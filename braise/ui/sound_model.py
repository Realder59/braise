"""Les réglages des instruments, et ce qui les fait bouger."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from .. import sounds
from ..engine import Engine
from ..factory import kind_of
from ..params import (
    BASSES,
    LINES,
    MACRO0,
    MOVE_RES,
    N_MOVES,
    N_STEPS,
    PARAMS,
    S_ARP,
    S_CUT,
    S_VOICES,
    SYNTHS,
    can_link,
    morph_of,
    offset,
    settings_of,
)
from ..song import can_loop, can_move
from ..words import tr
from .pattern_model import PatternModel
from .recorder import Loop, Take
from .state import State

LINE_OF = {i: t for t in LINES for i in settings_of(t)}  # la ligne mélodique que règle un bouton

LEAP = 1.5  # mesures : la lecture n'avance jamais autant d'un coup, sauf si elle saute


class SoundModel(PatternModel):
    """Les réglages des instruments, et tout ce qui les fait bouger : la main, les gestes, les macros, les fondus."""

    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.lane = S_CUT  # le bouton dont on regarde le mouvement
        self.recording = False
        self._takes: dict[int, Take] = {}
        # la part de sa course dont la pression du trackpad pousse un bouton ; 0 hors de la vue Live, ou coupée
        self.pressing = 0.0
        self.looping = False  # tourner un bouton pendant la lecture enregistre un geste bouclé
        self._loops: dict[int, Loop] = {}
        self._letting_go: set[int] = set()
        self._starts: dict[int, tuple] = {}  # le son et le second son de chaque ligne, là où « Revenir » ramène
        self._auditions: dict[int, dict] = {}  # les réglages d'avant un son essayé en survolant la liste
        self.names: dict[int, tuple[str, dict]] = {}  # le dernier son choisi pour chaque instrument
        self._posed: list = [None] * len(self.pads.sounds)  # les sons que le moteur connaît
        self.linking: int | None = None  # la macro à laquelle on est en train de lier des boutons
        self._before_link = 0.0  # la position qu'elle retrouvera ensuite
        self._links: dict[int, list[tuple[int, float]]] = {}  # bouton -> les macros qui le poussent, et de combien

    def snapshot(self) -> State:
        """Le projet tel qu'il est à cet instant, à l'abri de ce qui suit."""
        params, patterns, song, pads = super().snapshot()
        if self.linking is not None:  # elle n'est à fond que le temps de la régler
            params[MACRO0 + self.linking] = self._before_link
        return params, patterns, song, pads

    # --- réglages ---
    def set_param(self, index: int, value: float) -> None:
        """Tourne un bouton : pour tout l'instrument, pour les pas choisis, ou pour la macro qu'on lie."""
        q = PARAMS[index]
        value = min(q.hi, max(q.lo, value))
        if self.aims(index):
            return self._lock(index, value)
        if self.linking is not None:
            if can_link(index):
                return self._link(index, value)
            if index == MACRO0 + self.linking:  # tourner la macro elle-même : on a fini de la régler
                self.link(None)
        self._put(index, round(value) if q.curve == "int" else value)
        self._sample(index)
        self._follow_hand(index)
        self.edited.emit()
        return None

    def reset_param(self, index: int) -> None:
        """Revient à la valeur de départ ; pour un pas choisi, au réglage de l'instrument ; sinon arrête d'abord le
        geste."""
        if self.aims(index):
            self.unlock(index)
        elif self.linking is not None and can_link(index):
            self._link(index, None)
        elif index in self.gestures():
            self.drop_gestures([index])
        else:
            self.set_param(index, PARAMS[index].default)

    def shown(self, index: int) -> float:
        """La valeur à montrer : pendant le morceau, un bouton qui bouge tout seul se voit bouger."""
        if (x := self.locked(index)) is not None:
            return PARAMS[index].from_norm(x)
        if self.linking is not None and can_link(index):  # là où la macro le mènera, à fond
            return PARAMS[index].from_norm(self.rest(index) + self.push(index))
        if index in self.song.lanes and self.song_playing and not self.engine.HOLD[index]:
            return float(self.engine.NOW[index])
        return PARAMS[index].from_norm(self.rest(index)) if self.fade(index) else float(self.P[index])

    def rest(self, index: int) -> float:
        """La position d'un bouton (0 à 1) là où la main l'a laissé, déplacée par le fondu s'il y en a un."""
        x, fade = PARAMS[index].to_norm(float(self.P[index])), self.fade(index)
        if fade is None:
            return x
        f, goal = fade
        return (goal if f >= 0.5 else x) if PARAMS[index].curve == "int" else x + f * (goal - x)

    def poly(self, track: int) -> bool:
        """Cette piste joue-t-elle des accords, plaqués ou égrenés par l'arpège ?"""
        return track in SYNTHS and any(self.shown(i + offset(track)) > 0.5 for i in (S_VOICES, S_ARP))

    # --- prendre et lâcher un bouton ---
    @property
    def song_playing(self) -> bool:
        """Le morceau entier est-il en train de jouer ?"""
        return self.engine.song_mode and self.engine.playing

    def touch(self, index: int, undo: bool = True) -> None:
        """La main se pose sur un bouton : elle l'emporte sur le morceau, et peut être enregistrée."""
        if undo:
            self.checkpoint()
        if self.aims(index) or not can_move(index) or self.linking is not None:
            return
        self.pick_lane(index)
        self._start_loop(index)
        if self.song_playing and (self.recording or index in self.song.lanes):
            rest = PARAMS[index].to_norm(float(self.P[index]))
            self.P[index] = self._under(index, self.shown(index))
            self.engine.HOLD[index] = 1
            self._letting_go.discard(index)
            if self.recording and index not in self._takes:
                self._takes[index] = Take(rest, self._bar(), self.rest(index))

    def let_go(self, index: int) -> None:
        """La main se retire. Sans enregistrement, le bouton lui reste jusqu'à l'arrêt."""
        if index in self._loops:
            self._follow_hand(index)
            self._close_loop(index)
        if index in self._takes:
            self._sample(index)
            self._finish(index)
            self._letting_go.add(index)

    def _bar(self) -> float:
        return min(self.engine.position, float(self.song.size))

    def _sample(self, index: int) -> None:
        take = self._takes.get(index)
        if take is None or not self.song_playing:
            return
        bar = self._bar()
        if not take.last <= bar < take.last + LEAP:  # le morceau a bouclé ou sauté : le geste se coupe en deux
            self._finish(index)
            self._takes[index] = Take(take.rest, bar, self.rest(index))
        else:
            take.add(bar, self.rest(index))

    def _finish(self, index: int) -> None:
        take = self._takes.pop(index)
        self.song.record(index, take.so_far(), take.rest)
        self.song_changed()

    def take(self, index: int) -> list:
        """Le geste en cours d'enregistrement sur ce bouton."""
        return self._takes[index].so_far() if index in self._takes else []

    def pick_lane(self, index: int) -> None:
        """Montre le mouvement d'un autre bouton."""
        if index != self.lane:
            self.lane = index
            self.lane_picked.emit()

    def _follow_takes(self) -> None:
        """Suit les gestes en cours, et rend au morceau les boutons lâchés."""
        for index in list(self._loops):
            self._follow_hand(index)
        if self.song_playing:
            for index in list(self._takes):
                self._sample(index)
        else:
            for index in list(self._takes):
                self._finish(index)
            held = [i for i in np.flatnonzero(self.engine.HOLD) if i not in self._loops and i not in self._letting_go]
            self.engine.HOLD[held] = 0
        if self._unpublished:
            self._unpublished = not self.engine.publish(self.song)
        elif self._letting_go and self.engine.up_to_date:  # le son connaît le geste : il peut le rejouer
            for index in self._letting_go:
                self.engine.HOLD[index] = 0
            self._letting_go.clear()

    # --- gestes bouclés ---
    def _turn(self, index: int) -> float:
        """Les pas écoulés depuis le début du motif qui fait bouger ce bouton, fraction comprise."""
        return self.engine.clock - self._mover(index)[1]

    def _start_loop(self, index: int) -> None:
        if (
            not (self.looping and self.engine.playing and self.engine.clock >= 0)
            or self.engine.song_mode
            or not can_loop(index)
            or index in self._loops
        ):
            return
        pattern = self._mover(index)[0]
        steps, rest = self.pages_of(pattern) * N_STEPS, self.rest(index)
        old = self.song.moves.get(pattern, {}).get(index)
        if old is not None:  # le bouton part de là où son geste l'avait mené
            old = np.clip(rest + np.resize(old, steps * MOVE_RES), 0.0, 1.0)
            self._put(index, PARAMS[index].from_norm(float(old[int(self._turn(index) * MOVE_RES) % len(old)])))
        self._loops[index] = Loop(pattern, steps, rest, old)
        self._letting_go.discard(index)
        self.engine.HOLD[index] = 1
        self._follow_hand(index)

    def _follow_hand(self, index: int) -> None:
        take = self._loops.get(index)
        if take is None:
            return None
        at = self._turn(index)
        if (
            not self.engine.playing
            or self._mover(index)[0] != take.pattern
            or (take.points and at < take.points[-1][0])
        ):
            return self._close_loop(index)
        take.points.append((at, self.rest(index)))
        return None

    def _close_loop(self, index: int) -> None:
        take = self._loops.pop(index)
        self._letting_go.add(index)
        if not take.moved:  # un simple appui : rien n'a changé
            self._put(index, PARAMS[index].from_norm(take.rest))
            self._unpublished = True
            return
        moves = self.song.moves.setdefault(take.pattern, {})
        if index not in moves and len(moves) >= N_MOVES:
            self.hint.emit(tr("Un motif garde {n} gestes au plus : effaces-en un d'abord", n=N_MOVES))
        else:
            moves[index] = take.closed()
        self.song_changed()

    def drop_gestures(self, indexes: Iterable[int] | None = None) -> None:
        """Arrête des gestes du motif affiché, ou tous. Les boutons restent où ils sont."""
        for index in self._loops.keys() & set(self._loops if indexes is None else indexes):
            self._put(index, PARAMS[index].from_norm(self._loops.pop(index).rest))
            self._letting_go.add(index)
        for index in list(self.gestures() if indexes is None else indexes):
            self.song.moves.get(self._aimed(index), {}).pop(index, None)
        self.song_changed()

    def trace(self, index: int) -> np.ndarray | None:
        """Les positions (0 à 1) par où passe un bouton pendant un tour du motif, ou None s'il ne bouge pas."""
        take = self._loops.get(index)
        if take is not None and take.points:
            return np.clip(take.closed() + take.points[-1][1], 0.0, 1.0)
        y = self.gestures().get(index)
        return None if y is None else np.clip(self.rest(index) + y, 0.0, 1.0)

    def phase(self, index: int, steps: float) -> float | None:
        """Où en est le geste de ce bouton dans un tour de tant de pas, de 0 à 1 ; None si son motif ne joue pas."""
        if not self.engine.playing or self.engine.clock < 0 or self._mover(index)[0] != self._aimed(index):
            return None
        return self._turn(index) % steps / steps

    def sounding(self, index: int) -> float:
        """La valeur entendue en ce moment, geste et macros compris."""
        looped = index in self.gestures() and index not in self._loops and self.phase(index, 1) is not None
        value = float(self.engine.NOW[index]) if looped else self.shown(index)
        if self.linking is not None or not (push := self.push(index)):
            return value
        return PARAMS[index].from_norm(PARAMS[index].to_norm(value) + push)

    def is_making(self, index: int) -> bool:
        """Un geste est-il en train de s'enregistrer sur ce bouton ?"""
        return index in self._loops

    # --- revenir au son de départ ---
    def mark(self, tracks: Iterable[int]) -> None:
        """Retient le son de ces lignes : c'est là que « Revenir » ramènera."""
        for t in tracks:
            self._starts[t] = sounds.read(self.P, t), self.song.goals.get(t)

    @staticmethod
    def _line(track: int) -> set[int]:
        """Tous les réglages d'une ligne, son fondu compris."""
        return {*settings_of(track), morph_of(track)}

    def go_back(self, track: int) -> None:
        """Rend à une ligne le son retenu, et arrête les gestes faits depuis."""
        if track in self._starts:
            self.checkpoint()
            values, goal = self._starts[track]
            sounds.write(self.P, track, values)
            self.P[morph_of(track)] = 0.0
            self._set_goal(track, goal)
            self.drop_gestures(self._line(track))
            self.reloaded.emit()

    # --- les macros ---
    def push(self, index: int) -> float:
        """De combien les macros poussent ce bouton en ce moment, en part de sa course."""
        return sum(x * self.sounding(MACRO0 + k) for k, x in self._links.get(index, ()))

    def reach(self, index: int) -> float | None:
        """De combien elles le poussent quand elles sont à fond ; None si aucune ne le pousse."""
        return sum(x for _, x in self._links[index]) if index in self._links else None

    def pushed_by(self, index: int) -> list[int]:
        """Les macros qui poussent ce bouton."""
        return [k for k, _ in self._links.get(index, ())]

    def link(self, k: int | None) -> None:
        """Ouvre le réglage d'une macro : elle va à fond, et chaque bouton qu'on tourne lui est lié jusque-là. None : on
        a fini."""
        if self.linking is not None:
            self.P[MACRO0 + self.linking] = self._before_link
        self.linking = None if k == self.linking else k
        if self.linking is not None:
            self.unpick()
            self._before_link = float(self.P[MACRO0 + self.linking])
            self.P[MACRO0 + self.linking] = 1.0
        self.reloaded.emit()

    def _link(self, index: int, value: float | None) -> None:
        """Lie un bouton à la macro ouverte, de sa position à cette valeur ; None : le délie."""
        mine = self.linking
        if mine is None:
            return
        name, links = self.macro(mine)
        links = {i: x for i, x in links.items() if i != index}
        if value is not None:
            others = sum(x * self.sounding(MACRO0 + k) for k, x in self._links.get(index, ()) if k != mine)
            x = min(1.0, max(-1.0, PARAMS[index].to_norm(value) - self.rest(index) - others))
            if abs(x) > 0.004:
                links[index] = x
        self._set_macro(mine, name, links)

    def macro(self, k: int) -> tuple[str, dict[int, float]]:
        """Le nom d'une macro, et les boutons qu'elle pousse."""
        return self.song.macros.get(k, ("", {}))

    def _set_macro(self, k: int, name: str, links: dict[int, float]) -> None:
        if name or links:
            self.song.macros[k] = name, links
        else:
            self.song.macros.pop(k, None)
        self._pose_links()
        self.edited.emit()

    def name_macro(self, k: int, name: str) -> None:
        """Donne un nom à une macro."""
        self.checkpoint()
        self._set_macro(k, name, self.macro(k)[1])
        self.reloaded.emit()

    def clear_macro(self, k: int) -> None:
        """Délie tous ses boutons ; ils restent où ils sont."""
        self.checkpoint()
        self._set_macro(k, self.macro(k)[0], {})
        self.reloaded.emit()

    def macro_name(self, k: int) -> str:
        """Son nom : celui qu'on lui a donné, sinon ce qu'elle pousse."""
        name, links = self.macro(k)
        if name or not links:
            return name or tr("Macro {n}", n=k + 1)
        first = PARAMS[max(links, key=lambda i: abs(links[i]))].label
        return first if len(links) == 1 else f"{first} + {len(links) - 1}"

    def _pose_links(self) -> None:
        self.engine.LINK[:] = self.song.link_table()
        self._links = {}
        for k, (_, links) in self.song.macros.items():
            for index, x in links.items():
                self._links.setdefault(index, []).append((k, x))

    # --- le fondu vers un second son ---
    def _plain(self, index: int) -> bool:
        """Le morceau enregistre ou rejoue ce bouton : c'est le premier son qu'il retient, avant le fondu."""
        return index in self._takes or (self.song_playing and (self.recording or index in self.song.lanes))

    def fade(self, index: int) -> tuple[float, float] | None:
        """Ce que le fondu fait à ce bouton : (sa force, la position dans le second son), ou None."""
        track = LINE_OF.get(index)
        if track is None or track not in self.song.goals or track in self._auditions or self._plain(index):
            return None
        goal, f = self.song.goals[track][1].get(index), self.sounding(morph_of(track))
        return None if goal is None or f <= 0 else (f, goal)

    def _under(self, index: int, value: float) -> float:
        """Le réglage du premier son qui, fondu compris, donne cette valeur."""
        q, track = PARAMS[index], LINE_OF.get(index)
        goal = self.song.goals[track][1].get(index) if track in self.song.goals else None
        if track is None or goal is None:
            return value
        f = self.sounding(morph_of(track))
        if f <= 0 or f >= 1 or q.curve == "int":
            return value
        return q.from_norm(min(1.0, max(0.0, (q.to_norm(value) - f * goal) / (1 - f))))

    def _put(self, index: int, value: float) -> None:
        """Donne à un bouton la valeur entendue. Pendant un fondu, c'est le son le plus proche qui change."""
        fade, q = self.fade(index), PARAMS[index]
        if fade is None:
            self.P[index] = value
        elif fade[0] < 0.5:
            self.P[index] = self._under(index, value)
        else:
            (f, _), x = fade, q.to_norm(value)
            if q.curve != "int":
                x = min(1.0, max(0.0, (x - (1 - f) * q.to_norm(float(self.P[index]))) / f))
            name, goal = self.song.goals[LINE_OF[index]]
            self.song.goals[LINE_OF[index]] = name, goal | {index: x}
            self.engine.GOAL[index] = x

    def _pose_goals(self) -> None:
        self.engine.GOAL[:] = self.song.goal_table()

    def _set_goal(self, track: int, goal: tuple | None) -> None:
        if goal is None:
            self.song.goals.pop(track, None)
        else:
            self.song.goals[track] = goal
        self._pose_goals()

    def _heard(self, track: int) -> dict[str, float]:
        """Le son de cette ligne tel qu'on l'entend, fondu compris, sans les gestes."""
        values = self.P.copy()
        for i in settings_of(track):
            values[i] = PARAMS[i].from_norm(self.rest(i))
        return sounds.read(values, track)

    def _as_goal(self, track: int, values: dict[str, float]) -> dict[int, float]:
        params = self.P.copy()
        sounds.write(params, track, values)
        return {i: PARAMS[i].to_norm(float(params[i])) for i in settings_of(track)}

    def goal_name(self, track: int) -> str:
        """Le nom du second son de cette ligne ; vide s'il n'y en a pas."""
        return self.song.goals[track][0] if track in self.song.goals else ""

    def use_goal(self, track: int, name: str) -> None:
        """Choisit le second son dans la bibliothèque. Lève ValueError s'il est illisible."""
        values, _ = sounds.load(kind_of(track), name)
        self.checkpoint()
        self._set_goal(track, (name, self._as_goal(track, values)))
        self._goal_changed(track)

    def hold_goal(self, track: int) -> None:
        """Le son qu'on entend devient le second son. Le fondu y est déjà : rien ne saute à l'oreille."""
        self.checkpoint()
        goal, faded = self._as_goal(track, self._heard(track)), self.P[morph_of(track)] > 0
        self._set_goal(track, (sounds.HERE, goal))
        self.P[morph_of(track)] = 1.0 if faded else 0.0
        self._goal_changed(track)

    def drop_goal(self, track: int) -> None:
        """Enlève le second son ; le fondu revient au premier."""
        self.checkpoint()
        self._set_goal(track, None)
        self.P[morph_of(track)] = 0.0
        self.drop_gestures([morph_of(track)])
        self._goal_changed(track)

    def _goal_changed(self, track: int) -> None:
        self.mark([track])
        self._unpublished = True
        self.reloaded.emit()
        self.edited.emit()

    def audition(self, track: int, values: dict[str, float] | None) -> None:
        """Fait entendre un son sans le choisir ; None : le son d'avant revient."""
        if track in self._auditions:
            sounds.write(self.P, track, self._auditions.pop(track))
            self._pose_goals()
        if values is not None:
            self._auditions[track] = sounds.read(self.P, track)
            sounds.write(self.P, track, values)
            if track in LINES:
                self.engine.GOAL[list(settings_of(track))] = -1.0

    # --- les sons des instruments ---
    def _pose_sounds(self) -> None:
        """Donne au moteur les sons qui ont changé."""
        for i, sound in enumerate(self.pads.sounds):
            key = sound.id if sound else None
            if key != self._posed[i]:
                self._posed[i] = key
                self.engine.set_sound(i, sound.data if sound else None)

    def use_sound(self, track: int, name: str) -> None:
        """Donne à la piste un son de la bibliothèque. Lève ValueError s'il est illisible."""
        values, kit = sounds.load(kind_of(track), name)
        self.checkpoint()
        sounds.write(self.P, track, values)
        if kit is not None:
            self.pads = kit
            self._pose_sounds()
        self.names[track] = (name, values)
        self.mark([track] if track in (*BASSES, *SYNTHS) else [])
        self.reloaded.emit()
        self.pads_changed.emit()
        self.edited.emit()

    def save_sound(self, track: int, name: str) -> str:
        """Garde le son qu'on entend sous ce nom. Rend le nom retenu, débarrassé de ce qu'un fichier refuse."""
        name = sounds.clean_name(name)
        melodic = track in LINES
        values = self._heard(track) if melodic else sounds.read(self.P, track)
        sounds.save(kind_of(track), name, values, self.pads)
        if not melodic or not self.P[morph_of(track)]:  # un son pris au milieu d'un fondu n'est pas le premier
            self.names[track] = (name, values)
        self.mark([track] if track in (*BASSES, *SYNTHS) else [])
        self.reloaded.emit()
        return name

    def sound_name(self, track: int, search: bool = False) -> tuple[str, bool]:
        """Le nom du son que joue la piste, et s'il est resté tel quel. `search` : essaie aussi les sons fournis."""
        kind, (name, values) = kind_of(track), self.names.get(track, ("", None))
        if kind == "pads":
            return name, True
        if values is not None and sounds.plays(self.P, track, values):
            return name, True
        if search:
            for other in sounds.FACTORY[kind]:
                if sounds.plays(self.P, track, sounds.factory(kind, other)):
                    self.names[track] = (other, sounds.factory(kind, other))
                    return other, True
        return name, False
