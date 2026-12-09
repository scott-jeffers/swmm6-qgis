# SWMM 6 for QGIS

Stormwater and sewer modelling in [QGIS](https://qgis.org) with the
[OpenSWMM 6](https://github.com/HydroCouple/openswmm.engine) engine by Caleb Buahin: open a
SWMM model as layers, run it, and see where it floods, surcharges or runs over capacity, at
every reporting time on QGIS's time controller.

It shares its model code, **swmm6-core**, with [SWMM 6 for RustGIS](https://github.com/scott-jeffers/swmm6-rustgis),
so both run the same engine, with the same checks and results.

> **Experimental.** Version 0.1 opens, runs, checks and animates models. The tools of the
> RustGIS plugin (model building from GIS, working sets, scenarios, loads, calibration,
> design, 2D meshing with [MeshKit](https://github.com/HydroCouple/Meshkit)) follow; see the
> roadmap below.

## Install

1. In QGIS (3.34 or newer, 4.x included): **Plugins › Manage and Install Plugins › Install from
   ZIP**, and pick `swmm6_qgis-<version>.zip` from [Releases](https://github.com/scott-jeffers/swmm6-qgis/releases).
   (Once it's on plugins.qgis.org: search for SWMM 6, with **Show also experimental plugins**
   ticked in Settings.)
2. The first time you use it, it offers to install what QGIS lacks: `openswmm` (the engine),
   `swmm6-core`, and `pyproj` and `shapely` if QGIS doesn't have them. They go into a folder of
   the plugin's own in your QGIS profile (`python/swmm6-dependencies`); nothing else in your
   QGIS changes. **SWMM 6 › Install the Engine** does it at any time.

## Use

The **SWMM 6** menu and toolbar:

| Tool | What it does |
| --- | --- |
| **Open Model** | A SWMM `.inp` as layers in a group: subcatchments, outlets, links, nodes, rain gages. They live in a GeoPackage beside the model; edit them like any layer. The coordinate system is read from the model, or found from its coordinates. |
| **Run** | Saves the layers' edits into the `.inp` (the previous one is kept as `<model>.backup.inp`), runs it in the background, and writes the results into the layers: peaks, and a status that colours them (Flooding, Surcharged, Over capacity). |
| **Check Model** | Problems to fix before running, as a Model Check layer, with the list in the log. |
| **Animate Results** | Shows the results over time (node depth as a share of full, link flow as a share of capacity) and sets QGIS's Temporal Controller to the run, one reporting step a frame. |

Each is also in the **Processing Toolbox** under SWMM 6 (Open, Run and Check SWMM model), so it
works in the Model Designer, in batch, and from the command line:

```sh
qgis_process run swmm6:runmodel -- MODEL=/path/to/model.inp
```

## Roadmap

1. **First version (this):** open, run, results on the map and over time, Check Model, Processing.
2. **Parity with the RustGIS plugin:** an Attribute dock (an element's inputs and results at a
   time), working sets and Group Edit, HGL profiles, scenarios and batch runs, Build Model from
   GIS, elevations and subcatchments from terrain (with QGIS's own GDAL), dry-weather flow and
   RDII, calibration, pipe and pond sizing.
3. **2D with MeshKit:** mesh an area from its boundary, buildings, streets and a DEM, and show 2D
   depths and velocities as a QGIS mesh layer on the time controller.
4. **plugins.qgis.org**, a user guide, and tests on every QGIS long-term release.

## Develop

Tests run in a headless QGIS:

```sh
QT_QPA_PLATFORM=offscreen python3 -m pytest
```

with `SWMM6_CORE_WHEEL` naming a swmm6-core wheel to test against (built by
`scripts/build_core.py` in swmm6-rustgis) and `SWMM6_QGIS_DEPS` the folder to install into.
CI runs them in the official QGIS Docker images (3.44 and the newest). `python scripts/package.py`
makes the zip QGIS installs.

The Drexel campus model in `tests/data` comes from Saturday-SWMM's examples; see its README.

## Licence

GPL-2.0-or-later, as QGIS plugins are; see [LICENSE](LICENSE). swmm6-core is MIT. Copyright (C)
2026 Scott Jeffers.
