"""Download the embedding model for the image and check it (standard library only)."""
import hashlib
import sys
import urllib.request
from pathlib import Path

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
BASE = f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}/"
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}

for name, expected in FILES.items():
    target = Path(sys.argv[1]) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(BASE + name, target)
    found = hashlib.sha256(target.read_bytes()).hexdigest()
    if found != expected:
        sys.exit(f"{name}: checksum {found} does not match {expected}")
