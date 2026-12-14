"""Build/check a reproducible macOS installer; no runtime or secrets are bundled."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import textwrap
import tomllib
from pathlib import Path
from zipfile import ZipFile, ZipInfo

CLI = Path(__file__).resolve().parent
FRONTEND = CLI.parent / "frontend"
MANIFEST = FRONTEND / "src/features/admin/cli-tokens/macos-installer.json"
DOWNLOAD = FRONTEND / "src/app/downloads/npcink/[file]/installer.generated.json"
TEMPLATE = CLI / "install/macos.sh.in"


def artifacts() -> dict[Path, bytes]:
    project = tomllib.loads((CLI / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if project["dependencies"] or project["scripts"]["npcink"] != "npcink_cli.app:main":
        raise ValueError("The installer requires a dependency-free CLI and the known entrypoint.")
    version = project["version"]
    path = f"/downloads/npcink/npcink-cli-macos-{version}.sh"
    data = io.BytesIO()
    with ZipFile(data, mode="w") as archive:
        archive.writestr(
            ZipInfo("__main__.py"),
            "from npcink_cli.app import main\n\nraise SystemExit(main())\n",
        )
        for file in sorted((CLI / "npcink_cli").rglob("*.py")):
            archive.writestr(ZipInfo(file.relative_to(CLI).as_posix()), file.read_bytes())
    payload = "\n".join(textwrap.wrap(base64.b64encode(data.getvalue()).decode("ascii"), 76))
    template = TEMPLATE.read_text(encoding="utf-8")
    installer = template.replace("@VERSION@", version).replace("@PAYLOAD@", payload).encode()
    metadata = {"version": version, "path": path, "sha256": hashlib.sha256(installer).hexdigest()}
    download = json.dumps({"body": installer.decode("utf-8")}, ensure_ascii=False)
    return {
        DOWNLOAD: (download + "\n").encode(),
        MANIFEST: (json.dumps(metadata, indent=2) + "\n").encode(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if generated files drift")
    args = parser.parse_args()
    for path, data in artifacts().items():
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                raise SystemExit(f"Stale macOS installer artifact: {path.relative_to(CLI.parent)}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


if __name__ == "__main__":
    main()
