import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.config import Settings

STRONG = {
    "secret_key": "k9Qm2xVf7Lp4Rt8Zc1Wn6Hb3Jd5Sg0Ya-uE",
    "webhook_secret": "Zp3Kf9Qa1Xr7Mv5Tn2Bc8Wd4Lh6Gj0Ys-oI",
    "database_url": "postgresql+asyncpg://nexus:s3cret-real@db/nexus",
    "environment": "production",
    "allowed_origins": "https://app.nexus.test",
}


def test_strong_production_settings_pass():
    Settings(_env_file=None, **STRONG).check_startup()


@pytest.mark.parametrize("change", [
    {"secret_key": ""},
    {"secret_key": "dev-secret-change-in-production"},
    {"secret_key": "a" * 40},
    {"webhook_secret": ""},
    {"webhook_secret": "your_webhook_secret"},
    {"database_url": "postgresql+asyncpg://nexus:nexus_password@db/nexus"},
    {"allowed_origins": "*"},
])
def test_unsafe_settings_are_refused(change):
    with pytest.raises(RuntimeError, match="Refusing to start"):
        Settings(_env_file=None, **{**STRONG, **change}).check_startup()


def test_app_does_not_start_without_secrets(tmp_path):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    result = subprocess.run(
        [sys.executable, "-c", "import src.main"], cwd=tmp_path, env=env,
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "Refusing to start" in result.stderr
