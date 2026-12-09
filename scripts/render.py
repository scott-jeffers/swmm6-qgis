"""Opens and runs a model in headless QGIS and draws the map to a PNG, to look at the styles.

QT_QPA_PLATFORM=offscreen python scripts/render.py MODEL.inp OUT.png [--time N]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inp", type=Path)
    ap.add_argument("png", type=Path)
    ap.add_argument("--steps", action="store_true", help="draw the results over time at the peak")
    args = ap.parse_args()
    from qgis.core import QgsApplication, QgsMapRendererParallelJob, QgsMapSettings, QgsProject
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QColor

    app = QgsApplication([], False)
    app.initQgis()
    from swmm6_qgis import deps, ops
    from swmm6_qgis import model as mdl

    deps.add_to_path()
    model, _ = ops.open_files(args.inp)
    ops.show_model(model)
    if not model.out.is_file():
        print("\n".join(ops.run(model)))
        ops.show_model(model)
    root = QgsProject.instance().layerTreeRoot()
    layers = [n.layer() for n in root.findLayers() if n.isVisible() and n.layer() is not None]
    ms = QgsMapSettings()
    ms.setLayers(layers)
    ms.setDestinationCrs(mdl.find_layer(model, "nodes").crs())
    ext = mdl.find_layer(model, "links").extent()
    ext.combineExtentWith(mdl.find_layer(model, "subcatchments").extent())
    ext.scale(1.05)
    ms.setExtent(ext)
    ms.setOutputSize(QSize(1400, 1000))
    ms.setBackgroundColor(QColor("white"))
    job = QgsMapRendererParallelJob(ms)
    job.start()
    job.waitForFinished()
    job.renderedImage().save(str(args.png))
    print(args.png)
    app.exitQgis()
    return 0


if __name__ == "__main__":
    sys.exit(main())
