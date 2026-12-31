"""La bande au-dessus des grilles : la mesure affichée, la longueur du motif, et ce qu'un pas a de spécial."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from typing import override

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QEnterEvent, QFontMetricsF, QMouseEvent, QPaintEvent, QWheelEvent
from PySide6.QtWidgets import QHBoxLayout, QMenu, QWidget

from .. import params as p
from ..places import CMD
from ..words import tr
from . import theme as th
from .buttons import Tag
from .canvas import Canvas, Wheel, entry, row_color
from .model import Model

ODDS = (0, 90, 75, 50, 25, 10, 102, 103, 104, 108)  # celles du menu


def odds_text(v: int) -> str:
    """La chance de jouer d'un pas, en clair."""
    return tr("toujours") if v == 0 else tr("1 fois sur {n}", n=v - 100) if v > 100 else f"{v} %"


def shift_text(v: int) -> str:
    """Le décalage d'un pas, en clair."""
    return tr("aucun") if v == 0 else f"{v:+d} %"


def row_name(row: int) -> str:
    """Le nom d'une rangée, piste ou pad."""
    return p.TRACK_LABELS[row] if row < p.T_PADS else tr("Pad {n}", n=row - p.T_PADS + 1)


class PageTabs(Canvas):
    """Les mesures du motif, puis « + » pour l'allonger et « - » pour le raccourcir."""

    CELL = 26

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Mesures du motif"))
        self.playing = -1
        for signal in (model.page_changed, model.reloaded):
            signal.connect(self._fit)
        self._fit()

    def _fit(self) -> None:
        self.setFixedWidth(len(self.cells()) * self.CELL)
        self.update()

    def cells(self) -> list[tuple[str, int]]:
        """Ce que montre la bande : (texte, page) ; la page vaut -1 pour allonger, -2 pour raccourcir."""
        n = self.model.pages
        return (
            [(str(i + 1), i) for i in range(n)]
            + ([("+", -1)] if n < p.N_PAGES else [])
            + ([("−", -2)] if n > 1 else [])
        )

    def tick(self) -> None:
        """À chaque tour de l'écran : souligne la mesure qui joue."""
        now = self.model.page_heard
        if now != self.playing:
            self.playing = now
            self.update()

    def _at(self, pos: QPointF) -> int | None:
        k = int(pos.x() // self.CELL)
        cells = self.cells()
        return cells[k][1] if 0 <= k < len(cells) else None

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        page, m = self._at(e.position()), self.model
        if page == -1:
            m.set_pages(m.pages + 1)
        elif page == -2:
            m.set_pages(m.pages - 1)
        elif page is not None:
            m.unpick()
            m.follow = m.follow and not m.engine.playing  # sinon la lecture ramènerait aussitôt ailleurs
            m.set_page(page)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        page = self._at(e.position())
        self.model.hint.emit(
            ""
            if page is None
            else tr("Ajouter une mesure au motif ; elle reprend ce qui se joue déjà")
            if page == -1
            else tr("Enlever la dernière mesure du motif   ({cmd}+Z pour revenir)", cmd=CMD)
            if page == -2
            else tr("Afficher la mesure {n} du motif", n=page + 1)
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        for k, (text, page) in enumerate(self.cells()):
            r = QRectF(k * self.CELL + 1, 1, self.CELL - 2, 22)
            on = page == self.model.page
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.EMBER if on else th.RAISED2 if page >= 0 else th.WELL)
            g.drawRoundedRect(r, 4, 4)
            if page >= 0 and page == self.playing:
                g.setBrush(th.BG if on else th.EMBER)
                g.drawRoundedRect(QRectF(r.left() + 5, r.bottom() - 4, r.width() - 10, 2), 1, 1)
            g.setPen(th.BG if on else th.TEXT if page >= 0 else th.DIM)
            g.setFont(th.font(12, True))
            g.drawText(r, Qt.AlignmentFlag.AlignCenter, text)


class Field(Canvas):
    """Une valeur du pas choisi : clic pour la liste, glisser ou molette pour l'ajuster, double-clic pour l'annuler."""

    def __init__(
        self,
        model: Model,
        name: str,
        hint: str,
        width: int,
        read: Callable[[], int],
        write: Callable[[int], object],
        scale: Sequence[int],
        menu: Sequence[int],
        text: Callable[[int], str],
        neutral: Callable[[], int],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.name, self.hint_text, self.read, self.write = name, hint, read, write
        self.scale, self.menu, self.text, self.neutral = scale, menu, text, neutral
        self.drag: list | None = None  # où s'est posée la main, la valeur d'alors, et si elle a bougé
        self.wheel = Wheel(self)
        self.setFixedSize(width, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)
        for signal in (model.pick_changed, model.steps_edited):
            signal.connect(self.update)

    def _nudge(self, start: int, by: int) -> None:
        near = min(range(len(self.scale)), key=lambda k: abs(self.scale[k] - start))
        value = self.scale[min(len(self.scale) - 1, max(0, near + by))]
        if value != self.read():
            self.write(value)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.drag = [e.globalPosition().y(), self.read(), False]

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag:
            y, start, moved = self.drag
            by = round((y - e.globalPosition().y()) / 5)
            if by and not moved:
                self.model.checkpoint()
                self.drag[2] = moved = True
            if moved:
                self._nudge(start, by)

    @override
    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        drag, self.drag = self.drag, None
        if drag and not drag[2]:
            self.open(e.globalPosition().toPoint())

    def open(self, at: QPoint) -> None:
        """Ouvre la liste des valeurs à cet endroit."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addSection(self.name)
        for v in self.menu:
            entry(menu, self.text(v), partial(self.choose, v), v == self.read())
        menu.popup(at)

    def choose(self, value: int) -> None:
        """Applique cette valeur, en un geste qui s'annule."""
        self.model.checkpoint()
        self.write(value)

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.angleDelta().y()
        if d:
            if self.wheel.begins():
                self.model.checkpoint()
            self._nudge(self.read(), 1 if d > 0 else -1)
        e.accept()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(tr("{hint}   (clic : la liste, glisser : ajuster)", hint=self.hint_text))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, value = self.painter(), self.read()
        plain = value == self.neutral()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(self.rect()).adjusted(0, 1, 0, -1), 4, 4)
        box = self.rect().adjusted(8, 0, -8, 0)
        g.setFont(th.font(11))
        g.setPen(th.DIM)
        g.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.name)
        g.setPen(th.DIM if plain else th.TEXT)
        g.setFont(th.font(11, not plain))
        g.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.text(value))


class Locks(Canvas):
    """Les réglages propres au pas choisi ; un clic en enlève un."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedHeight(24)
        self.setMinimumWidth(120)
        self.setAccessibleName(tr("Réglages propres au pas"))
        model.pick_changed.connect(self.update)

    def chips(self) -> list[tuple[QRectF, int, str]]:
        """Une étiquette par réglage propre au pas : sa place, le réglage, son texte."""
        out: list[tuple[QRectF, int, str]] = []
        x = 0.0
        locks = self.model.locks()
        metrics = QFontMetricsF(th.font(11))
        for i, v in locks.items():
            q = p.PARAMS[i]
            text = f"{q.label} {q.text(q.from_norm(v), tr('dt'))}"
            w = min(26 + metrics.horizontalAdvance(text), max(40.0, (self.width() - 4.0) / len(locks) - 4))
            out.append((QRectF(x, 2, w, 20), i, text))
            x += w + 4
        return out

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        for r, i, _ in self.chips():
            if r.contains(e.position()):
                self.model.checkpoint()
                self.model.unlock(i)
                return

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        over = next((t for r, _, t in self.chips() if r.contains(e.position())), None)
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
        self.model.hint.emit(tr("{over}, pour ce pas seulement   (clic : l'enlever)", over=over) if over else "")

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, chips = self.painter(), self.chips()
        g.setFont(th.font(11))
        if not chips or not self.model.picked:
            g.setPen(th.DIM)
            text = g.fontMetrics().elidedText(
                tr("Tourne un bouton de cet instrument : il ne vaudra que pour ce pas"),
                Qt.TextElideMode.ElideRight,
                self.width(),
            )
            g.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)
            return
        color = row_color(self.model.picked[0])
        for r, _, text in chips:
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(color)
            g.drawRoundedRect(r, 4, 4)
            g.setPen(th.BG)
            g.drawText(
                r.adjusted(7, 0, -16, 0),
                Qt.AlignmentFlag.AlignVCenter,
                g.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 22)),
            )
            g.drawText(r.adjusted(0, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "×")


class Label(Canvas):
    """Le nom du pas choisi, ou comment en choisir un."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedHeight(24)
        model.pick_changed.connect(self._fit)
        self._fit()

    def words(self) -> str:
        """Ce qu'on dit du pas choisi, ou comment en choisir un."""
        m = self.model
        if not m.picked:
            return (
                tr("Clique sur un pas pour le régler")
                if m.picking
                else tr("{cmd}+clic sur un pas : sa chance, ses coups, son décalage, ses réglages à lui", cmd=CMD)
            )
        row, steps = m.picked
        return f"{row_name(row)}, " + (
            tr("pas {step}", step=steps[0] + 1) if len(steps) == 1 else tr("{n} pas", n=len(steps))
        )

    def _fit(self) -> None:
        self.setFixedWidth(132 if self.model.picked else 470)
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, picked = self.painter(), self.model.picked
        g.setPen(row_color(picked[0]) if picked else th.DIM)
        g.setFont(th.font(12, bool(picked)))
        g.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, self.words())


class StepBar(QWidget):
    """La barre du pas choisi : sa chance, ses répétitions, son décalage et ses réglages."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = m = model
        self.setFixedHeight(24)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.tabs = PageTabs(m)
        self.follow = Tag(
            m, tr("Suivre"), tr("Pendant la lecture, montrer la mesure qui joue"), th.EMBER, lit=lambda: m.follow
        )
        self.follow.clicked.connect(self._toggle_follow)
        self.mode = Tag(
            m,
            tr("Régler un pas"),
            tr("Un clic choisit un pas au lieu de le poser ; glisser en choisit plusieurs   ({cmd}+clic)", cmd=CMD),
            th.SAND,
            lit=lambda: m.picking or m.picked is not None,
        )
        self.mode.clicked.connect(self._toggle_mode)

        self.fields = self._fields()
        self.locks = Locks(m)
        self.plain = Tag(m, tr("Effacer"), tr("Ce pas redevient ordinaire   ({cmd}+Z pour revenir)", cmd=CMD))
        self.plain.clicked.connect(m.plain)
        self.done = Tag(m, tr("Fini"), tr("Les boutons règlent de nouveau tout l'instrument   (Échap)"))
        self.done.clicked.connect(m.unpick)
        for w in (self.tabs, self.follow):
            row.addWidget(w)
        row.addSpacing(6)
        for w in (self.mode, Label(m), *self.fields.values()):
            row.addWidget(w)
        row.addWidget(self.locks, 1)
        row.addWidget(self.plain)
        row.addWidget(self.done)
        self.space = QWidget()
        row.addWidget(self.space, 1)
        m.pick_changed.connect(self._show)
        m.page_changed.connect(self.follow.update)
        self._show()

    def _length(self) -> int:
        picked = self.model.picked
        return self.model.length(picked[0]) if picked else p.N_STEPS

    def _set_length(self, n: int) -> None:
        if self.model.picked:
            self.model.set_length(self.model.picked[0], n)

    def _fields(self) -> dict[str, Field]:
        """Ce qui se règle pour un pas, au-delà de sa note."""
        m = self.model

        return {
            "chance": Field(
                m,
                tr("Chance"),
                tr("À quel point ce pas a des chances de jouer, ou un tour sur combien"),
                132,
                lambda: m.extra(p.P_ODDS),
                lambda v: m.set_extra(p.P_ODDS, v),
                (*range(5, 100, 5), 0),
                ODDS,
                odds_text,
                lambda: 0,
            ),
            "rolls": Field(
                m,
                tr("Coups"),
                tr("Le nombre de coups joués dans ce pas : un roulement"),
                82,
                lambda: max(1, m.extra(p.P_ROLL)),
                lambda v: m.set_extra(p.P_ROLL, 0 if v == 1 else v),
                p.ROLLS,
                p.ROLLS,
                str,
                lambda: 1,
            ),
            "shift": Field(
                m,
                tr("Décalage"),
                tr("Jouer ce pas un peu en avance ou en retard, en part de pas"),
                118,
                lambda: m.extra(p.P_SHIFT),
                lambda v: m.set_extra(p.P_SHIFT, v),
                range(-p.MAX_SHIFT, p.MAX_SHIFT + 1),
                (-30, -15, -8, 0, 8, 15, 30),
                shift_text,
                lambda: 0,
            ),
            "length": Field(
                m,
                tr("Boucle"),
                tr("La piste recommence après ce nombre de pas, à son propre rythme   (Alt+clic sur un pas)"),
                108,
                self._length,
                self._set_length,
                range(1, p.MAX_STEPS + 1),
                (3, 5, 6, 7, 8, 10, 12, 14, 16, 24, 32, 48, 64),
                lambda v: tr("{n} pas", n=v),
                lambda: m.pages * p.N_STEPS,
            ),
        }

    def _show(self) -> None:
        on = self.model.picked is not None
        for w in (*self.fields.values(), self.locks, self.plain, self.done):
            w.setVisible(on)
        self.space.setVisible(not on)
        self.mode.update()

    def _toggle_follow(self) -> None:
        self.model.follow = not self.model.follow

    def _toggle_mode(self) -> None:
        if self.model.picking or self.model.picked:
            self.model.unpick()
        else:
            self.model.picking = True
            self.model.pick_changed.emit()

    def tick(self) -> None:
        """À chaque tour de l'écran."""
        self.tabs.tick()
