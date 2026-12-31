"""Les pads : le carré de seize, les réglages du pad choisi, et leurs pas dans le motif."""

from __future__ import annotations

import itertools
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import override

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFontMetrics,
    QMouseEvent,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from .. import params as p
from ..pads import FORMATS, Sound
from ..places import CMD
from ..project import NOTE_BASE, NOTE_RANGE, fraction
from ..scales import NOTE_NAMES
from ..words import WordMap, comma, tr
from . import keys
from . import theme as th
from .canvas import BLACK_KEYS, Canvas, Hit, draw_marks, note_name, row_color
from .grids import CHORDS, draw_pick, pick_to, too_far, wants_pick
from .model import Model

_SHORT = WordMap(
    {
        "Mineur": "min",
        "Majeur": "maj",
        "Mineur 7": "min7",
        "Majeur 7": "maj7",
        "Mineur 9": "min9",
        "Sus 2": "sus2",
        "Sus 4": "sus4",
        "Quinte": "5te",
    }
)

ONE = "Note"  # une note seule, parmi les accords


def chord_name(notes: Collection[int]) -> tuple[int, str] | None:
    """La fondamentale et le nom d'un accord, même renversé ; None s'il n'est pas connu."""
    for root in sorted(notes):
        shape = {(n - root) % 12 for n in notes}
        for name, intervals in CHORDS.items():
            if {d % 12 for d in intervals} == shape:
                return root % 12, name
    return None


def two_lines(metrics: QFontMetrics, text: str, width: int) -> str:
    """Coupe un nom sur deux lignes au plus, entre deux mots, et l'abrège s'il déborde encore."""
    words, first = text.split(), ""
    while words and metrics.horizontalAdvance(f"{first} {words[0]}".strip()) <= width:
        first = f"{first} {words.pop(0)}".strip()
    if not first:
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
    return f"{first}\n{metrics.elidedText(' '.join(words), Qt.TextElideMode.ElideRight, width)}" if words else first


def pad_name(model: Model, bank: int, i: int) -> str:
    """Le nom à écrire sur un pad ; vide si le pad l'est aussi."""
    if bank:
        sound = model.pads.sounds[i]
        return sound.name if sound else ""
    row, notes = model.pads.live[i]
    if row < p.N_DRUMS:
        return p.DRUM_LABELS[row]
    if len(notes) == 1:
        return note_name(notes[0])
    known = chord_name(notes)
    return f"{NOTE_NAMES[known[0]]} {_SHORT[known[1]]}" if known else f"{NOTE_NAMES[min(notes) % 12]} {tr('accord')}"


def audio_files(urls: Iterable[QUrl]) -> list[Path]:
    """Les fichiers audio d'un glisser-déposer ; un dossier donne tous les siens."""
    out = []
    for url in urls:
        path = Path(url.toLocalFile()) if url.isLocalFile() else None
        if path and path.is_dir():
            out += sorted(f for f in path.iterdir() if f.suffix[1:].lower() in FORMATS)
        elif path and path.suffix[1:].lower() in FORMATS:
            out.append(path)
    return out


class PadBoard(Canvas):
    """Seize pads. Le premier est en bas à gauche, comme sur une MPC."""

    wants_sound = Signal(int)  # clic sur un pad vide du jeu B
    dropped = Signal(int, list)  # fichiers déposés sur un pad

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedWidth(312)
        self.setMinimumHeight(4 * 46)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)
        self.setAccessibleName(tr("Pads"))
        self.down: int | None = None  # tenu à la souris
        self.over: int | None = None  # visé par un glisser-déposer
        self.flash = [0.0] * 16
        self.seen = [0.0] * p.N_ROWS
        model.pads_changed.connect(self.update)
        model.keyboard_moved.connect(self.update)

    def rect_of(self, i: int) -> QRectF:
        """La place du pad `i` ; le premier est en bas à gauche, comme sur une MPC."""
        w, h = self.width() / 4, self.height() / 4
        return QRectF((i % 4) * w + 2, (3 - i // 4) * h + 2, w - 4, h - 4)

    def _at(self, pos: QPointF) -> int | None:
        return next((i for i in range(16) if self.rect_of(i).adjusted(-2, -2, 2, 2).contains(pos)), None)

    def light(self, i: int) -> None:
        """Fait luire un pad qui vient de jouer."""
        self.flash[i] = 1.0
        self.update(self.rect_of(i).toAlignedRect())

    def tick(self) -> None:
        """Allume les pads qui viennent de sonner, joués par la main ou par le motif."""
        m, bank = self.model, self.model.bank
        for i in range(16):
            row = p.T_PADS + i if bank else m.pads.live[i][0]
            count = float(m.X[p.X_TRIG0 + row])
            if count != self.seen[row] and (bank or row < p.N_DRUMS):
                self.flash[i] = 1.0
            elif self.flash[i] > 0 and not m.is_down(bank, i):
                self.flash[i] = max(0.0, self.flash[i] - 0.2)
            else:
                continue
            self.update(self.rect_of(i).toAlignedRect())
        self.seen = [float(v) for v in m.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS]]

    # --- souris ---
    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        i = self._at(e.position())
        if i is None:
            return
        self.model.pick_pad(i)
        self.model.set_keyboard_track(p.T_PADS)
        if e.button() == Qt.MouseButton.RightButton:
            self._menu(i, e.globalPosition().toPoint())
        elif self.model.bank and self.model.pads.sounds[i] is None:
            self.wants_sound.emit(i)
        else:
            self.down = i
            self.model.pad_down(i, 2 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            self.light(i)

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.down is not None:
            self.model.pad_up(self.down)
            self.down = None

    def _menu(self, i: int, at: QPoint) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if self.model.bank:
            menu.addAction(tr("Importer un son..."), lambda: self.wants_sound.emit(i))
            if self.model.pads.sounds[i]:
                menu.addAction(tr("Enlever le son"), lambda: self.model.remove_sound(i))
        menu.addAction(tr("Vider ce pad dans le motif"), lambda: self.model.clear_pad(i))
        menu.popup(at)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        i = self._at(e.position())
        self.setCursor(Qt.CursorShape.ArrowCursor if i is None else Qt.CursorShape.PointingHandCursor)
        if i is None:
            return self.model.hint.emit("")
        name = pad_name(self.model, self.model.bank, i)
        self.model.hint.emit(
            tr("Pad {n} : {name}   (Maj : accent, clic droit : options)", n=i + 1, name=name)
            if name
            else tr("Pad {n}, vide   (clic : importer un son, ou dépose un fichier dessus)", n=i + 1)
        )
        return None

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    # --- glisser-déposer ---
    @override
    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if audio_files(e.mimeData().urls()):
            e.acceptProposedAction()

    @override
    def dragMoveEvent(self, e: QDragMoveEvent) -> None:
        self.over = self._at(e.position())
        self.update()
        e.acceptProposedAction()

    @override
    def dragLeaveEvent(self, _e: QDragLeaveEvent) -> None:
        self.over = None
        self.update()

    @override
    def dropEvent(self, e: QDropEvent) -> None:
        i, self.over = self._at(e.position()), None
        self.dropped.emit(self.model.pad if i is None else i, audio_files(e.mimeData().urls()))
        e.acceptProposedAction()
        self.update()

    # --- dessin ---
    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, bank = self.painter(), self.model, self.model.bank
        keyed = m.keyboard_track == p.T_PADS
        for i in range(16):
            r = self.rect_of(i)
            if not e.region().intersects(r.toAlignedRect()):
                continue
            color = row_color(p.T_PADS if bank else m.pads.live[i][0])
            empty = bank and m.pads.sounds[i] is None
            body = th.WELL if empty else th.mix(th.mix(th.RAISED, color, 0.22), color, 0.78 * self.flash[i])
            g.setPen(
                QPen(
                    th.TEXT if i == self.over else color if i == m.pad else th.LINE,
                    2.0 if i in (self.over, m.pad) else 1.0,
                )
            )
            g.setBrush(body)
            g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 6, 6)
            lit = self.flash[i] > 0.5 and not empty
            g.setPen(th.BG if lit else th.DIM)
            g.setFont(th.font(10))
            align = Qt.AlignmentFlag
            g.drawText(r.adjusted(7, 5, -7, 0), align.AlignLeft | align.AlignTop, str(i + 1))
            if keyed:
                g.drawText(r.adjusted(7, 5, -7, 0), align.AlignRight | align.AlignTop, keys.letter(keys.PADS[i]))
            if empty:
                g.setPen(th.DIM)
                g.setFont(th.font(18))
                g.drawText(r, align.AlignCenter, "+")
                continue
            g.setPen(th.BG if lit else th.TEXT)
            g.setFont(th.font(12, True))
            text = two_lines(g.fontMetrics(), pad_name(m, bank, i), int(r.width() - 12))
            under = "" if bank or m.pads.live[i][0] < p.N_DRUMS else p.TRACK_LABELS[m.pads.live[i][0]]
            g.drawText(r.adjusted(6, 0, -6, -18 if under else -7), align.AlignLeft | align.AlignBottom, text)
            if under:
                g.setFont(th.font(10))
                g.drawText(r.adjusted(6, 0, -6, -6), align.AlignLeft | align.AlignBottom, under)


class PadSetup(Canvas):
    """Jeu A : ce que joue le pad choisi. Des étiquettes à cliquer, et un petit clavier pour la note."""

    WIDTH, CHIP = 306, 22
    KEYS_H = 58

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedWidth(self.WIDTH)
        self.setMinimumHeight(20 + 6 * self.CHIP)
        self.sounding: int | None = None  # le pad que la souris fait entendre
        model.pads_changed.connect(self.update)

    # --- géométrie ---
    def _octave(self, row: int) -> int:
        """La première note du petit clavier : trois octaves, autour de la note du pad."""
        lo, hi = NOTE_RANGE[row]
        root = min(self.model.pads.live[self.model.pad][1])
        return min(hi - 36, max(lo, (root // 12 - 1) * 12))

    def chips(self) -> list[tuple[QRectF, str, bool, Hit]]:
        """Toutes les zones cliquables : (rectangle, texte, allumée, ce qu'elle choisit)."""
        row, notes = self.model.pads.live[self.model.pad]
        out: list[tuple[QRectF, str, bool, Hit]] = []
        y, w = 22.0, self.WIDTH / 5
        for k, (name, first) in enumerate(
            (
                (tr("Batterie"), 0),
                (tr("Basse"), p.T_BASS),
                (tr("Basse 2"), p.T_BASS2),
                (tr("Synthé"), p.T_SYNTH),
                (tr("Synthé 2"), p.T_SYNTH2),
            )
        ):
            on = row < p.N_DRUMS if k == 0 else row == first
            goes = row if k == 0 and on else first  # déjà une batterie : elle le reste
            out.append((QRectF(k * w, y, w - 3, self.CHIP - 3), name, on, ("row", goes)))
        y += self.CHIP + 8
        if row < p.N_DRUMS:
            for d, name in enumerate(p.DRUM_LABELS):
                out.append(
                    (
                        QRectF((d % 2) * self.WIDTH / 2, y + (d // 2) * self.CHIP, self.WIDTH / 2 - 3, self.CHIP - 3),
                        name,
                        d == row,
                        ("row", d),
                    )
                )
        elif row in p.SYNTHS:
            kind = ONE if len(notes) == 1 else (chord_name(notes) or (0, ""))[1]
            for c, name in enumerate((ONE, *CHORDS)):
                out.append(
                    (
                        QRectF((c % 3) * self.WIDTH / 3, y + (c // 3) * self.CHIP, self.WIDTH / 3 - 3, self.CHIP - 3),
                        tr(name),
                        name == kind,
                        ("chord", name),
                    )
                )
        return out

    def _keys(self) -> list[tuple[QRectF, int]]:
        """Les touches du petit clavier, les noires en dernier : (rectangle, note)."""
        row = self.model.pads.live[self.model.pad][0]
        if row < p.N_DRUMS:
            return []
        low, top = self._octave(row), self.height() - self.KEYS_H
        whites = [n for n in range(low, low + 37) if n % 12 not in BLACK_KEYS]
        w = self.WIDTH / len(whites)
        out = [(QRectF(k * w, top, w - 1, self.KEYS_H), n) for k, n in enumerate(whites)]
        out += [
            (QRectF((k + 1) * w - 0.31 * w, top, 0.62 * w, 0.6 * self.KEYS_H), n + 1)
            for k, n in enumerate(whites[:-1])
            if (n + 1) % 12 in BLACK_KEYS
        ]
        return out

    def _hit(self, pos: QPointF) -> tuple[Hit, str] | None:
        for r, name, _, what in self.chips():
            if r.contains(pos):
                return what, name
        for r, n in reversed(self._keys()):
            if r.contains(pos):
                return ("root", n), note_name(n)
        return None

    # --- souris ---
    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if not hit:
            return
        m = self.model
        (kind, value), _ = hit
        row, notes = m.pads.live[m.pad]
        root, shape = min(notes), tuple(n - min(notes) for n in notes)
        if kind == "row" and value < p.N_DRUMS:
            new = (value, (0,))
        elif kind == "row":
            if row < p.N_DRUMS:
                root, shape = NOTE_BASE[value] - 3, (0,)  # la
            elif value in p.BASSES:
                shape = (0,)
            lo, hi = NOTE_RANGE[value]
            while root < lo:
                root += 12
            while root + max(shape) > hi:
                root -= 12
            new = (value, tuple(root + d for d in shape))
        elif kind == "chord":
            new = (row, m.fitted(row, root, (0,) if value == ONE else CHORDS[value]))
        else:
            new = (row, m.fitted(row, value, shape))
        m.set_live_pad(m.pad, *new)
        self.sounding = m.pad
        m.pad_down(m.pad, 1)

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.sounding is not None:
            self.model.pad_up(self.sounding)
            self.sounding = None

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        self.model.hint.emit(tr("Pad {n} : {name}", n=self.model.pad + 1, name=hit[1]) if hit else "")

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, m = self.painter(), self.model
        row, notes = m.pads.live[m.pad]
        color, align = row_color(row), Qt.AlignmentFlag
        g.setPen(th.TEXT)
        g.setFont(th.font(12, True))
        what = p.DRUM_LABELS[row] if row < p.N_DRUMS else f"{p.TRACK_LABELS[row]}, {pad_name(m, 0, m.pad)}"
        g.drawText(QRectF(0, 0, self.WIDTH, 18), align.AlignVCenter, tr("Pad {n} : {what}", n=m.pad + 1, what=what))
        g.setFont(th.font(11))
        for r, name, on, _what in self.chips():
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(color if on else th.RAISED)
            g.drawRoundedRect(r, 3, 3)
            g.setPen(th.BG if on else th.DIM)
            g.drawText(r, align.AlignCenter, name)
        for r, n in self._keys():
            black = n % 12 in BLACK_KEYS
            g.setPen(QPen(th.PANEL, 1))
            g.setBrush(color if n in notes else th.BG if black else th.mix(th.DIM, th.TEXT, 0.35))
            g.drawRoundedRect(r, 2, 2)
            if n % 12 == 0:
                g.setPen(th.BG)
                g.setFont(th.font(9))
                g.drawText(r.adjusted(-6, 0, 6, -3), align.AlignHCenter | align.AlignBottom, note_name(n)[2:])


class Waveform(Canvas):
    """Jeu B : le son du pad choisi. Les deux bords se tirent pour n'en garder qu'une partie."""

    dropped = Signal(int, list)
    wants_sound = Signal(int)

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedWidth(306)
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)
        self.drag: tuple[int, int] | None = None  # le pad, et le bord tiré : A_START ou A_END
        self.shape_of: tuple[str, int, np.ndarray] | None = None  # le son, la largeur, la courbe
        model.pads_changed.connect(self.update)

    def index(self, which: int, pad: int | None = None) -> int:
        """Le réglage `which` de ce pad, ou du pad choisi."""
        return p.PAD0 + (self.model.pad if pad is None else pad) * p.PAD_STRIDE + which

    def _edges(self) -> tuple[float, float]:
        a, b = (self.model.shown(self.index(k)) * (self.width() - 1) for k in (p.A_START, p.A_END))
        return a, b

    def _shape(self, sound: Sound) -> np.ndarray:
        """Les crêtes du son, une colonne par pixel."""
        w = self.width()
        if self.shape_of is None or self.shape_of[0] != sound.id or self.shape_of[1] != w:
            edges = np.linspace(0, len(sound.data), w + 1).astype(int)
            loud = np.abs(sound.data).max(axis=1)
            peaks = np.array(
                [loud[a : max(a + 1, b)].max() for a, b in itertools.pairwise(edges) if a < len(loud)] or [0.0]
            )
            self.shape_of = (sound.id, w, peaks / max(1e-4, peaks.max()))
        return self.shape_of[2]

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if self.model.pads.sounds[self.model.pad] is None:
            self.wants_sound.emit(self.model.pad)
            return
        a, b = self._edges()
        x = e.position().x()
        self.drag = (self.model.pad, p.A_START if abs(x - a) < abs(x - b) or (a == b and x < a) else p.A_END)
        self.model.touch(self.index(self.drag[1]))
        self._pull(x, *self.drag)

    def _pull(self, x: float, pad: int, side: int) -> None:
        m, t = self.model, min(1.0, max(0.0, x / (self.width() - 1)))
        sound = m.pads.sounds[pad]
        if sound is None:
            return
        if side == p.A_START:
            t = min(t, float(m.P[self.index(p.A_END, pad)]) - 0.002)
        else:
            t = max(t, float(m.P[self.index(p.A_START, pad)]) + 0.002)
        m.set_param(self.index(side, pad), t)
        name = tr("Début") if side == p.A_START else tr("Fin")
        m.hint.emit(tr("{name} : {value}", name=name, value=comma(f"{t * sound.seconds:.2f} s")))
        self.update()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag is not None:
            self._pull(e.position().x(), *self.drag)
            return
        full = self.model.pads.sounds[self.model.pad] is not None
        self.setCursor(Qt.CursorShape.SizeHorCursor if full else Qt.CursorShape.PointingHandCursor)
        self.model.hint.emit(
            tr("Tire le début ou la fin pour ne garder qu'une partie du son")
            if full
            else tr("Clic pour importer un son")
        )

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.drag is not None:
            self.model.let_go(self.index(self.drag[1], self.drag[0]))
            self.drag = None

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if self.model.pads.sounds[self.model.pad] and e.button() == Qt.MouseButton.LeftButton:
            self.model.checkpoint()
            for k, v in ((p.A_START, 0.0), (p.A_END, 1.0)):
                self.model.set_param(self.index(k), v)
            self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if audio_files(e.mimeData().urls()):
            e.acceptProposedAction()

    @override
    def dropEvent(self, e: QDropEvent) -> None:
        self.dropped.emit(self.model.pad, audio_files(e.mimeData().urls()))
        e.acceptProposedAction()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, m = self.painter(), self.model
        sound, align = m.pads.sounds[m.pad], Qt.AlignmentFlag
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(self.rect()), 4, 4)
        g.setFont(th.font(11))
        if sound is None:
            g.setPen(th.DIM)
            g.drawText(self.rect(), align.AlignCenter, tr("Dépose un son ici, ou clique pour en choisir un"))
            return
        a, b = self._edges()
        peaks, mid, half = self._shape(sound), self.height() / 2 + 6, self.height() / 2 - 10
        for x, v in enumerate(peaks):
            g.fillRect(QRectF(x, mid - half * v - 0.4, 1, 2 * half * v + 0.8), th.SAND if a <= x <= b else th.RAISED2)
        g.setPen(QPen(th.TEXT, 1.5))
        for edge, side in ((a, 1), (b, -1)):
            x = min(self.width() - 1.0, max(1.0, edge))
            g.drawLine(QPointF(x, 2), QPointF(x, self.height() - 2))
            g.setBrush(th.TEXT)
            g.drawPolygon(
                QPolygonF(
                    [
                        QPointF(x, self.height() - 2),
                        QPointF(x + 6 * side, self.height() - 2),
                        QPointF(x, self.height() - 9),
                    ]
                )
            )
        g.setPen(th.TEXT)
        name = g.fontMetrics().elidedText(f"{m.pad + 1}. {sound.name}", Qt.TextElideMode.ElideRight, self.width() - 70)
        g.drawText(QRectF(8, 3, self.width() - 16, 14), align.AlignLeft | align.AlignVCenter, name)
        g.setPen(th.DIM)
        g.drawText(
            QRectF(8, 3, self.width() - 16, 14), align.AlignRight | align.AlignVCenter, comma(f"{sound.seconds:.2f} s")
        )


class PadGrid(Canvas):
    """Les pas des seize pads du jeu affiché, dans le motif choisi."""

    NAME = 92

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(self.NAME + 16 * 15, 16 * 11)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName(tr("Pas des pads"))
        self.steps = [-1] * 16  # la colonne que joue la rangée de chaque pad
        self.pick_from: tuple[int, int] | None = None  # d'où part le choix des pas
        self.paint_to: int | None = None  # ce que peint la souris
        self.last: tuple[int, int] = (-1, -1)  # le dernier pas peint
        self.heard: int | None = None
        for signal in (model.pads_changed, model.steps_edited, model.pick_changed):
            signal.connect(self.update)

    def _x(self, s: float) -> float:
        gap = 4
        return self.NAME + s * (self.width() - self.NAME - 3 * gap) / 16 + (int(s) // 4) * gap

    @property
    def row_h(self) -> float:
        """La hauteur d'une rangée."""
        return self.height() / 16

    def cell(self, i: int, s: int) -> QRectF:
        """La place du pas `s` du pad `i`."""
        return QRectF(self._x(s) + 1, i * self.row_h + 1, self._x(1) - self._x(0) - 2, self.row_h - 2)

    def _column(self, s: int) -> QRect:
        return QRectF(self._x(s), 0, self._x(1) - self._x(0), self.height()).toAlignedRect()

    def row_of(self, i: int) -> int:
        """La rangée du motif que joue ce pad."""
        return self.model.pad_target(self.model.bank, i)[0]

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine les pas que la lecture quitte et rejoint."""
        for i in range(16):
            step = self.model.cursor(self.row_of(i))
            if step != self.steps[i]:
                for s in (self.steps[i], step):
                    if s >= 0:
                        self.update(self.cell(i, s).adjusted(-2, -1, 2, 1).toAlignedRect())
                self.steps[i] = step

    def _hit(self, pos: QPointF) -> Hit | None:
        i = int(pos.y() // self.row_h)
        if not 0 <= i < 16:
            return None
        if pos.x() < self.NAME:
            return ("name", i)
        return next(
            (("step", i, s) for s in range(16) if self._x(s) <= pos.x() < self._x(s) + self._x(1) - self._x(0) + 4),
            None,
        )

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.model.on_steps = True
        hit, m = self._hit(e.position()), self.model
        if not hit:
            return
        m.pick_pad(hit[1])
        m.set_keyboard_track(p.T_PADS)
        if hit[0] == "name":
            self.heard = hit[1]
            m.pad_down(hit[1], 1)
            return
        _, i, s = hit
        row = self.row_of(i)
        if e.modifiers() & Qt.KeyboardModifier.AltModifier:
            m.checkpoint()
            m.set_length(row, m.at(s) + 1)
            return
        if wants_pick(m, e):
            self.pick_from = (row, m.at(s))
            m.pick(row, [m.at(s)] if m.pad_step(i, s)[0] else [])
            return
        if m.beyond(row, s):
            m.hint.emit(too_far())
            return
        m.unpick()
        now = m.pad_step(i, s)[0]
        accent = e.button() == Qt.MouseButton.RightButton or bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.paint_to = (0 if now == 2 else 2) if accent else (0 if now else 1)
        m.checkpoint()
        m.set_pad_step(i, s, self.paint_to)
        self.last = (i, s)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        hit, m = self._hit(e.position()), self.model
        if self.pick_from is not None:
            if hit and hit[0] == "step":
                pick_to(m, *self.pick_from, m.at(hit[2]))
            return None
        if self.paint_to is not None:
            if hit and hit[0] == "step" and hit[1] == self.last[0] and hit[2] != self.last[1]:
                i, a, b = hit[1], self.last[1], hit[2]
                for s in range(a, b, 1 if b > a else -1):
                    n = s + (1 if b > a else -1)
                    if m.beyond(self.row_of(i), n):
                        continue
                    if m.pad_holds(i) and self.paint_to and n > s:
                        m.extend_pad_step(i, s)  # un son tenu s'allonge au lieu de se répéter
                    else:
                        m.set_pad_step(i, n, self.paint_to)
                self.last = (i, b)
            return None
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        if not hit:
            return m.hint.emit("")
        name = f"Pad {hit[1] + 1} ({pad_name(m, m.bank, hit[1]) or tr('vide')})"
        if hit[0] == "name":
            return m.hint.emit(name)
        step = m.at(hit[2]) + 1
        m.hint.emit(
            tr(
                "{name}, pas {step}   (clic : poser ou enlever, Maj+clic : accent, glisser : allonger, {cmd}+clic : régler)",
                name=name,
                step=step,
                cmd=CMD,
            )
            if m.pad_holds(hit[1])
            else tr(
                "{name}, pas {step}   (clic : poser ou enlever, Maj+clic : accent, glisser : peindre, {cmd}+clic : régler)",
                name=name,
                step=step,
                cmd=CMD,
            )
        )
        return None

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.model.on_steps = False
        self.paint_to = self.pick_from = None
        if self.heard is not None:
            self.model.pad_up(self.heard)
            self.heard = None

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, area = self.painter(), self.model, e.region()
        g.fillRect(self.rect(), th.PANEL)
        columns = [s for s in range(16) if area.intersects(self._column(s))]
        names = area.intersects(QRect(0, 0, self.NAME, self.height()))
        muted = bool(m.P[p.MUTE0 + p.T_PADS]) and m.bank == 1
        for i in range(16):
            y, h = i * self.row_h, self.row_h
            row = p.T_PADS + i if m.bank else m.pads.live[i][0]
            color = th.mix(row_color(row), th.WELL, 0.6) if muted else row_color(row)
            name = pad_name(m, m.bank, i)
            if names:
                if i == m.pad:
                    g.setPen(Qt.PenStyle.NoPen)
                    g.setBrush(th.RAISED2)
                    g.drawRoundedRect(QRectF(0, y + 0.5, self.NAME - 4, h - 1), 3, 3)
                g.setPen(th.TEXT if name else th.DIM)
                g.setFont(th.font(min(11, h - 2)))
                text = g.fontMetrics().elidedText(f"{i + 1}  {name}", Qt.TextElideMode.ElideRight, self.NAME - 12)
                g.drawText(QRectF(5, y, self.NAME - 8, h), Qt.AlignmentFlag.AlignVCenter, text)
            g.setPen(Qt.PenStyle.NoPen)
            for s in columns:
                r = self.cell(i, s)
                vel, tie = m.pad_step(i, s)
                base = th.RAISED2 if (s // 4) % 2 == 0 else th.RAISED
                beyond, playing, cell = m.beyond(row, s), s == self.steps[i], m.steps(row)[s]
                if not name:
                    base = th.mix(base, th.WELL, 0.6)
                if beyond:
                    base = th.mix(base, th.PANEL, 0.78)
                if vel:
                    part = 0.8 if beyond else 0.65 * (1 - fraction(cell))
                    g.setBrush(th.mix(color if vel == 2 else th.mix(base, color, 0.62), base, part))
                    if tie:
                        r = r.adjusted(0, 0, self._x(s + 1) - self._x(s) - r.width() if s < 15 else 1, 0)
                else:
                    g.setBrush(th.mix(base, th.TEXT, 0.16) if playing else base)
                g.drawRoundedRect(r, 2.5, 2.5)
                if vel:
                    draw_marks(g, self.cell(i, s), cell, th.PANEL)
                if vel == 2:
                    g.setBrush(th.TEXT)
                    g.drawRoundedRect(
                        QRectF(r.left() + 3, r.top() + 1.5, max(3.0, self.cell(i, s).width() - 6), 2), 1, 1
                    )
                if vel and m.is_picked(row, s):
                    draw_pick(g, self.cell(i, s))
                    g.setPen(Qt.PenStyle.NoPen)
                elif playing and vel:
                    g.setPen(QPen(th.TEXT, 1.4))
                    g.setBrush(Qt.BrushStyle.NoBrush)
                    g.drawRoundedRect(self.cell(i, s).adjusted(0.6, 0.6, -0.6, -0.6), 2, 2)
                    g.setPen(Qt.PenStyle.NoPen)
