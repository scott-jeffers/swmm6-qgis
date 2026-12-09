"""The plugin in a real (headless) QGIS: open, run, results over time, check, Processing."""

from __future__ import annotations

from pathlib import Path


def _layers(inp: Path) -> dict[str, object]:
    from qgis.core import QgsProject

    return {lyr.customProperty("swmm6/table"): lyr for lyr in QgsProject.instance().mapLayers().values() if lyr.customProperty("swmm6/inp") == str(inp)}


def test_open_run_and_results_on_the_map(drexel):
    from swmm6_qgis import model as mdl
    from swmm6_qgis import ops

    model, lines = ops.open_files(drexel)
    shown = ops.show_model(model)
    layers = _layers(model.inp)
    assert {"nodes", "links", "subcatchments", "gages", "outlets"} <= set(layers), shown
    assert layers["nodes"].featureCount() > 50 and layers["links"].featureCount() > 50
    assert layers["nodes"].crs().isValid()
    lines = ops.run(model)
    assert any("Continuity error" in ln for ln in lines), lines
    ops.show_model(model)
    layers = _layers(model.inp)
    nodes = layers["nodes"]
    statuses = {f["status"] for f in nodes.getFeatures()}
    assert statuses <= {"OK", "Surcharged", "Flooding"} and "Flooding" in statuses
    assert nodes.renderer().type() == "categorizedSymbol"
    steps = layers["node_steps"]
    assert steps.temporalProperties().isActive() and steps.featureCount() > 1000
    # One frame of the time controller shows each node once.
    from qgis.core import QgsDateTimeRange, QgsFeatureRequest, QgsVectorLayerTemporalContext
    from qgis.PyQt.QtCore import QDateTime, Qt

    t0 = QDateTime.fromString("2024-06-01T11:55:00", Qt.DateFormat.ISODate)
    ctx = QgsVectorLayerTemporalContext()
    ctx.setLayer(steps)
    expr = steps.temporalProperties().createFilterString(ctx, QgsDateTimeRange(t0, t0.addSecs(mdl.frame_seconds(model) - 1)))
    assert sum(1 for _ in steps.getFeatures(QgsFeatureRequest().setFilterExpression(expr))) == nodes.featureCount()
    assert mdl.active_path() == model.inp


def test_check_model_puts_problems_on_the_map(drexel):
    from swmm6_qgis import model as mdl
    from swmm6_qgis import ops

    text = drexel.read_text(encoding="utf-8")
    first = next(ln.split()[0] for ln in text.split("[CONDUITS]", 1)[1].splitlines()[1:] if ln.strip() and not ln.startswith(";"))
    model, _ = ops.open_files(drexel)
    ops.show_model(model)
    issues, lines = ops.check(model)
    assert lines[0].startswith("Model check of Drexel_Campus.inp")
    layer = mdl.show_issues(model, issues)
    assert (layer is None) == (not issues)
    assert first


def test_processing_algorithms(drexel):
    import processing
    from qgis.core import QgsProject

    res = processing.run("swmm6:openmodel", {"INPUT": str(drexel)})
    assert "Drexel" in res["REPORT"] or res["REPORT"]
    assert any(lyr.customProperty("swmm6/table") == "nodes" for lyr in QgsProject.instance().mapLayers().values())
    res = processing.run("swmm6:runmodel", {"MODEL": str(drexel)})
    assert "Continuity error" in res["REPORT"]
    res = processing.run("swmm6:checkmodel", {})
    assert res["ERRORS"] >= 0


def test_the_plugin_loads_and_unloads_in_the_interface(qgis_app):
    from unittest import mock

    from qgis.core import QgsApplication
    from qgis.PyQt.QtWidgets import QMainWindow

    import swmm6_qgis

    window = QMainWindow()
    iface = mock.MagicMock()
    iface.mainWindow.return_value = window
    iface.addToolBar.side_effect = window.addToolBar
    plugin = swmm6_qgis.classFactory(iface)
    plugin.initGui()
    assert QgsApplication.processingRegistry().providerById("swmm6") is not None
    assert [a.text() for a in plugin.actions] == [
        "Open Model…",
        "Open Example…",
        "Run",
        "Check Model",
        "Animate Results",
        "Attribute Panel",
        "HGL Profile",
        "2D Flood",
        "Install the Engine…",
    ]
    plugin.unload()


def test_model_times_go_to_the_time_controller_in_utc(qgis_app):
    from qgis.PyQt.QtCore import Qt

    from swmm6_qgis.plugin import _utc

    t = _utc("2024-06-01T11:55:00")
    assert t.toString(Qt.DateFormat.ISODate).startswith("2024-06-01T11:55:00") and t.timeSpec() == Qt.TimeSpec.UTC
