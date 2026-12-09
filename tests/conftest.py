"""A headless QGIS for the tests, with the plugin's packages installed once per session.

    QT_QPA_PLATFORM=offscreen python -m pytest

SWMM6_CORE_WHEEL may name a local swmm6-core wheel (otherwise the release's); the packages go
into SWMM6_QGIS_DEPS, or a folder of the test session's own.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SWMM6_QGIS_DEPS", str(Path(tempfile.gettempdir()) / "swmm6-qgis-test-deps"))


@pytest.fixture(scope="session")
def qgis_app():
    from qgis.core import QgsApplication

    app = QgsApplication([], False)
    app.initQgis()
    plugins = Path(QgsApplication.pkgDataPath()) / "python" / "plugins"
    if str(plugins) not in sys.path:
        sys.path.append(str(plugins))  # where QGIS keeps Processing
    from processing.core.Processing import Processing

    Processing.initialize()
    from swmm6_qgis import deps
    from swmm6_qgis.provider import Provider

    deps.add_to_path()
    if deps.missing():
        deps.install(log=lambda m: None)
    provider = Provider()
    QgsApplication.processingRegistry().addProvider(provider)
    yield app
    QgsApplication.processingRegistry().removeProvider(provider)


@pytest.fixture
def drexel(tmp_path, qgis_app):
    from qgis.core import QgsProject

    QgsProject.instance().clear()
    inp = tmp_path / "Drexel_Campus.inp"
    shutil.copy(DATA / "Drexel_Campus.inp", inp)
    return inp
