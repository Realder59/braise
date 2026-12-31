"""Ce que répond le partenaire : ses cinq façons, son caractère, et ce qui ne doit jamais arriver."""

import itertools

import pytest

from braise.duet import (
    DUEL,
    ECHO,
    FILL,
    MIRROR,
    REPLY,
    Heard,
    Note,
    Taste,
    answer,
    climb,
    fifth,
    held_for,
    rank,
    silence,
)
from braise.scales import NAMES, SCALES

KEY = (9, "mineur")
REACH = (24, 60)
PLAIN = Taste(freedom=0.0, talk=0.5)
LINE = {0: (33, 2), 3: (33, 1), 4: (45, 1), 7: (36, 1), 8: (33, 1), 10: (40, 2), 11: (38, 1), 14: (36, 1)}


def bar(notes):
    out = silence()
    for s, (pitch, vel) in notes.items():
        out[s] = Note(pitch, vel)
    return out


def heard(before=LINE, now=LINE, last=True, key=KEY):
    return Heard(bar(before), bar(now), key, last)


def hits(line):
    return [s for s, x in enumerate(line) if x]


def pitches(line):
    return [x.pitch for x in line if x]


def ask(mode, taste=PLAIN, seed="a", reach=REACH, **more):
    return answer(mode, heard(**more), taste, seed, reach)


@pytest.mark.parametrize("name", NAMES)
def test_a_degree_goes_up_and_comes_back(name):
    key = (2, name)
    for note in range(30, 55):
        assert climb(note, 0, key) == note
        if (note - 2) % 12 in SCALES[name]:
            assert rank(climb(note, 3, key), key) == rank(note, key) + 3
            assert climb(climb(note, 3, key), -3, key) == note
    assert climb(38, fifth(key), key) - 38 == 7


@pytest.mark.parametrize("mode", [REPLY, DUEL])
def test_an_answer_begins_like_the_question_and_comes_to_rest(mode):
    line = ask(mode)
    assert hits(line) == hits(bar(LINE)) and pitches(line)[:4] == [33, 33, 45, 36]
    assert pitches(line)[-1] == 33  # la note la plus jouée, là où la phrase est chez elle
    assert pitches(ask(mode, last=False)) == pitches(bar(LINE))  # la réponse n'est pas finie : elle ne se pose pas


def test_a_single_note_is_answered_from_the_fifth():
    line = ask(REPLY, before={0: (33, 1), 4: (33, 1), 8: (33, 1), 12: (33, 1)})
    assert pitches(line)[0] == 40 and pitches(line)[-1] == 33


def test_an_echo_comes_half_a_bar_later():
    assert ask(ECHO)[8:] == bar(LINE)[:8]
    pulse = dict.fromkeys(range(0, 16, 4), (33, 1))  # à la demi-mesure, il se confondrait avec la ligne
    assert hits(ask(ECHO, before=pulse, now=pulse)) == [2, 6, 10, 14]


def test_a_mirror_goes_down_when_the_line_goes_up():
    up = {0: (33, 1), 4: (36, 1), 8: (40, 1), 12: (45, 1)}
    line = ask(MIRROR, now=up)
    assert hits(line) == [0, 4, 8, 12] and pitches(line) == sorted(pitches(line), reverse=True)
    for mine, theirs in zip(pitches(line), (33, 36, 40, 45), strict=True):
        assert (mine - theirs) % 12 not in (1, 2, 6, 10, 11)


def test_a_filler_never_plays_over_the_line():
    for talk in (0.0, 0.5, 1.0):
        line = ask(FILL, Taste(0.0, talk))
        assert line != silence() and not set(hits(line)) & set(LINE)
    assert len(hits(ask(FILL, Taste(0.0, 1.0)))) == 16 - len(LINE)


@pytest.mark.parametrize("mode", [REPLY, DUEL, ECHO, MIRROR, FILL])
def test_silence_gets_no_answer(mode):
    assert answer(mode, Heard(silence(), silence(), KEY), Taste(1.0, 1.0), "a", REACH) == silence()


@pytest.mark.parametrize("mode", [REPLY, ECHO, MIRROR, FILL])
def test_talk_sets_how_much_it_says(mode):
    counts = [len(hits(ask(mode, Taste(0.0, talk)))) for talk in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert counts == sorted(counts) and 1 <= counts[0] < counts[2] < counts[4]


def test_freedom_strays_a_little_then_a_lot():
    strict = ask(REPLY)
    apart = [
        sum(x != y for k in range(20) for x, y in zip(ask(REPLY, Taste(f, 0.5), f"{k}"), strict, strict=True)) / 20
        for f in (0.0, 0.3, 1.0)
    ]
    assert apart[0] == 0 < apart[1] < apart[2]
    assert [held_for(f) for f in (0.0, 0.2, 0.5, 1.0)] == [0, 8, 4, 2]


@pytest.mark.parametrize("mode", [REPLY, DUEL, ECHO, MIRROR, FILL])
def test_whatever_happens_it_can_be_played(mode):
    for k, (freedom, talk, height) in enumerate(itertools.product((0, 0.5, 1), (0, 0.5, 1), (-1, 0, 1))):
        taste = Taste(freedom, talk, height)
        for name in NAMES:
            line = ask(mode, taste, f"{k}", key=(k % 12, name))
            assert len(line) == 16 and line == ask(mode, taste, f"{k}", key=(k % 12, name))  # toujours la même
            assert all(24 <= n <= 60 for n in pitches(line))
            assert all(x.vel in (1, 2) for x in line if x)
            assert not any(x and x.tie and not y for x, y in zip(line, [*line[1:], None], strict=True))


def test_height_moves_the_whole_phrase_by_octaves():
    low, same, high = (pitches(ask(REPLY, Taste(0.0, 0.5, k), reach=(12, 72))) for k in (-1, 0, 1))
    assert low == [n - 12 for n in same] and high == [n + 12 for n in same]
    far = pitches(ask(REPLY, before={0: (76, 1), 8: (79, 1)}))
    assert all(24 <= n <= 60 for n in far)


def test_a_held_note_stays_one_note():
    held = silence()
    held[:8] = [Note(33, 1, True)] * 7 + [Note(33)]
    held[8] = Note(40)
    for k in range(30):
        line = answer(ECHO, Heard(held, silence(), KEY), Taste(0.6, 0.5), f"{k}", REACH)
        assert len({x.pitch for x in line[1:] if x}) <= 2
