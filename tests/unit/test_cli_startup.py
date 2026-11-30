import os
import subprocess
import sys
from pathlib import Path

SECRETS = ("JWT_SECRET", "SECRET_ENCRYPTION_KEY", "LEDGER_SIGNING_KEY")


def test_help_works_in_production_without_secrets(tmp_path: Path) -> None:
    env = {key: value for key, value in os.environ.items() if key not in SECRETS}
    env["ENVIRONMENT"] = "production"
    result = subprocess.run(
        [sys.executable, "-c", "from annexa.entrypoints.cli import app; app()", "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "run-jobs" in result.stdout
