"""Le partenaire, côté fenêtre : il écoute une ligne, écrite ou jouée à la main, et une basse lui répond.

Il joue comme une piste lancée séparément, dans un motif vide qui lui sert de brouillon : aucune note du projet n'est
touchée. Il y écrit au fil de la lecture, toujours quelques pas devant le son.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .. import params as p
from .. import project
from ..duet import DUEL, REPLY, TURNS, Bar, Heard, Note, Taste, answer, held_for, silence
from ..places import CMD
from ..words import tr

if TYPE_CHECKING:
    from .model import Model

LEADS = (p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2)  # les lignes qu'il sait écouter
ROOM = 2 * p.N_STEPS  # pas : son brouillon tourne sur deux mesures, il réécrit celle qui vient de passer
SAFE = 2  # pas : le moteur lit encore celui qui joue, et la liaison de celui d'avant
AHEAD = 4  # pas : la mesure suivante se prépare un temps avant la barre
KEPT = 8  # mesures dont il se souvient
LONGEST = p.N_STEPS  # pas : une note tenue plus longtemps ne lui apprend rien de plus
TWO_OCTAVES = 24  # un synthé joue bien plus haut qu'une basse
DARK = {"wave": None, "cutoff": 1.35, "reso": 0.95, "decay": 0.75, "drive": 0.8}  # son son, d'après celui de la ligne


class Partner:
    """Qui écoute quoi, et ce qui lui répond."""

    def __init__(self, model: Model) -> None:
        self.model, self.engine = model, model.engine
        self.mode, self.lead, self.taste = REPLY, p.T_BASS, Taste()
        self.home: int | None = None  # le motif où il écrit ; None : il se tait
        self.speaking = False  # c'est à lui de jouer, en ce moment
        self.idea = 0  # chaque nouvelle idée change toutes ses réponses
        self._hand: dict[int, Note] = {}  # ce que la main a joué sur la ligne écoutée, pas par pas
        self._down: dict[tuple, int] = {}  # les notes qu'elle tient, et leur premier pas
        self._turns: dict[int, tuple[int, int]] = {}  # à chaque mesure, le motif de la ligne et le pas où il a commencé
        self._made: dict[int, Bar] = {}  # ses dernières mesures
        self._phrase: dict[int, Bar] = {}  # la dernière phrase entendue, mesure par mesure
        self._seen: tuple = ()  # ce d'après quoi il a écrit la dernière fois
        self._cutting = False  # il a fait taire la ligne pour répondre
        self._left: list[tuple[int, int]] = []  # ses brouillons, qu'il efface dès que le son ne les lit plus

    # --- l'inviter, le renvoyer ---
    @property
    def on(self) -> bool:
        """Est-il là ?"""
        return self.home is not None

    @property
    def voice(self) -> int:
        """La basse qui joue ses réponses : celle qu'il n'écoute pas."""
        return p.T_BASS if self.lead == p.T_BASS2 else p.T_BASS2

    @property
    def waits(self) -> bool:
        """Attend-il la barre pour commencer ?"""
        return self.on and self.engine.playing and not self._begun()

    def _begun(self) -> bool:
        return self.home is not None and int(self.engine.X[p.X_ALONE + self.voice]) == self.home + 1

    def toggle(self) -> None:
        """L'invite, ou le renvoie."""
        if self.on:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        """Il commence à la prochaine barre."""
        m, home = self.model, self._free()
        if self.engine.song_mode:
            m.hint.emit(tr("Le partenaire joue avec les motifs : repasse du morceau au motif"))
            return
        if home is None:
            m.hint.emit(tr("Il faut un motif vide au partenaire : vides-en un, il te le rendra"))
            return
        if m.will_be_cut(self.voice):
            m.cut({self.voice: False}, later=False)
        self.home, self._seen = home, ()
        project.set_length(m.PAT[home, self.voice], ROOM)
        self.tick()
        self.engine.launch(self.voice, home)
        m.show_again()

    def stop(self) -> None:
        """Il se tait à la prochaine barre, et la basse reprend ce qu'elle jouait."""
        if self.home is None:
            return
        self._cut(False)
        if self.engine.alone(self.voice) == self.home:
            self.engine.launch(self.voice, None)
        self._left.append((self.home, self.voice))
        self._leave()
        self.model.show_again()

    def forget(self) -> None:
        """Un autre projet prend la place : son brouillon ne lui appartient plus."""
        if self.home is not None:
            self.engine.launch(self.voice, None)
        self._cutting = False
        self._left.clear()
        self._leave()

    def _leave(self) -> None:
        self.home, self.speaking = None, False
        self._made.clear()
        self._phrase.clear()

    def _free(self) -> int | None:
        """Un motif que rien n'utilise, en partant du dernier."""
        song, used = self.model.song, project.used(self.model.PAT).any(axis=1)
        taken = {self.model.pattern, *self.engine.apart.values(), *song.moves, *song.chain[: song.size].tolist()}
        return next((n for n in reversed(range(p.N_PATTERNS)) if not used[n] and n not in taken), None)

    # --- ce qui n'est pas au projet ---
    def lent(self) -> list[tuple[int, int]]:
        """Ses brouillons : ni enregistrés, ni retenus pour l'annulation."""
        return self._left + ([] if self.home is None else [(self.home, self.voice)])

    def unmute(self, params: np.ndarray) -> None:
        """Dans ce qui s'enregistre, la ligne qu'il a fait taire pour répondre n'est pas coupée."""
        if self._cutting or self.engine.CTL[p.C_MUTES + self.lead] == 1:
            params[p.MUTE0 + self.lead] = 0.0

    def restored(self) -> None:
        """Les motifs viennent d'être remplacés. Si le sien ne l'est plus, il s'en va sans y toucher."""
        used = project.used(self.model.PAT)
        self._left = [(n, row) for n, row in self._left if not used[n].any()]
        if self.home is not None:
            if used[self.home].any():
                self.forget()
            else:
                project.set_length(self.model.PAT[self.home, self.voice], ROOM)
                self._write(self._now(), 1)  # son brouillon vient d'être effacé : il reprend au plus près

    def _sweep(self) -> None:
        """Efface les brouillons que le son ne lit plus."""
        for home, row in list(self._left):
            if not self.engine.playing or int(self.engine.X[p.X_ALONE + row]) != home + 1:
                project.blank(self.model.PAT[home, row], row)
                self._left.remove((home, row))
                self.model.steps_edited.emit()

    # --- ses manières ---
    def choose(self, mode: int) -> None:
        """Change sa façon de répondre."""
        self.mode = mode

    def listen_to(self, lead: int) -> None:
        """Écoute une autre ligne. S'il jouait sur elle, il change de basse."""
        was, voice = self.on, self.voice
        self._cut(False)
        moves = (p.T_BASS if lead == p.T_BASS2 else p.T_BASS2) != voice
        if moves:
            self.stop()
        self.lead = lead
        self._hand.clear()
        self._turns.clear()
        self._phrase.clear()
        if was and moves:
            self.start()

    def think_again(self) -> None:
        """Une autre idée, tout de suite."""
        self.idea += 1

    def dress(self) -> None:
        """Lui donne un son de 303 qui se distingue de celui de la ligne : l'autre onde, plus court, un peu plus ouvert."""
        m, voice = self.model, self.voice
        m.unpick()
        m.checkpoint()
        for i in p.settings_of(voice):
            first = p.PARAMS[i - p.offset(voice)]
            name, own = first.key.split(".")[1], self.lead in p.BASSES
            if name == "level":
                continue
            value = m.shown(first.index + p.offset(self.lead)) if own else first.default
            if name == "wave":
                value = 1.0 - value
            elif (by := DARK.get(name)) is not None:
                value = min(first.hi, max(first.lo, value * by))
            m.P[i] = value
        m.P[p.morph_of(voice)] = 0.0
        m.names.pop(voice, None)
        m.reloaded.emit()
        m.edited.emit()

    # --- ce qu'il entend ---
    def hear(self, row: int, notes: tuple, vel: int, ago: float = 0.0) -> None:
        """La main joue. `ago` : depuis combien de secondes la note sonne déjà."""
        if self.on and row == self.lead and self.engine.playing and self.engine.clock >= 0:
            n = max(0, round(self.model.recorder.heard() - ago * float(self.model.P[p.G_TEMPO]) / 15.0))
            self._hand[n] = Note(max(notes), vel)
            self._down[row, notes] = n

    def let_go(self, row: int, notes: tuple) -> None:
        """La main lâche : il sait maintenant combien de temps la note a duré."""
        first = self._down.pop((row, notes), None)
        if first is None or first not in self._hand:
            return
        for n in range(first + 1, min(first + LONGEST, round(self.model.recorder.heard()))):
            if n in self._hand:
                break
            self._hand[n - 1] = self._hand[n - 1]._replace(tie=True)
            self._hand[n] = self._hand[first]._replace(vel=1, tie=False)

    def _where(self, bar: int, now: int) -> tuple[int, int]:
        """Le motif de la ligne à cette mesure, et le pas où il a commencé ; pour la suivante, celui qui est prévu."""
        if bar in self._turns:
            return self._turns[bar]
        soon = self.model.of(self.lead)
        if now < 0:
            return soon, 0
        playing = self.engine.plays(self.lead)
        return (soon, bar * p.N_STEPS) if soon != playing[0] and not self.engine.patient else playing

    def _line(self, bar: int, now: int) -> Bar:
        """Ce que la ligne joue à cette mesure, écrit ou à la main, transposition comprise."""
        if bar < 0:
            return silence()
        pattern, origin = self._where(bar, now)
        row = self.model.PAT[pattern, self.lead]
        size, out = project.length(row), silence()
        by = self.engine.transposed(self.lead - p.N_DRUMS)[0] - self.engine.transposed(self.voice - p.N_DRUMS)[0]
        by -= TWO_OCTAVES if self.lead in p.SYNTHS else 0
        for s in range(p.N_STEPS):
            n = bar * p.N_STEPS + s
            cell = row[(n - origin) % size]
            if x := self._hand.get(n):
                out[s] = x._replace(pitch=x.pitch + by)
            elif cell[p.P_VEL] and project.fraction(cell) >= 0.5:  # ce qui joue rarement est un ornement
                out[s] = Note(max(project.notes_of(cell)) + by, int(cell[p.P_VEL]), bool(cell[p.P_TIE]))
        return out

    def _form(self, pattern: int) -> tuple[int, int]:
        """Combien de mesures dure une phrase, et au bout de combien tout recommence."""
        row = self.model.PAT[pattern, self.lead]
        pages = -(-project.length(row) // p.N_STEPS) if self._written(pattern) else 1
        span = min(2, pages)
        return span, 2 * span if self.mode in TURNS else pages

    def _written(self, pattern: int) -> bool:
        """La ligne a-t-elle des notes écrites dans ce motif ?"""
        return bool(project.used(self.model.PAT[pattern, self.lead : self.lead + 1]).any())

    def _answers(self, bar: int, now: int) -> bool:
        """Est-ce son tour ?"""
        pattern, origin = self._where(bar, now)
        return self.mode not in TURNS or (bar - origin // p.N_STEPS) // self._form(pattern)[0] % 2 == 1

    # --- ce qu'il répond ---
    def _plan(self, bar: int, now: int) -> Bar:
        """Sa réponse pour cette mesure."""
        if not self._answers(bar, now):
            return silence()
        m, (pattern, origin) = self.model, self._where(bar, now)
        span, cycle = self._form(pattern)
        since = bar - origin // p.N_STEPS
        part, back = since % span, span if self.mode in TURNS else 1
        before = self._line(bar - back, now)
        if any(before):
            self._phrase[part] = before
        elif self.mode in TURNS:  # la ligne s'est tue : il reprend la dernière phrase entendue
            before = self._phrase.get(part, before)
        tonic, scale = m.key
        shift = self.engine.transposed(self.lead - p.N_DRUMS)[0] - self.engine.transposed(self.voice - p.N_DRUMS)[0]
        heard = Heard(before, self._line(bar, now), ((tonic + shift) % 12, scale), part == span - 1)
        hold = held_for(self.taste.freedom)
        seed = f"{self.idea}/{since // cycle // hold if hold else 0}/{since % cycle}"
        return answer(self.mode, heard, self.taste, seed, project.NOTE_RANGE[self.voice])

    def _now(self) -> int:
        """Le pas qui joue, compté depuis le départ ; -1 à l'arrêt."""
        e = self.engine
        return int(e.clock) if e.playing and e.clock >= 0 else -1

    def _write(self, now: int, margin: int = SAFE) -> None:
        """Écrit ses prochains pas, jamais ceux que le moteur est en train de lire."""
        assert self.home is not None  # noqa: S101 (`tick` vient de le vérifier)
        row = self.model.PAT[self.home, self.voice]
        first = 0 if now < 0 else now + margin
        start = 0 if now < 0 else (now // p.N_STEPS + 1) * p.N_STEPS
        if now >= 0 and self._begun():
            start = self.engine.plays(self.voice)[1]
        before = row.copy()
        for bar in range(first // p.N_STEPS, max(0, now + AHEAD) // p.N_STEPS + 1):
            line = self._made[bar] = self._plan(bar, now)
            for n in range(max(first, start, bar * p.N_STEPS), (bar + 1) * p.N_STEPS):
                self._put(row[(n - start) % ROOM], line[n % p.N_STEPS])
        self._made = {b: line for b, line in self._made.items() if b > now // p.N_STEPS - KEPT}
        if not np.array_equal(before, row):
            self.model.steps_edited.emit()

    @staticmethod
    def _put(cell: np.ndarray, x: Note | None) -> None:
        project.wipe(cell)
        if x:
            cell[p.P_NOTE], cell[p.P_TIE], cell[p.P_VEL] = x.pitch, x.tie, x.vel

    # --- le temps qui passe ---
    def tick(self) -> None:
        """À chaque tour de l'écran : écoute, et écrit la suite."""
        e, m = self.engine, self.model
        self._sweep()
        if self.home is None:
            return
        if self._seen and (e.alone(self.voice) != self.home or m.pattern == self.home):
            self.stop()  # on a repris sa piste, ou choisi son motif
            return
        if e.song_mode:
            self._cut(False)
            return
        now = self._now()
        bar = now // p.N_STEPS
        if now < 0:
            self._hand.clear()
            self._turns.clear()
            self._cut(False)
        elif bar not in self._turns:
            self._turns = {b: w for b, w in self._turns.items() if b > bar - KEPT} | {bar: e.plays(self.lead)}
            self._hand = {n: x for n, x in self._hand.items() if n >= (bar - KEPT) * p.N_STEPS}
        written = b"" if now >= 0 else m.PAT[m.of(self.lead), self.lead].tobytes()
        seen = (now, self.mode, self.lead, self.taste, self.idea, written)
        if seen != self._seen:
            self._seen = seen
            self._write(now)
        self.speaking = self._begun() and now >= 0 and any(self._made.get(bar, ()))
        if now >= 0 and (now + AHEAD) // p.N_STEPS > bar:
            turn = self.mode == DUEL and self._answers(bar + 1, now) and self._written(self._where(bar + 1, now)[0])
            self._cut(turn and (self._begun() or not e.patient))

    def _cut(self, on: bool) -> None:
        """En duel, la ligne se tait à la barre pendant qu'il répond, puis revient. Si elle l'était déjà, il n'y touche pas."""
        e, track = self.engine, self.lead
        code, muted = p.C_MUTES + track, bool(e.P[p.MUTE0 + track])
        if on == self._cutting or (on and (muted or e.CTL[code])):
            return
        self._cutting = on
        e.CTL[code] = 2 if on else int(muted)
        if not e.playing:  # il n'y a pas de barre à attendre
            e.P[p.MUTE0 + track], e.CTL[code] = 0.0, 0

    # --- garder ce qu'il a trouvé ---
    def keep(self) -> bool:
        """Écrit sa réponse dans le motif affiché, puis s'en va. En duel, la ligne garde aussi ses silences."""
        m = self.model
        if not self.on:
            m.hint.emit(tr("Le partenaire n'est pas là : invite-le d'abord"))
            return False
        now = self._now()
        pattern, origin = self._where(max(0, now) // p.N_STEPS, now)
        span, cycle = self._form(pattern)
        bar = max(0, now) // p.N_STEPS
        start = bar - (bar - origin // p.N_STEPS) % cycle
        lines = [
            self._made.get(b) or self._made.get(b - cycle) or self._plan(b, now) for b in range(start, start + cycle)
        ]
        if not any(any(line) for line in lines):
            m.hint.emit(tr("Rien à garder : le partenaire n'a encore rien répondu"))
            return False
        m.checkpoint()
        row = m.PAT[m.pattern, self.voice]
        project.blank(row, self.voice)
        project.set_length(row, cycle * p.N_STEPS)
        for s, x in enumerate(x for line in lines for x in line):
            self._put(row[s], x)
        if self.mode == DUEL and self._written(pattern):
            self._leave_room(pattern, span, cycle)
        self.stop()
        m.edited.emit()
        m.hint.emit(
            tr("Réponse gardée dans le motif {n}, sur la basse   ({cmd}+Z pour revenir)", n=m.pattern + 1, cmd=CMD)
        )
        return True

    def _leave_room(self, pattern: int, span: int, cycle: int) -> None:
        """La ligne s'allonge autant que l'échange, et se tait quand on lui répond."""
        row = self.model.PAT[pattern, self.lead]
        size, long = project.length(row), cycle * p.N_STEPS
        row[:long] = row[np.arange(long) % size].copy()
        row[:, p.P_LEN] = 0
        project.set_length(row, long)
        for s in range(0, long, p.N_STEPS):
            if s // p.N_STEPS // span % 2:
                project.wipe(row[s : s + p.N_STEPS])
                row[s - 1, p.P_TIE] = 0


__all__ = ["LEADS", "Partner"]
