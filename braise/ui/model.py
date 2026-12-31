"""Le projet vu de l'écran : le morceau, le jeu en direct et les pads, par-dessus le son et les motifs."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import override

import numpy as np

from .. import project, scales
from ..crests import Crests
from ..engine import Engine
from ..loops import near
from ..pads import Pads, import_files
from ..params import (
    A_END,
    A_MODE,
    A_START,
    A_TUNE,
    BASSES,
    C_BAR,
    C_MUTES,
    G_TEMPO,
    HIT,
    KEY_SCALE,
    KEY_TONIC,
    MAX_NOTES,
    MUTE0,
    N_DRUMS,
    N_GROUP,
    N_PAGES,
    N_STEPS,
    N_TRACKS,
    P_TIE,
    P_VEL,
    PAD0,
    PAD_STRIDE,
    PARAMS,
    S_CUT,
    SYNTHS,
    T_PADS,
    T_SYNTH,
)
from ..song import Song
from ..words import tr
from .ground import Ground
from .launch import Launch
from .partner import Partner
from .recorder import Recorder
from .sampling import Sampling, times
from .sound_model import SoundModel
from .state import Owner, State


class Model(SoundModel):
    """L'état du projet vu de l'écran : tout ce qui se modifie passe par lui, et s'annule."""

    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.keyboard_track = T_SYNTH
        self.guessed = (9, "mineur")  # la tonalité que suggèrent les motifs, tant que personne n'en choisit une
        self._clip_bars: Song | None = None
        self.bank = 0  # le jeu de pads affiché : 0 sons de Braise, 1 sons importés
        self.pad = 0
        self.latency = 0.0  # retard de la sortie audio, en secondes
        self.loose = False  # enregistrer le geste tel quel, sans le caler sur la grille
        self.recorder = Recorder(self)
        self.crests = Crests(engine)
        self.ground = Ground(self)
        self.launch = Launch(self)
        self.partner = Partner(self)
        self.sampling = Sampling(self)
        self._down: dict = {}  # ce que la main tient, et les notes vraiment envoyées
        self._pads_down: dict = {}  # les pads tenus, et ce qu'ils jouaient quand on les a enfoncés
        self.load(*project.demo(), forget=True)

    @override
    def _lent(self) -> list[tuple[int, int]]:
        return self.partner.lent()

    @override
    def snapshot(self) -> State:
        params, patterns, song, pads = super().snapshot()
        self.partner.unmute(params)
        return params, patterns, song, pads

    def _undone(self) -> None:
        self.recorder.bar = -1  # ce qui sera enregistré ensuite s'annulera à part

    # --- le projet ---
    def load(
        self,
        params: np.ndarray,
        patterns: np.ndarray,
        song: Song,
        pads: Pads | None = None,
        forget: bool = False,
        owner: Owner | None = None,
    ) -> None:
        """Remplace tout le projet. `forget` : sans pouvoir revenir en arrière ; `owner` : à qui il appartient."""
        if forget:
            self._undo.clear()
            self._redo.clear()
        else:
            self.checkpoint()
        self.unpick()
        self.owner = owner or Owner()
        self.partner.forget()  # le projet d'avant s'en va avec son brouillon
        self.names.clear()  # avant de tout réafficher : sinon les menus gardent le nom des sons d'avant
        self._restore(params, patterns, song, pads or Pads())
        self.engine.seek(0)
        self.ground.let_go()
        self.launch.gather()
        self.show_group(self.pattern // N_GROUP)
        self.guessed = self.guess_key()
        self.mark((*BASSES, *SYNTHS))
        self.set_page(0)
        if self.lane not in song.lanes:
            self.lane = min(song.lanes, default=S_CUT)

    def _restore(self, params: np.ndarray, patterns: np.ndarray, song: Song, pads: Pads) -> None:
        self._takes.clear()
        self._loops.clear()
        self.engine.HOLD[:] = 0
        self.linking = None
        if self.engine.cue >= max(1, song.size):  # le départ de la lecture resterait après la fin du morceau
            self.engine.CTL[C_BAR] = 0
        self.P[:] = params
        self.PAT[...] = patterns
        self.song = song.copy()
        self.partner.restored()
        self._pose_goals()
        self._pose_links()
        self.pads = pads.copy()
        self._pose_sounds()
        self._unpublished = True
        if self.picked:
            self.pick(*self.picked)  # un pas choisi a pu disparaître
        self.reloaded.emit()
        self.pads_changed.emit()
        self.set_page(self.page)

    # --- le temps qui passe ---
    def tick(self) -> None:
        """À appeler souvent : suit les gestes et tient le moteur à jour."""
        self.engine.send_sounds()
        self.crests.tick()
        self.recorder.tick()
        self.partner.tick()
        self.sampling.tick()
        self._follow()
        if not self.engine.playing and self.engine.waiting:
            self._settle()
        self._follow_takes()

    def _settle(self) -> None:
        """À l'arrêt, il n'y a pas de barre à attendre : ce qui était préparé prend effet."""
        for t in range(N_TRACKS):
            if self.pending(t) is not None:
                self.P[MUTE0 + t] = 1.0 if self.pending(t) else 0.0
        self.engine.CTL[C_MUTES : C_MUTES + N_TRACKS] = 0
        self.edited.emit()
        for line in range(4):
            if (due := self.engine.transposed(line)[1]) is not None:
                self.engine.transpose(line, due)
        if self.engine.ground_waits:
            self.engine.hold_ground(self.engine.ground)

    # --- tonalité et transposition ---
    @property
    def key(self) -> tuple[int, str]:
        """La tonique (0 à 11) et la gamme : celles du projet, sinon celles que suggèrent ses motifs."""
        tonic = int(self.P[KEY_TONIC])
        return self.guessed if tonic < 0 else (tonic, scales.NAMES[int(self.P[KEY_SCALE])])

    @key.setter
    def key(self, key: tuple[int, str]) -> None:
        self.P[KEY_TONIC], self.P[KEY_SCALE] = key[0], scales.NAMES.index(key[1])

    def forget_key(self) -> None:
        """Revient à la tonalité que suggèrent les motifs."""
        self.guessed = self.guess_key()
        if self.ground.used:  # le moteur, lui, ne la devine pas
            self.key = self.guessed
        else:
            self.P[KEY_TONIC] = -1

    @override
    def song_changed(self) -> None:
        if self.ground.used:  # une boucle ou un mouvement du morceau vient peut-être de s'en servir
            self.key = self.key
        super().song_changed()

    def guess_key(self) -> tuple[int, str]:
        """La tonalité que suggèrent les motifs."""
        notes, used = [], project.used(self.PAT)
        for pattern in range(len(self.PAT)):
            for t in (t for t in (*BASSES, *SYNTHS) if used[pattern, t]):
                for cell in self.PAT[pattern, t, : self.length_of(pattern, t)]:
                    if cell[P_VEL]:
                        notes += [(n, 2 if t in BASSES else 1) for n in project.notes_of(cell)]
        return scales.guess(notes)

    def transpose(self, tracks: Iterable[int], semitones: int, later: bool) -> None:
        """Décale des lignes mélodiques sans toucher à leurs notes."""
        for t in tracks:
            self.engine.transpose(t - N_DRUMS, semitones, later and self.engine.playing)

    def transposed(self, track: int) -> int:
        """La transposition choisie, même si elle attend encore la barre."""
        now, soon = self.engine.transposed(track - N_DRUMS)
        return now if soon is None else soon

    # --- morceau ---
    def copy_bars(self, a: int, b: int) -> None:
        """Garde les mesures de `a` à `b` pour les coller."""
        self._clip_bars = self.song.part(a, b)

    def paste_bars(self, at: int) -> int:
        """Insère les mesures copiées et rend leur nombre."""
        if self._clip_bars is None or not self._clip_bars.size:
            return 0
        self.checkpoint()
        self.song.insert(at, self._clip_bars, self.rest)
        self.song_changed()
        return self._clip_bars.size

    def duplicate_bars(self, a: int, b: int) -> None:
        """Répète les mesures de `a` à `b` juste après elles."""
        self.checkpoint()
        self.song.insert(b, self.song.part(a, b), self.rest)
        self.song_changed()

    def delete_bars(self, a: int, b: int) -> None:
        """Enlève les mesures de `a` à `b`."""
        self.checkpoint()
        self.song.remove(a, b)
        self.song_changed()

    def clear_lane(self) -> None:
        """Efface le mouvement affiché."""
        if self.lane in self.song.lanes:
            self.checkpoint()
            del self.song.lanes[self.lane]
            self.song_changed()

    # --- couper et rétablir des pistes ---
    def toggle_mute(self, track: int) -> None:
        """Coupe ou rétablit une piste, tout de suite."""
        self.checkpoint()
        self.set_param(MUTE0 + track, 0 if self.P[MUTE0 + track] else 1)
        self.reloaded.emit()

    def pending(self, track: int) -> bool | None:
        """La coupure préparée pour la prochaine mesure : True couper, False rétablir, None rien."""
        code = int(self.engine.CTL[C_MUTES + track])
        return None if code == 0 else code == 2

    def cut(self, wanted: dict[int, bool], later: bool) -> None:
        """Coupe ou rétablit des pistes, tout de suite ou à la prochaine mesure."""
        if later and self.engine.playing:
            for t, off in wanted.items():
                self.engine.CTL[C_MUTES + t] = 0 if bool(self.P[MUTE0 + t]) == off else 2 if off else 1
        else:
            self.checkpoint()
            for t, off in wanted.items():
                self.engine.CTL[C_MUTES + t] = 0
                self.P[MUTE0 + t] = 1.0 if off else 0.0
            self.reloaded.emit()
        self.edited.emit()

    def will_be_cut(self, track: int) -> bool:
        """Cette piste est-elle coupée, ou le sera-t-elle à la prochaine barre ?"""
        waiting = self.pending(track)
        return bool(self.P[MUTE0 + track]) if waiting is None else waiting

    def solo(self, track: int, later: bool) -> None:
        """N'entendre que cette piste ; une seconde fois, tout revient."""
        others = [t for t in range(N_TRACKS) if t != track]
        alone = not self.will_be_cut(track) and all(self.will_be_cut(t) for t in others)
        self.cut(dict.fromkeys(others, not alone) | {track: False}, later)

    # --- jouer ---
    def set_keyboard_track(self, track: int) -> None:
        """Le clavier joue maintenant cette piste."""
        if track != self.keyboard_track:
            self.keyboard_track = track
            self.keyboard_moved.emit()

    def holds(self, row: int) -> bool:
        """Le son dure-t-il tant qu'on tient la touche ?"""
        if row >= T_PADS:
            return self.P[PAD0 + (row - T_PADS) * PAD_STRIDE + A_MODE] != HIT
        return row >= N_DRUMS

    def _voiced(self, row: int, notes: tuple) -> tuple:
        """Les notes que cette piste jouera vraiment : en Mono, un accord se réduit à sa basse."""
        return notes if len(notes) == 1 or self.poly(row) else (min(notes),)

    def press(self, row: int, notes: tuple, vel: int) -> None:
        """La main joue une rangée. En enregistrement, le motif le retient."""
        self.release(row, notes)
        sent = self._down[row, notes] = self._voiced(row, notes)
        for n in sent:
            self.engine.note(row, n, vel)
        self.recorder.press(row, sent, vel)
        self.partner.hear(row, sent, vel)

    def release(self, row: int, notes: tuple) -> None:
        """Relâche ces notes, telles qu'elles étaient parties."""
        sent = self._down.pop((row, notes), None)
        if sent:
            for n in sent:
                self.engine.note(row, n, 0)
            self.recorder.release(row, sent)
            self.partner.let_go(row, sent)

    def hear(self, row: int, notes: tuple, vel: int, ago: float = 0.0) -> None:
        """Un clavier MIDI a joué. Le moteur l'a déjà entendu : il reste à le montrer, et à l'enregistrer."""
        self.unhear(row, notes)
        self._down[row, notes] = notes
        self.recorder.press(row, notes, vel, ago)
        self.partner.hear(row, notes, vel, ago)

    def unhear(self, row: int, notes: tuple) -> None:
        """Un clavier MIDI relâche ces notes : le moteur le sait déjà, seul l'enregistrement les attend."""
        if self._down.pop((row, notes), None):
            self.recorder.release(row, notes)
            self.partner.let_go(row, notes)

    def write_hit(self, pattern: int, row: int, step: int, notes: tuple, vel: int) -> None:
        """Ajoute un coup à un motif, par-dessus ce qui y est déjà."""
        cell = self.PAT[pattern, row, step]
        if N_DRUMS <= row < T_PADS:
            there = project.notes_of(cell) if self.poly(row) else []
            both = sorted({*there, *notes})
            if there and len(both) <= MAX_NOTES:
                vel = max(vel, int(cell[P_VEL]))
                project.set_notes(cell, both)
            else:
                cell[P_TIE] = 0
                project.set_notes(cell, notes)
        else:
            cell[P_TIE] = 0
        cell[P_VEL] = vel
        self.steps_edited.emit()
        self.edited.emit()

    def random_tracks(self, tracks: Iterable[int]) -> None:
        """Remplit ces pistes au hasard."""
        self.checkpoint()
        for t in tracks:
            project.randomize(self.PAT, self.of(t), t, chords=self.poly(t))
        self.reloaded.emit()
        self.edited.emit()

    # --- pads ---
    def pad_target(self, bank: int, i: int) -> tuple[int, tuple]:
        """Ce que joue un pad : une rangée, et ses notes."""
        return (T_PADS + i, (0,)) if bank else self.pads.live[i]

    def show_bank(self, bank: int) -> None:
        """Montre l'autre jeu de pads : les sons de Braise, ou ceux qu'on importe."""
        self.bank = bank
        self.pads_changed.emit()

    def pick_pad(self, i: int) -> None:
        """Choisit le pad à régler."""
        if i != self.pad:
            self.pad = i
            self.pads_changed.emit()

    def is_down(self, bank: int, i: int) -> bool:
        """Ce pad est-il enfoncé ?"""
        return self.pad_target(bank, i) in self._down

    def pad_down(self, i: int, vel: int) -> None:
        """Enfonce un pad du jeu affiché."""
        if self.bank and self.pads.sounds[i] is None:
            return  # un pad vide ne joue rien, et n'enregistre rien
        row, notes = self._pads_down[i] = self.pad_target(self.bank, i)
        self.press(row, notes, vel)

    def pad_up(self, i: int) -> None:
        """Relâche un pad : ce qu'il jouait quand on l'a enfoncé, même s'il a changé depuis."""
        target = self._pads_down.pop(i, None)
        if target:
            self.release(*target)

    def pad_holds(self, i: int) -> bool:
        """Ce pad joue-t-il tant qu'on le tient ?"""
        return self.holds(self.pad_target(self.bank, i)[0])

    def pad_step(self, i: int, s: int) -> tuple[int, bool]:
        """La force et la liaison d'un pas de ce pad ; 0 si le pas joue autre chose."""
        row, notes = self.pad_target(self.bank, i)
        cell = self.steps(row)[s]
        if cell[P_VEL] and N_DRUMS <= row < T_PADS:
            there = project.notes_of(cell)
            if not set(self._voiced(row, notes)) <= set(there if self.poly(row) else there[:1]):
                return 0, False
        return int(cell[P_VEL]), bool(cell[P_VEL] and cell[P_TIE])

    def set_pad_step(self, i: int, s: int, vel: int) -> None:
        """Pose ou enlève ce que joue ce pad, sur un pas affiché."""
        row, notes = self.pad_target(self.bank, i)
        notes = self._voiced(row, notes)
        if vel:
            self.write_hit(self.of(row), row, self.at(s), notes, vel)
            return
        cell = self.steps(row)[s]
        rest = [n for n in project.notes_of(cell) if n not in notes] if self.poly(row) else []
        if self.pad_step(i, s)[0]:
            if rest:
                project.set_notes(cell, rest)
            else:
                project.wipe(cell)
                if self.at(s):  # la note d'avant ne mène plus nulle part
                    self.PAT[self.of(row), row, self.at(s) - 1, P_TIE] = 0
        self.steps_edited.emit()
        self.edited.emit()

    def extend_pad_step(self, i: int, s: int) -> None:
        """Prolonge jusqu'au pas suivant le son posé au pas s."""
        row, _ = self.pad_target(self.bank, i)
        if s + 1 < N_STEPS and self.pad_step(i, s)[0]:
            self.set_pad_step(i, s + 1, 1)
            self.steps(row)[s, P_TIE] = 1
            self.steps_edited.emit()

    def clear_pad(self, i: int) -> None:
        """Enlève ce pad de tout le motif."""
        self.checkpoint()
        page = self.page
        for self.page in range(N_PAGES):
            for s in range(N_STEPS):
                self.set_pad_step(i, s, 0)
        self.page = page
        self.steps_edited.emit()

    @staticmethod
    def fitted(row: int, root: int, shape: tuple) -> tuple:
        """Un accord dans l'étendue de l'instrument ; une note trop aiguë descend d'une octave."""
        hi = project.NOTE_RANGE[row][1]
        return tuple(sorted({root + d - (12 if root + d > hi else 0) for d in shape}))

    def set_live_pad(self, i: int, row: int, notes: tuple) -> None:
        """Change ce que joue un pad du premier jeu."""
        self.checkpoint()
        self.pads.live[i] = (row, notes)
        self.pads_changed.emit()
        self.edited.emit()

    def import_sounds(self, paths: Iterable[Path], first: int) -> list[str]:
        """Pose des fichiers audio : le premier sur ce pad, les autres sur les pads vides suivants."""
        sounds, problems = import_files(paths)
        if not sounds:
            return problems
        self.checkpoint()
        free = [
            first,
            *(i for i in range(first + 1, 16) if self.pads.sounds[i] is None),
            *(i for i in range(first) if self.pads.sounds[i] is None),
        ]
        for i, sound in zip(free, sounds, strict=False):  # l'un ou l'autre peut manquer
            self.pads.put(i, sound)
            for k, v in ((A_START, 0.0), (A_END, 1.0), (A_TUNE, 0.0)):
                self.P[PAD0 + i * PAD_STRIDE + k] = v
        if len(sounds) > len(free):
            problems.append(tr("{n} sons en trop : il n'y a plus de pad libre", n=len(sounds) - len(free)))
        self.bank, self.pad = 1, first
        self.pads_ready()
        return problems

    def pads_ready(self) -> None:
        """Des pads viennent de changer de son : le moteur et l'écran les prennent."""
        self._pose_sounds()
        self.pads_changed.emit()
        self.edited.emit()

    def remove_sound(self, i: int) -> None:
        """Enlève le son d'un pad."""
        if self.pads.sounds[i]:
            self.checkpoint()
            self.pads.put(i, None)
            self.pads_ready()

    def fit_to_tempo(self, i: int) -> str:
        """Accorde un son pour qu'il dure un nombre rond de temps. Rend ce qui a été fait."""
        sound, base = self.pads.sounds[i], PAD0 + i * PAD_STRIDE
        if not sound:
            return tr("Ce pad est vide")
        beats = sound.seconds * float(self.P[base + A_END] - self.P[base + A_START]) * float(self.P[G_TEMPO]) / 60.0
        goal = near(self.sampling.lasts(i))
        self.unpick()  # ce réglage vaut pour tout le pad
        self.checkpoint()
        self.set_param(base + A_TUNE, 12 * float(np.log2(beats / goal)))
        self.pads_changed.emit()
        return tr(
            "Calé sur {times} à {tempo:.0f} BPM : {tune}",
            times=times(goal),
            tempo=self.P[G_TEMPO],
            tune=PARAMS[base + A_TUNE].text(self.P[base + A_TUNE]),
        )
