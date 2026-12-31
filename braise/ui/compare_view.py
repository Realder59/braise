"""Le morceau face à un titre de référence : deux courbes, et ce qui les sépare."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, override

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPaintEvent, QPen, QShowEvent
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import compare
from ..finish import TARGETS, master
from ..pads import FORMATS
from ..places import log
from ..words import comma, tr
from . import theme as th
from .canvas import Canvas
from .midi_view import STYLE
from .model import Model
from .state import Owner

if TYPE_CHECKING:
    from .project_window import ProjectWindow


SPAN = 24.0  # dB au-dessus et en dessous du milieu


class Curves(Canvas):
    """L'équilibre des deux sons, des graves aux aigus, et l'écart dans chaque zone."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.mine: compare.Portrait | None = None
        self.other: compare.Portrait | None = None
        self.setMinimumSize(620, 260)

    def _x(self, hz: float) -> float:
        lo, hi = compare.ZONES[0][1], compare.ZONES[-1][2]
        return 8 + (self.width() - 16) * float(np.log(hz / lo) / np.log(hi / lo))

    def _y(self, db: float) -> float:
        return 34 + (self.height() - 66) * (0.5 - min(1.0, max(-1.0, db / SPAN)) / 2)

    def _path(self, bands: np.ndarray) -> QPainterPath:
        path = QPainterPath()
        for k, (hz, db) in enumerate(zip(compare.BANDS, bands, strict=True)):
            at = QPointF(self._x(min(hz, compare.ZONES[-1][2])), self._y(db))
            path.lineTo(at) if k else path.moveTo(at)
        return path

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.fillRect(self.rect(), th.WELL)
        for k, (name, lo, hi) in enumerate(compare.ZONES):
            r = QRectF(self._x(lo), 0, self._x(hi) - self._x(lo), self.height())
            if k:
                g.setPen(QPen(th.RAISED, 1))
                g.drawLine(r.topLeft(), r.bottomLeft())
            g.setPen(th.DIM)
            g.setFont(th.font(11))
            g.drawText(r.adjusted(0, 8, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, tr(name))
            if self.mine and self.other:
                gap = float(self.mine.zones[k] - self.other.zones[k])
                near = abs(gap) < compare.CLOSE
                g.setPen(th.DIM if near else th.TEXT)
                text = tr("pareil") if near else comma(f"{gap:+.1f} dB").replace("-", "−")
                g.drawText(r.adjusted(0, 0, 0, -8), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, text)
        g.setBrush(Qt.BrushStyle.NoBrush)
        for one, color, width in ((self.other, th.SAND, 2.0), (self.mine, th.EMBER, 2.5)):
            if one:
                g.setPen(QPen(color, width))
                g.drawPath(self._path(one.bands))


class ComparePanel(QDialog):
    """La fenêtre qui compare le morceau à un titre de référence."""

    ready = Signal(object, object, str)  # « mine » ou « other », le portrait, l'erreur

    def __init__(self, window: ProjectWindow) -> None:
        super().__init__(window)
        self.window_, self.model = window, window.model
        self.setWindowTitle(tr("Comparer à un titre de référence"))
        self.setStyleSheet(STYLE)
        self.name = ""
        self.busy: set[str] = set()  # ce qui se calcule : « mine », « other »
        self.heard: Owner | None = None  # à qui appartient le morceau lu
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        head = QHBoxLayout()
        self.pick = QPushButton(tr("Choisir un titre..."))
        self.pick.clicked.connect(self._choose)
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        head.addWidget(self.pick)
        head.addSpacing(8)
        head.addWidget(self.legend, 1)
        self.again = QPushButton(tr("Relire mon morceau"))
        self.again.clicked.connect(self.listen)
        head.addWidget(self.again)
        box.addLayout(head)
        self.curves = Curves(self.model)
        box.addWidget(self.curves, 1)
        self.said = QLabel()
        self.said.setWordWrap(True)
        self.said.setMinimumHeight(120)
        self.said.setAlignment(Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.said)
        note = QLabel(
            tr(
                "Les deux sons sont comparés au même volume. C'est un repère, pas une règle : "
                "quelques décibels d'écart font aussi un style."
            )
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {th.DIM.name()}")
        box.addWidget(note)
        self.ready.connect(self._done)
        self.resize(720, 520)
        self._tell()

    @override
    def showEvent(self, e: QShowEvent) -> None:
        super().showEvent(e)
        if self.curves.mine is None and "mine" not in self.busy:
            self.listen()

    def _work(self, which: str, job: Callable[[], compare.Portrait]) -> None:
        self.busy.add(which)
        self._tell()

        def work() -> None:
            try:
                self.ready.emit(which, job(), "")
            except Exception as e:  # noqa: BLE001 (dans un fil à part, l'erreur doit revenir à la fenêtre)
                log.exception("comparaison")
                self.ready.emit(which, None, str(e) or type(e).__name__)

        threading.Thread(target=work, daemon=True).start()

    def listen(self) -> None:
        """Le morceau tel qu'il sortirait, avec la finition choisie."""
        if "mine" in self.busy:
            return
        self.heard = self.model.owner
        params, patterns, song, pads = self.model.snapshot()
        target = TARGETS[self.window_.finish]
        self._work("mine", lambda: compare.portrait(master(params, patterns, song, pads, target)[0]))

    def forget(self) -> None:
        """La courbe était celle d'un autre morceau."""
        self.curves.mine = None
        self.curves.update()
        self._tell()
        if self.isVisible() and self.model.song.size:
            self.listen()

    def _choose(self) -> None:
        kinds = " ".join(f"*.{k}" for k in FORMATS)
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Un titre que tu aimes"), str(Path.home() / "Music"), tr("Audio ({kinds})", kinds=kinds)
        )
        if name:
            self.load(Path(name))

    def load(self, path: Path) -> None:
        """Choisit le titre de référence, et le lit dans un fil à part."""
        if "other" not in self.busy:
            self.name = path.stem
            self._work("other", lambda: compare.read(path))

    def _done(self, which: str, found: compare.Portrait | None, error: str) -> None:
        self.busy.discard(which)
        if which == "mine" and self.heard is not self.model.owner:  # un autre morceau a pris la place entre-temps
            self.forget()
            return
        setattr(self.curves, which, found)
        self.curves.update()
        self._tell(error)

    def _tell(self, error: str = "") -> None:
        mine, other = self.curves.mine, self.curves.other

        def dot(color: QColor) -> str:
            return f"<span style='color:{color.name()}'>●</span>"

        name = self.name.replace("&", "&amp;").replace("<", "&lt;")
        self.legend.setText(
            f"{dot(th.EMBER)} {tr('ton morceau')}" + (f" &nbsp; {dot(th.SAND)} {name}" if self.name else "")
        )
        self.again.setEnabled("mine" not in self.busy)
        self.pick.setEnabled("other" not in self.busy)
        if error:
            text = tr("Lecture impossible : {error}", error=error)
        elif self.busy:
            text = tr("Lecture de ton morceau...") if "mine" in self.busy else tr("Lecture de la référence...")
        elif mine and other:
            text = "\n".join(compare.advice(mine, other))
        else:
            text = tr(
                "Choisis un titre dont tu aimes le son : un fichier audio de ton ordinateur, de préférence dans le même style."
            )
        self.said.setText(text)
