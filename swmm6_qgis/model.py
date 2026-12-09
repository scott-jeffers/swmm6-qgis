"""The model on QGIS's map: its GeoPackage layers in a group, their styles, the active model.

swmm6-core keeps the model as GeoPackage tables beside the .inp (nodes, links,
subcatchments, outlets, rain gages, and after a run the results over time). This module
shows them as QGIS layers, colours them by their results, and makes the tables of results
over time play on QGIS's time controller.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsClassificationJenks,
    QgsGraduatedSymbolRenderer,
    QgsLayerTreeGroup,
    QgsMarkerSymbol,
    QgsProject,
    QgsRendererCategory,
    QgsStyle,
    QgsSymbol,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

KEY = "swmm6"
STATUS_COLORS = {
    "nodes": {"Flooding": "#d7191c", "Surcharged": "#fdae61", "OK": "#2c7bb6"},
    "links": {"Over capacity": "#d7191c", "Full": "#fdae61", "OK": "#2c7bb6"},
}
SEVERITY_COLORS = {"Error": "#d7191c", "Warning": "#fdae61", "Info": "#2c7bb6"}


def core() -> Any:
    """swmm6-core's modules (imported late: they may not be installed yet)."""
    from swmm6 import live, network, store

    class Core:
        pass

    c = Core()
    c.live, c.network, c.store = live, network, store  # type: ignore[attr-defined]
    return c


# ---------------------------------------------------------------------------------------
# The active model
# ---------------------------------------------------------------------------------------


def set_active(inp: Path) -> None:
    QgsProject.instance().writeEntry(KEY, "model", str(inp))


def active_path() -> Path | None:
    value, ok = QgsProject.instance().readEntry(KEY, "model", "")
    if ok and value and Path(value).is_file():
        return Path(value)
    for layer in QgsProject.instance().mapLayers().values():
        inp = layer.customProperty(f"{KEY}/inp")
        if inp and Path(inp).is_file():
            return Path(inp)
    return None


def active(path: str | Path | None = None) -> Any:
    """The model named, or the one opened last."""
    c = core()
    inp = Path(path) if path else active_path()
    if inp is None:
        raise ValueError("Open a SWMM model first (SWMM 6 › Open Model)")
    if not inp.is_file():
        raise ValueError(f"No model at {inp}")
    return c.live.Model.of(inp.resolve())


# ---------------------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------------------


def layer_name(model: Any, table: str) -> str:
    c = core()
    label = (c.store.TABLES.get(table) or c.store.STEP_TABLES.get(table) or (table.title(),))[-1]
    if table == "issues":
        label = "Model Check"
    return f"{model.inp.stem} {label}"


def group_of(model: Any) -> QgsLayerTreeGroup:
    """The model's group in the Layers panel, made at the top if it's new."""
    root = QgsProject.instance().layerTreeRoot()
    for g in root.findGroups():
        if g.customProperty(f"{KEY}/inp") == str(model.inp):
            return g
    g = root.insertGroup(0, model.inp.stem)
    g.setCustomProperty(f"{KEY}/inp", str(model.inp))
    return g


def find_layer(model: Any, table: str) -> QgsVectorLayer | None:
    for layer in QgsProject.instance().mapLayers().values():
        if layer.customProperty(f"{KEY}/inp") == str(model.inp) and layer.customProperty(f"{KEY}/table") == table:
            return layer  # type: ignore[return-value]
    return None


def show_table(model: Any, table: str, group: QgsLayerTreeGroup | None = None, visible: bool = True) -> QgsVectorLayer | None:
    """The table as a layer of the model's group (reloaded if it's there already)."""
    c = core()
    if table not in c.store.tables(model.gpkg):
        return None
    layer = find_layer(model, table)
    if layer is not None:
        layer.dataProvider().reloadData()
        layer.updateFields()
        layer.updateExtents()
        layer.triggerRepaint()
        return layer
    layer = QgsVectorLayer(f"{model.gpkg}|layername={table}", layer_name(model, table), "ogr")
    if not layer.isValid():
        raise RuntimeError(f"QGIS couldn't read the {table} table of {model.gpkg}")
    layer.setCustomProperty(f"{KEY}/inp", str(model.inp))
    layer.setCustomProperty(f"{KEY}/table", table)
    QgsProject.instance().addMapLayer(layer, False)
    node = (group or group_of(model)).insertLayer(0, layer)
    node.setItemVisibilityChecked(visible)
    return layer


def show_model(model: Any) -> list[QgsVectorLayer]:
    """The model's own layers, nodes on top, subcatchments at the bottom."""
    c = core()
    group = group_of(model)
    shown = []
    for table in c.store.MODEL_TABLES:  # bottom first; each goes on top of the last
        layer = show_table(model, table, group)
        if layer is not None:
            shown.append(layer)
    style(model)
    return shown


def show_steps(model: Any, visible: bool | None = None) -> list[QgsVectorLayer]:
    """The results over time, in a sub-group, playing on QGIS's time controller. The group
    starts hidden (with the time controller off it would draw every time at once); Animate
    shows it."""
    c = core()
    if "node_steps" not in c.store.tables(model.gpkg):
        return []
    group = group_of(model)
    sub = next((g for g in group.findGroups() if g.name() == "Results over time"), None)
    if sub is None:
        sub = group.insertGroup(0, "Results over time")
        sub.setItemVisibilityChecked(False)
    if visible is not None:
        sub.setItemVisibilityChecked(visible)
    shown = []
    for table in ("link_steps", "node_steps"):
        layer = show_table(model, table, sub)
        if layer is None:
            continue
        # Each row lasts one (written) reporting step: start and end from expressions, so the
        # filter runs in QGIS (as text in the GeoPackage the times don't compare with QGIS's
        # own, and an instant on a frame's start would be missed).
        tp = layer.temporalProperties()
        tp.setMode(Qgis.VectorTemporalMode.FeatureDateTimeStartAndEndFromExpressions)
        tp.setStartExpression('to_datetime("time")')
        tp.setEndExpression(f'to_datetime("time") + make_interval(seconds:={frame_seconds(model)})')
        tp.setIsActive(True)
        _style_steps(layer, table)
        shown.append(layer)
    return shown


def frame_seconds(model: Any) -> int:
    """The time between the rows of the results over time (a run's reporting step, or a
    multiple of it when the run was thinned to fit)."""
    import sqlite3
    from datetime import datetime

    with sqlite3.connect(str(model.gpkg)) as con:
        times = [r[0] for r in con.execute("SELECT DISTINCT time FROM node_steps ORDER BY time LIMIT 2")]
    if len(times) < 2:
        return 300
    a, b = (datetime.fromisoformat(t) for t in times)
    return max(int((b - a).total_seconds()), 1)


# ---------------------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------------------


def style(model: Any) -> list[str]:
    """Colours nodes and links by their status after a run, subcatchments by runoff."""
    done = []
    for table in ("nodes", "links"):
        layer = find_layer(model, table)
        if layer is None or layer.fields().indexOf("status") < 0:
            continue
        cats = []
        for value, color in STATUS_COLORS[table].items():
            sym = QgsSymbol.defaultSymbol(layer.geometryType())
            sym.setColor(QColor(color))
            if table == "links":
                sym.setWidth(0.5 if value == "OK" else 1.2)
            else:
                sym.setSize(2.0 if value == "OK" else 3.6)
            cats.append(QgsRendererCategory(value, sym, value))
        layer.setRenderer(QgsCategorizedSymbolRenderer("status", cats))
        layer.triggerRepaint()
        done.append(layer.name())
    sub = find_layer(model, "subcatchments")
    if sub is not None and sub.fields().indexOf("runoff_coeff") >= 0:
        renderer = QgsGraduatedSymbolRenderer("runoff_coeff")
        ramp = QgsStyle.defaultStyle().colorRamp("YlOrBr")
        if ramp is not None:
            renderer.updateColorRamp(ramp)
        renderer.setClassificationMethod(QgsClassificationJenks())
        renderer.updateClasses(sub, 5)
        sub.setRenderer(renderer)
        sub.setOpacity(0.6)
        sub.triggerRepaint()
        done.append(sub.name())
    return done


def _style_steps(layer: QgsVectorLayer, table: str) -> None:
    if table == "node_steps":
        field, breaks = "pct_full", [(0, "#2c7bb6"), (50, "#abd9e9"), (80, "#fdae61"), (100, "#d7191c")]
        sym = QgsMarkerSymbol.createSimple({"name": "circle", "size": "2.4", "outline_style": "no"})
        prop = "fill_color"
    else:
        field, breaks = "capacity", [(0, "#2c7bb6"), (0.5, "#abd9e9"), (0.8, "#fdae61"), (1.0, "#d7191c")]
        sym = QgsSymbol.defaultSymbol(layer.geometryType())
        sym.setWidth(1.0)
        prop = "line_color"
    # A colour from the value at that time: one symbol, a data-defined colour ramp.
    stops = ",".join(f"{b[0] / breaks[-1][0]},'{b[1]}'" for b in breaks)
    expr = f'ramp_color(create_ramp(map({stops})), scale_linear(coalesce("{field}",0),0,{breaks[-1][0]},0,1))'
    from qgis.core import QgsProperty, QgsSymbolLayer

    name = "FillColor" if prop == "fill_color" else "StrokeColor"
    key = getattr(QgsSymbolLayer.Property, name, None) or getattr(QgsSymbolLayer, f"Property{name}")  # QGIS 4, 3
    sym.symbolLayer(0).setDataDefinedProperty(key, QgsProperty.fromExpression(expr))
    from qgis.core import QgsSingleSymbolRenderer

    layer.setRenderer(QgsSingleSymbolRenderer(sym))
    layer.triggerRepaint()


def show_issues(model: Any, issues: list[dict]) -> QgsVectorLayer | None:
    """Check Model's findings as a layer of diamonds, red for errors."""
    c = core()
    old = find_layer(model, "issues")
    if old is not None:
        QgsProject.instance().removeMapLayer(old.id())
    net = c.network.Network.read(model.gpkg)
    feats = []
    for i in issues:
        g = net.where(i["element_kind"], i["element"])
        if g:
            feats.append({"type": "Feature", "geometry": g, "properties": i})
    if not feats:
        c.store.drop_table(model.gpkg, "issues")
        return None
    c.store.write_table(model.gpkg, "issues", "POINT", feats)
    layer = show_table(model, "issues")
    if layer is None:
        return None
    cats = []
    for value, color in SEVERITY_COLORS.items():
        sym = QgsMarkerSymbol.createSimple({"name": "diamond", "color": color, "size": "4.2" if value == "Error" else "3.2"})
        cats.append(QgsRendererCategory(value, sym, value))
    layer.setRenderer(QgsCategorizedSymbolRenderer("severity", cats))
    layer.triggerRepaint()
    return layer
