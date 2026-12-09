"""What each tool does, without the interface: used by the menu, the toolbar and Processing.

The work in ``open_files``, ``run`` and ``check`` touches no layer, so it can run off QGIS's
main thread; ``show_*`` put the results on the map and run on the main thread.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import model as mdl

Log = Callable[[str], None]


def _quiet(_: str) -> None:
    pass


def open_files(inp: Path, crs: str = "", log: Log = _quiet) -> tuple[Any, list[str]]:
    """Builds the model's layers (its GeoPackage beside it). Returns the model and a report."""
    c = mdl.core()
    inp = Path(inp).resolve()
    if not inp.is_file():
        raise ValueError(f"No SWMM model at {inp}")
    prev = c.live.Model.of(inp) if c.store.path_for(inp).is_file() else None
    model = c.live.Model(inp, crs or (prev.crs if prev else ""), prev.anchor if prev else (0.0, 0.0))
    if prev is None or crs or c.live.needs_rebuild(model) or c.live.newer_results(model):
        out = c.live.build(model, log)
    else:
        out = c.live.Outcome(messages=[f"{inp.name}: its layers are up to date."], has_results=model.out.is_file())
    lines = list(out.messages)
    if getattr(out, "placement", ""):
        lines.append(f"Placed: {out.placement}")
    return model, lines


def show_model(model: Any) -> list[str]:
    mdl.set_active(model.inp)
    shown = [layer.name() for layer in mdl.show_model(model)]
    shown += [layer.name() for layer in mdl.show_steps(model)]
    return shown


def run(model: Any, log: Log = _quiet) -> list[str]:
    """Saves edits made on the layers into the .inp, runs it, writes the results."""
    c = mdl.core()
    out = c.live.run(model, log, plugin_version=_version())
    return list(out.messages)


def check(model: Any) -> tuple[list[dict], list[str]]:
    """Check Model: problems to fix before running."""
    c = mdl.core()
    net = c.network.Network.read(model.gpkg)
    unit = c.store.meta(model.gpkg).get("unit_system", "US")
    issues = net.check(unit)
    counts = {s: sum(1 for i in issues if i["severity"] == s) for s in ("Error", "Warning", "Info")}
    lines = [f"Model check of {model.inp.name}: {counts['Error']} errors, {counts['Warning']} warnings, {counts['Info']} notes."]
    lines += [f"{i['severity']}: {i['element_kind']} {i['element']}: {i['issue']}" + (f" ({i['detail']})" if i.get("detail") else "") for i in issues[:200]]
    return issues, lines


def _version() -> str:
    import configparser

    cp = configparser.ConfigParser()
    cp.read(Path(__file__).with_name("metadata.txt"), encoding="utf-8")
    return f"QGIS plugin {cp.get('general', 'version', fallback='?')}"
