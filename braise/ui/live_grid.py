"""La grille de la vue Live : seize pas, seize rangées, et seize touches du clavier qui changent de rôle.

Trois faces. Notes : la gamme de l'instrument choisi, sur deux octaves. Pistes : tout le motif d'un coup d'œil.
Pads : les seize pads. Au-dessus, seize cases montrent ce que font les seize touches en ce moment.
"""

from __future__ import annotations

from functools import partial
from typing import NamedTuple, override

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from .. import params as p
from .. import project
from ..scales import NOTE_NAMES, SCALES, degree, ladder
from ..words import Words, tr
from . import keys
from . import theme as th
from .canvas import Canvas, draw_marks, entry, note_name, row_color
from .grids import too_far
from .ground import COUNT, LINES, LOWEST
from .launch import DRUMS
from .live_view import MUTES, SHORT
from .model import Model

NOTES, TRACKS, PADS = range(3)  # les faces
WRITE, LOOP, PLAY, SHIFT, MUTE, GROUND, LAUNCH = range(7)  # ce que font les seize touches
MODES = Words("Poser", "Boucler", "Jouer", "Transposer", "Couper", "Le sol", "Lancer")
MODE_HINTS = Words(
    "Les seize touches posent ou enlèvent les pas de la rangée choisie   (flèches haut et bas : changer de rangée)",
    "Les pas tenus tournent en boucle ; tout revient à sa place quand tu lâches",
    "Les seize touches jouent en direct : des notes toujours dans la gamme, ou les percussions",
    "La séquence entière se transpose, comme sur un vieux Moog : {key} la rend telle qu'elle est écrite",
    "Les touches coupent et rétablissent les pistes",
    "L'accord change sous ta note : en bas, les huit sols ; en haut, les lignes qui les suivent",
    "Choisis des pistes, puis un motif (1 à 8) : elles seules le jouent. {last} les ramène toutes ensemble",
)
# Toutes les rangées d'un motif qui tiennent sur la face Pistes
ROWS = (*range(p.N_DRUMS), p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2, *range(p.T_PADS, p.T_PADS + 4))
# En mode Lancer : les treize pistes à la place qu'elles ont en mode Couper, puis deux familles, puis le rappel
TEAMS: tuple[tuple[int, ...], ...] = (*((t,) for t in MUTES), DRUMS, LINES)
GATHER = len(TEAMS)
TINY = Words("Kick", "Cais.", "Clap", "Char.", "Ouv.", "Tom", "Rim", "Cloc.", "Ba 1", "Sy 1", "Ba 2", "Sy 2", "Pads")


def mode_hint(mode: int) -> str:
    """L'aide du mode, avec la touche telle qu'elle est écrite sur ce clavier."""
    text = MODE_HINTS[mode].replace("{key}", keys.letter(keys.SIXTEEN[8]))
    return text.replace("{last}", keys.letter(keys.SIXTEEN[15]))


class Line(NamedTuple):
    """Une rangée de la grille au moment de la dessiner."""

    row: int
    notes: tuple[int, ...]
    cells: np.ndarray  # ses seize pas affichés
    color: QColor
    quiet: bool  # coupée, ou un pad vide
    root: bool  # la tonique de la gamme


class LiveGrid(Canvas):
    """La grille de la vue Live : seize pas par rangée, jouables au clavier."""

    HEAD = 78  # la largeur des noms de rangée

    changed = Signal()  # une autre face, un autre rôle des touches ou une autre rangée

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(self.HEAD + 16 * 26, 16 * 16)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Grille de seize pas sur seize rangées"))
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.face, self.mode, self.track = NOTES, WRITE, p.T_SYNTH
        model.watched = self.track
        self.later = False  # une transposition attend la prochaine mesure
        self.cursor_row = {NOTES: 0, TRACKS: 0, PADS: 0}
        self.low: dict[int, int] = {}  # la note du bas, par instrument
        self.scale: tuple[int, ...] = ()
        self.steps = [-1] * 16  # la colonne que joue chaque rangée
        self.flash = [0.0] * 16
        self.seen = [0.0] * p.N_ROWS
        self.paint: tuple[int, tuple[int, int]] | None = None  # le trait en cours : (force à poser, dernière case)
        self.held: dict[object, tuple] = {}  # ce que tient chaque touche, ou la souris
        self.frame()
        model.reloaded.connect(self.frame)
        model.page_changed.connect(self.frame)
        model.steps_edited.connect(self.update)
        model.pads_changed.connect(self.changed)
        self.changed.connect(self.update)

    # --- ce que montre la grille ---
    def frame(self) -> None:
        """Place les rangées de la face Notes autour de ce qui est écrit."""
        for t in LINES:
            notes = [n for c in self.model.PAT[self.model.of(t), t] for n in project.notes_of(c)]
            lo, hi = project.NOTE_RANGE[t]
            if notes and not (t in self.low and self._ladder(t)[0] <= min(notes) and max(notes) <= self._ladder(t)[-1]):
                self.low[t] = min(notes)
            self.low[t] = min(hi - 12, max(lo, self.low.get(t, project.NOTE_BASE[t])))
        self.scale = self._ladder(self.track)
        self.changed.emit()

    def _ladder(self, track: int) -> tuple[int, ...]:
        tonic, scale = self.model.key
        return ladder(tonic, scale, self.low[track])

    def set_key(self, tonic: int, name: str) -> None:
        """Change de tonique et de gamme ; les rangées suivent."""
        self.model.key = tonic, name
        self.model.edited.emit()
        self.frame()

    def guess_key(self) -> None:
        """Revient à la tonalité que suggèrent les motifs."""
        self.model.forget_key()
        self.model.edited.emit()
        self.frame()

    def set_face(self, face: int) -> None:
        """Change ce que montrent les rangées : la gamme de l'instrument, tout le motif, ou les seize pads."""
        self.let_go()
        self.face = face
        self._watch()
        self.changed.emit()

    def set_mode(self, mode: int) -> None:
        """Change ce que font les seize touches : poser, boucler, jouer, transposer ou couper."""
        self.let_go()
        self.model.launch.disarm()
        self.mode = mode
        self.model.hint.emit(mode_hint(mode))
        self.changed.emit()

    def set_track(self, track: int) -> None:
        """Montre une autre ligne mélodique."""
        self.let_go()
        self.track = track
        self.scale = self._ladder(track)
        self._watch()
        self.changed.emit()

    def _watch(self) -> None:
        """Dit au modèle quelle piste on regarde : les mesures affichées sont les siennes."""
        self.model.watched = self.track if self.face == NOTES else None
        self.model.set_page(self.model.page)

    def move_cursor(self, by: int) -> None:
        """Vers le haut de l'écran pour un nombre positif."""
        at = self.cursor_row[self.face] + (by if self.face == NOTES else -by)
        self.cursor_row[self.face] = min(15, max(0, at))
        self.changed.emit()

    def octave(self, by: int) -> None:
        """Monte ou descend la grille d'octaves, sans sortir de ce que la ligne sait jouer."""
        lo, hi = project.NOTE_RANGE[self.track]
        low = self.low[self.track] + 12 * by
        if lo - 11 <= low <= hi - 12:
            self.let_go()
            self.low[self.track] = low
            self.scale = self._ladder(self.track)
            self.changed.emit()

    @property
    def row(self) -> int:
        """La rangée choisie, celle que les touches remplissent."""
        return self.cursor_row[self.face]

    def target(self, k: int) -> tuple[int, tuple]:
        """Ce que joue une rangée de l'écran : une rangée du motif, et ses notes."""
        if self.face == NOTES:
            return self.track, (self.scale[k],)
        if self.face == PADS:
            return self.model.pad_target(self.model.bank, k)
        row = ROWS[k]
        return row, (self._note_near(row, 0) if row in LINES else 0,)

    def _note_near(self, row: int, step: int) -> int:
        """La note d'une ligne à cet endroit : celle du pas, sinon celle du dernier pas écrit avant lui."""
        cells = self.model.steps(row)
        for s in [*range(step, -1, -1), *range(p.N_STEPS - 1, step, -1)]:
            if cells[s, p.P_VEL]:
                return int(cells[s, p.P_NOTE])
        tonic, scale = self.model.key
        return ladder(tonic, scale, project.NOTE_BASE[row])[0]

    def name(self, k: int) -> str:
        """Ce qui s'écrit devant la rangée `k`."""
        if self.face == NOTES:
            return note_name(self.scale[k])
        if self.face == PADS:
            m = self.model
            if m.bank:
                sound = m.pads.sounds[k]
                return sound.name if sound else tr("Pad {n}", n=k + 1)
            row, notes = m.pads.live[k]
            if row < p.N_DRUMS:
                return SHORT.get(row, p.TRACK_LABELS[row])
            return note_name(notes[0]) + ("+" if len(notes) > 1 else "")
        row = ROWS[k]
        return tr("Son {n}", n=row - p.T_PADS + 1) if row >= p.T_PADS else SHORT.get(row, p.TRACK_LABELS[row])

    def cell(self, k: int, s: int) -> int:
        """La force du pas s sur cette rangée ; 0 s'il est vide ou joue autre chose."""
        m = self.model
        if self.face == PADS:
            return m.pad_step(k, s)[0]
        row, notes = self.target(k)
        c = m.steps(row)[s]
        return int(c[p.P_VEL]) if self.face == TRACKS or notes[0] in project.notes_of(c) else 0

    # --- géométrie ---
    def _w(self) -> float:
        return (self.width() - self.HEAD) / 16

    def _h(self) -> float:
        return self.height() / 16

    def _y(self, k: int) -> float:
        return (15 - k if self.face == NOTES else k) * self._h()

    def spot(self, k: int, s: int) -> QRectF:
        """La place du pas `s` de la rangée `k`."""
        return QRectF(self.HEAD + s * self._w() + 1.5, self._y(k) + 1, self._w() - 3, self._h() - 2)

    def _hit(self, pos: QPointF) -> tuple[int, int] | None:
        """La rangée et le pas sous la souris ; le pas vaut -1 sur le nom de la rangée."""
        line = int(pos.y() // self._h())
        if not 0 <= line < 16:
            return None
        s = -1 if pos.x() < self.HEAD else int((pos.x() - self.HEAD) // self._w())
        return (15 - line if self.face == NOTES else line, s) if s < 16 else None

    # --- écrire ---
    def write(self, k: int, s: int, vel: int) -> None:
        """Pose un pas (force 1 ou 2), ou l'enlève (0)."""
        m = self.model
        row, notes = self.target(k)
        if m.beyond(row, s):
            m.hint.emit(too_far())
        elif self.face == PADS:
            m.set_pad_step(k, s, vel)
        elif self.face == TRACKS and row in LINES:
            m.set_chord(row, s, None if not vel or m.steps(row)[s, p.P_VEL] else [self._note_near(row, s)], vel)
        elif self.face == TRACKS or (not vel and not m.poly(row)):
            m.set_chord(row, s, None, vel)
        elif vel:
            there = project.notes_of(m.steps(row)[s]) if m.poly(row) else []
            both = sorted({*there, *notes})
            m.set_chord(row, s, both if len(both) <= p.MAX_NOTES else notes, vel)
        else:
            rest = [n for n in project.notes_of(m.steps(row)[s]) if n not in notes]
            m.set_chord(row, s, rest or None, int(m.steps(row)[s, p.P_VEL]) if rest else 0)

    def toggle(self, k: int, s: int, accent: bool = False) -> int:
        """Change un pas et rend sa nouvelle force."""
        now = self.cell(k, s)
        vel = (1 if now == 2 else 2) if accent else 0 if now else 1
        self.model.checkpoint()
        self.write(k, s, vel)
        return vel

    # --- jouer et tenir ---
    def loop_rows(self) -> tuple:
        """Les rangées que touche une boucle de pas : la ligne affichée, ou toutes."""
        return (self.track,) if self.face == NOTES else tuple(range(p.N_ROWS))

    def _loop(self) -> None:
        """Dit au moteur quels pas sont tenus."""
        self.model.engine.hold_steps([v[1] for v in self.held.values() if v[0] == LOOP], self.loop_rows())
        self.changed.emit()

    @property
    def looped(self) -> set[int]:
        """Les pas que la main tient en boucle."""
        return {v[1] for v in self.held.values() if v[0] == LOOP}

    def press_row(self, k: int, vel: int, by: object) -> None:
        """Joue une rangée tant qu'on la tient. `by` : la touche ou la souris qui la tient."""
        self.release(by)
        if self.face == PADS and self.model.bank and self.model.pads.sounds[k] is None:
            return
        target = self.target(k)
        self.held[by] = (PLAY, *target)
        self.model.press(*target, vel)
        self.flash[k] = 1.0
        self.update()

    def press(self, k: int, accent: bool = False, by: object = "mouse") -> None:
        """Enfonce la k-ième des seize touches."""
        m = self.model
        if self.mode == WRITE:
            self.toggle(self.row, k, accent)
        elif self.mode == LOOP:
            self.held[by] = (LOOP, m.at(k))
            self._loop()
        elif self.mode == PLAY:
            self.cursor_row[self.face] = k
            self.press_row(k, 2 if accent else 1, by)
            self.changed.emit()
        elif self.mode == SHIFT:
            m.transpose(self.shift_tracks(), self.shift_at(k), self.later)
            self.changed.emit()
        elif self.mode == GROUND:
            if k < COUNT:
                m.ground.go(LOWEST + k, self.later)
            elif k < COUNT + len(LINES):
                m.ground.toggle(LINES[k - COUNT])
            self.changed.emit()
        elif self.mode == LAUNCH:
            if k == GATHER:
                m.launch.gather()
            elif m.launch.arm(TEAMS[k]):
                self.held[by] = (LAUNCH, TEAMS[k], m.launch.count)
            self.changed.emit()
        elif k < len(MUTES):
            m.cut({MUTES[k]: not m.will_be_cut(MUTES[k])}, self.later)
            self.changed.emit()

    def release(self, by: object = "mouse") -> None:
        """Relâche ce que tenait cette touche : une note, une boucle ou une transposition."""
        what = self.held.pop(by, None)
        if what is None:
            return
        if what[0] == PLAY:
            self.model.release(what[1], what[2])
        elif what[0] == LAUNCH:  # tenue pendant qu'on lançait un motif : elle a servi
            if self.model.launch.count != what[2] and self.model.launch.armed.issuperset(what[1]):
                self.model.launch.arm(what[1])
            self.changed.emit()
        else:
            self._loop()

    def let_go(self) -> None:
        """Lâche tout ce qui est tenu."""
        for by in list(self.held):
            self.release(by)

    def shift_tracks(self) -> tuple:
        """Les pistes que transpose une touche : la ligne affichée, ou les quatre."""
        return (self.track,) if self.face == NOTES else LINES

    def shift_at(self, k: int) -> int:
        """Les demi-tons de la k-ième touche : une octave sous la tonique, puis une octave au-dessus."""
        return degree(self.model.key[1], k - 8)

    # --- souris ---
    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if hit is None:
            return
        (k, s), accent = (
            hit,
            e.button() == Qt.MouseButton.RightButton or bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier),
        )
        self.cursor_row[self.face] = k
        if s < 0:
            self.press_row(k, 2 if accent else 1, "mouse")
        elif e.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.model.checkpoint()
            self.model.set_length(self.target(k)[0], self.model.at(s) + 1)
        else:
            vel = self.toggle(k, s, accent)
            self.paint = vel, (k, s)
            if vel and not self.model.engine.playing:
                self.press_row(k, vel, "mouse")  # à l'arrêt, on entend ce qu'on pose
        self.changed.emit()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if self.paint is None:
            if hit:
                self.model.hint.emit(
                    tr("{name}   (maintiens pour la jouer)", name=self.name(hit[0]))
                    if hit[1] < 0
                    else tr(
                        "{name}, pas {step}   "
                        "(clic : poser ou enlever, Maj+clic : accent, glisser : dessiner, Alt+clic : boucler ici)",
                        name=self.name(hit[0]),
                        step=self.model.at(hit[1]) + 1,
                    )
                )
            return
        vel, last = self.paint
        if hit and hit[1] >= 0 and hit != last:
            k, s = hit
            if s != last[1]:  # un trait suit la main d'une colonne à l'autre, sans trou
                step = 1 if s > last[1] else -1
                k = k if self.face == NOTES else last[0]
                for n in range(last[1] + step, s + step, step):
                    self.write(round(last[0] + (k - last[0]) * (n - last[1]) / (s - last[1])), n, vel)
            elif self.face == NOTES and vel and not self.model.poly(self.track):
                self.write(k, s, vel)
            else:
                k = last[0]
            self.paint = vel, (k, s)
            self.cursor_row[self.face] = k

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.paint = None
        self.release()

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.angleDelta().y()
        if self.face == NOTES and abs(d) >= 120:
            self.octave(1 if d > 0 else -1)
        e.accept()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    # --- temps ---
    def tick(self) -> None:
        """À chaque tour de l'écran : fait luire les rangées qui jouent et avancer la lecture."""
        m = self.model
        counts = [float(v) for v in m.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS]]
        fired = [counts[r] != self.seen[r] for r in range(p.N_ROWS)]
        self.seen = counts
        for k in range(16):
            row = self.target(k)[0]
            step = m.cursor(row)
            if step != self.steps[k]:
                for s in (self.steps[k], step):
                    if s >= 0:
                        self.update(self.spot(k, s).adjusted(-2, -2, 2, 2).toAlignedRect())
                self.steps[k] = step
            old = self.flash[k]
            hit = fired[row] and (self.face == TRACKS or (step >= 0 and self.cell(k, step) > 0))
            self.flash[k] = 1.0 if hit else max(0.0, old - 0.14)
            if self.flash[k] != old:
                self.update(QRectF(0, self._y(k), self.HEAD, self._h()).toAlignedRect())
                if step >= 0:
                    self.update(self.spot(k, step).adjusted(-2, -2, 2, 2).toAlignedRect())

    # --- dessin ---
    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, area = self.painter(), self.model, e.region()
        g.fillRect(self.rect(), th.PANEL)
        looped, page = self.looped, m.page * p.N_STEPS
        rows = set(self.loop_rows())
        for k in range(16):
            if not area.intersects(QRectF(0, self._y(k), self.width(), self._h()).toAlignedRect()):
                continue
            row, notes = self.target(k)
            empty = self.face == PADS and bool(m.bank) and m.pads.sounds[k] is None
            line = Line(
                row,
                notes,
                m.steps(row),
                row_color(row),
                quiet=bool(m.P[p.MUTE0 + p.track_of(row)]) or empty,
                root=self.face == NOTES and notes[0] % 12 == m.key[0],
            )
            self._draw_head(g, k, line)
            for s in range(16):
                if area.intersects(self.spot(k, s).adjusted(-1, -1, 1, 1).toAlignedRect()):
                    self._draw_cell(g, k, s, line, held=row in rows and page + s in looped)
        if self.face == NOTES:
            self._strangers(g)

    def _draw_head(self, g: QPainter, k: int, line: Line) -> None:
        """Le bout de la rangée : ce qu'elle joue. La tonique est teintée, la rangée choisie a son repère."""
        y, h, chosen, flash, color = self._y(k), self._h(), k == self.row, self.flash[k], line.color
        head = QRectF(1, y + 1, self.HEAD - 6, h - 2)
        g.setPen(Qt.PenStyle.NoPen)
        base = th.mix(th.RAISED2 if chosen else th.WELL, color, 0.22 if line.root else 0.0)
        g.setBrush(th.mix(base, color, 0.75 * flash))
        g.drawRoundedRect(head, 3, 3)
        if chosen:
            g.setBrush(color)
            g.drawRoundedRect(QRectF(1, y + 2, 3, h - 4), 1.5, 1.5)
        g.setFont(th.font(11, line.root))
        g.setPen(th.DIM if line.quiet else th.BG if flash > 0.6 else th.TEXT)
        g.drawText(
            head.adjusted(9, 0, -3, 0),
            Qt.AlignmentFlag.AlignVCenter,
            g.fontMetrics().elidedText(self.name(k), Qt.TextElideMode.ElideRight, int(head.width() - 12)),
        )

    def _draw_cell(self, g: QPainter, k: int, s: int, line: Line, held: bool) -> None:
        """Un pas de la rangée : ce qui y est écrit, et s'il joue. `held` : la main le tient en boucle."""
        m, r, color, cell = self.model, self.spot(k, s), line.color, line.cells[s]
        vel, playing, beyond = self.cell(k, s), s == self.steps[k], m.beyond(line.row, s)
        base = th.RAISED2 if (s // 4) % 2 == 0 else th.RAISED
        if line.root:
            base = th.mix(base, color, 0.10)
        if beyond:
            base = th.mix(base, th.PANEL, 0.78)
        g.setPen(Qt.PenStyle.NoPen)
        if vel:
            ink = th.mix(
                color if vel == 2 else th.mix(base, color, 0.66),
                base,
                0.8 if beyond or line.quiet else 0.6 * (1 - project.fraction(cell)),
            )
            if self.face == NOTES and not m.poly(line.row) and line.notes[0] != int(cell[p.P_NOTE]):
                ink = th.mix(base, color, 0.2)  # en Mono, les autres notes d'un accord se taisent
            g.setBrush(th.mix(ink, th.TEXT, 0.65 * self.flash[k]) if playing and not line.quiet else ink)
        else:
            g.setBrush(th.mix(base, th.TEXT, 0.20 if playing else 0.12 if held else 0.0))
        if vel and cell[p.P_TIE] and s < 15:
            g.drawRect(QRectF(r.right() - 3, r.top() + r.height() * 0.3, 6, r.height() * 0.4))
        g.drawRoundedRect(r, 3, 3)
        if vel:
            draw_marks(g, r, cell, th.PANEL)
        if (playing and vel) or held:
            g.setPen(QPen(th.TEXT if playing else th.mix(color, th.TEXT, 0.3), 1.4))
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawRoundedRect(r.adjusted(0.7, 0.7, -0.7, -0.7), 2.6, 2.6)

    def _strangers(self, g: QPainter) -> None:
        """Les notes écrites hors de la gamme ou de l'écran : un trait entre deux rangées, ou au bord."""
        color = row_color(self.track)
        for s, c in enumerate(self.model.steps(self.track)):
            if not c[p.P_VEL]:
                continue
            for n in project.notes_of(c):
                if n in self.scale:
                    continue
                above = sum(1 for q in self.scale if q < n)  # les rangées sous cette note
                y = min(self.height() - 2.0, max(2.0, (16 - above) * self._h()))
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(color)
                g.drawRoundedRect(QRectF(self.HEAD + s * self._w() + 5, y - 2, self._w() - 10, 4), 2, 2)


class KeyStrip(Canvas):
    """Les seize touches, alignées sur les colonnes de la grille, et ce que chacune fait en ce moment."""

    def __init__(self, model: Model, grid: LiveGrid, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.grid = grid
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Les seize touches"))
        self.down: int | None = None
        self.state: tuple = ()  # ce que montrent les touches
        grid.changed.connect(self.update)
        model.steps_edited.connect(self.update)

    def rect_of(self, k: int) -> QRectF:
        """La place de la touche `k`."""
        w = (self.width() - self.grid.HEAD) / 16
        return QRectF(self.grid.HEAD + k * w + 1.5, 1, w - 3, self.height() - 2)

    def letter(self, k: int) -> str:
        """La lettre du clavier qui la joue."""
        return keys.letter(keys.SIXTEEN[(k + 8) % 16 if self.rising else k])  # la rangée du bas est la plus grave

    @property
    def rising(self) -> bool:
        """Les touches montent-elles du grave à l'aigu ?"""
        return self.grid.mode in (SHIFT, GROUND) or (self.grid.mode == PLAY and self.grid.face == NOTES)

    def face(self, k: int) -> tuple[str, QColor, bool]:
        """Le texte d'une touche, sa couleur, et si elle est allumée."""
        q, m = self.grid, self.model
        color = row_color(q.target(q.row)[0])
        if q.mode == WRITE:
            return str(m.at(k) + 1), color, q.cell(q.row, k) > 0
        if q.mode == LOOP:
            return str(m.at(k) + 1), th.TEXT, m.at(k) in q.looped
        if q.mode == PLAY:
            row, _ = q.target(k)
            text = q.name(k)
            return (
                text[:-1] if q.face == NOTES else text,
                row_color(row),
                any(v[0] == PLAY and v[1:] == q.target(k) for v in q.held.values()),
            )
        if q.mode == SHIFT:
            shift = q.shift_at(k)
            return (
                NOTE_NAMES[(m.key[0] + shift) % 12],
                row_color(q.track) if q.face == NOTES else th.SAND,
                all(m.transposed(t) == shift for t in q.shift_tracks()),
            )
        if q.mode == GROUND:
            if k < COUNT:
                return m.ground.name(LOWEST + k), th.IRIS if LOWEST + k else th.SAND, m.ground.heard == LOWEST + k
            if k < COUNT + len(LINES):
                t = LINES[k - COUNT]
                return TINY[t], row_color(t), m.ground.follows(t)
            return "", th.DIM, False
        if q.mode == LAUNCH:
            if k == GATHER:
                return tr("Tous"), th.TEXT, not m.engine.apart
            text = TINY[TEAMS[k][0]] if k < len(MUTES) else tr("Batt.") if k == len(MUTES) else tr("Lign.")
            return text, row_color(TEAMS[k][0]), m.launch.armed.issuperset(TEAMS[k])
        if k < len(MUTES):
            return TINY[MUTES[k]], row_color(MUTES[k]), not m.will_be_cut(MUTES[k])
        return "", th.DIM, False

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si ce que montrent les touches a changé."""
        q, m = self.grid, self.model
        state = (
            q.steps[q.row],
            q.mode,
            m.ground.heard,
            tuple(m.engine.CTL[p.C_MUTES : p.N_CTL]),
            tuple(m.P[p.MUTE0 :]),
            tuple(m.P[p.G_FOLLOW : p.G_FOLLOW + 4]),
            tuple(q.held),
            tuple(m.launch.armed),
        )
        if state != self.state:
            self.state = state
            self.update()

    def _shifted(self) -> str:
        now = {self.model.transposed(t) for t in self.grid.shift_tracks()}
        return tr("Écrit") if now == {0} else f"{now.pop():+d} {tr('dt')}" if len(now) == 1 else tr("Mêlé")

    def _at(self, pos: QPointF) -> int | None:
        return next((k for k in range(16) if self.rect_of(k).contains(QPointF(pos.x(), 10))), None)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        k = self._at(e.position())
        if k is not None:
            self.down = k
            self.grid.press(k, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier), "strip")

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        k = self._at(e.position())
        if self.down is None:
            return self.model.hint.emit(mode_hint(self.grid.mode))
        if k is not None and k != self.down and self.grid.mode in (LOOP, PLAY, SHIFT):  # glisser d'une touche à l'autre
            self.down = k
            self.grid.press(k, False, "strip")
        return None

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.down = None
        self.grid.release("strip")

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align, q = self.painter(), Qt.AlignmentFlag, self.grid
        g.setFont(th.font(10))
        g.setPen(th.DIM)
        g.drawText(
            QRectF(2, 0, q.HEAD - 8, self.height()),
            align.AlignVCenter,
            q.name(q.row) if q.mode in (WRITE, PLAY) else self._shifted() if q.mode == SHIFT else MODES[q.mode],
        )
        step = q.steps[q.row]
        for k in range(16):
            text, color, lit = self.face(k)
            r = self.rect_of(k)
            g.setPen(QPen(th.TEXT, 1.4) if k == step and q.mode in (WRITE, LOOP) else QPen(th.LINE, 1))
            g.setBrush(color if lit else th.mix(th.WELL, color, 0.12) if text else th.PANEL)
            g.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
            if not text:
                continue
            g.setPen(th.BG if lit else th.TEXT)
            g.setFont(th.font(13, True))
            g.drawText(r.adjusted(0, 1, 0, -12), align.AlignCenter, self.letter(k))
            g.setFont(th.font(9))
            g.setPen(th.BG if lit else th.DIM)
            g.drawText(
                r.adjusted(1, 17, -1, 0),
                align.AlignCenter,
                g.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 2)),
            )


class KeyTag(Canvas):
    """La tonalité de la grille ; un clic en choisit une autre."""

    def __init__(self, model: Model, grid: LiveGrid, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.grid = grid
        self.setFixedSize(118, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Tonalité"))
        grid.changed.connect(self.update)

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.menu().popup(self.mapToGlobal(self.rect().bottomLeft()))

    def menu(self) -> QMenu:
        """La liste des toniques et des gammes."""
        menu, (tonic, name) = QMenu(self), self.model.key
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("D'après les motifs"), self.grid.guess_key)
        menu.addSection(tr("Tonique"))
        for k, note in enumerate(NOTE_NAMES):
            entry(menu, note, partial(self.grid.set_key, k, name), k == tonic)
        menu.addSection(tr("Gamme"))
        for scale in SCALES:
            entry(menu, tr(scale).capitalize(), partial(self.grid.set_key, tonic, scale), scale == name)
        return menu

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(
            tr("La gamme des seize rangées de notes   (clic : en changer ; molette sur la grille : octave)")
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align, (tonic, name) = self.painter(), Qt.AlignmentFlag, self.model.key
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(self.rect()), 4, 4)
        g.setPen(th.TEXT if self.grid.face == NOTES or self.grid.mode == SHIFT else th.DIM)
        g.setFont(th.font(11))
        text = g.fontMetrics().elidedText(
            f"{NOTE_NAMES[tonic]} {tr(name)}", Qt.TextElideMode.ElideRight, self.width() - 24
        )
        g.drawText(self.rect().adjusted(8, 0, -16, 0), align.AlignVCenter, text)
        g.setPen(th.DIM)
        g.drawText(self.rect().adjusted(0, 0, -6, 0), align.AlignVCenter | align.AlignRight, "▾")
