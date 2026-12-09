"""The 2D surface on QGIS's map: flood depth and velocity on the model's mesh, over time.

A model with a 2D surface (OpenSWMM's [2D_MESH_FILE]) keeps its mesh in an OpenSWMM .2dm
and its results per triangle in the engine's results file (or its compact .npz copy).
QGIS draws meshes natively (QgsMeshLayer, read by MDAL), with time, colour ramps,
velocity arrows, streamlines and particle traces, and in 3D. So this module writes the
mesh as a standard SMS .2dm and the results as binary .dat datasets MDAL reads, in
``<model> 2D/qgis/``, and shows them as:

- "Flood depth": depth over time in water blues (dry triangles hidden), with the velocity
  as streamlines coloured by speed; it plays on the Temporal Controller with the pipes.
- "Peak flood": the deepest each triangle got, with the peak velocity and hazard as
  other datasets to switch to in the Layer Styling panel.
- "Ground": the mesh's ground levels in soft greys under the water.

Values are moved from the triangles to their corners (QGIS colours a mesh smoothly from
its vertices): the water level of the wet triangles around a corner, less its ground.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

WET = 0.01  # metres: the core's threshold for a wet triangle
FOLDER = "qgis"
DEPTH, VELOCITY, LEVEL = "Depth", "Velocity", "Water level"
PEAK_DEPTH, PEAK_VELOCITY, HAZARD = "Peak depth", "Peak velocity", "Hazard"
# Depth colours: light to dark blue (the core's flood-map bands, as a smooth ramp).
DEPTH_RAMP = [(0.0, "#c6dbef"), (0.05, "#9ecae1"), (0.1, "#6baed6"), (0.3, "#3182bd"), (0.5, "#08519c"), (1.0, "#08306b")]
SPEED_RAMP = [(0.0, "#ffffcc"), (0.5, "#fed976"), (1.0, "#fd8d3c"), (2.0, "#e31a1c"), (3.0, "#800026")]
GROUND_RAMP = [(0.0, "#f7f7f2"), (0.5, "#dcdad0"), (1.0, "#a9a79c")]
HAZARD_RAMP = [(0.0, "#fef0d9"), (0.75, "#fdcc8a"), (1.25, "#fc8d59"), (2.0, "#d7301f")]


@dataclass
class Exported:
    folder: Path
    mesh: Path
    animated: list[Path]  # depth, velocity, water level
    peaks: list[Path]  # peak depth, peak velocity, hazard
    start: datetime
    terrain: Path | None
    max_depth: float
    max_speed: float
    triangles: int
    steps: int
    crs: str = ""  # the mesh's coordinate system (EPSG:xxxx or WKT), "" when unknown


def has_surface(inp: Path) -> bool:
    from swmm6 import twod

    f = twod.files(inp)
    return f is not None and f.mesh is not None and f.mesh.is_file()


def has_results(inp: Path) -> bool:
    from swmm6 import twod

    f = twod.files(inp)
    return f is not None and f.mesh is not None and f.mesh.is_file() and f.results is not None and f.results.is_file()


# ---------------------------------------------------------------------------------------
# Writing the mesh and its datasets for MDAL
# ---------------------------------------------------------------------------------------


def export(model: Any, progress: Any = lambda s: None) -> Exported:
    """Writes the mesh and results for QGIS (again only when the results changed)."""
    from swmm6 import live

    inp = model.inp
    ex = _export(inp, progress)
    try:
        place = live.placement_of(model)
        if not place.local:
            ex.crs = place.code or place.crs.to_wkt()
    except Exception:  # noqa: BLE001 - no placement: the layer asks QGIS for one
        pass
    return ex


def _export(inp: Path, progress: Any) -> Exported:
    from swmm6 import flood, twod

    f = twod.files(inp)
    if f is None or f.mesh is None or not f.mesh.is_file():
        raise ValueError(f"{inp.name} has no 2D surface")
    if f.results is None or not f.results.is_file():
        raise ValueError(f"No 2D results for {inp.name} yet: run it first")
    root = flood.folder(inp)
    out = root / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    terrain = root / "terrain.tif"
    names = {k: out / f"{k.lower().replace(' ', '_')}.dat" for k in (DEPTH, VELOCITY, LEVEL, PEAK_DEPTH, PEAK_VELOCITY, HAZARD)}
    mesh_path = out / "mesh.2dm"
    stamp_path = out / "from.txt"
    st = f.results.stat()
    stamp = f"{f.results}|{st.st_size}|{st.st_mtime_ns}|{f.mesh.stat().st_mtime_ns}|2"
    if stamp_path.is_file() and mesh_path.is_file():
        lines = stamp_path.read_text(encoding="utf-8").splitlines()
        if lines and lines[0] == stamp and len(lines) >= 6:
            have = [names[k] for k in (DEPTH, VELOCITY, LEVEL, PEAK_DEPTH, PEAK_VELOCITY, HAZARD)]
            return Exported(
                out, mesh_path, [p for p in have[:3] if p.is_file()], [p for p in have[3:] if p.is_file()],
                datetime.fromisoformat(lines[1]), terrain if terrain.is_file() else None,
                float(lines[2]), float(lines[3]), int(lines[4]), int(lines[5]),
            )  # fmt: skip
    progress("Reading the 2D mesh")
    mesh = twod.read_mesh(f.mesh)
    progress("Reading the 2D results")
    res = twod.read_results(f.results, mesh)
    progress(f"Writing the mesh for QGIS ({mesh.n_cells:,} triangles)")
    write_2dm(mesh_path, mesh.xyz, mesh.tris)
    start = res.times[0]
    hours = np.array([(t - start).total_seconds() / 3600.0 for t in res.times])
    z = mesh.xyz[:, 2]
    bed = res.bed()
    depth = np.nan_to_num(res.depth, nan=0.0)
    wet = depth >= WET
    progress("Writing the depth over time")
    level_v = np.empty((len(hours), len(z)), dtype=np.float32)
    depth_v = np.empty_like(level_v)
    vel_v = np.empty((len(hours), len(z), 2), dtype=np.float32) if res.vx is not None else None
    for i in range(len(hours)):
        w = np.where(wet[i], depth[i], 0.0)
        lv, has = corner_mean(mesh.tris, len(z), depth[i] + bed, w)
        level_v[i] = np.where(has, lv, z)
        depth_v[i] = np.where(has, np.clip(lv - z, 0.0, None), 0.0)
        if vel_v is not None:
            vx, _ = corner_mean(mesh.tris, len(z), np.nan_to_num(res.vx[i]), w)
            vy, _ = corner_mean(mesh.tris, len(z), np.nan_to_num(res.vy[i]), w)
            vel_v[i, :, 0] = np.where(has, vx, 0.0)
            vel_v[i, :, 1] = np.where(has, vy, 0.0)
    write_dat(names[DEPTH], DEPTH, hours, depth_v, wet, start)
    write_dat(names[LEVEL], LEVEL, hours, level_v, wet, start)
    animated = [names[DEPTH]]
    if vel_v is not None:
        progress("Writing the velocity over time")
        write_dat(names[VELOCITY], VELOCITY, hours, vel_v, wet, start)
        animated.append(names[VELOCITY])
    animated.append(names[LEVEL])
    progress("Writing the peaks")
    mx = res.maxima()
    peak_wet = mx["max_depth"] >= WET
    pd, has = corner_mean(mesh.tris, len(z), mx["max_wse"], mx["max_depth"] * peak_wet)
    peak_depth_v = np.where(has, np.clip(pd - z, 0.0, None), 0.0)[None, :]
    write_dat(names[PEAK_DEPTH], PEAK_DEPTH, np.zeros(1), peak_depth_v, peak_wet[None, :], start)
    peaks = [names[PEAK_DEPTH]]
    max_speed = 0.0
    if "max_velocity" in mx:
        for key, name in (("max_velocity", PEAK_VELOCITY), ("max_hazard", HAZARD)):
            v, _ = corner_mean(mesh.tris, len(z), mx[key], peak_wet.astype(float))
            write_dat(names[name], name, np.zeros(1), np.nan_to_num(v)[None, :], peak_wet[None, :], start)
            peaks.append(names[name])
        max_speed = float(np.nanmax(np.where(peak_wet, mx["max_velocity"], 0.0)))
    max_depth = float(np.nanmax(mx["max_depth"]))
    stamp_path.write_text(
        "\n".join([stamp, start.isoformat(), f"{max_depth:.4f}", f"{max_speed:.4f}", str(mesh.n_cells), str(len(hours))]) + "\n",
        encoding="utf-8",
    )
    return Exported(out, mesh_path, animated, peaks, start, terrain if terrain.is_file() else None, max_depth, max_speed, mesh.n_cells, len(hours))


def corner_mean(tris: np.ndarray, n: int, values: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each vertex's weighted mean of the values of the triangles around it, and whether
    any of them had weight (a wet neighbour)."""
    w = np.clip(np.nan_to_num(weights), 0.0, None)
    v = np.nan_to_num(values) * w
    num = np.zeros(n)
    den = np.zeros(n)
    for c in range(3):
        num += np.bincount(tris[:, c], weights=v, minlength=n)
        den += np.bincount(tris[:, c], weights=w, minlength=n)
    has = den > 0
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(has, num / np.where(has, den, 1.0), 0.0), has


def write_2dm(path: Path, xyz: np.ndarray, tris: np.ndarray) -> None:
    """A standard (SMS) .2dm of the triangles: 1-based ids."""
    n = len(xyz)
    ids = np.arange(1, n + 1)
    e = np.arange(1, len(tris) + 1)
    with path.open("w", encoding="ascii", newline="\n") as f:
        f.write("MESH2D\n")
        np.savetxt(f, np.column_stack([e, tris + 1, np.ones(len(tris), dtype=np.int64)]), fmt="E3T %d %d %d %d %d")
        np.savetxt(f, np.column_stack([ids, xyz]), fmt="ND %d %.4f %.4f %.4f")


# Binary .dat cards (SMS; read by MDAL's binary DAT driver).
_CT = {"VERSION": 3000, "OBJTYPE": 100, "SFLT": 110, "SFLG": 120, "BEGSCL": 130, "BEGVEC": 140, "VECTYPE": 150,
       "OBJID": 160, "NUMDATA": 170, "NUMCELLS": 180, "NAME": 190, "TS": 200, "ENDDS": 210, "RT_JULIAN": 240, "TIMEUNITS": 250}  # fmt: skip
_JULIAN_EPOCH = datetime(1858, 11, 17)  # Modified Julian Day 0


def julian(t: datetime) -> float:
    return (t - _JULIAN_EPOCH).total_seconds() / 86400.0 + 2400000.5


def write_dat(path: Path, name: str, hours: np.ndarray, values: np.ndarray, active: np.ndarray, start: datetime) -> None:
    """A binary .dat dataset: values (times, vertices) or (times, vertices, 2) for a
    vector, at hours after ``start``, with each triangle active (drawn) where ``active``."""
    vector = values.ndim == 3
    nv = values.shape[1]
    nc = active.shape[1]
    i = lambda *a: struct.pack(f"<{len(a)}i", *a)  # noqa: E731
    with path.open("wb") as f:
        f.write(i(_CT["VERSION"]))
        f.write(i(_CT["OBJTYPE"], 3))
        f.write(i(_CT["SFLT"], 4))
        f.write(i(_CT["SFLG"], 1))
        f.write(i(_CT["BEGVEC"] if vector else _CT["BEGSCL"]))
        if vector:
            f.write(i(_CT["VECTYPE"], 0))
        f.write(i(_CT["OBJID"], 1))
        f.write(i(_CT["NUMDATA"], nv))
        f.write(i(_CT["NUMCELLS"], nc))
        f.write(i(_CT["NAME"]) + name.encode("ascii", "replace")[:40].ljust(40, b"\0"))
        f.write(i(_CT["RT_JULIAN"]) + struct.pack("<bd", 1, julian(start)))  # a flag, then the day
        f.write(i(_CT["TIMEUNITS"], 0))  # hours
        for k, h in enumerate(hours):
            f.write(i(_CT["TS"]) + struct.pack("<bf", 1, float(h)))
            f.write(np.asarray(active[k], dtype=np.uint8).tobytes())
            f.write(np.ascontiguousarray(values[k], dtype="<f4").tobytes())
        f.write(i(_CT["ENDDS"]))


# ---------------------------------------------------------------------------------------
# On the map
# ---------------------------------------------------------------------------------------


def find(model: Any, role: str) -> Any:
    from qgis.core import QgsProject

    for layer in QgsProject.instance().mapLayers().values():
        if layer.customProperty("swmm6/inp") == str(model.inp) and layer.customProperty("swmm6/table") == role:
            return layer
    return None


def show(model: Any, ex: Exported, crs: str = "") -> list[Any]:
    """The 2D layers in the model's group: animated depth and velocity, the peaks and the
    terrain (replaced if they're there already)."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsMeshLayer, QgsProject

    from . import model as mdl

    project = QgsProject.instance()
    for role in ("surface", "peak", "terrain"):
        old = find(model, role)
        if old is not None:
            project.removeMapLayer(old.id())
    group = mdl.group_of(model)
    sub = None
    for g in group.findGroups():
        if g.name() == "2D surface":
            sub = g
    if sub is None:
        sub = group.addGroup("2D surface")
    crs = crs or ex.crs
    qcrs = None
    if crs:
        qcrs = QgsCoordinateReferenceSystem(crs) if crs.upper().startswith("EPSG:") else QgsCoordinateReferenceSystem.fromWkt(crs)
    shown = []

    surface = QgsMeshLayer(str(ex.mesh), f"{model.inp.stem} Flood depth", "mdal")
    if not surface.isValid():
        raise RuntimeError(f"QGIS couldn't read the mesh {ex.mesh}")
    for p in ex.animated:
        _add_datasets(surface, p)
    peak = QgsMeshLayer(str(ex.mesh), f"{model.inp.stem} Peak flood", "mdal")
    for p in ex.peaks:
        _add_datasets(peak, p)
    for layer, role in ((surface, "surface"), (peak, "peak")):
        if qcrs is not None and qcrs.isValid():
            layer.setCrs(qcrs)
        layer.setCustomProperty("swmm6/inp", str(model.inp))
        layer.setCustomProperty("swmm6/table", role)
    style_surface(surface, ex)
    style_peak(peak, ex)
    _temporal(surface, ex.start)
    project.addMapLayer(surface, False)
    project.addMapLayer(peak, False)
    sub.insertLayer(0, surface)
    node = sub.insertLayer(1, peak)
    node.setItemVisibilityChecked(False)
    shown += [surface, peak]
    ground = QgsMeshLayer(str(ex.mesh), f"{model.inp.stem} Ground", "mdal")
    if ground.isValid():
        if qcrs is not None and qcrs.isValid():
            ground.setCrs(qcrs)
        ground.setCustomProperty("swmm6/inp", str(model.inp))
        ground.setCustomProperty("swmm6/table", "terrain")
        style_ground(ground)
        project.addMapLayer(ground, False)
        sub.addLayer(ground)
        shown.append(ground)
    # The 2D surface goes under the pipes and nodes, above the subcatchments.
    group.insertChildNode(len(group.children()), sub.clone())
    group.removeChildNode(sub)
    try:
        _three_d(surface)
    except Exception:  # noqa: BLE001 - QGIS built without 3D: the 2D map still works
        pass
    return shown


def _add_datasets(layer: Any, path: Path) -> None:
    ok = layer.addDatasets(str(path)) if hasattr(layer, "addDatasets") else layer.dataProvider().addDataset(str(path))
    if not ok:
        raise RuntimeError(f"QGIS couldn't read the 2D results {path.name}")


def group_index(layer: Any, name: str) -> int | None:
    from qgis.core import QgsMeshDatasetIndex

    for g in layer.datasetGroupsIndexes():
        if layer.datasetGroupMetadata(QgsMeshDatasetIndex(g, 0)).name() == name:
            return g
    return None


def _shader(stops: list[tuple[float, str]], lo: float, hi: float) -> Any:
    from qgis.core import QgsColorRampShader
    from qgis.PyQt.QtGui import QColor

    top = stops[-1][0] or 1.0
    items = [QgsColorRampShader.ColorRampItem(lo + (hi - lo) * v / top, QColor(c), f"{lo + (hi - lo) * v / top:.2f}") for v, c in stops]
    sh = QgsColorRampShader(lo, hi)
    sh.setColorRampItemList(items)
    interp = getattr(QgsColorRampShader, "Type", QgsColorRampShader)
    sh.setColorRampType(interp.Interpolated)
    return sh


def _scalar(settings: Any, index: int, stops: list[tuple[float, str]], lo: float, hi: float, opacity: float) -> None:
    sc = settings.scalarSettings(index)
    sc.setClassificationMinimumMaximum(lo, hi)
    sc.setColorRampShader(_shader(stops, lo, hi))
    sc.setOpacity(opacity)
    settings.setScalarSettings(index, sc)


def _no_mesh_lines(settings: Any) -> None:
    for get, put in (("nativeMeshSettings", "setNativeMeshSettings"), ("triangularMeshSettings", "setTriangularMeshSettings")):
        m = getattr(settings, get)()
        m.setEnabled(False)
        getattr(settings, put)(m)


def style_surface(layer: Any, ex: Exported) -> None:
    """Depth in water blues, velocity as streamlines coloured by speed."""
    from qgis.core import QgsMeshRendererVectorSettings, QgsMeshRendererVectorStreamlineSettings

    s = layer.rendererSettings()
    _no_mesh_lines(s)
    d = group_index(layer, DEPTH)
    if d is not None:
        top = max(0.5, min(ex.max_depth, 2.0))
        _scalar(s, d, DEPTH_RAMP, WET, top, 0.85)
        s.setActiveScalarDatasetGroup(d)
    lv = group_index(layer, LEVEL)
    v = group_index(layer, VELOCITY)
    if v is not None:
        vs = s.vectorSettings(v)
        sym = getattr(QgsMeshRendererVectorSettings, "Symbology", QgsMeshRendererVectorSettings)
        vs.setSymbology(sym.Streamlines)
        sl = vs.streamLinesSettings() if hasattr(vs, "streamLinesSettings") else QgsMeshRendererVectorStreamlineSettings()
        seed = getattr(QgsMeshRendererVectorStreamlineSettings, "SeedingStartPointsMethod", QgsMeshRendererVectorStreamlineSettings)
        sl.setSeedingMethod(seed.Random)
        sl.setSeedingDensity(0.03)
        vs.setStreamLinesSettings(sl)
        vs.setLineWidth(0.3)
        # White flow lines over the blue water, as a dye trace shows the current.
        from qgis.core import QgsInterpolatedLineColor
        from qgis.PyQt.QtGui import QColor

        col = getattr(QgsInterpolatedLineColor, "ColoringMethod", QgsInterpolatedLineColor)
        vs.setColoringMethod(col.SingleColor)
        vs.setColor(QColor(255, 255, 255, 170))
        s.setVectorSettings(v, vs)
        s.setActiveVectorDatasetGroup(v)
    layer.setRendererSettings(s)
    if lv is not None:
        layer.setCustomProperty("swmm6/level_group", lv)


def style_peak(layer: Any, ex: Exported) -> None:
    """The deepest each triangle got; peak velocity and hazard styled to switch to."""
    from qgis.core import QgsMeshDatasetIndex

    s = layer.rendererSettings()
    _no_mesh_lines(s)
    for name, stops, lo, hi in (
        (PEAK_VELOCITY, SPEED_RAMP, 0.0, max(1.0, ex.max_speed)),
        (HAZARD, HAZARD_RAMP, 0.0, 2.0),
        (PEAK_DEPTH, DEPTH_RAMP, WET, max(0.5, min(ex.max_depth, 2.0))),
    ):
        g = group_index(layer, name)
        if g is not None:
            _scalar(s, g, stops, lo, hi, 0.85)
    g = group_index(layer, PEAK_DEPTH)
    if g is not None:
        s.setActiveScalarDatasetGroup(g)
    layer.setRendererSettings(s)
    if g is not None and hasattr(layer, "setStaticScalarDatasetIndex"):
        layer.setStaticScalarDatasetIndex(QgsMeshDatasetIndex(g, 0))
    layer.temporalProperties().setIsActive(False)


def style_ground(layer: Any) -> None:
    """The mesh's ground levels in soft greys under the water (smooth, from its vertices)."""
    from qgis.core import QgsMeshDatasetIndex

    s = layer.rendererSettings()
    _no_mesh_lines(s)
    g = 0
    meta = layer.datasetGroupMetadata(QgsMeshDatasetIndex(g, 0))
    lo, hi = meta.minimum(), meta.maximum()
    if hi <= lo:
        hi = lo + 1.0
    _scalar(s, g, GROUND_RAMP, lo, hi, 1.0)
    s.setActiveScalarDatasetGroup(g)
    layer.setRendererSettings(s)
    layer.temporalProperties().setIsActive(False)


def _temporal(layer: Any, start: datetime) -> None:
    """The depth plays on the Temporal Controller at the model's wall-clock times (given in
    UTC with the same clock numbers, as the pipes' are)."""
    from qgis.core import QgsMeshDataProviderTemporalCapabilities  # noqa: F401
    from qgis.PyQt.QtCore import QDate, QDateTime, Qt, QTime

    spec = getattr(Qt, "TimeSpec", Qt).UTC
    ref = QDateTime(QDate(start.year, start.month, start.day), QTime(start.hour, start.minute, start.second), spec)
    tp = layer.temporalProperties()
    tp.setIsActive(True)
    if hasattr(tp, "setAlwaysLoadReferenceTimeFromSource"):
        tp.setAlwaysLoadReferenceTimeFromSource(False)
    if hasattr(tp, "setReferenceTime"):
        tp.setReferenceTime(ref, layer.dataProvider().temporalCapabilities())
    if hasattr(layer, "setReferenceTime"):
        layer.setReferenceTime(ref)


def _three_d(layer: Any) -> None:
    """In a 3D map view, the water surface at its level, coloured by depth."""
    from qgis._3d import QgsMesh3DSymbol, QgsMeshLayer3DRenderer

    lv = group_index(layer, LEVEL)
    d = group_index(layer, DEPTH)
    if lv is None or d is None:
        return
    sym = QgsMesh3DSymbol()
    sym.setVerticalDatasetGroupIndex(lv)
    sym.setIsVerticalMagnitudeRelative(False)
    sym.setVerticalScale(1.0)
    style = getattr(QgsMesh3DSymbol, "RenderingStyle", QgsMesh3DSymbol)
    sym.setRenderingStyle(style.ColorRamp2DRendering)
    if hasattr(sym, "setEnabled"):
        sym.setEnabled(True)
    if hasattr(sym, "setSmoothedTriangles"):
        sym.setSmoothedTriangles(True)
    layer.setRenderer3D(QgsMeshLayer3DRenderer(sym))
