"""SWMM 6 for QGIS: stormwater and sewer models with the OpenSWMM 6 engine.

Copyright (C) 2026 Scott Jeffers. GPL-2.0-or-later; see LICENSE.
"""


def classFactory(iface):  # noqa: N802 - QGIS's name
    from .plugin import Swmm6Plugin

    return Swmm6Plugin(iface)
