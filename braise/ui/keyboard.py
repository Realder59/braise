"""Le clavier de l'ordinateur : ce que fait chaque touche selon la vue, et ce qu'elle tient tant qu'elle est enfoncée."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from .. import params as p
from .. import project
from ..words import tr
from . import keys
from .keymap import (
    ARROWS,
    KEY_DOWN,
    KEY_ERASE,
    KEY_GESTURES,
    KEY_GROUPS,
    KEY_MODES,
    KEY_NOTES,
    KEY_PADS,
    KEY_PATTERNS,
    KEY_SIXTEEN,
    KEY_STAGE,
    KEY_UP,
)
from .live_grid import LINES
from .panels import LIVE

if TYPE_CHECKING:
    from .main import Window

COMMANDS = (  # Cmd, Ctrl ou Alt : la touche ne joue pas, elle commande
    Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.AltModifier
)


class Keyboard(QObject):
    """Traduit les touches en gestes sur la fenêtre."""

    def __init__(self, window: Window) -> None:
        super().__init__(window)
        self.window, self.model = window, window.model
        self.held: dict[int, Callable[[], object]] = {}  # touche enfoncée -> de quoi la relâcher
        self.octave = 0
        self._listened: QWidget | None = None  # le menu ouvert pendant qu'on tient une touche

    def press(self, e: QKeyEvent) -> bool:
        """Une touche s'enfonce. Rend False si elle ne sert à rien ici."""
        code, mods = keys.physical(e), e.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier and code in KEY_PATTERNS:  # Cmd, sur un Mac
            self._pattern(code)
            return True
        if mods & COMMANDS:
            return False
        if self._command(e.key(), e.isAutoRepeat()) or e.isAutoRepeat() or not e.text() or code in self.held:
            return True
        return self._play(code, bool(mods & Qt.KeyboardModifier.ShiftModifier))

    def release(self, e: QKeyEvent) -> bool:
        """Une touche remonte. Rend False si rien ne la tenait."""
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and not e.isAutoRepeat():
            self.window.song_panel.skipper.stop()
        if e.isAutoRepeat() or (code := keys.physical(e)) not in self.held:
            return False
        self.held.pop(code)()
        return True

    def release_all(self) -> None:
        """Lâche tout : la fenêtre change de vue, d'instrument, ou passe derrière une autre."""
        for release in self.held.values():
            release()
        self.held.clear()
        self.window.song_panel.skipper.stop()

    def watch(self) -> None:
        """Un menu ouvert reçoit les touches à notre place : une note tenue ne s'arrêterait plus."""
        popup = QApplication.activePopupWidget() if self.held else None
        if popup is not None and popup is not self._listened:
            popup.installEventFilter(self)
        self._listened = popup

    @override
    def eventFilter(self, thing: QObject, e: QEvent) -> bool:
        if isinstance(e, QKeyEvent) and e.type() == QEvent.Type.KeyRelease and thing is self._listened:
            self.release(e)
        return super().eventFilter(thing, e)

    def next_instrument(self) -> None:
        """Tab : la basse affichée, le synthé affiché, les pads. En vue Live : la face suivante de la grille."""
        w = self.window
        if w.view == LIVE:
            w.live.show_face((w.live.sixteen.face + 1) % 3)
            return
        turn = [w.line[p.BASSES], w.line[p.SYNTHS], p.T_PADS]
        now = self.model.keyboard_track
        self.model.set_keyboard_track(turn[(turn.index(now) + 1) % len(turn)] if now in turn else p.T_PADS)

    def _command(self, key: int, again: bool) -> bool:
        """Espace, Échap et les flèches. Rend False si la touche n'en est pas une, ou ne commande rien ici."""
        w = self.window
        if key == Qt.Key.Key_Space:
            if not again:
                w.toggle_play()
        elif key == Qt.Key.Key_Escape:
            self._escape()
        elif w.view == LIVE and key in ARROWS:
            q = w.live.sixteen
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                q.move_cursor(ARROWS[key])
            else:
                q.set_track(LINES[(LINES.index(q.track) + ARROWS[key]) % len(LINES)])
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and w.engine.song_mode:
            if not again:
                w.song_panel.skip(ARROWS[key])
        else:
            return False
        return True

    def _escape(self) -> None:
        w = self.window
        if w.desk.learning:
            w.desk.set_learning(False)
            return
        self.model.unpick()
        if w.view == LIVE:  # tout lâcher d'un coup
            w.live.calm()
            w.live.sixteen.changed.emit()

    def _play(self, code: int, accent: bool) -> bool:
        """Une touche qui joue ou choisit, selon la vue et l'instrument. Rend False si elle n'y sert à rien."""
        m, vel = self.model, 2 if accent else 1
        if self.window.view == LIVE:
            return self._play_live(code, accent)
        if m.keyboard_track == p.T_PADS:
            if code in KEY_PADS:
                i = KEY_PADS[code]
                m.pick_pad(i)
                m.pad_down(i, vel)
                self.window.pads_panel.board.light(i)
                self.held[code] = lambda: m.pad_up(i)
            # un chiffre à côté des pads ne change pas de motif par erreur
            return code in KEY_PADS or code in KEY_PATTERNS
        if code in KEY_PATTERNS or code in KEY_GROUPS:
            self._pattern(code)
        elif code in (KEY_DOWN, KEY_UP):
            self.octave = min(2, max(-2, self.octave + (1 if code == KEY_UP else -1)))
            m.hint.emit(tr("Clavier : octave {octave:+d}", octave=self.octave))
        elif code in KEY_NOTES:
            track = m.keyboard_track
            notes = (project.NOTE_BASE[track] + KEY_NOTES[code] + 12 * self.octave,)
            m.press(track, notes, vel)
            self.held[code] = lambda: m.release(track, notes)
        else:
            return False
        return True

    def _pattern(self, code: int) -> None:
        """Un chiffre : un motif du groupe affiché, ou le groupe voisin."""
        m = self.model
        if code in KEY_PATTERNS:
            self.window.choose_pattern(m.group * p.N_GROUP + KEY_PATTERNS[code])
            return
        m.show_group(m.group + KEY_GROUPS[code])
        first = m.group * p.N_GROUP
        m.hint.emit(tr("Motifs {first} à {last} : touches 1 à 8", first=first + 1, last=first + p.N_GROUP))

    def _play_live(self, code: int, accent: bool) -> bool:
        """Une touche en vue Live. Rend False si elle n'y sert à rien."""
        live = self.window.live
        q, stage = live.sixteen, live.stage
        if code in KEY_SIXTEEN:
            k = KEY_SIXTEEN[code]
            q.press((k + 8) % 16 if live.keys16.rising else k, accent, code)
            self.held[code] = lambda: q.release(code)
        elif code in KEY_STAGE:
            stage.press(KEY_STAGE[code], code)
            self.held[code] = lambda: stage.release(code)
        elif code in KEY_MODES:
            q.set_mode(KEY_MODES[code])
        elif code in KEY_PATTERNS or code in KEY_GROUPS:
            self._pattern(code)
        elif code == KEY_GESTURES:
            live.toggle_gestures()
        elif code == KEY_ERASE:
            live.clear_gestures()
        else:
            return False
        return True
