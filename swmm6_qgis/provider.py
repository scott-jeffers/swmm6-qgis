"""SWMM 6 in QGIS Processing: each tool as an algorithm, for the toolbox, the Model Designer,
batch runs and ``qgis_process``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputNumber,
    QgsProcessingOutputString,
    QgsProcessingParameterCrs,
    QgsProcessingParameterFile,
    QgsProcessingProvider,
)
from qgis.PyQt.QtGui import QIcon

from . import deps, ops
from . import model as mdl

ICONS = Path(__file__).resolve().parent / "icons"


class Provider(QgsProcessingProvider):
    def id(self) -> str:
        return "swmm6"

    def name(self) -> str:
        return "SWMM 6"

    def icon(self) -> QIcon:
        return QIcon(str(ICONS / "swmm6.svg"))

    def loadAlgorithms(self) -> None:
        for alg in (OpenModel(), RunModel(), CheckModel()):
            self.addAlgorithm(alg)


class _Base(QgsProcessingAlgorithm):
    NAME = ""
    LABEL = ""
    HELP = ""
    ICON = "swmm6.svg"

    def name(self) -> str:
        return self.NAME

    def displayName(self) -> str:
        return self.LABEL

    def group(self) -> str:
        return "Model"

    def groupId(self) -> str:
        return "model"

    def shortHelpString(self) -> str:
        return self.HELP

    def icon(self) -> QIcon:
        return QIcon(str(ICONS / self.ICON))

    def createInstance(self) -> QgsProcessingAlgorithm:
        return type(self)()

    def _ready(self) -> None:
        if deps.missing():
            raise QgsProcessingException(
                f"The SWMM 6 engine isn't installed yet: choose SWMM 6 › Install the Engine in QGIS's Plugins menu (it needs {', '.join(deps.missing())})"
            )

    def _model(self, parameters: dict, context: Any) -> Any:
        path = self.parameterAsFile(parameters, "MODEL", context)
        try:
            return mdl.active(path or None)
        except ValueError as e:
            raise QgsProcessingException(str(e)) from e


class OpenModel(_Base):
    NAME = "openmodel"
    LABEL = "Open SWMM model"
    ICON = "open.svg"
    HELP = (
        "Opens a SWMM model (.inp) as layers: nodes, links, subcatchments, outlets and rain gages, kept "
        "in a GeoPackage beside the model. Edit them like any layer; Run saves the edits into the .inp. "
        "The model's coordinate system is found from its coordinates when the .inp doesn't say it."
    )

    def initAlgorithm(self, config: Any = None) -> None:
        self.addParameter(QgsProcessingParameterFile("INPUT", "SWMM model", extension="inp"))
        self.addParameter(QgsProcessingParameterCrs("CRS", "Coordinate system (blank: found from the model)", optional=True))
        self.addOutput(QgsProcessingOutputString("REPORT", "Report"))

    def processAlgorithm(self, parameters: dict, context: Any, feedback: Any) -> dict:
        self._ready()
        inp = Path(self.parameterAsFile(parameters, "INPUT", context))
        crs = self.parameterAsCrs(parameters, "CRS", context)
        code = crs.authid() if crs.isValid() else ""
        self._model_out, lines = ops.open_files(inp, code, feedback.pushInfo)
        for ln in lines:
            feedback.pushInfo(ln)
        return {"REPORT": "\n".join(lines)}

    def postProcessAlgorithm(self, context: Any, feedback: Any) -> dict:
        shown = ops.show_model(self._model_out)
        feedback.pushInfo(f"On the map: {', '.join(shown)}")
        return {}


class RunModel(_Base):
    NAME = "runmodel"
    LABEL = "Run SWMM model"
    ICON = "run.svg"
    HELP = (
        "Saves edits made on the model's layers into the .inp (keeping the previous one as a backup), runs it "
        "with the OpenSWMM 6 engine, and writes the results into the layers: peaks and a status (Flooding, "
        "Surcharged, Over capacity) for every element, and every reporting time for the time controller."
    )

    def initAlgorithm(self, config: Any = None) -> None:
        self.addParameter(QgsProcessingParameterFile("MODEL", "SWMM model (blank: the one opened last)", extension="inp", optional=True))
        self.addOutput(QgsProcessingOutputString("REPORT", "Report"))

    def processAlgorithm(self, parameters: dict, context: Any, feedback: Any) -> dict:
        self._ready()
        self._model_out = self._model(parameters, context)

        def log(msg: str) -> None:
            if feedback.isCanceled():
                raise QgsProcessingException("Cancelled")
            if msg.startswith("Simulating") and msg.rstrip("%").split()[-1].isdigit():
                feedback.setProgress(int(msg.rstrip("%").split()[-1]))
            else:
                feedback.pushInfo(msg)

        lines = ops.run(self._model_out, log)
        for ln in lines:
            feedback.pushInfo(ln)
        return {"REPORT": "\n".join(lines)}

    def postProcessAlgorithm(self, context: Any, feedback: Any) -> dict:
        if mdl.find_layer(self._model_out, "nodes") is not None:
            ops.show_model(self._model_out)
        return {}


class CheckModel(_Base):
    NAME = "checkmodel"
    LABEL = "Check SWMM model"
    ICON = "check.svg"
    HELP = (
        "Finds problems to fix before running: nodes no link reaches, links whose ends are missing, outfalls "
        "with several links, adverse slopes, missing data and more. They go on the map as Model Check."
    )

    def initAlgorithm(self, config: Any = None) -> None:
        self.addParameter(QgsProcessingParameterFile("MODEL", "SWMM model (blank: the one opened last)", extension="inp", optional=True))
        self.addOutput(QgsProcessingOutputNumber("ERRORS", "Errors"))
        self.addOutput(QgsProcessingOutputString("REPORT", "Report"))

    def flags(self) -> Any:
        flag = getattr(getattr(Qgis, "ProcessingAlgorithmFlag", None), "NoThreading", None)  # QGIS 3.36+
        return super().flags() | (flag if flag is not None else QgsProcessingAlgorithm.Flag.FlagNoThreading)

    def processAlgorithm(self, parameters: dict, context: Any, feedback: Any) -> dict:
        self._ready()
        model = self._model(parameters, context)
        issues, lines = ops.check(model)
        for ln in lines:
            feedback.pushInfo(ln)
        mdl.show_issues(model, issues)
        return {"ERRORS": sum(1 for i in issues if i["severity"] == "Error"), "REPORT": "\n".join(lines)}
