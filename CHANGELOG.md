# Changelog

## 0.2.0 - 2026-12-09

- **2D Flood**: a model's 2D surface as a QGIS mesh layer. Flood depth in water blues with the
  flow as white streamlines at every reporting time, playing on the Temporal Controller with the
  pipes; a Peak flood layer with the peak depth, velocity and hazard; the ground in soft greys;
  the water surface in a 3D Map View. Shown by itself after Open and Run.
- **Attribute Panel**: the RustGIS plugin's Attribute tab as a dock: results source (this run or
  a scenario), a time slider tied both ways to the Temporal Controller, Find, Use Map Selection,
  the element's inputs with Save Changes (to the layer and the .inp), its results at the time and
  peaks, Graph, Report and HGL Profile.
- **HGL Profile**: along the selected nodes or links, opened in the browser.
- **Open Example**: downloads and opens an example model (Bellinge 2D among them).
- Processing: **HGL profile** and **Map the 2D flood**.

## 0.1.1 - 2026-12-09

- **Animate Results** sets the Temporal Controller's range in the model's own times. It showed
  them shifted by the computer's offset from UTC (four hours in New York in June), and changing
  the range in the panel then shifted the frames off the results. Found testing in QGIS 4.2.3 on
  Windows.

## 0.1.0 - 2026-12-09

First version.

- **Open Model**: a SWMM model as layers, kept in a GeoPackage beside it; its coordinate system
  read from the model or found from its coordinates.
- **Run**: the layers' edits into the .inp, a background run with the OpenSWMM 6 engine, results
  into the layers, coloured by status.
- **Check Model**: problems to fix before running, on the map.
- **Animate Results**: the results over time on QGIS's Temporal Controller.
- Each tool is also a Processing algorithm.
- On first use, installs the engine and swmm6-core into a folder of the plugin's own.
