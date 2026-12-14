import subprocess
import sys
from pathlib import Path

CLI = Path(__file__).resolve().parents[1]


def test_macos_installer_matches_shipped_cli_and_manifest() -> None:
    subprocess.run([sys.executable, str(CLI / "build_macos_installer.py"), "--check"], check=True)
