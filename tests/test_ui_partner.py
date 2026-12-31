"""Le partenaire, à la main : il entre à la barre, écoute, répond, se tait, et ne laisse rien derrière lui."""

import numpy as np
import pytest
from hands import NONE, click, key, run, step, to_bar
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise import project
from braise.duet import DUEL, ECHO, FILL, Taste
from braise.ui.midi_desk import exists, label
from braise.ui.panels import LIVE, MIX, MOTIF
from braise.ui.partner_board import ASK, DRESS, FREEDOM, HEIGHT, IDEA, KEEP, KEYS, LEAD, TALK, WAY

BA, B2 = p.T_BASS, p.T_BASS2
LINE = {0: 33, 3: 36, 6: 33, 8: 40, 11: 33, 14: 38}


def write(m, pattern, row, line, bars=1):
    cells = m.PAT[pattern, row]
    project.set_length(cells, 16 * bars)
    for s, note in line.items():
        cells[s, p.P_VEL], cells[s, p.P_NOTE] = 1, note


def hits(m, pattern, row):
    return np.flatnonzero(m.PAT[pattern, row, :, p.P_VEL]).tolist()


def played(win, row, bars, start=0):
    """Les notes que le moteur a vraiment lues sur cette rangée, mesure par mesure."""
    now = win.impros.memory.now
    out = []
    for b in range(start, start + bars):
        cells = [np.frombuffer(s.cells, np.int16).reshape(p.N_ROWS, -1)[row] for s in now.steps[16 * b : 16 * b + 16]]
        out.append([(s, int(c[p.P_NOTE])) for s, c in enumerate(cells) if c[p.P_VEL]])
    return out


@pytest.fixture
def duo(on_stage):
    """Une ligne de basse d'une mesure, et une autre qui dormait sur la seconde basse."""
    m = on_stage.model
    m.PAT[2:] = project.empty_patterns()[2:]
    write(m, 0, BA, LINE)
    write(m, 0, B2, {0: 28, 8: 28})
    m.reloaded.emit()
    m.partner.taste = Taste(0.0, 0.5)
    on_stage.live.stage_pages.setCurrentWidget(on_stage.live.partner)
    QApplication.processEvents()
    return on_stage


def press(win, k):
    click(win.live.partner, win.live.partner.rect_of(k).center())


def test_it_comes_in_on_the_bar_and_answers_every_other_bar(duo):
    q, m = duo.model.partner, duo.model
    duo.toggle_play()
    run(duo, 5 * step(duo))
    press(duo, ASK)
    assert q.on and q.waits and duo.engine.plays(B2)[0] == 0  # la basse finit sa mesure
    to_bar(duo)
    run(duo, 34 * step(duo))
    assert not q.waits and duo.engine.plays(B2)[0] == q.home
    first, second, third = played(duo, B2, 3)
    assert first == [(0, 28), (8, 28)]
    assert [s for s, _ in second] == list(LINE) and second[0][1] == 33 == second[-1][1]
    assert third == []
    assert hits(m, 0, B2) == [0, 8]  # ce qu'elle jouait n'a pas bougé


def test_it_leaves_no_trace(duo):
    m, q = duo.model, duo.model.partner
    before, groups = m.snapshot(), m.groups()
    duo.toggle_play()
    press(duo, ASK)
    run(duo, 40 * step(duo))
    assert project.used(m.PAT[q.home]).any() and m.groups() == groups
    kept = m.snapshot()  # ce qu'un enregistrement écrirait en ce moment
    assert np.array_equal(kept[0], before[0]) and np.array_equal(kept[1], before[1])
    press(duo, ASK)
    assert not q.on
    to_bar(duo)
    run(duo, 2 * step(duo))
    assert np.array_equal(m.PAT, before[1]) and duo.engine.plays(B2)[0] == 0 and not duo.engine.apart


def test_playback_that_starts_with_it_is_ready_at_once(duo):
    duo.model.partner.choose(FILL)
    press(duo, ASK)
    run(duo, 0.1)
    duo.toggle_play()
    run(duo, 17 * step(duo))
    first = played(duo, B2, 1)[0]
    assert first and not {s for s, _ in first} & set(LINE)


def test_in_a_duel_the_line_falls_silent_and_comes_back(duo):
    m, mute, seen = duo.model, p.MUTE0 + BA, []
    m.partner.choose(DUEL)
    press(duo, ASK)
    duo.toggle_play()
    for _ in range(64):
        run(duo, step(duo))
        seen.append((int(duo.engine.clock) // 16, bool(m.P[mute])))
        assert not m.snapshot()[0][mute]  # ce silence n'est pas au projet
    assert {off for bar, off in seen if bar in (0, 2)} == {False} and {off for bar, off in seen if bar in (1, 3)} == {
        True
    }
    to_bar(duo)
    run(duo, 18 * step(duo))
    assert m.P[mute]
    press(duo, ASK)
    to_bar(duo)
    run(duo, step(duo))
    assert not m.P[mute]


def test_stopping_in_the_middle_of_a_duel_gives_the_line_back(duo):
    m = duo.model
    m.partner.choose(DUEL)
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 20 * step(duo))
    assert m.P[p.MUTE0 + BA]
    duo.toggle_play()
    run(duo, 0.1)
    assert not m.P[p.MUTE0 + BA] and m.partner.on


def test_a_line_already_cut_stays_cut(duo):
    m = duo.model
    m.cut({BA: True}, later=False)
    m.partner.choose(DUEL)
    press(duo, ASK)
    duo.toggle_play()
    for _ in range(36):
        run(duo, step(duo))
        assert m.P[p.MUTE0 + BA]
    press(duo, ASK)
    run(duo, 20 * step(duo))
    assert m.P[p.MUTE0 + BA]


def test_it_answers_what_the_hand_plays(duo):
    m = duo.model
    project.wipe(m.PAT[0, BA])
    press(duo, ASK)
    duo.toggle_play()
    down = {}

    def play(now):
        for s, note in ((2, 33), (6, 36), (9, 40)):
            if now >= s and s not in down:
                down[s] = note
                m.press(BA, (note,), 1)
            elif now >= s + 1.4 and down.get(s):
                down[s] = 0
                m.release(BA, (note,))

    run(duo, 33 * step(duo), play)
    first, second = played(duo, B2, 2)
    assert first == [] and [s for s, _ in second] == [2, 6, 9]
    assert not m.PAT[0, BA, :, p.P_VEL].any()  # rien ne s'est écrit


def test_it_follows_another_pattern_and_a_transposition(duo):
    m = duo.model
    write(m, 1, BA, {0: 40, 4: 40, 8: 43, 12: 40})
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 3 * step(duo))
    duo.choose_pattern(1)
    to_bar(duo)
    m.transpose([BA], 2, later=False)
    run(duo, 34 * step(duo))
    after = played(duo, B2, 1, start=2)[0]
    assert [s for s, _ in after] == [0, 4, 8, 12] and after[0][1] == 42


def test_keeping_writes_what_was_heard(duo):
    m, q = duo.model, duo.model.partner
    q.taste = Taste(0.5, 0.7)
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 36 * step(duo))
    second = played(duo, B2, 2)[1]
    press(duo, KEEP)
    assert not q.on and m.length_of(0, B2) == 32
    assert [(s - 16, int(m.PAT[0, B2, s, p.P_NOTE])) for s in hits(m, 0, B2)] == second
    to_bar(duo)
    run(duo, 34 * step(duo))
    assert played(duo, B2, 1, start=3)[0] == second  # et c'est ce que joue maintenant le motif
    m.undo()
    assert hits(m, 0, B2) == [0, 8] and m.length_of(0, B2) == 16


def test_keeping_a_duel_keeps_its_silences(duo):
    m, q = duo.model, duo.model.partner
    q.choose(DUEL)
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 36 * step(duo))
    press(duo, KEEP)
    assert hits(m, 0, BA) == list(LINE) and m.length_of(0, BA) == 32 and min(hits(m, 0, B2)) >= 16
    run(duo, 20 * step(duo))
    assert not m.P[p.MUTE0 + BA]


def test_undo_never_brings_its_notes_back(duo):
    m, q = duo.model, duo.model.partner
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 18 * step(duo))
    m.clear_tracks([0])
    run(duo, 4 * step(duo))
    m.undo()
    assert m.PAT[0, 0, 0, p.P_VEL] and q.on
    run(duo, 28 * step(duo))
    assert [s for s, _ in played(duo, B2, 1, start=1)[0]] == list(LINE)
    press(duo, ASK)
    to_bar(duo)
    run(duo, step(duo))
    m.undo()
    m.redo()
    assert not project.used(m.PAT[8:]).any()


def test_another_project_sends_it_away_untouched(duo):
    m, q = duo.model, duo.model.partner
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 20 * step(duo))
    params, patterns, song, pads = m.snapshot()
    write(m, q.home, 0, {0: 36})  # le nouveau projet se sert justement de ce motif
    patterns[q.home, B2, :4, p.P_VEL] = 1
    m.load(params, patterns, song, pads)
    run(duo, 40 * step(duo))
    assert not q.on and np.array_equal(m.PAT, patterns)


def test_leaving_the_live_view_sends_it_away_but_not_the_mixer(duo):
    q = duo.model.partner
    press(duo, ASK)
    duo.set_view(MIX)
    assert q.on
    duo.set_view(LIVE)
    assert q.on
    duo.set_view(MOTIF)
    assert not q.on
    duo.call_partner()
    assert duo.view == LIVE and q.on and duo.live.partner.isVisible()
    key(duo, 53, "", qt=Qt.Key.Key_Escape)
    assert not q.on


def test_taking_its_track_back_sends_it_away(duo):
    m = duo.model
    press(duo, ASK)
    run(duo, 0.1)
    m.launch.gather()
    run(duo, 0.1)
    assert not m.partner.on and not project.used(m.PAT[8:]).any()


def test_it_needs_an_empty_pattern_and_no_song(duo):
    m, said = duo.model, []
    m.hint.connect(said.append)
    m.PAT[:, 0, 0, p.P_VEL] = 1
    m.partner.start()
    assert not m.partner.on and "motif vide" in said[-1]
    m.PAT[8:] = project.empty_patterns()[8:]
    duo.engine.song_mode = True
    m.partner.start()
    assert not m.partner.on and "motifs" in said[-1]


def test_it_can_listen_to_the_other_lines(duo):
    m, q = duo.model, duo.model.partner
    write(m, 0, p.T_SYNTH, {0: 69, 8: 72})
    press(duo, ASK)
    press(duo, LEAD)
    assert (q.lead, q.voice) == (B2, BA) and duo.engine.alone(BA) == q.home and duo.engine.alone(B2) is None
    press(duo, LEAD)
    assert (q.lead, q.voice) == (p.T_SYNTH, B2) and duo.engine.alone(BA) is None
    q.choose(ECHO)
    duo.toggle_play()
    run(duo, 33 * step(duo))
    assert played(duo, B2, 1, start=1)[0] == [(0, 48), (8, 45)]  # deux octaves plus bas


def test_the_board_answers_the_hand(duo):
    board, q = duo.live.partner, duo.model.partner
    said = []
    duo.model.hint.connect(said.append)
    for k in range(5):
        press(duo, WAY + k)
        assert q.mode == k
    r = board.rect_of(FREEDOM)
    click(board, QPointF(r.left() + 0.8 * r.width(), r.center().y()))
    assert q.taste.freedom == pytest.approx(0.8, abs=0.02) and "Sa liberté" in said[-1]
    r = board.rect_of(TALK)
    QTest.mousePress(board, Qt.MouseButton.LeftButton, NONE, r.center().toPoint())
    QTest.mouseMove(board, QPointF(r.right() + 40, r.center().y()).toPoint())
    QTest.mouseRelease(board, Qt.MouseButton.LeftButton, NONE, r.center().toPoint())
    assert q.taste.talk in (0.5, 1.0)  # selon que Qt a transmis le glissé hors écran
    for want in (1, -1, 0):
        press(duo, HEIGHT)
        assert q.taste.height == want
    idea = q.idea
    press(duo, IDEA)
    assert q.idea == idea + 1
    for k in range(TALK + 1):
        assert board.about(k)
        assert QRectF(board.rect()).contains(board.rect_of(k))
    board.tick()
    assert not board.grab().isNull()


def test_a_303_sound_that_stands_apart(duo):
    m = duo.model
    m.P[p.B_WAVE], m.P[p.B_CUT], level = 0, 400, float(m.P[p.B_LEVEL + p.OFF2])
    before = m.P.copy()
    press(duo, DRESS)
    assert m.P[p.B_WAVE + p.OFF2] == 1 and m.P[p.B_CUT + p.OFF2] == pytest.approx(540)
    assert m.P[p.B_LEVEL + p.OFF2] == pytest.approx(level)
    assert np.array_equal(m.P[p.settings_of(BA)], before[p.settings_of(BA)])
    m.undo()
    assert np.array_equal(m.P, before)


def test_a_controller_can_call_it(duo):
    assert exists(f"do:partner:{KEYS - 1}") and not exists(f"do:partner:{KEYS}")
    assert label("do:partner:0") == "Partenaire : inviter ou renvoyer" and label("do:partner:2") == "Partenaire : Duel"


def test_an_impro_remembers_its_answers(duo):
    """Garder l'impro : le morceau rejoue ce que le partenaire a répondu, sans avoir besoin de lui."""
    from braise import impro

    duo.model.partner.taste = Taste(0.4, 0.6)
    press(duo, ASK)
    duo.toggle_play()
    run(duo, 66 * step(duo))
    heard = played(duo, B2, 4)
    passage = duo.impros.memory.dress(duo.impros.memory.now.frozen())
    _, patterns, song, _ = impro.compose(passage, 4)
    at, before, got = 0, -1, []
    for b in range(4):
        n = int(song.chain[b])
        at, before = (at + 16 if n == before else 0), n
        row = patterns[n, B2]
        size = project.length(row)
        got.append([(s, int(row[(at + s) % size, p.P_NOTE])) for s in range(16) if row[(at + s) % size, p.P_VEL]])
    assert got == heard and any(heard)
