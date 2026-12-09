"""The Attribute panel, the HGL profile and the 2D surface, in a real (headless) QGIS."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data"


@pytest.fixture
def tiny(tmp_path, qgis_app):
    from qgis.core import QgsProject

    QgsProject.instance().clear()
    for f in (DATA / "tiny2d").iterdir():
        shutil.copy(f, tmp_path / f.name)
    return tmp_path / "tiny.inp"


def _opened_and_run(inp: Path):
    from swmm6_qgis import ops

    model, _ = ops.open_files(inp)
    ops.show_model(model)
    ops.run(model)
    ops.show_model(model)
    return model


def test_the_2d_surface_is_a_mesh_layer_that_plays_over_time(tiny):
    from qgis.core import QgsDateTimeRange, QgsMeshDatasetIndex, QgsProject
    from qgis.PyQt.QtCore import QDateTime, Qt

    from swmm6_qgis import surface

    model = _opened_and_run(tiny)
    assert surface.has_results(tiny)
    ex = surface.export(model)
    assert ex.triangles == 800 and ex.steps == 12 and ex.max_depth > 0.1 and ex.crs == "EPSG:25832"
    assert surface.export(model).mesh == ex.mesh  # unchanged results: the files kept
    shown = surface.show(model, ex)
    flood, peak, ground = shown
    groups = {flood.datasetGroupMetadata(QgsMeshDatasetIndex(g, 0)).name(): g for g in flood.datasetGroupsIndexes()}
    assert {"Depth", "Velocity", "Water level"} <= set(groups)
    assert flood.datasetCount(QgsMeshDatasetIndex(groups["Depth"], 0)) == 12
    assert flood.crs().authid() == "EPSG:25832"
    # The depth plays at the model's clock times, as the pipes do.
    rng = flood.temporalProperties().timeExtent()
    assert rng.begin().toString(Qt.DateFormat.ISODate).startswith("2024-01-01T00:05:00")
    at = QDateTime.fromString("2024-01-01T00:55:00", Qt.DateFormat.ISODate)
    at.setTimeSpec(Qt.TimeSpec.UTC)
    idx = flood.activeScalarDatasetAtTime(QgsDateTimeRange(at, at.addSecs(60)))
    assert idx.group() == groups["Depth"] and idx.dataset() == 10  # 00:05 + 10 steps of 5 minutes
    assert flood.datasetMetadata(idx).maximum() > 0.1
    s = flood.rendererSettings()
    assert s.activeScalarDatasetGroup() == groups["Depth"] and s.activeVectorDatasetGroup() == groups["Velocity"]
    pgroups = {peak.datasetGroupMetadata(QgsMeshDatasetIndex(g, 0)).name() for g in peak.datasetGroupsIndexes()}
    assert {"Peak depth", "Peak velocity", "Hazard"} <= pgroups
    root = QgsProject.instance().layerTreeRoot()
    assert root.findLayer(flood.id()).isVisible() and not root.findLayer(peak.id()).isVisible()
    # Showing again replaces the layers.
    surface.show(model, ex)
    assert sum(1 for lyr in QgsProject.instance().mapLayers().values() if lyr.customProperty("swmm6/table") == "surface") == 1


def test_binary_dat_round_trips_through_mdal(tmp_path, qgis_app):
    from datetime import datetime

    import numpy as np
    from qgis.core import QgsMeshDatasetIndex, QgsMeshLayer

    from swmm6_qgis import surface

    xyz = np.array([[0, 0, 1], [10, 0, 2], [0, 10, 3], [10, 10, 4]], dtype=float)
    tris = np.array([[0, 1, 2], [1, 3, 2]])
    surface.write_2dm(tmp_path / "m.2dm", xyz, tris)
    vals = np.array([[0.0, 0.5, 0.25, 1.0], [0.1, 0.2, 0.3, 0.4]], dtype=np.float32)
    surface.write_dat(tmp_path / "d.dat", "Depth", np.array([0.0, 0.5]), vals, np.array([[1, 0], [1, 1]], bool), datetime(2024, 1, 1))
    layer = QgsMeshLayer(str(tmp_path / "m.2dm"), "m", "mdal")
    assert layer.isValid() and layer.addDatasets(str(tmp_path / "d.dat"))
    g = surface.group_index(layer, "Depth")
    assert layer.datasetCount(QgsMeshDatasetIndex(g, 0)) == 2
    assert layer.datasetMetadata(QgsMeshDatasetIndex(g, 1)).time() == pytest.approx(0.5)
    assert layer.datasetMetadata(QgsMeshDatasetIndex(g, 0)).maximum() == pytest.approx(1.0)
    assert not layer.areFacesActive(QgsMeshDatasetIndex(g, 0), 0, 2).active(1)


def test_attribute_results_inputs_and_report(drexel):
    from swmm6_qgis import attribute, ops

    model, _ = ops.open_files(drexel)
    ops.show_model(model)
    ops.run(model)
    srcs = attribute.sources(model)
    assert srcs[0][0] == attribute.LATEST and srcs[0][2].is_file()
    times = attribute.times_of(srcs[0][2])
    assert len(times) > 10
    from swmm6 import network

    net = network.Network.read(model.gpkg)
    node = next(iter(net.nodes))
    assert attribute.find_element(model, node) == ("node", node)
    text = attribute.results_text(model, "node", node, srcs[0][2], 5)
    assert text.startswith(f"At {times[5]}:") and "Peaks:" in text and "Units:" in text
    fields = dict(attribute.inputs(model, "node", node))
    assert fields and not any(k.startswith("peak_") or k == "status" for k in fields)
    assert node in attribute.report_lines(model.rpt, node)
    page = attribute.graph_page(model, "node", [node], srcs[0][2])
    assert page.is_file() and "<html" in page.read_text(encoding="utf-8").lower()


def test_hgl_profile_page_from_selected_nodes(drexel):
    from swmm6 import network

    from swmm6_qgis import attribute, ops

    model, _ = ops.open_files(drexel)
    ops.show_model(model)
    ops.run(model)
    net = network.Network.read(model.gpkg)
    start = next(n for n in net.nodes if net.path(n, None) and len(net.path(n, None)) >= 3)
    path, lines = attribute.hgl_profile(model, [start])
    assert path.is_file() and path.suffix == ".html"
    assert lines[0].startswith(f"HGL profile from {start} to ")
    import processing

    res = processing.run("swmm6:hglprofile", {"MODEL": str(model.inp), "NODES": start, "OUTPUT": str(path.with_name("p.html"))})
    assert Path(res["OUTPUT"]).is_file()


def test_the_attribute_dock_follows_the_map(drexel):
    from unittest import mock

    from qgis.core import QgsProject, QgsTemporalNavigationObject
    from qgis.gui import QgsMapCanvas
    from qgis.PyQt.QtWidgets import QMainWindow

    import swmm6_qgis
    from swmm6_qgis import model as mdl
    from swmm6_qgis import ops

    model, _ = ops.open_files(drexel)
    ops.show_model(model)
    ops.run(model)
    window = QMainWindow()
    canvas = QgsMapCanvas()
    nav = QgsTemporalNavigationObject()
    canvas.setTemporalController(nav)
    iface = mock.MagicMock()
    iface.mainWindow.return_value = window
    iface.mapCanvas.return_value = canvas
    iface.addToolBar.side_effect = window.addToolBar
    plugin = swmm6_qgis.classFactory(iface)
    plugin.initGui()
    plugin._set_time(model)
    plugin.toggle_dock()
    dock = plugin.dock
    assert dock is not None and dock.source.count() >= 1 and len(dock.times) > 10
    nodes = mdl.find_layer(model, "nodes")
    nodes.selectByExpression("$id = 1")
    dock.use_selection()
    assert dock.element and dock.element[0] == "node"
    assert "Peaks:" in dock.text.toPlainText() and dock.table.rowCount() > 0
    # The time controller moves the panel's time, and the panel moves the controller.
    nav.setCurrentFrameNumber(7)
    assert dock.slider.value() == 7
    dock.slider.setValue(3)
    assert nav.currentFrameNumber() == 3
    # Save Changes writes the input into the GeoPackage and the .inp.
    name = dock.element[1]
    row = next(r for r in range(dock.table.rowCount()) if dock.table.item(r, 0).text() in ("max_depth", "invert_elev", "elevation"))
    key = dock.table.item(row, 0).text()
    new = float(dock.table.item(row, 1).text()) + 0.5
    dock.table.item(row, 1).setText(str(new))
    dock.save()
    from swmm6_qgis import attribute

    assert float(dict(attribute.inputs(model, "node", name))[key]) == pytest.approx(new)
    assert QgsProject.instance().mapLayers()
    plugin.unload()
