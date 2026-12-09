"""The plugin in QGIS's interface: a SWMM 6 menu and toolbar, and the Processing provider."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import Qgis, QgsApplication, QgsDateTimeRange, QgsInterval, QgsMessageLog, QgsProject, QgsTask
from qgis.PyQt.QtCore import QDateTime, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox

from . import deps, ops
from . import model as mdl

ICONS = Path(__file__).resolve().parent / "icons"
TITLE = "SWMM 6"


def log(msg: str, level: Any = Qgis.MessageLevel.Info) -> None:
    QgsMessageLog.logMessage(msg, TITLE, level)


def _utc(text: str) -> QDateTime:
    """A model time (ISO text, no zone) as a UTC QDateTime with the same clock numbers."""
    local = QDateTime.fromString(text[:19], Qt.DateFormat.ISODate)
    spec = getattr(Qt, "TimeSpec", Qt).UTC
    return QDateTime(local.date(), local.time(), spec)


class Job(QgsTask):
    """Work off the main thread, then ``done`` on it with the result (or the error)."""

    def __init__(self, description: str, work: Any, done: Any) -> None:
        super().__init__(description, QgsTask.Flag.CanCancel)
        self.work, self.done_cb = work, done
        self.result: Any = None
        self.error: Exception | None = None

    def progress_text(self, msg: str) -> None:
        if self.isCanceled():
            raise RuntimeError("Cancelled")
        tail = msg.rstrip("%").split()[-1] if msg else ""
        if msg.startswith("Simulating") and tail.isdigit():
            self.setProgress(float(tail))
        else:
            log(msg)

    def run(self) -> bool:
        try:
            self.result = self.work(self)
            return True
        except Exception as e:  # noqa: BLE001 - reported on the main thread
            self.error = e
            return False

    def finished(self, ok: bool) -> None:
        self.done_cb(self)


class Swmm6Plugin:
    def __init__(self, iface: Any) -> None:
        self.iface = iface
        self.actions: list[QAction] = []
        self.provider = None
        self.toolbar = None
        self.tasks: list[Job] = []  # keep a reference while they run
        self.dock: Any = None

    # -- QGIS's plugin interface -----------------------------------------------------------

    def initProcessing(self) -> None:
        from .provider import Provider

        provider = Provider()
        # Refused (and deleted) when a provider of that id is already there.
        self.provider = provider if QgsApplication.processingRegistry().addProvider(provider) else None

    def initGui(self) -> None:
        deps.add_to_path()
        self.initProcessing()
        self.toolbar = self.iface.addToolBar(TITLE)
        self.toolbar.setObjectName("Swmm6Toolbar")
        self._add("open.svg", "Open Model…", self.open_model, "Open a SWMM model (.inp) as layers")
        self._add("open.svg", "Open Example…", self.open_example, "Download and open an example model (some with a 2D surface)", toolbar=False)
        self._add("run.svg", "Run", self.run_model, "Save the layers' edits into the model, run it and map the results")
        self._add("check.svg", "Check Model", self.check_model, "Problems to fix before running, on the map")
        self._add("animate.svg", "Animate Results", self.animate, "Play the results over time on the time controller")
        self._add("attribute.svg", "Attribute Panel", self.toggle_dock, "One element's inputs and results, at the time on the time controller")
        self._add("profile.svg", "HGL Profile", self.hgl_profile, "The hydraulic grade line along the selected nodes or links, in your browser")
        self._add("flood.svg", "2D Flood", self.show_flood, "The 2D surface's flood depth and flow over time, and its peaks")
        self._add("swmm6.svg", "Install the Engine…", self.install, "Install the OpenSWMM 6 engine and the plugin's other packages", toolbar=False)

    def unload(self) -> None:
        if self.dock is not None:
            try:
                self.iface.mapCanvas().temporalController().updateTemporalRange.disconnect(self.dock.map_time_changed)
                self.iface.mapCanvas().selectionChanged.disconnect(self.dock.selection_changed)
            except Exception:  # noqa: BLE001
                pass
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        for a in self.actions:
            self.iface.removePluginMenu(TITLE, a)
            self.iface.removeToolBarIcon(a)
        if self.toolbar is not None:
            self.toolbar.deleteLater()
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)

    def _add(self, icon: str, text: str, slot: Any, tip: str, toolbar: bool = True) -> None:
        a = QAction(QIcon(str(ICONS / icon)), text, self.iface.mainWindow())
        a.setToolTip(tip)
        a.triggered.connect(slot)
        self.iface.addPluginToMenu(TITLE, a)
        if toolbar and self.toolbar is not None:
            self.toolbar.addAction(a)
        self.actions.append(a)

    # -- Helpers ---------------------------------------------------------------------------

    def _bar(self, text: str, level: Any = Qgis.MessageLevel.Info, seconds: int = 8) -> None:
        self.iface.messageBar().pushMessage(TITLE, text, level, seconds)

    def _start(self, description: str, work: Any, done: Any) -> None:
        def finish(job: Job) -> None:
            self.tasks = [t for t in self.tasks if t is not job]
            if job.error is not None:
                log(f"{description}: {job.error}", Qgis.MessageLevel.Critical)
                self._bar(str(job.error), Qgis.MessageLevel.Critical, 0)
                return
            try:
                done(job.result)
            except Exception as e:  # noqa: BLE001
                log(f"{description}: {e}", Qgis.MessageLevel.Critical)
                self._bar(str(e), Qgis.MessageLevel.Critical, 0)

        job = Job(description, work, finish)
        self.tasks.append(job)
        QgsApplication.taskManager().addTask(job)

    def _ensure_engine(self) -> bool:
        need = deps.missing()
        if not need:
            return True
        answer = QMessageBox.question(
            self.iface.mainWindow(),
            TITLE,
            "SWMM 6 needs a few Python packages QGIS doesn't have:\n\n  "
            + "\n  ".join(need)
            + f"\n\nInstall them now? They go into a folder of the plugin's own:\n{deps.folder()}\n\nNothing else in QGIS changes.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.install()
        return False

    # -- Actions ---------------------------------------------------------------------------

    def install(self) -> None:
        need = deps.missing()
        if not need:
            self._bar("The SWMM 6 engine is installed and ready.", Qgis.MessageLevel.Success)
            return

        def work(job: Job) -> list[str]:
            return deps.install(log=log, is_cancelled=job.isCanceled)

        def done(installed: list[str]) -> None:
            self._bar(f"Installed {', '.join(installed)}. SWMM 6 is ready: open a model.", Qgis.MessageLevel.Success, 12)

        self._bar("Installing the SWMM 6 engine. This takes a minute; the log has the details.")
        self._start("Installing the SWMM 6 engine", work, done)

    def open_model(self) -> None:
        if not self._ensure_engine():
            return
        start = str(mdl.active_path().parent) if mdl.active_path() else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self.iface.mainWindow(), "Open a SWMM model", start, "SWMM models (*.inp)")
        if not path:
            return
        self.open_path(Path(path))

    def open_path(self, inp: Path) -> None:
        def work(job: Job) -> Any:
            return ops.open_files(inp, "", job.progress_text)

        def done(result: Any) -> None:
            model, lines = result
            ops.show_model(model)
            for ln in lines:
                log(ln)
            self.iface.mapCanvas().setExtent(self._extent(model))
            self.iface.mapCanvas().refresh()
            self._bar(f"Opened {model.inp.name}." + (" " + lines[0] if lines else ""))
            self._after_results(model)

        self._start(f"Opening {inp.name}", work, done)

    def _extent(self, model: Any) -> Any:
        from qgis.core import QgsCoordinateTransform, QgsProject, QgsRectangle

        ext = QgsRectangle()
        for table in ("nodes", "links", "subcatchments"):
            layer = mdl.find_layer(model, table)
            if layer is not None and not layer.extent().isEmpty():
                ext.combineExtentWith(layer.extent())
                src = layer.crs()
        if ext.isEmpty():
            return self.iface.mapCanvas().extent()
        tr = QgsCoordinateTransform(src, self.iface.mapCanvas().mapSettings().destinationCrs(), QgsProject.instance())
        out = tr.transformBoundingBox(ext)
        out.scale(1.1)
        return out

    def run_model(self) -> None:
        if not self._ensure_engine():
            return
        try:
            model = mdl.active()
        except ValueError as e:
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        for table in ("nodes", "links", "subcatchments"):
            layer = mdl.find_layer(model, table)
            if layer is not None and layer.isEditable() and layer.isModified():
                self._bar(f"Save the edits to {layer.name()} first (Toggle Editing, then Save).", Qgis.MessageLevel.Warning)
                return

        def work(job: Job) -> list[str]:
            return ops.run(model, job.progress_text)

        def done(lines: list[str]) -> None:
            ops.show_model(model)
            for ln in lines:
                log(ln)
            self._set_time(model)
            self._bar(" ".join(lines[-2:]) if lines else "Run finished.", Qgis.MessageLevel.Success, 15)
            self._after_results(model)

        self._start(f"Running {model.inp.name}", work, done)

    def check_model(self) -> None:
        if not self._ensure_engine():
            return
        try:
            model = mdl.active()
            issues, lines = ops.check(model)
        except Exception as e:  # noqa: BLE001
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        mdl.show_issues(model, issues)
        for ln in lines:
            log(ln)
        level = Qgis.MessageLevel.Warning if issues else Qgis.MessageLevel.Success
        self._bar(lines[0] + (" They're on the map as Model Check; the log lists them." if issues else ""), level, 12)

    def animate(self) -> None:
        if not self._ensure_engine():
            return
        try:
            model = mdl.active()
        except ValueError as e:
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        if not mdl.show_steps(model, visible=True):
            self._bar("No results over time yet: Run first.", Qgis.MessageLevel.Warning)
            return
        from . import surface

        layer = surface.find(model, "surface")
        if layer is not None:
            node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
            if node is not None:
                node.setItemVisibilityChecked(True)
        self._set_time(model)
        from qgis.PyQt.QtWidgets import QDockWidget

        for dock in self.iface.mainWindow().findChildren(QDockWidget):
            if "temporal" in dock.objectName().lower() or dock.windowTitle() == "Temporal Controller":
                dock.show()
                dock.raise_()
        self._bar("Play the results with the Temporal Controller (View › Panels › Temporal Controller).", Qgis.MessageLevel.Info, 10)

    def _set_time(self, model: Any) -> None:
        """The time controller spans the run, one reporting step a frame."""
        import sqlite3

        c = mdl.core()
        if "node_steps" not in c.store.tables(model.gpkg):
            return
        with sqlite3.connect(str(model.gpkg)) as con:
            lo, hi = con.execute("SELECT MIN(time), MAX(time) FROM node_steps").fetchone()
        if not lo:
            return
        # The model's times are wall-clock times with no zone. QGIS's Temporal Controller shows
        # and edits its range in UTC, so the range is given in UTC with the same clock numbers:
        # a range in local time showed shifted by the computer's UTC offset, and moving it in
        # the panel shifted the frames off the results.
        start, end = _utc(lo), _utc(hi)
        step = float(mdl.frame_seconds(model))
        nav = self.iface.mapCanvas().temporalController()
        nav.setTemporalExtents(QgsDateTimeRange(start, end))
        nav.setFrameDuration(QgsInterval(step))
        try:
            nav.setNavigationMode(nav.NavigationMode.Animated)
        except AttributeError:
            nav.setNavigationMode(nav.Animated)

    # -- Phase 2: the Attribute panel, HGL profile and the 2D surface -------------------

    def _after_results(self, model: Any) -> None:
        """New results: the 2D surface (when the model has one) and the Attribute panel."""
        if self.dock is not None:
            self.dock.refresh()
        from . import surface

        try:
            has = surface.has_results(model.inp)
        except Exception:  # noqa: BLE001
            has = False
        if has:
            self._show_flood(model, quiet=True)

    def show_flood(self) -> None:
        if not self._ensure_engine():
            return
        try:
            model = mdl.active()
        except ValueError as e:
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        from . import surface

        if not surface.has_surface(model.inp):
            self._bar(f"{model.inp.name} has no 2D surface ([2D_MESH_FILE]).", Qgis.MessageLevel.Warning)
            return
        if not surface.has_results(model.inp):
            self._bar("No 2D results yet: Run first.", Qgis.MessageLevel.Warning)
            return
        self._show_flood(model, quiet=False)

    def _show_flood(self, model: Any, quiet: bool) -> None:
        from . import surface

        def work(job: Job) -> Any:
            return surface.export(model, job.progress_text)

        def done(ex: Any) -> None:
            surface.show(model, ex)
            self._set_time(model)
            self.iface.mapCanvas().refresh()
            msg = (
                f"2D surface: {ex.triangles:,} triangles over {ex.steps} times; deepest {ex.max_depth:.2f} m"
                + (f", fastest {ex.max_speed:.2f} m/s" if ex.max_speed else "")
                + ". Play it with Animate Results; Peak flood shows the worst."
            )
            log(msg)
            if not quiet:
                self._bar(msg, Qgis.MessageLevel.Success, 12)

        self._start(f"Mapping the 2D surface of {model.inp.name}", work, done)

    def toggle_dock(self) -> None:
        if not self._ensure_engine():
            return
        if self.dock is None:
            from . import attribute

            self.dock = attribute.make_dock(self)
            area = getattr(Qt, "DockWidgetArea", Qt).RightDockWidgetArea
            self.iface.addDockWidget(area, self.dock)
            self.dock.refresh()
            self.dock.show()
            return
        self.dock.setVisible(not self.dock.isVisible())
        if self.dock.isVisible():
            self.dock.refresh()

    def _selected(self, model: Any) -> tuple[list[str], list[str]]:
        out = {}
        for table in ("nodes", "links"):
            layer = mdl.find_layer(model, table)
            out[table] = [str(f["name"]) for f in layer.selectedFeatures()][:50] if layer is not None else []
        return out["nodes"], out["links"]

    def hgl_profile(self) -> None:
        if not self._ensure_engine():
            return
        try:
            model = mdl.active()
        except ValueError as e:
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        from . import attribute

        nodes, links = self._selected(model)
        if not nodes and not links and self.dock is not None and self.dock.element and self.dock.element[0] == "node":
            nodes = [self.dock.element[1]]
        out = self.dock.out() if self.dock is not None else None
        at = self.dock.slider.value() if self.dock is not None and self.dock.times else None
        try:
            path, lines = attribute.hgl_profile(model, nodes, links, out, at)
        except Exception as e:  # noqa: BLE001
            self._bar(str(e), Qgis.MessageLevel.Warning)
            return
        for ln in lines:
            log(ln)
        opened = attribute.open_page(path)
        self._bar(lines[0] + (" Opened in your browser." if opened else f" Saved as {path}."), Qgis.MessageLevel.Success, 12)

    def open_example(self) -> None:
        if not self._ensure_engine():
            return
        from qgis.PyQt.QtWidgets import QInputDialog
        from swmm6 import examples

        cat = examples.catalog()
        labels = [examples.label(e) for e in cat]
        chosen, ok = QInputDialog.getItem(self.iface.mainWindow(), TITLE, f"Example models (downloaded to {examples.home()}):", labels, 0, False)
        if not ok or not chosen:
            return
        e = cat[labels.index(chosen)]

        def work(job: Job) -> Path:
            where, _ = examples.download(e, progress=job.progress_text)
            return where / e["model"]

        self._start(f"Downloading {e['title']}", work, self.open_path)
