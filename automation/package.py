"""Package reviewed service sources and describe the exact release candidate."""

import hashlib
import json
import os
import zipfile
from pathlib import Path


def build(output: Path, commit: str) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "pilot.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
        for path in sorted(Path("src/pilot_demo").rglob("*.py")):
            if path.is_symlink():
                raise ValueError(f"Cannot package symlink {path}")
            info = zipfile.ZipInfo(path.relative_to("src").as_posix())
            package.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    manifest = {
        "commit": commit,
        "file": archive.name,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
    return manifest


if __name__ == "__main__":
    build(Path("dist"), os.environ["GITHUB_SHA"])
