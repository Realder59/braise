"""Les grilles d'un motif : la batterie, et les notes d'une basse ou d'un synthé."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from typing import override

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from ..params import DRUM_LABELS, MAX_NOTES, MUTE0, N_DRUMS, N_STEPS, P_TIE, P_VEL, SYNTHS, X_TRIG0
from ..places import CMD
from ..project import NOTE_BASE, NOTE_RANGE, fraction, notes_of
from ..words import known, tr
from . import theme as th
from .canvas import BLACK_KEYS, Canvas, Hit, draw_marks, draw_mute, entry, note_name
from .model import Model


def too_far() -> str:
    """L'aide affichée sur un pas que la piste n'atteint pas."""
    return tr("Cette piste recommence avant ce pas   (Alt+clic : l'allonger jusqu'ici)")


def wants_pick(model: Model, e: QMouseEvent) -> bool:
    """Ce clic choisit-il un pas pour le régler ?"""
    return model.picking or bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)


def pick_to(model: Model, row: int, first: int, last: int) -> None:
    """Choisit tous les pas de l'un à l'autre."""
    steps = range(min(first, last), max(first, last) + 1)
    if model.picked is None or tuple(s for s in steps if model.PAT[model.of(row), row, s, P_VEL]) != model.picked[1]:
        model.pick(row, steps)


def draw_pick(g: QPainter, r: QRectF) -> None:
    """Entoure un pas choisi."""
    g.setPen(QPen(th.TEXT, 2.2))
    g.setBrush(Qt.BrushStyle.NoBrush)
    g.drawRoundedRect(r.adjusted(-0.6, -0.6, 0.6, 0.6), 4, 4)


CHORDS = {
    "Mineur": (0, 3, 7),
    "Majeur": (0, 4, 7),
    "Mineur 7": (0, 3, 7, 10),
    "Majeur 7": (0, 4, 7, 11),
    "Mineur 9": (0, 3, 10, 14),
    "Sus 2": (0, 2, 7),
    "Sus 4": (0, 5, 7),
    "Quinte": (0, 7, 12),
}

known(*CHORDS)


class DrumGrid(Canvas):
    """Les noms, les coupures et les seize pas des huit voix de batterie."""

    NAME, MUTE, ROW = 104, 26, 31  # la hauteur des boutons d'à côté

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedHeight(self.ROW * N_DRUMS)
        self.setMinimumWidth(self.NAME + self.MUTE + 16 * 26)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)  # sinon le cadre se redessine aussi
        self.steps = [-1] * N_DRUMS  # la colonne que joue chaque rangée
        self.paint_to: int | None = None  # ce que peint la souris
        self.last: tuple[int, int] = (-1, -1)  # le dernier pas peint
        self.pick_from: tuple[int, int] | None = None  # d'où part le choix des pas
        self.flash = [0.0] * N_DRUMS
        self.seen = [0.0] * N_DRUMS
        self.heard: int | None = None
        model.steps_edited.connect(self.update)
        model.pick_changed.connect(self.update)

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine les pas que la lecture quitte et rejoint."""
        for d in range(N_DRUMS):
            step = self.model.cursor(d)
            if step != self.steps[d]:
                for s in (self.steps[d], step):
                    if s >= 0:
                        self.update(self.cell(d, s).adjusted(-2, -2, 2, 2).toAlignedRect())
                self.steps[d] = step
            n = float(self.model.X[X_TRIG0 + d])
            if n != self.seen[d]:
                self.seen[d], self.flash[d] = n, 1.0
            elif self.flash[d] > 0:
                self.flash[d] = max(0.0, self.flash[d] - 0.2)
            else:
                continue
            self.update(self._name(d))

    def _column(self, s: int) -> QRect:
        return QRectF(self._x(s), 0, self._x(1) - self._x(0), self.height()).toAlignedRect()

    def _name(self, d: int) -> QRect:
        return QRect(0, d * self.ROW, self.NAME + self.MUTE, self.ROW)

    def _x(self, s: float) -> float:
        left = self.NAME + self.MUTE + 6
        gap = 6  # un espace entre les temps
        w = (self.width() - left - 3 * gap - 8) / N_STEPS
        return left + s * w + (int(s) // 4) * gap

    def cell(self, d: int, s: int) -> QRectF:
        """La place du pas `s` de la batterie `d`."""
        w = self._x(1) - self._x(0)
        return QRectF(self._x(s) + 1.5, d * self.ROW + 4, w - 3, self.ROW - 8)

    def _hit(self, pos: QPointF) -> Hit | None:
        d = int(pos.y() // self.ROW)
        if not 0 <= d < N_DRUMS:
            return None
        if pos.x() < self.NAME:
            return ("name", d)
        if pos.x() < self.NAME + self.MUTE:
            return ("mute", d)
        for s in range(N_STEPS):
            r = self.cell(d, s)
            if r.left() - 2 <= pos.x() <= r.right() + 2:
                return ("step", d, s)
        return None

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.model.on_steps = True
        hit = self._hit(e.position())
        if not hit:
            return
        if hit[0] == "name":
            self.heard = hit[1]
            self.model.press(hit[1], (0,), 1)
        elif hit[0] == "mute":
            self.model.checkpoint()
            i = MUTE0 + hit[1]
            self.model.set_param(i, 0 if self.model.P[i] else 1)
        else:
            _, d, s = hit
            if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.model.checkpoint()
                self.model.set_length(d, self.model.at(s) + 1)
                return
            if wants_pick(self.model, e):
                self.pick_from = (d, self.model.at(s))
                self.model.pick(d, [self.model.at(s)])
                return
            if self.model.beyond(d, s):
                self.model.hint.emit(too_far())
                return
            self.model.unpick()
            now = int(self.model.steps(d)[s, P_VEL])
            accent = e.button() == Qt.MouseButton.RightButton or bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.paint_to = (0 if now == 2 else 2) if accent else (0 if now else 1)
            self.model.checkpoint()
            self.model.set_step(d, s, self.paint_to)
            self.last = (d, s)
        self.update()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if self.pick_from is not None:
            if hit and hit[0] == "step":
                pick_to(self.model, *self.pick_from, self.model.at(hit[2]))
            return
        if self.paint_to is not None:
            if (
                hit
                and hit[0] == "step"
                and hit[1:] != self.last
                and hit[1] == self.last[0]
                and not self.model.beyond(*hit[1:])
            ):
                self.last = hit[1:]
                self.model.set_step(hit[1], hit[2], self.paint_to)
                self.update()
            return
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        text = ""
        if hit:
            name = DRUM_LABELS[hit[1]]
            text = {
                "name": tr("{name} : clic pour l'écouter", name=name),
                "mute": tr("Couper ou rétablir : {name}", name=name),
                "step": tr(
                    "{name}, pas {step}   (clic : poser ou enlever, Maj+clic : accent, "
                    "{cmd}+clic : régler ce pas, Alt+clic : boucler ici)",
                    name=name,
                    step=self.model.at(hit[-1]) + 1,
                    cmd=CMD,
                ),
            }[hit[0]]
        self.model.hint.emit(text)

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.model.on_steps = False
        self.paint_to = self.pick_from = None
        if self.heard is not None:
            self.model.release(self.heard, (0,))
            self.heard = None

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def contextMenuEvent(self, e: QContextMenuEvent) -> None:
        e.accept()  # le clic droit pose un accent

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, area = self.painter(), e.region()
        g.fillRect(self.rect(), th.PANEL)
        columns = [s for s in range(N_STEPS) if area.intersects(self._column(s))]
        for d in range(N_DRUMS):
            y = d * self.ROW
            muted = bool(self.model.P[MUTE0 + d])
            g.setPen(Qt.PenStyle.NoPen)
            if area.intersects(self._name(d)):
                self._draw_name(g, d, y, muted)
            steps = self.model.steps(d)
            for s in columns:
                r = self.cell(d, s)
                vel = int(steps[s, P_VEL])
                base = th.RAISED2 if (s // 4) % 2 == 0 else th.RAISED
                beyond, playing = self.model.beyond(d, s), s == self.steps[d]
                if beyond:
                    base = th.mix(base, th.PANEL, 0.78)
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(th.mix(base, th.TEXT, 0.16) if playing and not vel else base)
                g.drawRoundedRect(r, 4, 4)
                if not vel:
                    continue
                color = th.EMBER if vel == 2 else th.mix(base, th.EMBER, 0.62)
                g.setBrush(th.mix(color, base, 0.8 if beyond else 0.65) if muted or beyond else color)
                # à moitié plein, il joue une fois sur deux
                full = r.adjusted(0, (1 - fraction(steps[s])) * r.height(), 0, 0)
                g.drawRoundedRect(full, min(4.0, full.height() / 2), min(4.0, full.height() / 2))
                if vel == 2:  # l'accent se lit aussi sans la couleur
                    g.setBrush(th.TEXT)
                    g.drawRoundedRect(QRectF(r.left() + 5, r.top() + 4, r.width() - 10, 3), 1.5, 1.5)
                draw_marks(g, r, steps[s], th.PANEL)
                if self.model.is_picked(d, s):
                    draw_pick(g, r)
                elif playing:
                    g.setPen(QPen(th.TEXT, 1.6))
                    g.setBrush(Qt.BrushStyle.NoBrush)
                    g.drawRoundedRect(r.adjusted(0.8, 0.8, -0.8, -0.8), 3.4, 3.4)

    def _draw_name(self, g: QPainter, d: int, y: int, muted: bool) -> None:
        g.setBrush(th.mix(th.RAISED, th.EMBER, 0.75 * self.flash[d]))
        g.drawRoundedRect(QRectF(0, y + 4, self.NAME - 4, self.ROW - 8), 4, 4)
        g.setPen(th.DIM if muted else th.TEXT)
        g.setFont(th.font(12))
        th.write(g, QRectF(10, y + 4, self.NAME - 14, self.ROW - 8), Qt.AlignmentFlag.AlignVCenter, DRUM_LABELS[d])
        draw_mute(g, QRectF(self.NAME, y + 6, 20, self.ROW - 12), muted)


class NoteGrid(Canvas):
    """Seize pas et leurs notes, plus deux rangées : accent et liaison."""

    KEYS, LANE = 44, 18

    def __init__(self, model: Model, track: int, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.track, self.color = track, color
        self.lo, self.hi = NOTE_RANGE[track]
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)  # sinon le cadre se redessine aussi
        self.step = -1
        self.painted_poly = False
        self.drag: tuple | None = None  # ce que fait la souris, puis ce qu'il lui faut
        self.heard: tuple[int, ...] = ()  # ce que la souris fait entendre
        self.rolled = 0.0  # ce que la molette a tourné sans faire encore une note
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(150)
        self.bottom = NOTE_BASE[track] - 5
        self.span = 0
        self.pick_from: int | None = None  # le pas d'où part le choix
        self.model.reloaded.connect(self.frame)
        self.model.steps_edited.connect(self._steps_edited)
        self.model.page_changed.connect(self.frame)
        self.model.pick_changed.connect(self.update)

    # --- géométrie ---
    @property
    def rows(self) -> int:
        """Combien de notes tiennent en hauteur."""
        # au moins une octave et demie, et toujours assez pour montrer tout le motif
        return max(17, self.span, min(self.hi - self.lo + 1, int((self.height() - 2 * self.LANE - 4) // 10)))

    @property
    def row_h(self) -> float:
        """La hauteur d'une note."""
        return (self.height() - 2 * self.LANE - 4) / self.rows

    def frame(self) -> None:
        """Cadre la vue sur les notes du motif quand certaines en sortent."""
        notes = [n for cell in self.model.PAT[self.model.of(self.track), self.track] for n in notes_of(cell)]
        self.span = max(notes) - min(notes) + 1 if notes else 0
        if notes and (min(notes) < self.bottom or max(notes) >= self.bottom + self.rows):
            self.bottom = min(notes) - max(0, (self.rows - self.span) // 2)
        self.bottom = max(self.lo, min(self.hi + 1 - self.rows, self.bottom))
        self.update()

    @override
    def resizeEvent(self, _e: QResizeEvent) -> None:
        self.frame()

    def _steps_edited(self) -> None:
        if self.model.recording and not self.drag:
            self.frame()  # une note enregistrée peut tomber hors de la vue
        else:
            self.update()

    def _w(self) -> float:
        return (self.width() - self.KEYS - 2) / N_STEPS

    def _note_at(self, y: float) -> int:
        n = self.bottom + self.rows - 1 - int(y // self.row_h)
        return max(self.lo, min(self.hi, n))

    def _y(self, note: int) -> float:
        return (self.bottom + self.rows - 1 - note) * self.row_h

    def _hit(self, pos: QPointF) -> Hit | None:
        s = int((pos.x() - self.KEYS) // self._w())
        body = self.rows * self.row_h
        if pos.x() < self.KEYS:
            return ("key", self._note_at(pos.y())) if 0 <= pos.y() < body else None
        if not 0 <= s < N_STEPS or pos.y() < 0:
            return None
        if pos.y() < body:
            return ("note", s, self._note_at(pos.y()))
        if pos.y() < body + 4 + self.LANE:
            return ("accent", s)
        return ("tie", s)

    # --- souris ---
    def _preview(self, *notes: int) -> None:
        """Fait entendre ces notes, et seulement elles, tant que le bouton de la souris est enfoncé."""
        for n in self.heard:
            if n not in notes:
                self.model.release(self.track, (n,))
        for n in notes:
            if n not in self.heard:
                self.model.press(self.track, (n,), 1)
        self.heard = notes

    def _notes(self, s: int) -> list[int]:
        return notes_of(self.model.steps(self.track)[s])

    def _write(self, s: int, notes: Sequence[int], vel: int | None = None, tie: int | None = None) -> None:
        self.model.set_chord(self.track, s, notes, vel or int(self.model.steps(self.track)[s, P_VEL]) or 1, tie)
        if not self.model.engine.playing:
            self._preview(*notes)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.model.on_steps = True
        self.model.set_keyboard_track(self.track)
        hit = self._hit(e.position())
        if not hit:
            return
        if e.button() == Qt.MouseButton.RightButton:
            if hit[0] == "note":
                self._menu(hit[1], hit[2], e.globalPosition().toPoint())
            return
        if hit[0] != "key":
            s = hit[1]
            if e.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.model.checkpoint()
                self.model.set_length(self.track, self.model.at(s) + 1)
                return
            if wants_pick(self.model, e):
                self.pick_from = self.model.at(s)
                self.model.pick(self.track, [self.pick_from])
                return
            if self.model.beyond(self.track, s):
                self.model.hint.emit(too_far())
                return
            self.model.unpick()
        if hit[0] == "key":
            self.drag = ("key",)
            self._preview(hit[1])
        elif hit[0] == "note":
            self._press_note(hit[1], hit[2], bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        else:
            self._press_lane(hit[1], hit[0])
        self.update()

    def _press_note(self, s: int, note: int, shift: bool) -> None:
        """Un clic sur une case : pose la note, prend celle qui y est, ou tout l'accord avec Maj."""
        notes, poly = self._notes(s), self.model.poly(self.track)
        if poly and notes and shift:
            self.model.checkpoint()
            self.drag = ("chord", s, note, notes)
            if not self.model.engine.playing:
                self._preview(*notes)
        elif note in (notes if poly else notes[:1]):
            self.model.checkpoint()
            self.drag = ("maybe", s, note)  # enlevée au relâchement, sauf si on la déplace
        elif poly and len(notes) == MAX_NOTES:
            self.model.hint.emit(tr("Un pas joue {n} notes au plus : enlèves-en une d'abord", n=MAX_NOTES))
        else:
            self.model.checkpoint()
            self.drag = ("move", s, note)
            self._write(s, [*notes, note] if poly else [note])

    def _press_lane(self, s: int, lane: str) -> None:
        """Un clic sous les notes : accentue le pas (« accent ») ou le lie au suivant (« tie »)."""
        step = self.model.steps(self.track)[s]
        vel = int(step[P_VEL])
        if vel:
            self.model.checkpoint()
            value = (1 if vel == 2 else 2) if lane == "accent" else 1 - int(step[P_TIE])
            self.drag = (lane, s, value)
            self._lane(s, lane, value)

    def _menu(self, s: int, root: int, at: QPoint) -> None:
        if self.model.beyond(self.track, s):
            return self.model.hint.emit(too_far())
        if not self.model.poly(self.track):
            if self.track in SYNTHS:
                self.model.hint.emit(tr("Pour poser des accords, passe les voix du synthé en Poly"))
            return None
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addSection(tr("Accord sur {note}", note=note_name(root)))
        for name in CHORDS:
            entry(menu, tr(name), partial(self.place_chord, s, root, name))
        menu.popup(at)
        return None

    def place_chord(self, s: int, root: int, name: str) -> None:
        """Pose un accord sur un pas ; une note trop aiguë pour la grille descend d'une octave."""
        self.model.checkpoint()
        notes = [root + d for d in CHORDS[name]]
        self.model.set_chord(
            self.track,
            s,
            [n - 12 if n > self.hi else n for n in notes],
            int(self.model.steps(self.track)[s, P_VEL]) or 1,
        )
        self.frame()

    def _lane(self, s: int, lane: str, value: int) -> None:
        steps = self.model.steps(self.track)
        vel = int(steps[s, P_VEL])
        if vel and lane == "accent":
            self.model.set_step(self.track, s, value)
        elif vel:
            self.model.set_step(self.track, s, vel, tie=value)
        elif lane == "tie" and value and s and steps[s - 1, P_VEL] and steps[s - 1, P_TIE]:
            self.model.set_chord(self.track, s, self._notes(s - 1), 1, 1)  # la note d'avant se prolonge

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if self.pick_from is not None:
            if hit and hit[0] != "key":
                pick_to(self.model, self.track, self.pick_from, self.model.at(hit[1]))
            return
        if self.drag:
            kind = self.drag[0]
            note = self._note_at(min(max(0.0, e.position().y()), self.rows * self.row_h - 1))
            if kind == "key" and hit and hit[0] == "key":
                self._preview(hit[1])
            elif kind in ("maybe", "move") and note != self.drag[2]:
                _, s, old = self.drag
                notes = [n for n in self._notes(s) if n != old] if self.model.poly(self.track) else []
                self.drag = ("move", s, old)
                if note not in notes:  # elle saute par-dessus les autres notes de l'accord
                    self.drag = ("move", s, note)
                    self._write(s, [*notes, note])
            elif kind == "chord":
                _, s, start, notes = self.drag
                by = max(self.lo - min(notes), min(self.hi - max(notes), note - start))
                if [n + by for n in notes] != self._notes(s):
                    self._write(s, [n + by for n in notes])
            elif kind in ("accent", "tie") and hit and hit[0] in ("accent", "tie", "note"):
                _, last, value = self.drag
                way = 1 if hit[1] > last else -1
                for s in range(last + way, hit[1] + way, way):  # aucun pas sauté, même d'un geste vif
                    if not self.model.beyond(self.track, s):
                        self._lane(s, kind, value)
                self.drag = (kind, hit[1], value)
            self.update()
            return
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        text = ""
        if hit:
            how = (
                tr("clic : ajouter ou enlever, clic droit : poser un accord, Maj + glisser : déplacer tout l'accord")
                if self.model.poly(self.track)
                else tr(
                    "clic : poser ou enlever, glisser : déplacer, {cmd}+clic : régler ce pas, Alt+clic : boucler ici",
                    cmd=CMD,
                )
            )
            text = {
                "key": lambda: tr("{note} : clic pour l'écouter", note=note_name(hit[1])),
                "note": lambda: tr(
                    "Pas {step}, {note}   ({how})", step=self.model.at(hit[1]) + 1, note=note_name(hit[2]), how=how
                ),
                "accent": lambda: tr("Accent du pas {step}", step=self.model.at(hit[1]) + 1),
                "tie": lambda: tr(
                    "Liaison du pas {step} avec le suivant   (glisser : prolonger la note)",
                    step=self.model.at(hit[1]) + 1,
                ),
            }[hit[0]]()
        self.model.hint.emit(text)

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.model.on_steps = False
        if self.drag and self.drag[0] == "maybe":
            _, s, note = self.drag
            notes = [n for n in self._notes(s) if n != note] if self.model.poly(self.track) else []
            if notes:
                self.model.set_chord(self.track, s, notes, int(self.model.steps(self.track)[s, P_VEL]))
            else:
                self.model.set_step(self.track, s, 0, tie=0)
        self.drag = self.pick_from = None
        self._preview()
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        self.rolled += e.pixelDelta().y() / self.row_h if e.pixelDelta().y() else e.angleDelta().y() / 40.0
        n = int(self.rolled)
        self.rolled -= n
        self.bottom = max(self.lo, min(self.hi + 1 - self.rows, self.bottom + n))
        self.update()
        e.accept()

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine les colonnes que la lecture quitte et rejoint."""
        step = self.model.cursor(self.track)
        if self.model.poly(self.track) != self.painted_poly:
            self.update()
        if step != self.step:
            for s in (self.step, step):
                if 0 <= s < N_STEPS:
                    self.update(self._column(s))
            self.step = step

    def _column(self, s: int) -> QRect:
        return QRectF(self.KEYS + s * self._w(), 0, self._w(), self.height()).toAlignedRect()

    # --- dessin ---
    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, area = self.painter(), e.region()
        g.fillRect(self.rect(), th.PANEL)
        columns = [s for s in range(N_STEPS) if area.intersects(self._column(s))]
        w, body = self._w(), self.rows * self.row_h
        muted = bool(self.model.P[MUTE0 + self.track])
        poly = self.painted_poly = self.model.poly(self.track)
        color = th.mix(self.color, th.WELL, 0.6) if muted else self.color
        self._draw_board(g, area.intersects(QRect(0, 0, self.KEYS, self.height())))
        steps = self.model.steps(self.track)
        self._draw_lanes(g, steps, columns, color)
        for s in sorted({n for c in columns for n in (c - 1, c, c + 1)} & set(range(N_STEPS))):  # une liaison déborde
            if not steps[s, P_VEL]:
                continue
            self._draw_step(g, steps, s, poly, color)
            if self.model.is_picked(self.track, s):
                draw_pick(g, QRectF(self.KEYS + s * w + 1, 1, w - 2, body - 2))
        end = self.model.length(self.track) - self.model.page * N_STEPS
        if end < N_STEPS:  # ce que la boucle de cette piste ne joue pas
            shade = QColor(th.PANEL)
            shade.setAlpha(185)
            g.fillRect(QRectF(self.KEYS + max(0, end) * w + 0.5, 0, (N_STEPS - max(0, end)) * w, self.height()), shade)

    def _draw_board(self, g: QPainter, keys: bool) -> None:
        """Le fond : une ligne par note, et le clavier à gauche s'il est à repeindre (`keys`)."""
        w, h, body = self._w(), self.row_h, self.rows * self.row_h
        g.fillRect(QRectF(self.KEYS, 0, w * N_STEPS, body), th.WELL)
        for r in range(self.rows):
            note = self.bottom + self.rows - 1 - r
            black = note % 12 in BLACK_KEYS
            y = r * h
            if not black:
                g.fillRect(QRectF(self.KEYS, y, w * N_STEPS, h), th.mix(th.WELL, th.RAISED, 0.55))
            if keys:
                g.fillRect(
                    QRectF(0, y + 0.5, self.KEYS - 3, h - 1),
                    self.color if note in self.heard else (th.BG if black else th.mix(th.DIM, th.TEXT, 0.35)),
                )
            if note % 12 == 0:
                g.setPen(th.BG)
                g.setFont(th.font(min(10, h + 1)))
                g.drawText(
                    QRectF(4, y, self.KEYS - 9, h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    note_name(note),
                )
                g.fillRect(QRectF(self.KEYS, y + h - 0.5, w * N_STEPS, 1), th.RAISED2)
        for s in range(N_STEPS + 1):
            g.fillRect(QRectF(self.KEYS + s * w - 0.5, 0, 1, body), th.RAISED2 if s % 4 == 0 else th.LINE)
        if 0 <= self.step < N_STEPS:
            c = QColor(th.TEXT)
            c.setAlpha(28)
            g.fillRect(QRectF(self.KEYS + self.step * w, 0, w, self.height()), c)

    def _draw_lanes(self, g: QPainter, steps: np.ndarray, columns: list[int], color: QColor) -> None:
        """Sous les notes : les accents et les liaisons."""
        w, body = self._w(), self.rows * self.row_h
        g.setFont(th.font(10))
        for i, name in enumerate((tr("Accent"), tr("Lié"))):
            y = body + 4 + i * self.LANE
            g.setPen(th.DIM)
            th.write(
                g,
                QRectF(0, y, self.KEYS - 6, self.LANE),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                name,
            )
            for s in columns:
                vel = int(steps[s, P_VEL])
                on = vel == 2 if i == 0 else bool(vel and steps[s, P_TIE])
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(color if on else (th.RAISED2 if vel else th.WELL))
                g.drawRoundedRect(QRectF(self.KEYS + s * w + 2, y + 2, w - 4, self.LANE - 4), 3, 3)

    def _draw_step(self, g: QPainter, steps: np.ndarray, s: int, poly: bool, color: QColor) -> None:
        """Les notes d'un pas."""
        w, h, body = self._w(), self.row_h, self.rows * self.row_h
        vel, tie, notes = int(steps[s, P_VEL]), int(steps[s, P_TIE]), self._notes(s)
        x = self.KEYS + s * w
        after = self._notes(s + 1) if tie and s + 1 < N_STEPS else []
        if after and not poly:  # en Mono la note glisse jusqu'à la suivante
            g.setPen(QPen(color, 2.0))
            g.drawLine(QPointF(x + w - 2, self._y(notes[0]) + h / 2), QPointF(x + w + 3, self._y(after[0]) + h / 2))
        g.setPen(Qt.PenStyle.NoPen)
        for k, note in enumerate(notes):
            y = self._y(note)
            if not 0 <= y < body:
                continue
            if k and not poly:  # les autres notes d'un accord, muettes en Mono
                g.setBrush(th.mix(color, th.WELL, 0.75))
                g.drawRoundedRect(QRectF(x + 1.5, y + 0.5, w - 3, h - 1), 2.5, 2.5)
                continue
            part = fraction(steps[s])  # plus il joue rarement, plus il est pâle
            g.setBrush(th.mix(color if vel == 2 else th.mix(color, th.WELL, 0.32), th.WELL, 0.65 * (1 - part)))
            held = tie and (not poly or note in after or s + 1 == N_STEPS)
            g.drawRoundedRect(QRectF(x + 1.5, y + 0.5, w - (0 if held else 3), h - 1), 2.5, 2.5)
            if vel == 2:
                g.setBrush(th.TEXT)
                g.drawRoundedRect(QRectF(x + 3.5, y + 2, 3, max(3.0, h - 4)), 1.5, 1.5)
            draw_marks(g, QRectF(x + 1.5, y + 0.5, w - 3, h - 1), steps[s], th.WELL)
