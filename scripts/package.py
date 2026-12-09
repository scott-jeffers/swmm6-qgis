#!/usr/bin/env python3
"""Packages the plugin as the zip QGIS installs (Plugins › Install from ZIP) and
plugins.qgis.org takes: dist/swmm6_qgis-<version>.zip, the swmm6_qgis folder inside it.

    python scripts/package.py
"""

from __future__ import annotations

import configparser
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "swmm6_qgis"
LIMIT = 20 * 1024 * 1024  # plugins.qgis.org's limit


def main() -> int:
    cp = configparser.ConfigParser()
    cp.read(PLUGIN / "metadata.txt", encoding="utf-8")
    version = cp.get("general", "version")
    for key in ("name", "qgisMinimumVersion", "description", "about", "version", "author", "email", "repository"):
        if not cp.get("general", key, fallback="").strip():
            raise SystemExit(f"metadata.txt has no {key}")
    out = ROOT / "dist" / f"swmm6_qgis-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(PLUGIN.rglob("*")):
            if f.is_dir() or "__pycache__" in f.parts or f.suffix in (".pyc", ".pyo"):
                continue
            if f.suffix in (".so", ".pyd", ".dll", ".dylib", ".exe"):
                raise SystemExit(f"plugins.qgis.org takes no binaries: {f}")
            z.write(f, Path("swmm6_qgis") / f.relative_to(PLUGIN))
        z.write(ROOT / "LICENSE", "swmm6_qgis/LICENSE")
    size = out.stat().st_size
    if size > LIMIT:
        raise SystemExit(f"{out.name} is {size / 1e6:.1f} MB, over plugins.qgis.org's 20 MB")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
