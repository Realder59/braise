"""Prendre un son et le travailler : reprendre ce qui vient de jouer, enregistrer, découper, retourner, étirer.

Tout finit sur un pad du second jeu, et s'annule. Ce qui demande du temps se calcule à côté : la lecture continue.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

import numpy as np

from .. import loops, pads, project
from .. import params as p
from ..ear import allowed
from ..places import CMD, log
from ..stretch import stretch
from ..tape import ALL, DRUM_KIT, LONGEST, SOUND, TAPE_OF, Tape, trimmed
from ..words import Words, comma, known, tr

if TYPE_CHECKING:
    from .model import Model

BARS = (1, 2, 4, 8)  # ce qu'on reprend d'un geste, en mesures
SOURCES = Words("Tout", "Batterie", "Basse 1", "Basse 2", "Synthé 1", "Synthé 2", "Pads", "Entrée")
LINES = {2: p.T_BASS, 3: p.T_BASS2, 4: p.T_SYNTH, 5: p.T_SYNTH2}  # celles qui ont leur écho et leur réverb
TAPES = (ALL, DRUM_KIT, *(TAPE_OF[t] for t in LINES.values()), TAPE_OF[p.T_PADS])
INPUT = len(TAPES)  # la dernière source : le micro ou la prise ligne
SENDS = {"delay": p.A_DELAY, "reverb": p.A_REVERB}
CLOSE = 0.25  # part de mesure : un appui un peu en retard vaut encore pour la barre qui vient de passer
LATE = 0.15  # secondes à attendre, le temps que l'entrée livre ce qu'on a joué
LOUD, MOST = 0.9, 30.0  # la crête où l'on amène l'entrée, et de combien on peut la monter pour y arriver
FULL = "Il n'y a plus de pad libre : enlève un son, ou prends un autre pad"
known(FULL)


@dataclass
class Take:
    """Un enregistrement en cours. Ses instants sont ceux de la bande."""

    owner: object  # le projet pour lequel on enregistre
    asked: int  # quand on l'a demandé
    since: int  # la première barre qui compte : un appui un peu en retard vaut pour celle qui vient de passer
    free: bool  # la lecture est arrêtée : rien ne le cale
    began: int | None = None
    until: int | None = None  # quand on a demandé d'arrêter
    end: int | None = None


class Sampling:
    """Les gestes qui font un son d'un autre, et ce qui s'enregistre."""

    def __init__(self, model: Model) -> None:
        self.model, self.engine = model, model.engine
        self.tape = Tape(model.engine.shared)
        self.source = 0  # rang dans SOURCES
        self.bars = 2  # le dernier nombre de mesures repris
        self.input = ""  # l'entrée voulue ; vide : celle de l'ordinateur
        self.inputs: list[str] = []
        self.take: Take | None = None
        self.placing = True  # une boucle découpée se rejoue aussitôt dans le motif
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="sons")
        self.work: tuple[Future, Callable[[Any], None]] | None = None

    # --- à chaque tour de l'écran ---
    def tick(self) -> None:
        """Suit l'enregistrement, et pose ce qui vient d'être calculé."""
        if self.take is not None:
            self._follow(self.take)
        if self.work is not None and self.work[0].done():
            (made, then), self.work = self.work, None
            try:
                then(made.result())
            except (ValueError, OSError, MemoryError) as e:
                log.exception("un son n'a pas pu être travaillé")
                self._say(tr("Impossible de travailler ce son : {error}", error=e))

    @property
    def busy(self) -> bool:
        """Un son est-il en train d'être calculé ?"""
        return self.work is not None

    def stop(self) -> None:
        """La fenêtre se ferme."""
        self.take = None
        self.pool.shutdown(wait=True, cancel_futures=True)

    def _say(self, text: str) -> None:
        self.model.hint.emit(text)

    def _later(self, pad: int, work: Callable[[], Any], then: Callable[[Any], None]) -> None:
        """Calcule à côté, puis pose le résultat, si le pad porte toujours le même son."""
        m = self.model
        owner, sound = m.owner, m.pads.sounds[pad]

        def pose(made: Any) -> None:
            if m.owner is owner and m.pads.sounds[pad] is sound:
                then(made)

        self.work = self.pool.submit(work), pose

    # --- ce qu'on reprend ---
    def choose(self, source: int) -> None:
        """Change de source. L'entrée n'écoute que tant qu'elle est choisie."""
        if source == self.source or self.take is not None:
            return
        was, self.source = self.source, source
        if source == INPUT:
            self.engine.order("listen", self.input)
        elif was == INPUT:
            self.engine.order("listen", None)

    def reopen(self) -> None:
        """Le son vient de repartir : s'il était tombé, l'entrée choisie est à rouvrir."""
        if self.source == INPUT and not self.tape.listening:
            self.engine.order("listen", self.input)

    def use_input(self, name: str) -> None:
        """Prend une autre entrée ; vide : celle de l'ordinateur."""
        self.input = name
        if self.source == INPUT:
            self.engine.order("listen", name)

    def heard(self, kind: str, arg: Any) -> None:
        """Ce que dit le processus du son : les entrées qu'il voit, celle qu'il écoute, ou pourquoi il ne peut pas."""
        if kind == "inputs":
            self.inputs = arg
        elif kind == "deaf":
            self.take, self.source = None, 0
            self._say(tr("Impossible d'écouter cette entrée : {error}", error=arg))
        elif allowed() is False:
            self._say(tr("macOS refuse le micro à Braise : Réglages Système, Confidentialité et sécurité, Micro"))
        else:
            self._say(tr("Braise écoute : {device}", device=arg["device"]))

    def target(self) -> int | None:
        """Le pad qui recevra le prochain son : celui qui est choisi s'il est vide, sinon le premier qui l'est."""
        free = self.free()
        return self.model.pad if self.model.pad in free else free[0] if free else None

    def free(self) -> list[int]:
        """Les pads sans son. Un son que le projet n'a pas su relire garde sa place."""
        kit = self.model.pads
        return [i for i in range(p.N_PADS) if kit.sounds[i] is None and i not in kit.lost]

    def ready(self, bars: int) -> bool:
        """Y a-t-il autant de mesures entières à reprendre ?"""
        span = self.tape.last(bars)
        return span is not None and (self.source != INPUT or self.tape.heard_since(span[0]))

    def grab(self, bars: int) -> bool:
        """Reprend les dernières mesures jouées, et les pose sur un pad."""
        self.bars, span = bars, self.tape.last(bars)
        if span is None:
            self._say(tr("Pas encore assez de mesures entières à reprendre : laisse tourner la lecture"))
            return False
        if self.source == INPUT and not self.tape.heard_since(span[0]):
            self._say(tr("L'entrée n'écoutait pas encore au début de ce passage"))
            return False
        return self._keep(self._read(*span), bars)

    def _read(self, a: int, b: int) -> np.ndarray:
        return self.tape.read_input(a, b) if self.source == INPUT else self.tape.read(TAPES[self.source], a, b)

    def _keep(self, x: np.ndarray, bars: int) -> bool:
        """Pose un passage sur un pad, au niveau où il s'entendait. `bars` : 0 s'il n'est pas calé sur des mesures."""
        m, pad, name = self.model, self.target(), SOURCES[self.source]
        if pad is None:
            self._say(tr(FULL))
            return False
        peak = float(np.abs(x).max()) if len(x) else 0.0
        if peak < loops.MUTE:
            self._say(tr("{name} : rien à reprendre, c'était muet", name=name))
            return False
        given = {}
        if self.source == INPUT:
            x = x * min(MOST, LOUD / peak)
        else:
            x, _ = loops.full(x)
            given[p.A_LEVEL] = loops.level_for(peak)
        if self.source in LINES:  # son écho et sa réverb ne sont pas sur la bande : le pad les refera
            line = p.TRACKS[LINES[self.source]]
            given |= {k: float(m.shown(p.BY_KEY[f"{line}.{what}"].index)) for what, k in SENDS.items()}
        said = tr("{name}, {n} mes.", name=name, n=bars) if bars else tr("{name}, prise", name=name)
        sound = pads.make(said, x, 4.0 * bars)
        m.checkpoint()
        self._dress(pad, given)
        self._pose({pad: sound})
        self._say(tr("{name} : sur le pad {n}   ({cmd}+Z pour revenir)", name=said, n=pad + 1, cmd=CMD))
        return True

    def _dress(self, pad: int, given: dict[int, float]) -> None:
        """Les réglages d'un pad tout neuf, sauf ceux-ci."""
        base = p.PAD0 + pad * p.PAD_STRIDE
        for k in range(p.PAD_STRIDE):
            self.model.P[base + k] = given.get(k, p.PARAMS[base + k].default)

    def _pose(self, made: dict[int, pads.Sound]) -> None:
        """Pose ces sons, montre le premier, et les range sans faire attendre."""
        m = self.model
        for pad, sound in made.items():
            m.pads.put(pad, sound)
        m.bank, m.pad = 1, next(iter(made))
        self.pool.submit(pads.store, list(made.values()))
        m.pads_ready()

    # --- enregistrer ---
    def record(self) -> None:
        """Commence un enregistrement, ou l'arrête. Pendant la lecture, il va d'une barre à l'autre."""
        m, t = self.model, self.tape
        if self.take is None:
            if self.target() is None:
                self._say(tr(FULL))
                return
            if not t.rate:
                return
            free, now = not self.engine.playing, t.now
            self.take = take = Take(m.owner, now, now if free else now - self._grace(), free)
            if take.free:
                take.began = take.asked
                self._say(tr("J'enregistre : appuie encore pour finir"))
            else:
                self._say(tr("J'enregistre dès la prochaine barre : appuie encore pour finir"))
        elif self.take.began is None:
            self._drop()
        elif self.take.until is None:
            self.take.until = t.now - (0 if self.take.free else self._grace())

    def _drop(self) -> None:
        self.take = None
        self._say(tr("Enregistrement annulé"))

    def _grace(self) -> int:
        """De combien d'échantillons un appui peut être en retard sur la barre."""
        return round(CLOSE * 240.0 / float(self.model.P[p.G_TEMPO]) * self.tape.rate)

    def lasted(self) -> float:
        """Les secondes déjà enregistrées ; négatif si l'on attend la barre."""
        take = self.take
        return -1.0 if take is None or take.began is None else (self.tape.now - take.began) / self.tape.rate

    def _follow(self, take: Take) -> None:
        t = self.tape
        if take.owner is not self.model.owner or t.now < take.asked:  # un autre projet, ou une autre sortie audio
            self._drop()
            return
        longest = round(LONGEST * t.rate / SOUND)
        if take.free and take.began is not None:
            take.end = take.began + longest if take.until is None else min(take.until, take.began + longest)
        elif take.end is None:
            self._follow_bars(take, longest)
        if take.end is not None and take.began is not None:
            ready = take.end + (LATE * t.rate if self.source == INPUT else 0)
            if t.now >= ready:
                self.take = None
                self._finish(take, take.began, take.end)

    def _follow_bars(self, take: Take, longest: int) -> None:
        """Commence et finit sur des barres. Un arrêt de la lecture finit à la dernière mesure entière."""
        for at, tempo in self.tape.marks(take.since):
            if take.began is None:
                if not tempo and at < take.asked:
                    continue  # l'arrêt d'une lecture d'avant
                if not tempo:
                    self._drop()
                    return
                take.began = at
                continue
            if at <= take.began:
                continue
            bar = round(240.0 / tempo * self.tape.rate) if tempo else 0
            if not tempo:
                whole = [b for _, b in self.tape.bars() if b > take.began]
                take.end = whole[-1] if whole else at
                take.free = not whole
            elif (take.until is not None and at >= take.until) or at + bar - take.began > longest:
                take.end = at
            if take.end is not None:
                return

    def _finish(self, take: Take, a: int, b: int) -> None:
        x = self._read(a, b)
        if take.free:
            self._keep(trimmed(x)[:LONGEST], 0)
        else:
            self._keep(x, sum(a <= start < b for start, _ in self.tape.bars()))

    # --- travailler un son ---
    def _sound(self, pad: int) -> tuple[pads.Sound, float, float] | None:
        """Le son d'un pad, et la part qu'on en garde. Dit pourquoi, s'il n'y a rien à travailler."""
        sound, base = self.model.pads.sounds[pad], p.PAD0 + pad * p.PAD_STRIDE
        if sound is None:
            self._say(tr("Ce pad est vide"))
        elif self.busy:
            self._say(tr("Un instant : un son se calcule encore"))
        else:
            return sound, float(self.model.P[base + p.A_START]), float(self.model.P[base + p.A_END])
        return None

    def lasts(self, pad: int) -> float:
        """Combien de temps dure la part gardée d'un son : ce qu'on en sait, sinon ce qu'il dure à ce tempo."""
        sound, base = self.model.pads.sounds[pad], p.PAD0 + pad * p.PAD_STRIDE
        if sound is None:
            return 0.0
        whole = sound.beats or sound.seconds * float(self.model.P[p.G_TEMPO]) / 60.0
        return whole * float(self.model.P[base + p.A_END] - self.model.P[base + p.A_START])

    def turn_round(self, pad: int) -> None:
        """Retourne un son : il se joue à l'envers. Une seconde fois le remet à l'endroit."""
        if (found := self._sound(pad)) is None:
            return
        (sound, a, b), m, base, mark = found, self.model, p.PAD0 + pad * p.PAD_STRIDE, tr(" à l'envers")
        name = sound.name.removesuffix(mark) if sound.name.endswith(mark) else sound.name[: 80 - len(mark)] + mark
        m.unpick()
        m.checkpoint()
        m.P[base + p.A_START], m.P[base + p.A_END] = 1.0 - b, 1.0 - a
        self._pose({pad: pads.make(name, sound.data[::-1], sound.beats)})
        self._say(name)

    def goals(self, pad: int) -> list[float]:
        """Les durées qu'on peut donner à un son, en temps : la plus proche d'abord, puis sa moitié et son double."""
        if self.model.pads.sounds[pad] is None:
            return []
        first = loops.near(self.lasts(pad))
        return [g for g in (first, first / 2, first * 2) if self._size(pad, g) <= LONGEST]

    def _size(self, pad: int, beats: float) -> float:
        """Les échantillons qu'il faut à un son pour que sa part gardée dure tant de temps."""
        v = self.model.P[p.PAD0 + pad * p.PAD_STRIDE :]
        speed = 2.0 ** (
            float(v[p.A_TUNE]) / 12.0
        )  # le bouton Accord le fait aussi aller plus vite : on en tient compte
        return beats * 60.0 / float(self.model.P[p.G_TEMPO]) * SOUND * speed / float(v[p.A_END] - v[p.A_START])

    def stretch(self, pad: int, beats: float) -> None:
        """Étire un son pour que sa part gardée dure tant de temps à ce tempo, sans changer sa hauteur."""
        if (found := self._sound(pad)) is None:
            return
        (sound, a, b), size = found, round(self._size(pad, beats))
        if not SOUND // 50 <= size <= LONGEST:
            self._say(tr("Étiré à ce point, il dépasserait ce que tient un pad"))
            return
        said = tr("{times} à {tempo:.0f} BPM", times=times(beats), tempo=self.model.P[p.G_TEMPO])

        def work() -> tuple[pads.Sound, np.ndarray]:
            first = pads.source_of(sound)
            return first, stretch(first.data, size, loop=(a, b) == (0.0, 1.0))

        def then(made: tuple[pads.Sound, np.ndarray]) -> None:
            first, y = made
            self.model.unpick()
            self.model.checkpoint()
            y = self._tame(pad, y)
            self._pose({pad: pads.make(sound.name, y, beats / (b - a), first.id)})
            self._say(tr("Étiré sur {goal}, sans changer de hauteur", goal=said))

        self._say(tr("J'étire..."))
        self._later(pad, work, then)

    def _tame(self, pad: int, x: np.ndarray) -> np.ndarray:
        """Un son étiré peut dépasser la pleine crête : il redescend, et le niveau du pad compense."""
        level = p.PAD0 + pad * p.PAD_STRIDE + p.A_LEVEL
        peak = float(np.abs(x).max())
        if peak <= 1.0:
            return x
        self.model.P[level] = min(1.0, float(self.model.P[level]) * float(np.sqrt(peak)))
        return x / peak

    def cut(self, pad: int, parts: int = 0) -> None:
        """Découpe la part gardée d'un son en morceaux égaux, ou à ses attaques (0) : un par pad libre."""
        if (found := self._sound(pad)) is None:
            return
        (sound, a, b), room = found, len(self.free()) + 1
        size = len(sound.data)
        x = sound.data[round(a * size) : round(b * size)]
        steps = loops.near(self.lasts(pad)) * p.N_STEPS / 4
        placed, swing = self.placing and 1 <= steps <= p.MAX_STEPS, self._swing()

        def work() -> list[tuple[int, np.ndarray]]:
            edges = loops.even(len(x), parts) if parts else loops.at_attacks(x, room)
            return loops.pieces(x, loops.on_the_grid(edges, steps, swing) if placed else edges, (a, b) == (0.0, 1.0))

        self._say(tr("Je découpe..."))
        self._later(pad, work, partial(self._lay_out, pad, sound.name, len(x) / steps, round(steps) if placed else 0))

    def _swing(self) -> float:
        """De combien le motif retarde un pas sur deux, en part de pas."""
        return 0.66 * float(self.model.P[p.G_SWING])

    def _lay_out(self, pad: int, name: str, long: float, steps: int, made: list[tuple[int, np.ndarray]]) -> None:
        """Pose chaque morceau sur son pad, réglé comme le son entier, et le rejoue dans le motif. `long` : les
        échantillons d'un pas ; `steps` : ceux de la boucle, 0 si elle reste hors du motif."""
        m, free = self.model, [pad, *self.free()]
        if len(made) < 2:
            self._say(tr("Rien à découper : ce son n'a qu'une attaque"))
            return
        if len(made) > len(free):
            self._say(
                tr("Il faut {n} pads libres pour ces morceaux, il en reste {m}", n=len(made) - 1, m=len(free) - 1)
            )
            return
        m.unpick()
        m.checkpoint()
        src = m.P[p.PAD0 + pad * p.PAD_STRIDE :][: p.PAD_STRIDE].copy()
        given = {k: float(v) for k, v in enumerate(src)}
        given |= {p.A_START: 0.0, p.A_END: 1.0, p.A_MODE: float(p.HIT), p.A_GROUP: self._group()}
        there = dict(zip(free, made, strict=False))
        for i in there:
            self._dress(i, given)
        if steps:
            self._place({i: at / long for i, (at, _) in there.items()}, steps)
        self._pose({i: pads.make(f"{k}/{len(made)} {name[:70]}", x) for k, (i, (_, x)) in enumerate(there.items(), 1)})
        said = tr("{n} morceaux, du pad {a} au pad {b}", n=len(made), a=pad + 1, b=list(there)[-1] + 1)
        if self.placing and not steps:
            said = tr("{what} : trop longs pour tenir dans un motif, à toi de les jouer", what=said)
        self._say(said)

    def _group(self) -> float:
        """Un groupe que n'a encore aucun pad : chaque morceau coupera celui d'avant."""
        m = self.model
        used = {int(m.P[p.PAD0 + i * p.PAD_STRIDE + p.A_GROUP]) for i in range(p.N_PADS) if m.pads.sounds[i]}
        return float(next((g for g in range(1, 5) if g not in used), 0))

    def _place(self, where: dict[int, float], steps: int) -> None:
        """Un coup par morceau, là où il tombait dans la boucle ; `where` : le pad, et son pas."""
        m = self.model
        pattern, swing = m.of(p.T_PADS), self._swing()
        for i, at in where.items():
            row = m.PAT[pattern, p.T_PADS + i]
            project.wipe(row)
            project.set_length(row, steps)
            s, shift = loops.step_for(at, swing)
            row[s % steps, p.P_VEL], row[s % steps, p.P_SHIFT] = 1, shift
        m.set_page(m.page)
        m.steps_edited.emit()


def times(beats: float) -> str:
    """Une durée en temps, pour l'écran."""
    if beats == 1:
        return tr("un temps")
    return tr("{n} temps", n=f"{beats:g}") if beats > 1 else tr("{n} de temps", n=comma(f"{beats:g}"))
