"""Le tableau des prises : ce qu'on reprend, d'où, et l'enregistrement. En vue Live, et dans une petite fenêtre ailleurs."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QSizePolicy, QVBoxLayout, QWidget

from .. import params as p
from ..places import CMD
from ..words import comma, tr
from . import theme as th
from .canvas import Canvas, row_color
from .model import Model
from .panels import caption
from .sampling import BARS, INPUT, LINES, SOURCES

RECORD = len(BARS)  # la grande touche qui suit les quatre reprises
FIRST = RECORD + 1  # puis les sources, une par une
SPOTS = FIRST + len(SOURCES)
WIDE = 1.7  # la touche d'enregistrement est plus large que les autres
FALL = 0.88  # à chaque tour, ce qui reste de la crête affichée
SHOWN = 24  # tours pendant lesquels une reprise reste allumée


class TakeBoard(Canvas):
    """Les dernières mesures à reprendre et l'enregistrement, puis la source."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(320, 84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Reprendre ou enregistrer un son"))
        self.level = 0.0  # la crête de l'entrée, qui retombe doucement
        self.lit, self.left = -1, 0  # la reprise qu'on vient de faire, et pour combien de tours encore
        self.state: tuple = ()

    def rect_of(self, k: int) -> QRectF:
        """La place de chaque touche : les reprises, l'enregistrement, puis les sources."""
        low = 24.0
        if k < FIRST:
            w = self.width() / (RECORD + WIDE)
            return QRectF(k * w + 2, 2, w * (WIDE if k == RECORD else 1) - 4, self.height() - low - 6)
        w = self.width() / len(SOURCES)
        return QRectF((k - FIRST) * w + 1.5, self.height() - low, w - 3, low - 2)

    def _at(self, pos: QPointF) -> int | None:
        return next((k for k in range(SPOTS) if self.rect_of(k).contains(pos)), None)

    def tick(self) -> None:
        """À chaque tour de l'écran : ce qu'on peut reprendre, le temps qui passe, le niveau de l'entrée."""
        q = self.model.sampling
        if self.left:
            self.left -= 1
        self.level = max(q.tape.loudest(), self.level * FALL) if q.source == INPUT else 0.0
        blink = int(self.model.X[p.X_STEP]) % 4 < 2
        state = (
            tuple(q.ready(n) for n in BARS),
            q.source,
            q.target(),
            self.left > 0,
            round(self.level * 100),
            q.take is not None and (round(q.lasted(), 1), q.take.began is None and blink, q.take.until is not None),
        )
        if state != self.state:
            self.state = state
            self.update()

    def press(self, k: int) -> None:
        """Appuie sur une touche, de l'écran ou d'un contrôleur."""
        q = self.model.sampling
        if k < RECORD:
            if q.grab(BARS[k]):
                self.lit, self.left = k, SHOWN
        elif k == RECORD:
            q.record()
        else:
            q.choose(k - FIRST)
        self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        k = self._at(e.position())
        if k is not None and e.button() == Qt.MouseButton.LeftButton:
            self.press(k)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        k = self._at(e.position())
        self.model.hint.emit("" if k is None else self.about(k))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    def about(self, k: int) -> str:
        """Ce que fait cette touche."""
        q = self.model.sampling
        pad, name = q.target(), SOURCES[q.source]
        if k == FIRST + INPUT:
            return tr(
                "Le micro ou la prise ligne, choisi dans le menu Audio ; il n'écoute que tant qu'il est allumé ici"
            )
        if k >= FIRST:
            return tr("Reprendre ou enregistrer : {name}", name=SOURCES[k - FIRST])
        if pad is None:
            return tr("Les seize pads sont pris : enlève un son pour en reprendre un autre")
        if k == RECORD:
            return tr(
                "Enregistrer {name} sur le pad {n}, d'une barre à l'autre ; encore une fois : finir",
                name=name,
                n=pad + 1,
            )
        if BARS[k] == 1:
            return tr("Reprendre la mesure qui vient de jouer : {name}, sur le pad {n}", name=name, n=pad + 1)
        return tr(
            "Reprendre les {bars} mesures qui viennent de jouer : {name}, sur le pad {n}",
            bars=BARS[k],
            name=name,
            n=pad + 1,
        )

    # --- dessin ---
    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, q, align = self.painter(), self.model.sampling, Qt.AlignmentFlag
        for k, bars in enumerate(BARS):
            r, on, flash = self.rect_of(k), q.ready(bars), self.left > 0 and self.lit == k
            g.setPen(QPen(th.LINE, 1))
            g.setBrush(th.SAND if flash else th.mix(th.RAISED, th.SAND, 0.3) if on else th.WELL)
            g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 7, 7)
            g.setPen(th.BG if flash else th.TEXT if on else th.mix(th.DIM, th.WELL, 0.5))
            g.setFont(th.font(15, True))
            g.drawText(r.adjusted(0, 0, 0, -13), align.AlignCenter, str(bars))
            g.setFont(th.font(9))
            g.setPen(th.BG if flash else th.DIM)
            g.drawText(r.adjusted(0, 0, 0, -7), align.AlignHCenter | align.AlignBottom, tr("mes."))
        self._record_key(g)
        g.setFont(th.font(10))
        for k, name in enumerate(SOURCES):
            r, on = self.rect_of(FIRST + k), k == q.source
            color = th.ALERT if k == INPUT else row_color(LINES[k]) if k in LINES else th.SAND
            g.setPen(QPen(th.LINE, 1))
            g.setBrush(color if on else th.WELL)
            g.drawRoundedRect(r, 4, 4)
            g.setPen(th.BG if on else th.DIM)
            th.write(g, r, align.AlignCenter, name)

    def _record_key(self, g: QPainter) -> None:
        """La touche d'enregistrement : ce qu'elle attend, le temps passé, et le niveau de l'entrée."""
        q, r, align = self.model.sampling, self.rect_of(RECORD).adjusted(1, 1, -1, -1), Qt.AlignmentFlag
        take, pad = q.take, q.target()
        waits = take is not None and take.began is None
        on = take is not None and (not waits or int(self.model.X[p.X_STEP]) % 4 < 2)
        g.setPen(QPen(th.LINE, 1))
        g.setBrush(th.ALERT if on else th.RAISED)
        g.drawRoundedRect(r, 7, 7)
        g.setPen(th.BG if on else th.TEXT)
        g.setFont(th.font(12, True))
        title = tr("Enregistrer§jouer") if take is None else tr("à la barre") if waits else comma(f"{q.lasted():.1f} s")
        th.write(g, r.adjusted(4, 0, -4, -13), align.AlignCenter, title)
        g.setFont(th.font(9))
        g.setPen(th.BG if on else th.DIM)
        said = tr("plus de pad libre") if pad is None else tr("vers le pad {n}", n=pad + 1)
        th.write(g, r.adjusted(4, 0, -4, -7), align.AlignHCenter | align.AlignBottom, said)
        if q.source == INPUT:  # ce qui entre : la barre rougit avant de saturer
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.BG if on else th.ALERT if self.level > 0.95 else th.MOSS)
            g.drawRoundedRect(QRectF(r.left() + 6, r.top() + 5, (r.width() - 12) * min(1.0, self.level), 3), 1.5, 1.5)


class TakePanel(QFrame):
    """Le même tableau, dans une petite fenêtre : il s'ouvre depuis les pads de la vue Motif."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("takes")
        self.setStyleSheet(f"#takes {{ background: {th.PANEL.name()}; border: 1px solid {th.RAISED2.name()}; }}")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 12)
        box.setSpacing(8)
        self.board = TakeBoard(model)
        self.board.setFixedSize(440, 104)
        box.addWidget(caption(tr("Reprendre ce qui vient de jouer   ({cmd}+P), ou enregistrer", cmd=CMD), 12))
        box.addWidget(self.board)

    def open_under(self, button: QWidget) -> None:
        """S'ouvre sous ce bouton, sans sortir de l'écran."""
        self.adjustSize()
        at, area = button.mapToGlobal(QPoint(0, button.height() + 4)), button.screen().availableGeometry()
        self.move(min(at.x(), area.right() - self.width() - 8), min(at.y(), area.bottom() - self.height() - 8))
        self.show()
