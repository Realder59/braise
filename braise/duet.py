"""Le partenaire : ce qu'une seconde 303 répond à la ligne qu'elle écoute.

Rien que des notes, mesure par mesure. Les mêmes oreilles, le même caractère et la même graine donnent toujours la même
réponse : une phrase qui se répète se retient, et rien ne change au hasard pendant qu'on joue. La fenêtre s'en sert dans
`ui/partner.py`.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from .params import N_STEPS
from .scales import SCALES

REPLY, DUEL, ECHO, MIRROR, FILL = range(5)
TURNS = (REPLY, DUEL)  # chacun son tour ; dans les autres, les deux jouent ensemble
DELAYS = (8, 6, 3)  # pas : le retard de l'écho, le premier qui ne retombe pas pile sur la ligne
HARSH = (1, 2, 6, 10, 11)  # demi-tons : les écarts qui grincent quand deux basses sonnent ensemble
HOLDS = ((0.34, 8), (0.67, 4), (1.01, 2))  # plus il est libre, moins il répète la même réponse


class Note(NamedTuple):
    """Un pas joué : sa hauteur, sa force (2 : accent), et s'il glisse vers le suivant."""

    pitch: int
    vel: int = 1
    tie: bool = False


Bar = list[Note | None]
Dice = Callable[[str, int], float]  # un tirage entre 0 et 1, toujours le même pour le même usage et le même pas


@dataclass(frozen=True)
class Taste:
    """Le caractère du partenaire."""

    freedom: float = 0.25  # de 0, il s'en tient à ce qu'il entend, à 1, il n'en fait qu'à sa tête
    talk: float = 0.5  # de 0, presque muet, à 1, bavard ; à la moitié, il joue autant que la ligne
    height: int = 0  # octaves au-dessus ou en dessous de la ligne


@dataclass(frozen=True)
class Heard:
    """Ce qu'il entend."""

    before: Bar  # la mesure à laquelle il répond
    now: Bar  # ce que joue la ligne pendant qu'il répond
    key: tuple[int, str]  # la tonique et la gamme
    last: bool = True  # cette mesure finit sa réponse


def silence() -> Bar:
    """Une mesure où l'on se tait."""
    return [None] * N_STEPS


def held_for(freedom: float) -> int:
    """Combien de fois il redonne la même réponse avant d'en changer ; 0 : il n'en change jamais."""
    return next(count for most, count in HOLDS if freedom < most) if freedom > 0 else 0


def answer(mode: int, heard: Heard, taste: Taste, seed: str, reach: tuple[int, int]) -> Bar:
    """Sa mesure. `reach` : la note la plus grave et la plus aiguë de son instrument."""

    def dice(what: str, step: int) -> float:
        return random.Random(f"{seed}/{what}/{step}").random()  # nosec B311 # noqa: S311 (on tire des notes, pas des secrets)

    line = _WAYS[mode](heard, taste, dice)
    if mode == FILL:
        line = _thin(line, 0.1 + 0.9 * taste.talk, dice)
    else:
        line = _thin(line, 2 * taste.talk, dice)
        line = _thick(line, heard.now if mode not in TURNS else silence(), 2 * taste.talk - 1, dice)
    return _within(_joined(_wander(line, taste.freedom, heard.key, dice)), taste.height, reach)


# --- la gamme -------------------------------------------------------------------------------------
def rank(note: int, key: tuple[int, str]) -> int:
    """Le numéro de cette note dans la gamme, en comptant les octaves."""
    steps = SCALES[key[1]]
    octave, above = divmod(note - key[0], 12)
    return octave * len(steps) + max(k for k, x in enumerate(steps) if x <= above)


def climb(note: int, by: int, key: tuple[int, str]) -> int:
    """La note `by` degrés plus haut. Une note étrangère à la gamme garde son écart avec celle du dessous."""
    steps, k = SCALES[key[1]], rank(note, key)

    def place(i: int) -> int:
        return key[0] + 12 * (i // len(steps)) + steps[i % len(steps)]

    return note - place(k) + place(k + by)


def fifth(key: tuple[int, str]) -> int:
    """La quinte, en degrés de cette gamme."""
    return len(SCALES[key[1]]) // 2 + 1


def _pitches(line: Bar) -> list[int]:
    return [x.pitch for x in line if x]


def _rest(line: Bar, tonic: int) -> int:
    """La note où une phrase se pose : la plus jouée, à toutes les octaves ; à égalité, la tonique. La plus grave d'entre elles."""
    names = [n % 12 for n in _pitches(line)]
    name = max(sorted(set(names)), key=lambda n: (names.count(n), n == tonic % 12))
    return min(n for n in _pitches(line) if n % 12 == name)


# --- ses façons de répondre -----------------------------------------------------------------------
def _reply(heard: Heard, taste: Taste, dice: Dice) -> Bar:
    """Il reprend le rythme de la question, commence comme elle, et revient se poser sur sa note la plus jouée."""
    key, line = heard.key, heard.before
    hits = [s for s, x in enumerate(line) if x]
    if not hits:
        return silence()
    lifts = (2, fifth(key), -3)
    lift = lifts[int(3 * dice("envol", 1))] if dice("envol", 0) < taste.freedom else 0
    if len(set(_pitches(line))) == 1:  # une seule note : la redire ne serait pas répondre
        lift = lift or fifth(key)
    half = len(hits) // 2 if heard.last else len(hits)
    rest = _rest(line, key[0])
    out = silence()
    for j, s in enumerate(hits):
        x = line[s]
        assert x is not None  # noqa: S101 (`hits` ne garde que les pas joués ; mypy ne peut pas le voir)
        by = lift
        if j >= half:
            near = (j - half + 1) / (len(hits) - half)
            by = round((1 - near) * (rank(x.pitch, key) + lift) + near * rank(rest, key)) - rank(x.pitch, key)
        out[s] = x._replace(pitch=climb(x.pitch, by, key))
    if heard.last and (end := out[hits[-1]]):  # même après une note étrangère à la gamme, il finit là
        out[hits[-1]] = end._replace(pitch=rest)
    return out


def _echo(heard: Heard, _taste: Taste, _dice: Dice) -> Bar:
    """Il redit ce qui vient de se jouer, un peu plus tard."""
    both = heard.before + heard.now
    tries = [both[N_STEPS - late : 2 * N_STEPS - late] for late in DELAYS]
    return next((x for x in tries if x != heard.now), tries[-1])


def _mirror(heard: Heard, _taste: Taste, _dice: Dice) -> Bar:
    """Il joue en même temps, et descend quand la ligne monte."""
    key, ranks = heard.key, sorted(rank(n, heard.key) for n in _pitches(heard.now))
    if not ranks:
        return silence()
    middle, out = ranks[0] + ranks[-1], silence()
    alone = fifth(key) if ranks[0] == ranks[-1] else 0
    for s, x in enumerate(heard.now):
        if x:
            by = middle - 2 * rank(x.pitch, key) + alone
            harsh = [k for k in range(3) if (climb(x.pitch, by + k, key) - x.pitch) % 12 not in HARSH]
            out[s] = x._replace(pitch=climb(x.pitch, by + (harsh[0] if harsh else 0), key))
    return out


def _fill(heard: Heard, _taste: Taste, dice: Dice) -> Bar:
    """Il ne joue que là où la ligne se tait, avec les notes qui l'entourent."""
    out, last = silence(), next((x for x in reversed(heard.before) if x), None)
    for s, x in enumerate(heard.now):
        last = x or last
        if x is None:
            after = next((y for y in heard.now[s:] if y), last)
            near = after if dice("vers", s) < 0.35 else last or after
            if near:
                up = 12 if dice("saut", s) < 0.2 else 0
                strong = s % 4 == 2 and dice("appui", s) < 0.4
                out[s] = Note(near.pitch + up, 2 if strong else 1, dice("lien", s) < 0.25)
    return out


_WAYS: dict[int, Callable[[Heard, Taste, Dice], Bar]] = {
    REPLY: _reply,
    DUEL: _reply,
    ECHO: _echo,
    MIRROR: _mirror,
    FILL: _fill,
}


# --- ce que son caractère y change ----------------------------------------------------------------
def _thin(line: Bar, share: float, dice: Dice) -> Bar:
    """Ne garde que cette part des notes : les accents et les temps forts d'abord, et toujours la première."""
    hits = [s for s, x in enumerate(line) if x]
    if share >= 1.0 or not hits:
        return line

    def weight(s: int) -> float:
        x = line[s]
        strong = 1.0 if s % 4 == 0 else 0.5 if s % 2 == 0 else 0.0
        return 10.0 * (s == hits[0]) + (x.vel if x else 0) + strong + dice("tri", s)

    kept = sorted(hits, key=weight, reverse=True)[: max(1, round(share * len(hits)))]
    return [x if s in kept else None for s, x in enumerate(line)]


def _thick(line: Bar, now: Bar, more: float, dice: Dice) -> Bar:
    """Ajoute des notes dans les trous : il insiste sur celle qu'il vient de jouer, comme une 303 qui roule."""
    free = [s for s, x in enumerate(line) if x is None and s and any(line[:s])]
    if more <= 0.0 or not free:
        return line

    def weight(s: int) -> float:
        return 0.6 * (line[s - 1] is not None) + 0.6 * (now[s] is None) + dice("plus", s)

    out = list(line)
    for s in sorted(sorted(free, key=weight, reverse=True)[: round(0.8 * more * len(free))]):
        near = next(x for x in reversed(out[:s]) if x)
        out[s] = Note(near.pitch + (12 if dice("octave", s) < 0.2 else 0))
    return out


def _wander(line: Bar, freedom: float, key: tuple[int, str], dice: Dice) -> Bar:
    """S'écarte de ce qui était prévu : une autre note, un accent, un glissé, un coup en retard. Jamais la première."""
    if freedom <= 0.0:
        return line
    moves = (-2, -1, 1, 2, fifth(key))
    out, first, was, by = list(line), True, None, 0
    for s, x in enumerate(line):
        if x is None or first:
            first, was, by = first and x is None, x, 0
            continue
        if not (was and was.tie and was.pitch == x.pitch):  # une note tenue ne change pas en route
            by = moves[int(5 * dice("degré", s))] if dice("note", s) < 0.4 * freedom else 0
        was, tie = x, x.tie != (dice("glissé", s) < 0.3 * freedom)
        vel = 3 - x.vel if dice("accent", s) < 0.3 * freedom else x.vel
        late = s + 1 < N_STEPS and line[s + 1] is None and out[s + 1] is None and dice("retard", s) < 0.2 * freedom
        out[s] = None
        out[s + late] = Note(climb(x.pitch, by, key), vel, tie)
    return out


def _joined(line: Bar) -> Bar:
    """Un glissé mène à une note, ou n'existe pas."""
    after = [*line[1:], None]
    return [x and x._replace(tie=x.tie and y is not None) for x, y in zip(line, after, strict=True)]


def _within(line: Bar, height: int, reach: tuple[int, int]) -> Bar:
    """Toute la mesure à la bonne octave, puis ce qui dépasse de l'instrument ramené dedans."""
    pitches = [n + 12 * height for n in _pitches(line)]
    if not pitches:
        return line
    low, high = reach
    middle, by = sum(pitches) / len(pitches), 12 * height
    by += 12 * ((middle < low) - (middle > high)) * (1 + int(max(low - middle, middle - high)) // 12)

    def fold(n: int) -> int:
        while n > high:
            n -= 12
        while n < low:
            n += 12
        return n

    return [x and x._replace(pitch=fold(x.pitch + by)) for x in line]
