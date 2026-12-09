# SWMM 6 for QGIS

Stormwater and sewer modelling in [QGIS](https://qgis.org) with the
[OpenSWMM 6](https://github.com/HydroCouple/openswmm.engine) engine by Caleb Buahin: open a
SWMM model as layers, run it, and see where it floods, surcharges or runs over capacity, at
every reporting time on QGIS's time controller.

It shares its model code, **swmm6-core**, with [SWMM 6 for RustGIS](https://github.com/scott-jeffers/swmm6-rustgis),
so both run the same engine, with the same checks and results.

> **Experimental.** Version 0.2 opens, runs, checks and animates models, has the RustGIS
> plugin's Attribute panel and HGL profile, and draws a 2D surface's flood as a QGIS mesh
> layer: depth and flow over time, and the peaks. The rest of the RustGIS plugin's tools
> (model building from GIS, working sets, scenarios, loads, calibration, design, 2D meshing
> with [MeshKit](https://github.com/HydroCouple/Meshkit)) follow; see the roadmap below.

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
| **Attribute Panel** | One element at a time, as in InfoWater Pro: the results to show (this run or a saved scenario's), a time slider that moves with the Temporal Controller both ways, Find by ID or the map's selection, the element's inputs to edit (**Save Changes** writes them to the layer and the `.inp`), its results at that time and at their peaks, and **Graph**, **Report** and **HGL Profile**. |
| **HGL Profile** | A long-section along the selected nodes (one node runs on down to its outfall) or a run of links: ground, inverts, crowns, the HGL at every reporting time with a slider, its peak, freeboard, and the 2D water over it where there's a surface. It opens in your browser. |
| **2D Flood** | For a model with a 2D surface: the mesh as a QGIS mesh layer with the flood depth in water blues and the flow as white streamlines at every reporting time (it plays on the Temporal Controller with the pipes), a **Peak flood** layer (depth, velocity, hazard) and the ground. It's shown by itself after Open and Run. Open a **3D Map View** to see the water surface in 3D. |
| **Open Example** | Downloads an example model and opens it: Bellinge 2D (156,000-triangle street flooding, with results) among them. |

Open, Run, Check, HGL profile and Map the 2D flood are also in the **Processing Toolbox** under SWMM 6, so they
works in the Model Designer, in batch, and from the command line:

```sh
qgis_process run swmm6:runmodel -- MODEL=/path/to/model.inp
```

## Roadmap

1. **First version (0.1):** open, run, results on the map and over time, Check Model, Processing.
2. **Parity with the RustGIS plugin:** the Attribute panel, HGL profiles and the 2D flood on
   the map (0.2, done); working sets and Group Edit, scenarios and batch runs, Build Model from
   GIS, elevations and subcatchments from terrain (with QGIS's own GDAL), dry-weather flow and
   RDII, calibration, pipe and pond sizing (next).
3. **2D with MeshKit:** mesh an area from its boundary, buildings, streets and a DEM.
4. **plugins.qgis.org**, a user guide, and tests on every QGIS long-term release.

### How the 2D flood is drawn

QGIS draws meshes natively (MDAL), with time, colour ramps, streamlines and particle traces,
and in 3D. The plugin writes the OpenSWMM mesh as a standard `.2dm` and the results as binary
`.dat` datasets in `<model> 2D/qgis/`, moving each triangle's value to its corners (the water
level of the wet triangles around a corner, less its ground) so the map shades smoothly; dry
triangles are left out. In the Layer Styling panel you can switch the flow to arrows or
particle traces, or the Peak flood layer to its peak velocity or hazard.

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
