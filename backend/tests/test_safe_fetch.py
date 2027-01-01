"""The URL crawl must not reach internal addresses. DNS and the network are stubbed."""
import asyncio
import datetime
import ipaddress
import socket
import ssl

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from src.services import safe_fetch
from src.services.safe_fetch import UnsafeURL, fetch_public_page

PUBLIC = "93.184.216.34"


def _dns(monkeypatch, table):
    """Names come from the table (a list value answers once per lookup); IPs map to themselves."""
    real = socket.getaddrinfo

    def fake(host, port, *args, **kwargs):
        host = host.decode() if isinstance(host, bytes) else host
        try:
            ipaddress.ip_address(host)
            return real(host, port, *args, **kwargs)
        except ValueError:
            pass
        if host == "localhost":  # the test database may be there too
            return real(host, port, *args, **kwargs)
        answer = table.get(host)
        if answer is None:
            raise socket.gaierror("unknown")
        if isinstance(answer, list):
            answer = answer.pop(0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
                for a in answer.split()]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def _web(monkeypatch, handler):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(safe_fetch, "_transport", lambda: httpx.MockTransport(record))
    return seen


def _streamed(body: bytes):
    """A response that is read from the "network", like a real one."""
    async def chunks():
        yield body

    return httpx.Response(200, content=chunks())


def _page(request):
    return _streamed(b"<html>hello</html>")


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "172.16.1.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
    "100.64.0.1", "224.0.0.1", "255.255.255.255",
    "::1", "::", "fe80::1", "fc00::1", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "2002:7f00:1::", "64:ff9b::a00:1",
])
def test_internal_addresses_are_not_public(address):
    assert not safe_fetch._is_public(address)


def test_public_addresses_are_public():
    for address in (PUBLIC, "2606:2800:220:1::1", "::ffff:93.184.216.34"):
        assert safe_fetch._is_public(address), address


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://site.test/", "gopher://site.test/", "//site.test/",
    "http://user:pw@site.test/", "http://127.0.0.1:8002/health", "http://[::1]/",
    "http://[::ffff:10.0.0.1]/", "http://internal.test/", "http://mixed.test/",
    "http://nowhere.test/",
])
async def test_unsafe_urls_are_refused_without_any_request(monkeypatch, url):
    _dns(monkeypatch, {"site.test": PUBLIC, "internal.test": "10.0.0.5",
                       "mixed.test": f"{PUBLIC} 127.0.0.1"})
    seen = _web(monkeypatch, _page)
    with pytest.raises(UnsafeURL):
        await fetch_public_page(url)
    assert seen == []


async def test_connects_to_the_checked_address_with_the_original_name(monkeypatch):
    # A second lookup would answer with an internal address; there must be none.
    _dns(monkeypatch, {"site.test": [PUBLIC, "127.0.0.1"]})
    seen = _web(monkeypatch, _page)

    final, text = await fetch_public_page("https://site.test:8443/a?b=1")

    assert (final, text) == ("https://site.test:8443/a?b=1", "<html>hello</html>")
    assert str(seen[0].url) == f"https://{PUBLIC}:8443/a?b=1"
    assert seen[0].headers["host"] == "site.test:8443"
    assert seen[0].extensions["sni_hostname"] == "site.test"


@pytest.mark.parametrize("location", [
    "http://169.254.169.254/latest/meta-data/", "http://internal.test/",
    "//127.0.0.1/", "file:///etc/passwd",
])
async def test_redirect_to_internal_address_is_refused(monkeypatch, location):
    _dns(monkeypatch, {"site.test": PUBLIC, "internal.test": "192.168.0.9"})
    seen = _web(monkeypatch, lambda r: httpx.Response(302, headers={"location": location}))
    with pytest.raises(UnsafeURL):
        await fetch_public_page("http://site.test/")
    assert len(seen) == 1


async def test_relative_redirect_is_followed_and_loops_are_limited(monkeypatch):
    _dns(monkeypatch, {"site.test": PUBLIC})
    _web(monkeypatch, lambda r: _page(r) if r.url.path == "/b"
         else httpx.Response(301, headers={"location": "/b"}))
    assert (await fetch_public_page("http://site.test/a"))[0] == "http://site.test/b"

    seen = _web(monkeypatch, lambda r: httpx.Response(302, headers={"location": "/again"}))
    with pytest.raises(UnsafeURL, match="redirects"):
        await fetch_public_page("http://site.test/")
    assert len(seen) == safe_fetch.MAX_REDIRECTS + 1


async def test_large_compressed_and_slow_responses_are_refused(monkeypatch):
    _dns(monkeypatch, {"site.test": PUBLIC})
    monkeypatch.setattr(safe_fetch, "MAX_BYTES", 10)

    async def stream():
        for _ in range(3):
            yield b"12345"

    _web(monkeypatch, lambda r: httpx.Response(200, content=stream()))
    with pytest.raises(UnsafeURL, match="too large"):
        await fetch_public_page("http://site.test/")

    _web(monkeypatch, lambda r: httpx.Response(
        200, headers={"content-encoding": "gzip"}, content=stream()))
    with pytest.raises(UnsafeURL, match="compressed"):
        await fetch_public_page("http://site.test/")

    async def slow(*_):
        await asyncio.sleep(5)

    monkeypatch.setattr(safe_fetch, "TOTAL_TIMEOUT", 0.05)
    monkeypatch.setattr(safe_fetch, "_fetch", slow)
    with pytest.raises(asyncio.TimeoutError):
        await fetch_public_page("http://site.test/")


async def test_tls_certificate_is_checked_against_the_host_name(monkeypatch, tmp_path):
    """Real TLS on a local server: loopback is allowed for this test only."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "site.test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(minutes=10))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("site.test")]), False)
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    (tmp_path / "cert.pem").write_bytes(cert_pem)
    (tmp_path / "key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    server_ssl = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")

    async def serve(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0, ssl=server_ssl)
    port = server.sockets[0].getsockname()[1]
    trust = ssl.create_default_context(cadata=cert_pem.decode())
    monkeypatch.setattr(safe_fetch, "_transport", lambda: httpx.AsyncHTTPTransport(verify=trust))
    monkeypatch.setattr(safe_fetch, "_is_public", lambda _: True)
    _dns(monkeypatch, {"site.test": "127.0.0.1", "other.test": "127.0.0.1"})
    try:
        assert (await fetch_public_page(f"https://site.test:{port}/"))[1] == "ok"
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            await fetch_public_page(f"https://other.test:{port}/")
    finally:
        server.close()


def test_crawl_endpoint_refuses_internal_url_and_saves_public_page(client, tenants, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr("src.services.kb_service.build_index", lambda *_: None)
    _dns(monkeypatch, {"site.test": PUBLIC})
    _web(monkeypatch, lambda r: _streamed(b"<title>Refunds</title>30 days"))
    url = f"/api/businesses/{a.business_id}/kb/crawl"

    refused = client.post(url, headers=a.headers, json={"url": "http://127.0.0.1:8002/health"})
    saved = client.post(url, headers=a.headers, json={"url": "http://site.test/refunds"})

    assert (refused.status_code, refused.json()["detail"]) == (400, "Failed to crawl URL")
    assert (saved.status_code, saved.json()["title"]) == (201, "Refunds")
