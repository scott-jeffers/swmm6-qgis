"""The plugin's Python dependencies: what it needs, whether QGIS has it, installing the rest.

QGIS's plugin repository takes no compiled code, so the engine comes from PyPI on first use.
Everything goes into a folder of the plugin's own under the QGIS profile
(``<profile>/python/swmm6-dependencies``), put at the END of ``sys.path``: a package QGIS
already has (numpy above all) is always QGIS's own, and nothing in QGIS's Python changes.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

#: swmm6-core, the model code shared with the RustGIS plugin, from the release it rides on.
CORE_VERSION = "0.6.3"
CORE_URL = f"https://github.com/scott-jeffers/swmm6-rustgis/releases/download/v{CORE_VERSION}/swmm6_core-{CORE_VERSION}-py3-none-any.whl"
#: Packages QGIS brings (or that the plugin does without): never installed by the plugin.
FROM_QGIS = {"numpy"}
OPTIONAL = {"rasterio"}  # terrain tools use QGIS's own GDAL instead
#: Import name of each distribution, where it differs.
IMPORT_NAME = {"swmm6-core": "swmm6", "hydrocouple.meshkit": "meshkit"}

Log = Callable[[str], None]


def folder() -> Path:
    """Where the plugin's own packages live."""
    override = os.environ.get("SWMM6_QGIS_DEPS")
    if override:
        return Path(override)
    try:
        from qgis.core import QgsApplication

        return Path(QgsApplication.qgisSettingsDirPath()) / "python" / "swmm6-dependencies"
    except Exception:  # noqa: BLE001 - outside QGIS (tests)
        return Path.home() / ".swmm6-qgis" / "dependencies"


def add_to_path() -> None:
    """Puts the plugin's folder on sys.path, after QGIS's own."""
    f = str(folder())
    if f not in sys.path:
        sys.path.append(f)
    importlib.invalidate_caches()


def _have(module: str) -> bool:
    try:
        importlib.import_module(module)
        return True
    except Exception:  # noqa: BLE001 - a broken install counts as missing
        return False


def missing() -> list[str]:
    """The distributions to install for the plugin to work (an empty list: ready)."""
    add_to_path()
    need = []
    if not _have("swmm6"):
        need.append("swmm6-core")
    for req in core_requirements():
        name = _dist(req)
        if name in FROM_QGIS or name in OPTIONAL:
            continue
        if not _have(IMPORT_NAME.get(name, name.replace("-", "_"))):
            need.append(name)
    if "swmm6-core" in need and "openswmm" not in need and not _have("openswmm"):
        need.append("openswmm")
    return need


def _dist(req: str) -> str:
    return re.split(r"[\s<>=!~;\[@]", req.strip(), maxsplit=1)[0].lower()


def core_requirements() -> list[str]:
    """swmm6-core's requirements, once it's installed; before that, the engine alone."""
    try:
        reqs = importlib.metadata.requires("swmm6-core") or []
    except importlib.metadata.PackageNotFoundError:
        return ["openswmm", "pyproj", "shapely"]
    return [r for r in reqs if "extra ==" not in r]


def python_executable() -> str:
    """The Python QGIS runs on (sys.executable is QGIS itself on Windows and macOS)."""
    exe = Path(sys.executable)
    if exe.name.lower().startswith("python"):
        return str(exe)
    names = ["python.exe", "python3.exe"] if os.name == "nt" else [f"python{sys.version_info[0]}.{sys.version_info[1]}", "python3", "python"]
    for base in (Path(sys.prefix), Path(sys.exec_prefix), Path(sys.prefix) / "bin", exe.parent, exe.parent / "bin"):
        for n in names:
            p = base / n
            if p.is_file():
                return str(p)
    found = shutil.which(names[0]) or shutil.which("python3")
    if found:
        return found
    raise RuntimeError("Couldn't find QGIS's Python to install the SWMM 6 engine with")


def install(log: Log = print, is_cancelled: Callable[[], bool] = lambda: False) -> list[str]:
    """Installs what's missing into the plugin's folder: swmm6-core without its dependencies,
    then each of those QGIS lacks. Returns what it installed."""
    target = folder()
    target.mkdir(parents=True, exist_ok=True)
    py = python_executable()
    installed: list[str] = []

    def pip(*args: str) -> None:
        cmd = [py, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--upgrade", "--target", str(target), *args]
        log(" ".join(cmd[3:]))
        env = {**os.environ, "PYTHONNOUSERSITE": "1"}
        creation = 0x08000000 if os.name == "nt" else 0  # no console window on Windows
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, creationflags=creation)
        assert proc.stdout is not None
        tail: list[str] = []
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                tail = (tail + [line])[-15:]
                log(line)
            if is_cancelled():
                proc.kill()
                raise RuntimeError("Cancelled")
        proc.stdout.close()
        if proc.wait() != 0:
            if any("no wheel matched" in t or "Source builds are supported only" in t for t in tail):
                v = f"{sys.version_info[0]}.{sys.version_info[1]}"
                raise RuntimeError(
                    f"The OpenSWMM 6 engine has no build for this QGIS's Python ({v}) yet: it has them for Python 3.10 to 3.13 "
                    "on Windows, macOS and Linux. QGIS's installers for Windows and macOS use one of those."
                )
            raise RuntimeError("pip failed:\n" + "\n".join(tail))

    if "swmm6-core" in missing():
        pip("--no-deps", os.environ.get("SWMM6_CORE_WHEEL") or CORE_URL)
        installed.append("swmm6-core")
        add_to_path()
    pinned = {_dist(r): r.split(";")[0].strip() for r in core_requirements()}
    rest = [pinned.get(n, n) for n in missing() if n != "swmm6-core"]
    if rest:
        # Their own dependencies may already be in QGIS (numpy): pip sees only the target,
        # so each is installed without dependencies, after checking it needs nothing else.
        pip("--no-deps", *rest)
        installed += [_dist(r) for r in rest]
    add_to_path()
    # A package installed without its dependencies may want one QGIS doesn't have (pyproj
    # wants certifi): install whatever the import names, one at a time.
    for _ in range(8):
        lacking = _first_missing_import()
        if lacking is None:
            break
        if lacking in FROM_QGIS:
            raise RuntimeError(f"QGIS's Python has no {lacking}, which the SWMM 6 engine needs")
        pip("--no-deps", lacking)
        installed.append(lacking)
        add_to_path()
    left = missing()
    if left or _first_missing_import():
        raise RuntimeError(f"Still missing after installing: {', '.join(left) or _first_missing_import()}")
    return installed


def _first_missing_import() -> str | None:
    """The first module that importing the core's pieces can't find, or None."""
    for mod in ("openswmm", "pyproj", "shapely", "swmm6.live", "swmm6.network"):
        try:
            importlib.import_module(mod)
        except ModuleNotFoundError as e:
            return (e.name or mod).split(".")[0]
        except Exception:  # noqa: BLE001 - a deeper failure is reported when used
            return None
    return None
