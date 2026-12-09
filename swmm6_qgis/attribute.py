"""The Attribute panel: one element at a time, the way InfoWater Pro's Attribute tab works.

At the top, the results to show (this model's run, or a saved scenario's) and the
reporting time, which moves with QGIS's Temporal Controller both ways. Then the element,
found by ID or taken from the map's selection, with its inputs to edit (Save Changes writes
them to the GeoPackage and the .inp) and its results at that time and at their peak.
Graph, Report and HGL Profile act on it.

The logic that doesn't need Qt (``results_text``, ``report_lines``, ``sources``) is kept
apart from the dock so the tests can call it headless.
"""

from __future__ import annotations

import html
import tempfile
import webbrowser
from pathlib import Path
from typing import Any

import numpy as np

KIND_TABLE = {"node": "nodes", "link": "links", "subcatchment": "subcatchments"}
TABLE_KIND = {v: k for k, v in KIND_TABLE.items()}
VARIABLES = {
    "node": [
        ("depth", "Depth"),
        ("head", "Head (HGL)"),
        ("volume", "Volume"),
        ("lateral_inflow", "Lateral inflow"),
        ("total_inflow", "Total inflow"),
        ("overflow", "Flooding"),
    ],
    "link": [("flow", "Flow"), ("depth", "Depth"), ("velocity", "Velocity"), ("volume", "Volume"), ("capacity", "Capacity (depth/full)")],
    "subcatchment": [("rainfall", "Rainfall"), ("runoff", "Runoff"), ("infil", "Infiltration"), ("evap", "Evaporation")],
}
# Columns a run adds to the layers (not inputs to edit).
RESULT_PREFIXES = ("peak_", "depth_", "flood_", "surcharge_", "flow_", "inflow_", "status", "cmp_", "stats_", "runoff_coeff", "time_", "kind")
LATEST = "latest"


# ---------------------------------------------------------------------------------------
# Without Qt
# ---------------------------------------------------------------------------------------


def sources(model: Any) -> list[tuple[str, str, Path]]:
    """Where results can come from: (id, label, .out) for this run and each saved scenario."""
    from swmm6 import store

    meta = store.meta(model.gpkg)
    out = [(LATEST, f"This model's run ({model.out.name})", Path(meta["results"]) if meta.get("results") else model.out)]
    folder = model.inp.parent / f"{model.inp.stem} scenarios"
    if folder.is_dir():
        for p in sorted(folder.glob("*.out"), key=lambda p: p.stat().st_mtime):
            out.append((f"s:{p.stem}", f"Scenario {p.stem}", p))
    return out


def times_of(out: Path) -> list[str]:
    from swmm6 import engine

    if not out.is_file():
        return []
    with engine.results(out) as r:
        return [t.strftime("%Y-%m-%d %H:%M") for t in engine.result_times(r)]


def fmt(v: float) -> str:
    v = float(v)
    if not np.isfinite(v):
        return "—"
    return f"{v:.4g}" if abs(v) < 1e5 else f"{v:,.0f}"


def units_line(model: Any) -> str:
    from swmm6 import store

    meta = store.meta(model.gpkg)
    us = meta.get("unit_system", "US") == "US"
    flow = str(meta.get("flow_units") or ("CFS" if us else "CMS")).split(".")[-1]
    return f"Units: flow {flow}, depth and head {'ft' if us else 'm'}, volume {'ft³' if us else 'm³'}, velocity {'ft/s' if us else 'm/s'}."


def results_text(model: Any, kind: str, name: str, out: Path, i: int) -> str:
    """The element's results at reporting time ``i`` and at their peaks."""
    from swmm6 import engine

    if not out.is_file():
        return "No results yet: SWMM 6 › Run."
    lines: list[str] = []
    with engine.results(out) as r:
        times = [t.strftime("%Y-%m-%d %H:%M") for t in engine.result_times(r)]
        if not times:
            return "These results have no reporting times."
        i = max(0, min(i, len(times) - 1))
        have = set(engine.series_variables(r, kind))
        lines.append(f"At {times[i]}:")
        peaks = []
        for var, label in VARIABLES[kind]:
            if var not in have:
                continue
            try:
                v = np.asarray(engine.series(r, kind, name, var), dtype=float)
            except Exception:  # noqa: BLE001 - not in this results file
                continue
            if not len(v):
                continue
            lines.append(f"  {label}: {fmt(v[min(i, len(v) - 1)])}")
            k = int(np.nanargmax(v)) if np.isfinite(v).any() else 0
            peaks.append(f"  {label}: {fmt(v[k])}" + (f" at {times[min(k, len(times) - 1)]}" if float(v[k]) != 0 else ""))
    if peaks:
        lines += ["Peaks:", *peaks]
    else:
        lines.append(f"  No {kind} called {name} in these results.")
    row = element_row(model, KIND_TABLE[kind], name) or {}
    if row.get("status"):
        lines.append(f"Status: {row['status']}")
    lines.append(units_line(model))
    return "\n".join(lines)


def element_row(model: Any, table: str, name: str) -> dict | None:
    from swmm6 import store

    if table not in store.tables(model.gpkg):
        return None
    return next((f["properties"] for f in store.read_features(model.gpkg, table) if str(f["properties"].get("name")) == name), None)


def find_element(model: Any, name: str) -> tuple[str, str] | None:
    """(kind, name) of the node, link or subcatchment called ``name``."""
    for table in ("nodes", "links", "subcatchments"):
        if element_row(model, table, name) is not None:
            return TABLE_KIND[table], name
    return None


def inputs(model: Any, kind: str, name: str) -> list[tuple[str, Any]]:
    """The element's input attributes (what a run doesn't write)."""
    from swmm6 import store

    row = element_row(model, KIND_TABLE[kind], name) or {}
    res_cols = set((store.meta(model.gpkg).get("result_columns") or {}).get(KIND_TABLE[kind], []))
    return [(k, v) for k, v in row.items() if k != "name" and k not in res_cols and not k.startswith(RESULT_PREFIXES)]


def report_lines(rpt: Path, name: str) -> str:
    """Every line of the status report about the element, by table."""
    if not rpt.is_file():
        return "No status report yet: SWMM 6 › Run."
    lines: list[str] = []
    section, after_stars = "", False
    for raw in rpt.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if s and set(s) <= {"*"}:
            after_stars = not after_stars  # a title sits between two lines of stars
            continue
        if after_stars and s:
            section = s
            continue
        toks = s.split()
        if toks and toks[0] == name:
            if section and f"{section}:" not in lines:
                lines.append(f"{section}:")
            lines.append("  " + s)
    return "\n".join(lines) or f"The status report has no table rows for {name}."


def graph_page(model: Any, kind: str, names: list[str], out: Path) -> Path:
    """A page of the elements' results over time (swmm6-core's charts), in the model's
    folder (or the temp folder when that's read-only)."""
    from swmm6 import charts, engine, store

    meta = store.meta(model.gpkg)
    us = meta.get("unit_system", "US") == "US"
    flow = str(meta.get("flow_units") or ("CFS" if us else "CMS")).split(".")[-1]
    unit = {"depth": "ft" if us else "m", "head": "ft" if us else "m", "velocity": "ft/s" if us else "m/s",
            "flow": flow, "total_inflow": flow, "overflow": flow, "runoff": flow, "lateral_inflow": flow,
            "rainfall": "in/hr" if us else "mm/hr", "infil": "in/hr" if us else "mm/hr"}  # fmt: skip
    panels = []
    with engine.results(out) as r:
        t = [x.isoformat() for x in engine.result_times(r)]
        have = set(engine.series_variables(r, kind))
        for var, label in VARIABLES[kind]:
            if var not in have:
                continue
            series = []
            for el in names:
                try:
                    vals = np.asarray(engine.series(r, kind, el, var), dtype=float)
                except Exception:  # noqa: BLE001
                    continue
                series.append({"name": el, "t": t, "v": [round(float(v), 5) if np.isfinite(v) else None for v in vals]})
            if series and any(any(v for v in s["v"] if v) for s in series):
                panels.append({"title": f"{kind.title()} {label}", "unit": unit.get(var, ""), "series": series, "fits": []})
    if not panels:
        raise ValueError(f"No results for {', '.join(names)} in {out.name}")
    page = charts.series_page(f"{model.inp.stem}: {kind} {', '.join(names)}", panels)
    return write_page(model, f"{model.inp.stem} {kind} {'-'.join(names)[:60]}.html", page)


def write_page(model: Any, filename: str, text: str) -> Path:
    safe = "".join(c if c.isalnum() or c in " ._-" else "_" for c in filename)
    for folder in (model.inp.parent / f"{model.inp.stem} pages", Path(tempfile.gettempdir()) / "swmm6-qgis"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / safe
            target.write_text(text, encoding="utf-8")
            return target
        except OSError:
            continue
    raise OSError("Couldn't write the page anywhere")


def report_page(model: Any, name: str, text: str) -> Path:
    body = html.escape(text)
    page = (
        "<!doctype html><meta charset=utf-8><title>{t}</title>"
        "<style>body{{font:14px system-ui,sans-serif;margin:2em;color:#222}}pre{{font:13px ui-monospace,monospace}}</style>"
        "<h1>{t}</h1><pre>{b}</pre>"
    ).format(t=html.escape(f"{model.inp.stem}: status report for {name}"), b=body)
    return write_page(model, f"{model.inp.stem} report {name}.html", page)


def open_page(path: Path) -> bool:
    import os
    import sys

    if os.environ.get("CI") or os.environ.get("SWMM6_NO_DIALOG"):
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
            return True
        return webbrowser.open(path.as_uri())
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------------------
# HGL profile
# ---------------------------------------------------------------------------------------


def best_route(net: Any, nodes: list[str]) -> tuple[str, list[str]]:
    """The profile's path from selected nodes: one node runs on down to its outfall; two or
    more, the path between two of them (either way) that passes the most of them."""
    from swmm6 import profile

    nodes = [n for n in nodes if n in net.nodes][:12]
    if not nodes:
        raise ValueError("The selected nodes aren't in the model")
    if len(nodes) == 1:
        return profile.route_through(net, nodes)
    wanted = set(nodes)
    best: tuple[int, int, str, list[str]] | None = None
    for x in nodes:
        for y in nodes:
            if x == y:
                continue
            route = net._bfs(x, y, "down")
            if not route:
                continue
            on = {x} | {str(net.links[lk]["to_node"]) for lk in route}
            score = (len(on & wanted), -len(route))
            if best is None or score > best[:2]:
                best = (*score, x, route)
    if best is None:
        return profile.route_through(net, nodes[:2])
    return best[2], best[3]


def hgl_profile(model: Any, nodes: list[str], links: list[str] | None = None, out: Path | None = None, at_time: int | None = None) -> tuple[Path, list[str]]:
    """The HGL profile page along the nodes (or a run of links); its path and summary."""
    from swmm6 import network, profile, store

    net = network.Network.read(model.gpkg)
    if links and not nodes:
        first, last = net.links.get(links[0]), net.links.get(links[-1])
        nodes = [str(first["from_node"]), str(last["to_node"])] if first and last else []
    if not nodes:
        raise ValueError("Select one node (to profile down to its outfall), two or more nodes, or a run of links on the map first")
    a, route = best_route(net, nodes)
    meta = store.meta(model.gpkg)
    unit = meta.get("unit_system", "US")
    if out is None:
        out = Path(meta["results"]) if meta.get("results") else (model.out if model.out.is_file() else None)
    data = profile.build(net, a, route, out, unit, f"{model.inp.stem}: HGL profile", at_time=at_time)
    end = data["stations"][-1]["name"]
    data["title"] = f"{model.inp.stem}: HGL profile {a} to {end}"
    try:
        profile.add_surface(data, model, net)
    except Exception:  # noqa: BLE001 - the 1D profile stands on its own
        pass
    target = write_page(model, f"{model.inp.stem} profile {a} to {end}.html", "")
    profile.write(data, target)
    lines = [f"HGL profile from {a} to {end}: {len(route)} links, {len(data['stations'])} nodes."]
    lines += profile.summary(data)
    return target, lines


# ---------------------------------------------------------------------------------------
# The dock
# ---------------------------------------------------------------------------------------


def make_dock(plugin: Any) -> Any:
    """The Attribute dock (built late: Qt widgets need the QGIS app)."""
    from qgis.core import Qgis, QgsProject
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import (
        QAbstractItemView,
        QComboBox,
        QDockWidget,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QPlainTextEdit,
        QPushButton,
        QSlider,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    from . import model as mdl

    align = getattr(Qt, "Orientation", Qt).Horizontal
    editable = getattr(Qt, "ItemFlag", Qt).ItemIsEditable

    class AttributeDock(QDockWidget):
        def __init__(self) -> None:
            super().__init__("SWMM 6 Attribute")
            self.setObjectName("Swmm6AttributeDock")
            self.iface = plugin.iface
            self.element: tuple[str, str] | None = None
            self.times: list[str] = []
            self._quiet = False
            w = QWidget()
            lay = QVBoxLayout(w)
            row = QHBoxLayout()
            row.addWidget(QLabel("Results"))
            self.source = QComboBox()
            row.addWidget(self.source, 1)
            lay.addLayout(row)
            row = QHBoxLayout()
            self.slider = QSlider(align)
            self.time_label = QLabel("—")
            row.addWidget(self.slider, 1)
            row.addWidget(self.time_label)
            lay.addLayout(row)
            row = QHBoxLayout()
            self.find_box = QLineEdit()
            self.find_box.setPlaceholderText("Node, link or subcatchment ID")
            find = QPushButton("Find")
            use = QPushButton("Use Map Selection")
            row.addWidget(self.find_box, 1)
            row.addWidget(find)
            row.addWidget(use)
            lay.addLayout(row)
            self.title = QLabel("Choose an element: Find, or select one on the map.")
            self.title.setWordWrap(True)
            lay.addWidget(self.title)
            self.table = QTableWidget(0, 2)
            self.table.setHorizontalHeaderLabels(["Input", "Value"])
            self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            self.table.verticalHeader().setVisible(False)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            lay.addWidget(self.table, 2)
            save = QPushButton("Save Changes")
            lay.addWidget(save)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            lay.addWidget(self.text, 2)
            row = QHBoxLayout()
            for label, slot in (("Graph", self.graph), ("Report", self.report), ("HGL Profile", plugin.hgl_profile)):
                b = QPushButton(label)
                b.clicked.connect(slot)
                row.addWidget(b)
            lay.addLayout(row)
            self.setWidget(w)
            find.clicked.connect(self.find)
            self.find_box.returnPressed.connect(self.find)
            use.clicked.connect(self.use_selection)
            save.clicked.connect(self.save)
            self.source.currentIndexChanged.connect(self.source_changed)
            self.slider.valueChanged.connect(self.slider_moved)
            nav = self.iface.mapCanvas().temporalController()
            nav.updateTemporalRange.connect(self.map_time_changed)
            self.iface.mapCanvas().selectionChanged.connect(self.selection_changed)

        # -- state ---------------------------------------------------------------------
        def model(self) -> Any:
            try:
                return mdl.active()
            except Exception:  # noqa: BLE001
                return None

        def out(self) -> Path | None:
            m = self.model()
            if m is None:
                return None
            sid = self.source.currentData()
            for s, _, p in sources(m):
                if s == sid:
                    return p
            return sources(m)[0][2]

        def refresh(self) -> None:
            """The model or its results changed: the sources, times and element again."""
            m = self.model()
            self._quiet = True
            try:
                chosen = self.source.currentData()
                self.source.clear()
                if m is not None:
                    for sid, label, _ in sources(m):
                        self.source.addItem(label, sid)
                    k = self.source.findData(chosen)
                    self.source.setCurrentIndex(max(k, 0))
                self._load_times()
            finally:
                self._quiet = False
            self.show_element()

        def _load_times(self) -> None:
            out = self.out()
            self.times = times_of(out) if out else []
            self.slider.setRange(0, max(len(self.times) - 1, 0))
            self.slider.setEnabled(bool(self.times))
            self._label()

        def _label(self) -> None:
            i = self.slider.value()
            self.time_label.setText(self.times[i][5:] if self.times else "—")

        # -- events --------------------------------------------------------------------
        def source_changed(self, _: int) -> None:
            if self._quiet:
                return
            self._load_times()
            self.show_element()

        def slider_moved(self, i: int) -> None:
            self._label()
            if self._quiet:
                return
            nav = self.iface.mapCanvas().temporalController()
            try:
                if nav.totalFrameCount() > i:
                    self._quiet = True
                    nav.setCurrentFrameNumber(i)
            finally:
                self._quiet = False
            self.show_results()

        def map_time_changed(self, rng: Any) -> None:
            if self._quiet or not self.times or rng is None or not rng.begin().isValid():
                return
            stamp = rng.begin().toString("yyyy-MM-dd HH:mm")
            i = min(range(len(self.times)), key=lambda k: abs(_minutes(self.times[k]) - _minutes(stamp)))
            self._quiet = True
            try:
                self.slider.setValue(i)
            finally:
                self._quiet = False
            self.show_results()

        def selection_changed(self, layer: Any) -> None:
            if layer is None or not self.isVisible():
                return
            table = layer.customProperty("swmm6/table")
            if table in TABLE_KIND and layer.selectedFeatureCount():
                f = layer.selectedFeatures()[0]
                if "name" in f.fields().names():
                    self.element = (TABLE_KIND[table], str(f["name"]))
                    self.show_element()

        # -- actions -------------------------------------------------------------------
        def find(self) -> None:
            m = self.model()
            name = self.find_box.text().strip()
            if m is None or not name:
                return
            hit = find_element(m, name)
            if hit is None:
                plugin._bar(f"No node, link or subcatchment called {name}", Qgis.MessageLevel.Warning)
                return
            self.element = hit
            self.show_element()
            layer = mdl.find_layer(m, KIND_TABLE[hit[0]])
            if layer is not None:
                layer.selectByExpression(f"\"name\" = '{name.replace(chr(39), chr(39) * 2)}'")
                if layer.selectedFeatureCount():
                    self.iface.mapCanvas().zoomToSelected(layer)
                    if hit[0] == "node":
                        self.iface.mapCanvas().zoomScale(2500)
                    self.iface.mapCanvas().refresh()

        def use_selection(self) -> None:
            for layer in QgsProject.instance().mapLayers().values():
                if layer.customProperty("swmm6/table") in TABLE_KIND and getattr(layer, "selectedFeatureCount", lambda: 0)():
                    self.selection_changed(layer)
                    return
            plugin._bar("Select a node, link or subcatchment of the model on the map first.", Qgis.MessageLevel.Warning)

        def show_element(self) -> None:
            m = self.model()
            self.table.setRowCount(0)
            if m is None or self.element is None:
                self.text.setPlainText("")
                return
            kind, name = self.element
            row = element_row(m, KIND_TABLE[kind], name) or {}
            what = row.get("kind") or kind.title()
            self.title.setText(f"<b>{html.escape(str(what))} {html.escape(name)}</b>")
            fields = inputs(m, kind, name)
            self.table.setRowCount(len(fields))
            for r, (k, v) in enumerate(fields):
                key = QTableWidgetItem(k)
                key.setFlags(key.flags() & ~editable)
                self.table.setItem(r, 0, key)
                self.table.setItem(r, 1, QTableWidgetItem("" if v is None else str(v)))
            self.show_results()

        def show_results(self) -> None:
            m, out = self.model(), self.out()
            if m is None or self.element is None or out is None:
                return
            kind, name = self.element
            try:
                self.text.setPlainText(results_text(m, kind, name, out, self.slider.value()))
            except Exception as e:  # noqa: BLE001
                self.text.setPlainText(str(e))

        def save(self) -> None:
            m = self.model()
            if m is None or self.element is None:
                return
            kind, name = self.element
            layer = mdl.find_layer(m, KIND_TABLE[kind])
            if layer is None:
                return
            ids = [f.id() for f in layer.getFeatures(f"\"name\" = '{name.replace(chr(39), chr(39) * 2)}'")]
            if not ids:
                return
            old = dict(inputs(m, kind, name))
            started = not layer.isEditable()
            if started:
                layer.startEditing()
            changed = 0
            for r in range(self.table.rowCount()):
                k, text = self.table.item(r, 0).text(), self.table.item(r, 1).text().strip()
                was = old.get(k)
                if str("" if was is None else was) == text:
                    continue
                idx = layer.fields().indexOf(k)
                if idx < 0:
                    continue
                value: Any = text
                if isinstance(was, (int, float)) and not isinstance(was, bool):
                    try:
                        value = type(was)(float(text)) if isinstance(was, int) and float(text).is_integer() else float(text)
                    except ValueError:
                        plugin._bar(f"{k} needs a number", Qgis.MessageLevel.Warning)
                        if started:
                            layer.rollBack()
                        return
                layer.changeAttributeValue(ids[0], idx, value)
                changed += 1
            if not changed:
                if started:
                    layer.rollBack()
                plugin._bar("Nothing changed.")
                return
            if not layer.commitChanges():
                plugin._bar("QGIS couldn't save: " + "; ".join(layer.commitErrors()), Qgis.MessageLevel.Critical)
                return
            try:
                lines = mdl.core().live.sync(m)
            except Exception as e:  # noqa: BLE001
                plugin._bar(f"Saved on the map, but not into {m.inp.name}: {e}", Qgis.MessageLevel.Warning)
                return
            plugin._bar(
                f"Saved {changed} change{'s' if changed != 1 else ''} to {name} in {m.inp.name}. Run to see the results." + (f" {lines[0]}" if lines else ""),
                Qgis.MessageLevel.Success,
            )
            self.show_element()

        def graph(self) -> None:
            m, out = self.model(), self.out()
            if m is None or self.element is None or out is None:
                plugin._bar("Choose an element first: Find, or Use Map Selection.", Qgis.MessageLevel.Warning)
                return
            try:
                path = graph_page(m, self.element[0], [self.element[1]], out)
            except Exception as e:  # noqa: BLE001
                plugin._bar(str(e), Qgis.MessageLevel.Warning)
                return
            if not open_page(path):
                plugin._bar(f"Saved as {path}")

        def report(self) -> None:
            m = self.model()
            if m is None or self.element is None:
                plugin._bar("Choose an element first: Find, or Use Map Selection.", Qgis.MessageLevel.Warning)
                return
            text = report_lines(m.rpt, self.element[1])
            self.text.setPlainText(text)
            path = report_page(m, self.element[1], text)
            open_page(path)

    return AttributeDock()


def _minutes(stamp: str) -> float:
    from datetime import datetime

    return datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M").timestamp() / 60.0
