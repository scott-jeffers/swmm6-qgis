# Changelog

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
