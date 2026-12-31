"""Reprendre, enregistrer, découper, retourner, étirer : de la vue Live et de la vue Motif."""

import time

import numpy as np
import pytest
from hands import LEFT, NONE, run
from PySide6.QtCore import QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from rig import SR, db, sine

from braise import loops, pads, tape
from braise import params as p
from braise.ui.midi_desk import exists, label
from braise.ui.panels import LIVE, MOTIF
from braise.ui.sampling import INPUT
from braise.ui.take_board import FIRST, RECORD

BA, SY = p.T_BASS, p.T_SYNTH
KICK = slice(0, None, 4)


@pytest.fixture
def jam(on_stage):
    """Un kick à chaque temps et une basse, à 120 BPM, sans effet général ; les pads du second jeu sont vides."""
    m = on_stage.model
    m.P[p.G_TEMPO], m.P[p.F_DUCK], m.P[p.F_DRIVE], m.P[p.F_COMP] = 120, 0, 0, 0
    for q in p.PARAMS:
        if q.key.endswith((".reverb", ".delay")):
            m.P[q.index] = 0.0
    m.PAT[...] = 0
    for i in range(16):
        m.pads.put(i, None)
    pat = m.PAT[m.pattern]
    pat[0, KICK, p.P_VEL] = 1
    pat[BA, 2::4, p.P_VEL], pat[BA, :, p.P_NOTE] = 1, 38
    m.reloaded.emit()
    m._pose_sounds()
    on_stage.live.stage_faces.chosen.emit(2)
    QApplication.processEvents()
    run(on_stage, 0.2)
    return on_stage


def press(win, k):
    board = win.live.takes
    QTest.mouseClick(board, LEFT, NONE, board.rect_of(k).center().toPoint())


def worked(win):
    """Attend qu'un son calculé à côté soit posé."""
    until = time.monotonic() + 20
    while win.model.sampling.busy and time.monotonic() < until:
        time.sleep(0.01)
        win.model.sampling.tick()
    assert not win.model.sampling.busy
    run(win, 0.1)


def of(m, pad, k):
    return float(m.P[p.PAD0 + pad * p.PAD_STRIDE + k])


def hits(m, pad):
    row = m.PAT[m.pattern, p.T_PADS + pad]
    return [int(s) for s in np.flatnonzero(row[: m.length_of(m.pattern, p.T_PADS + pad), p.P_VEL])]


def said(win):
    return win.status.text()


# --- reprendre ---
def test_the_last_bars_go_to_a_pad(jam):
    m, board = jam.model, jam.live.takes
    assert board.isVisible()
    press(jam, 1)
    assert "Pas encore assez de mesures" in said(jam) and m.pads.sounds[0] is None
    jam.toggle_play()
    run(jam, 4.4)
    assert [m.sampling.ready(n) for n in (1, 2, 4, 8)] == [True, True, False, False]
    press(jam, 1)
    sound = m.pads.sounds[0]
    assert (sound.name, sound.beats, len(sound.data)) == ("Tout, 2 mes.", 8.0, 4 * SR)
    assert m.bank == 1 and m.pad == 0 and abs(np.abs(sound.data).max() - 1) < 1e-3
    assert of(m, 0, p.A_MODE) == p.HIT and of(m, 0, p.A_LEVEL) < 1
    press(jam, FIRST + 1)
    press(jam, 0)
    assert m.pads.sounds[1].name == "Batterie, 1 mes." and m.pad == 1  # le premier était pris
    m.undo()
    assert m.pads.sounds[1] is None and m.pads.sounds[0] is sound
    m.undo()
    assert m.pads.sounds[0] is None


def test_a_line_comes_back_with_its_echo(jam):
    m = jam.model
    m.P[p.B_DELAY], m.P[p.B_REVERB] = 0.4, 0.3
    jam.toggle_play()
    run(jam, 2.3)
    press(jam, FIRST + 2)
    press(jam, 0)
    assert m.pads.sounds[0].name == "Basse 1, 1 mes."
    assert (of(m, 0, p.A_DELAY), of(m, 0, p.A_REVERB)) == pytest.approx((0.4, 0.3))
    press(jam, FIRST + 5)
    press(jam, 0)
    assert "muet" in said(jam) and m.pads.sounds[1] is None


def test_no_free_pad_no_take(jam):
    m = jam.model
    for i in range(15):
        m.pads.put(i, pads.make(f"s{i}", sine(200 + i, 0.5, 0.1)))
    m.pads.lost[15] = {"nom": "perdu", "id": "f" * 40}  # un son qu'on n'a pas su relire garde sa place
    jam.toggle_play()
    run(jam, 2.3)
    press(jam, 0)
    assert "plus de pad libre" in said(jam) and m.pads.sounds[15] is None and 15 in m.pads.lost
    press(jam, RECORD)
    assert m.sampling.take is None


def test_the_shortcut_and_the_controller_take_too(jam):
    m = jam.model
    jam.toggle_play()
    run(jam, 4.3)
    action = next(
        a for a in jam.actions() + jam.findChildren(type(jam.menus.copy)) if a.shortcut().toString() == "Ctrl+P"
    )
    action.trigger()
    assert m.pads.sounds[0].beats == 8
    assert exists("do:take:4") and not exists("do:take:5")
    assert label("do:take:2") == "Reprendre 4 mes." and label("do:take:4") == "Enregistrer sur un pad"
    jam.desk._press(("x", 0, "note", 1), {"to": "do:take:0", "line": False}, True, 100)
    assert m.pads.sounds[1].beats == 4


# --- enregistrer ---
def test_a_recording_goes_from_bar_to_bar(jam):
    m, q = jam.model, jam.model.sampling
    jam.toggle_play()
    run(jam, 1.2)  # au milieu de la première mesure
    press(jam, RECORD)
    assert q.take.began is None and q.lasted() < 0
    run(jam, 1.0)
    assert 0 < q.lasted() < 0.5
    run(jam, 4.0)
    press(jam, RECORD)  # un rien après la barre : c'est celle-là qui compte
    run(jam, 0.1)
    assert q.take is None and m.pads.sounds[0].beats == 8 and len(m.pads.sounds[0].data) == 4 * SR


def test_a_late_press_still_takes_the_bar(jam):
    q = jam.model.sampling
    jam.toggle_play()
    run(jam, 2.2)
    press(jam, RECORD)
    run(jam, 0.05)
    assert q.take.began is not None and q.lasted() == pytest.approx(0.25, abs=0.06)
    run(jam, 1.0)
    press(jam, RECORD)
    run(jam, 0.5)
    assert q.take is not None  # la mesure n'est pas finie
    run(jam, 0.5)
    assert q.take is None and jam.model.pads.sounds[0].beats == 4


def test_a_stop_keeps_the_whole_bars(jam):
    m = jam.model
    jam.toggle_play()
    run(jam, 0.2)
    press(jam, RECORD)
    run(jam, 5.0)
    jam.toggle_play()
    run(jam, 0.2)
    assert m.sampling.take is None and m.pads.sounds[0].beats == 8


def test_recording_never_outgrows_a_pad(jam):
    m = jam.model
    jam.toggle_play()
    run(jam, 0.2)
    press(jam, RECORD)
    for _ in range(8):
        run(jam, 4.0)
    assert m.sampling.take is None and len(m.pads.sounds[0].data) == 30 * SR and m.pads.sounds[0].beats == 60


def test_pressing_twice_before_the_bar_gives_up(jam):
    q = jam.model.sampling
    jam.toggle_play()
    run(jam, 1.0)
    press(jam, RECORD)
    press(jam, RECORD)
    assert q.take is None and "annulé" in said(jam)
    press(jam, RECORD)
    jam.model.load(*jam.model.snapshot())  # un autre projet arrive
    run(jam, 0.1)
    assert q.take is None and jam.model.pads.sounds[0] is None


def test_a_free_recording_is_trimmed(jam):
    m = jam.model
    press(jam, RECORD)
    run(jam, 0.5)
    m.press(BA, (40,), 1)
    run(jam, 0.4)
    m.release(BA, (40,))
    run(jam, 1.0)
    press(jam, RECORD)
    run(jam, 0.1)
    sound = m.pads.sounds[0]
    assert sound.name == "Tout, prise" and not sound.beats and 0.3 < sound.seconds < 1.2
    assert np.abs(sound.data[:600]).max() > 0.02  # il part aussitôt


# --- l'entrée ---
def test_the_input_listens_only_while_chosen(jam, monkeypatch):
    orders = []
    monkeypatch.setattr(jam.engine, "order", lambda *a: orders.append(a))
    q = jam.model.sampling
    press(jam, FIRST + INPUT)
    q.use_input("Carte")
    press(jam, FIRST)
    q.use_input("")
    assert orders == [("listen", ""), ("listen", "Carte"), ("listen", None)]
    press(jam, FIRST + INPUT)
    jam._hear_engine("deaf", "occupée")
    assert q.source == 0 and "occupée" in said(jam)
    press(jam, FIRST + INPUT)
    orders.clear()
    jam._hear_engine("ok", {"device": "Casque", "rate": 48000.0, "latency": 0.01})  # le son était tombé
    assert orders == [("devices",), ("listen", "")]
    jam._hear_engine("inputs", ["Carte", "Micro"])
    jam.menus._fill_audio()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    names = [a.text() for menu in jam.menus.audio.findChildren(type(jam.menus.audio)) for a in menu.actions()]
    assert names[1:] == ["Carte", "Micro"]


def test_what_comes_in_is_taken_in_time(jam):
    q, s = jam.model.sampling, jam.engine.shared
    press(jam, FIRST + INPUT)
    jam._hear_engine("listening", {"device": "Micro", "rate": 48000.0})
    assert "Micro" in said(jam)
    jam.toggle_play()
    run(jam, 2.3)
    assert not q.ready(1)  # il n'écoutait pas encore
    start = q.tape.last(1)[0]
    x = np.zeros((SR * 4, 2), np.float32)
    x[start : start + 400, 0] = 0.05
    s.LINE[: len(x)] = x
    e = s.LINE_IN
    e[tape.E_RATE], e[tape.E_COUNT], e[tape.E_ZERO], e[tape.E_OPEN] = SR, len(x), 0.0, 1
    e[tape.E_PEAK] = 0.4
    jam.live.takes.tick()
    assert jam.live.takes.level == pytest.approx(0.4) and q.ready(1)
    press(jam, 0)
    got = jam.model.pads.sounds[0]
    assert got.name == "Entrée, 1 mes." and int(np.argmax(np.abs(got.data[:, 0]) > 0.4)) < 40
    assert np.abs(got.data).max() == pytest.approx(0.9, abs=1e-3) and of(jam.model, 0, p.A_LEVEL) == 0.75


# --- travailler un son ---
@pytest.fixture
def loop(jam):
    """Deux mesures de Braise reprises sur le pad 1, et la lecture arrêtée."""
    jam.toggle_play()
    run(jam, 4.3)
    press(jam, 1)
    jam.toggle_play()
    run(jam, 0.6)
    jam.model.PAT[jam.model.pattern, : p.T_PADS] = 0
    return jam


def replay(win, seconds):
    """Ce que joue le motif, depuis son début, sans la latence du moteur."""
    win.toggle_play()
    x = win.engine.run(seconds)
    win.toggle_play()
    run(win, 0.5)
    return x


def test_a_loop_cut_and_laid_out_plays_as_before(loop):
    m = loop.model
    m.PAT[m.pattern, p.T_PADS, 0, p.P_VEL] = 1
    m.set_length(p.T_PADS, 32)
    before = replay(loop, 3.9)
    m.sampling.cut(0, 8)
    worked(loop)
    assert [s.name for s in m.pads.sounds[:8]] == [f"{k}/8 Tout, 2 mes." for k in range(1, 9)]
    assert [hits(m, i) for i in range(8)] == [[4 * i] for i in range(8)]
    assert m.length_of(m.pattern, p.T_PADS + 3) == 32
    assert {of(m, i, p.A_GROUP) for i in range(8)} == {1.0} and m.pads.sounds[8] is None
    after = replay(loop, 3.9)
    assert db(after - before) < db(before) - 25
    m.undo()
    assert m.pads.sounds[1] is None and hits(m, 0) == [0] and m.pads.sounds[0].name == "Tout, 2 mes."


def test_a_loop_is_cut_at_its_attacks(loop):
    m = loop.model
    m.sampling.cut(0)
    worked(loop)
    count = sum(s is not None for s in m.pads.sounds)
    assert count == 16  # huit kicks et huit basses
    assert [hits(m, i) for i in range(16)] == [[2 * i] for i in range(16)]


def test_not_enough_pads_changes_nothing(loop):
    m = loop.model
    for i in range(3, 16):
        m.pads.put(i, pads.make(f"s{i}", sine(200 + i, 0.5, 0.1)))
    kept = list(m.pads.sounds)
    m.sampling.cut(0, 8)
    worked(loop)
    assert m.pads.sounds == kept and "7 pads libres" in said(loop)
    m.sampling.cut(0)  # aux attaques, il s'arrange de la place qu'il a
    worked(loop)
    assert all(m.pads.sounds)


def test_pieces_can_stay_out_of_the_pattern(loop):
    m, panel = loop.model, loop.pads_panel
    menu = panel.cut_menu()
    menu.actions()[-1].trigger()
    assert not m.sampling.placing and not panel.cut_menu().actions()[-1].isChecked()
    panel.cut_menu().actions()[0].trigger()
    worked(loop)
    assert m.pads.sounds[3] and not any(hits(m, i) for i in range(4))


def test_a_sound_turns_round_and_back(loop):
    m = loop.model
    first = m.pads.sounds[0]
    m.P[p.PAD0 + p.A_START], m.P[p.PAD0 + p.A_END] = 0.1, 0.7
    m.sampling.turn_round(0)
    back = m.pads.sounds[0]
    assert np.array_equal(back.data, first.data[::-1]) and back.name.endswith("à l'envers")
    assert (of(m, 0, p.A_START), of(m, 0, p.A_END)) == pytest.approx((0.3, 0.9)) and back.beats == 8
    m.sampling.turn_round(0)
    assert m.pads.sounds[0].id == first.id and m.pads.sounds[0].name == first.name


def test_a_loop_follows_a_new_tempo_without_losing_anything(loop):
    m = loop.model
    first = m.pads.sounds[0]
    m.set_param(p.G_TEMPO, 137)
    assert m.sampling.goals(0) == [8.0, 4.0, 16.0]
    loop.pads_panel.tempo_menu().actions()[0].trigger()
    worked(loop)
    one = m.pads.sounds[0]
    assert len(one.data) == round(8 * 60 / 137 * SR) and one.source == first.id and one.beats == 8
    assert "8 temps à 137 BPM" in said(loop)
    m.set_param(p.G_TEMPO, 120)
    m.sampling.stretch(0, 8.0)
    worked(loop)
    assert np.array_equal(m.pads.sounds[0].data, first.data)  # il est reparti de l'original
    m.undo()
    assert m.pads.sounds[0] is one


def test_the_tuning_knob_changes_the_pitch_and_not_the_length(loop):
    m = loop.model
    m.P[p.PAD0 + p.A_TUNE] = 5.0
    m.sampling.stretch(0, 8.0)
    worked(loop)
    played = len(m.pads.sounds[0].data) / 2 ** (5 / 12)
    assert played == pytest.approx(4 * SR, abs=1) and of(m, 0, p.A_TUNE) == 5.0


def test_too_long_or_empty_is_refused(loop):
    m = loop.model
    m.sampling.stretch(3, 8.0)
    assert "vide" in said(loop)
    m.P[p.G_TEMPO] = 40
    assert m.sampling.goals(0) == [8.0, 4.0, 16.0]
    m.P[p.PAD0 + p.A_END] = 0.5
    m.sampling.stretch(0, 32.0)
    assert "dépasserait" in said(loop) and not m.sampling.busy


def test_a_result_that_comes_too_late_is_dropped(loop):
    m = loop.model
    m.sampling.stretch(0, 4.0)
    m.sampling.turn_round(0)
    assert "Un instant" in said(loop)
    m.remove_sound(0)
    worked(loop)
    assert m.pads.sounds[0] is None


def test_the_loudness_survives_the_work(loop):
    m = loop.model
    m.PAT[m.pattern, p.T_PADS, 0, p.P_VEL] = 1
    m.set_length(p.T_PADS, 32)
    before = db(replay(loop, 3.5))
    m.set_param(p.G_TEMPO, 126)
    m.sampling.stretch(0, 8.0)
    worked(loop)
    assert db(replay(loop, 3.5)) == pytest.approx(before, abs=0.7)
    assert loops.level_for(9.0) == 1.0


# --- la petite fenêtre de la vue Motif ---
def test_the_motif_view_has_the_same_board(jam):
    jam.set_view(MOTIF)
    jam.choose_top(1)
    jam.model.show_bank(1)
    panel = jam.pads_panel
    assert panel.again.isVisible() and panel.ask.isVisible()
    panel.show_takes()
    assert panel.takes.isVisible()
    jam.toggle_play()
    run(jam, 2.3)
    board = panel.takes.board
    QTest.mouseClick(board, LEFT, NONE, board.rect_of(RECORD).center().toPoint())
    run(jam, 0.05)
    assert jam.model.sampling.take and panel.taking
    panel.takes.close()
    jam.model.show_bank(0)
    assert not panel.again.isVisible()
    jam.set_view(LIVE)
