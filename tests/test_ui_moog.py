"""Le fondu, les groupes de motifs et la table de mixage, à la souris et au clavier."""

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, click, run, tap, until
from PySide6.QtCore import QPoint
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise import project, sounds
from braise.ui import theme as th
from braise.ui.buttons import TrackMute
from braise.ui.keymap import KEY_GROUPS, KEY_PATTERNS
from braise.ui.knobs import Choice, Fade, Fader
from braise.ui.mixer_view import Head, mix_of, rack_of, response
from braise.ui.panels import LIVE, MIX, MOTIF, SONG
from braise.ui.sculpt_view import BigKnob

SY, BA, CUT = p.T_SYNTH, p.T_BASS, p.S_CUT
NINE, ZERO = KEY_GROUPS
CODE = {i: code for code, i in KEY_PATTERNS.items()}


def norm(i, v):
    return p.PARAMS[i].to_norm(v)


def fade(win, f, track=SY):
    win.model.set_param(p.morph_of(track), f)
    run(win, 0.05)


@pytest.fixture
def two(on_stage):
    """La vue Live sur Synthé 1, avec un second son très différent."""
    m = on_stage.model
    m.use_sound(SY, "Braise")
    m.use_goal(SY, "Verre")
    on_stage.live.sixteen.set_track(SY)
    run(on_stage, 0.05)
    return on_stage


# --- fondu ---


def test_the_fade_turns_all_the_knobs(two):
    m = two.model
    a, b = (sounds.factory("synthe", n)["cutoff"] for n in ("Braise", "Verre"))
    for f in (0.0, 0.3, 0.7, 1.0):
        fade(two, f)
        want = norm(CUT, a) + f * (norm(CUT, b) - norm(CUT, a))
        assert norm(CUT, m.shown(CUT)) == pytest.approx(want, abs=1e-6)
        assert norm(CUT, two.engine.NOW[CUT]) == pytest.approx(want, abs=1e-6)  # l'écran montre ce qui s'entend
    assert m.P[CUT] == pytest.approx(a)


@pytest.mark.parametrize("f", [0.0, 0.3, 0.5, 0.8, 1.0])
def test_a_knob_always_sets_what_is_heard(two, f):
    m = two.model
    fade(two, f)
    m.checkpoint()
    before = m.P[CUT], m.song.goals[SY]
    m.set_param(CUT, m.shown(CUT) * 0.9)
    want = m.shown(CUT)
    run(two, 0.05)
    assert two.engine.NOW[CUT] == pytest.approx(want)
    assert (m.P[CUT] != before[0]) == (f < 0.5) and (m.song.goals[SY] != before[1]) == (f >= 0.5)
    m.undo()
    run(two, 0.05)
    assert m.P[CUT] == before[0] and m.song.goals[SY] == before[1]
    assert np.allclose(two.engine.GOAL, m.song.goal_table())


def test_choices_flip_half_way_and_can_be_changed_on_both_sides(two):
    m = two.model
    assert not m.poly(SY)
    fade(two, 0.6)
    assert m.poly(SY) and m.P[p.S_VOICES] == 0  # « Verre » joue des accords
    m.set_param(p.S_VOICES, 0)
    assert not m.poly(SY) and m.song.goals[SY][1][p.S_VOICES] == 0


def test_the_fader_is_dragged_sideways_and_can_be_looped(two):
    page = two.live.sculptor.pages[SY]
    fader = page.fader
    assert isinstance(fader, Fade) and page.goal.said[0] == "Verre"
    at = QPoint(12, 12)
    QTest.mousePress(fader, LEFT, NONE, at)
    QTest.mouseMove(fader, at + QPoint(round(fader.travel / 2), 0))
    QTest.mouseRelease(fader, LEFT, NONE, at + QPoint(round(fader.travel / 2), 0))
    assert two.model.P[p.morph_of(SY)] == pytest.approx(0.5, abs=0.03)
    two.toggle_play()
    run(two, 0.3)
    two.live.toggle_gestures()
    m, i = two.model, p.morph_of(SY)
    m.touch(i)
    for f in np.linspace(0.5, 0.9, 20):
        m.set_param(i, f)
        run(two, 0.05)
    m.let_go(i)
    assert i in m.gestures()
    run(two, 2.0)
    seen = []
    for _ in range(40):
        run(two, 0.05)
        seen.append(m.shown(CUT))
    assert np.ptp(seen) > 100  # la coupure suit le fondu qui tourne


def test_the_fader_waits_for_a_second_sound(on_stage):
    m = on_stage.model
    m.drop_goal(SY)
    page = on_stage.live.sculptor.pages[SY]
    assert "second son" in page.fader.describe() and page.goal.said == ("", True)
    cut = m.shown(CUT)
    fade(on_stage, 1.0)
    assert m.shown(CUT) == cut


def test_the_sound_in_hand_becomes_the_second_one(two):
    m = two.model
    m.drop_goal(SY)
    m.set_param(CUT, 3000)
    m.hold_goal(SY)
    m.set_param(CUT, 300)
    fade(two, 1.0)
    assert m.shown(CUT) == pytest.approx(3000)
    fade(two, 0.4)
    heard = m.shown(CUT)
    m.hold_goal(SY)  # au milieu d'un fondu : ce qu'on entend ne saute pas
    assert m.shown(CUT) == pytest.approx(heard) and m.P[p.morph_of(SY)] == 1.0


def test_a_sound_found_between_two_can_be_kept(two):
    m = two.model
    fade(two, 0.35)
    heard = m.shown(CUT)
    m.save_sound(SY, "Entre deux")
    assert sounds.load("synthe", "Entre deux")[0]["cutoff"] == pytest.approx(heard, rel=1e-4)
    assert m.sound_name(SY, True) == ("Braise", True)  # le premier son n'a pas bougé


def test_listening_to_a_sound_in_the_list_ignores_the_fade(two):
    m = two.model
    fade(two, 1.0)
    before = m.P.copy(), two.engine.GOAL.copy()
    m.audition(SY, sounds.factory("synthe", "Drone"))
    run(two, 0.05)
    assert two.engine.NOW[CUT] == pytest.approx(sounds.factory("synthe", "Drone")["cutoff"])
    m.audition(SY, None)
    assert np.array_equal(m.P, before[0]) and np.array_equal(two.engine.GOAL, before[1])
    menu = two.live.sculptor.pages[SY].goal.menu()
    names = [a.text() for a in menu.actions()]
    assert names[:2] == ["Le son que j'entends", "Aucun"] and "Drone" in names


def test_go_back_undoes_the_fade_too(two):
    m = two.model
    start = m.song.goals[SY]
    fade(two, 0.9)
    m.set_param(CUT, 100)
    m.go_back(SY)
    assert m.P[p.morph_of(SY)] == 0 and m.song.goals[SY] == start
    run(two, 0.05)
    assert np.allclose(two.engine.GOAL, m.song.goal_table())


def test_a_project_keeps_its_fades(two, tmp_path):
    m = two.model
    fade(two, 0.25)
    project.save(tmp_path / "x.braise", *m.snapshot())
    params, _, song, _ = project.load(tmp_path / "x.braise")
    assert params[p.morph_of(SY)] == 0.25 and song.goals[SY][0] == "Verre"
    assert song.goals[SY][1] == pytest.approx(m.song.goals[SY][1], abs=1e-4)


def test_an_exported_pattern_has_its_fade(two, monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(
        "braise.ui.project_window.render_offline", lambda *a, **k: seen.update(song=a[2]) or np.zeros((10, 2))
    )
    monkeypatch.setattr("braise.ui.project_window.write_wav", lambda *a: None)
    two.export_to(tmp_path / "x.wav")
    until(lambda: seen)
    assert seen["song"].goals == two.model.song.goals and seen["song"].moves == two.model.song.moves


def test_arpeggio_accepts_chords_even_in_mono(on_stage):
    m = on_stage.model
    m.use_sound(SY, "Braise")
    assert not m.poly(SY)
    m.press(SY, (57, 60, 64), 1)
    assert len(m._down[SY, (57, 60, 64)]) == 1
    m.release(SY, (57, 60, 64))
    m.set_param(p.S_ARP, 1)
    m.press(SY, (57, 60, 64), 1)
    assert m.poly(SY) and len(m._down[SY, (57, 60, 64)]) == 3
    m.release(SY, (57, 60, 64))


# --- trente-deux motifs ---


def test_digits_play_the_group_on_screen(on_stage):
    m = on_stage.model
    tap(on_stage, ZERO)
    assert m.group == 1 and m.pattern == 0  # montrer d'autres motifs ne change pas ce qui joue
    tap(on_stage, CODE[2])
    assert m.pattern == 10
    click(on_stage.live.tiles, on_stage.live.tiles.rect_of(12).center())
    assert m.pattern == 12
    tap(on_stage, NINE)
    tap(on_stage, NINE)
    assert m.group == 3
    tap(on_stage, CODE[7])
    assert m.pattern == 31
    click(on_stage.live.groups, on_stage.live.groups.rect_of(0).center())
    assert m.group == 0 and m.pattern == 31


def test_the_other_views_follow_the_group(win):
    m = win.model
    win.choose_pattern(20)
    assert m.group == 2
    QTest.mouseClick(win.patterns, LEFT, NONE, QPoint(3 * 40 + 10, 20))
    assert m.pattern == 19
    win.set_view(SONG)
    m.song.put(0, m.pattern)
    assert project.from_dict(project.to_dict(*m.snapshot()))[2].chain[0] == 19
    m.PAT[31, 0, 3, p.P_VEL] = 1
    assert project.from_dict(project.to_dict(*m.snapshot()))[1][31, 0, 3, p.P_VEL] == 1


def test_a_project_with_eight_patterns_still_opens():
    data = project.to_dict(*project.demo())
    assert len(data["motifs"]) == p.N_GROUP  # les motifs vides de la fin ne sont pas écrits
    data["braise"] = 2
    del data["fondus"]
    _, patterns, song, _ = project.from_dict(data)
    assert patterns.shape[0] == p.N_PATTERNS and not patterns[8:, :, :, p.P_VEL].any() and not song.goals


# --- table de mixage ---


def test_the_desk_leaves_the_music_alone(on_stage):
    m = on_stage.model
    m.transpose((BA,), 3, False)
    on_stage.live.toggle_gestures()
    on_stage.toggle_play()
    run(on_stage, 0.2)
    on_stage.set_view(MIX)
    assert (
        on_stage.mix_panel.isVisible()
        and not on_stage.live.isVisible()
        and not on_stage.top_deck.isVisible()
        and not on_stage.low_deck.isVisible()
    )
    assert on_stage.engine.playing and m.transposed(BA) == 3 and m.looping
    on_stage.set_view(LIVE)
    assert m.transposed(BA) == 3 and not on_stage.mix_panel.isVisible()
    on_stage.set_view(SONG)
    assert on_stage.engine.song_mode and m.transposed(BA) == 0
    on_stage.set_view(MIX)
    assert on_stage.engine.song_mode
    on_stage.set_view(MOTIF)
    assert not on_stage.engine.song_mode and on_stage.top_deck.isVisible()


def test_desk_faders_mutes_and_flat(win):
    m = win.model
    win.set_view(MIX)
    QApplication.processEvents()
    level = p.level_of(SY)
    fader = next(w for w in win.mixer.findChildren(Fader) if w.q.index == level)
    before = m.P[level]
    QTest.mousePress(fader, LEFT, NONE, QPoint(10, 60))
    QTest.mouseMove(fader, QPoint(10, 60 + round(fader.travel / 10)))
    QTest.mouseRelease(fader, LEFT, NONE, QPoint(10, 60))
    assert m.P[level] < before
    level = m.P[level]
    mute = next(w for w in win.mixer.mutes if w.index == p.MUTE0 + SY)
    click(mute, mute.rect().center())
    assert m.P[p.MUTE0 + SY] == 1
    click(mute, mute.rect().center())
    QTest.mouseClick(mute, RIGHT, NONE, mute.rect().center())
    assert not m.P[p.MUTE0 + SY] and m.P[p.MUTE0 : p.N_PARAMS].sum() == p.N_TRACKS - 1
    m.set_param(mix_of(SY, p.M_LOW), -9)
    m.set_param(p.F_COMP, 0.5)
    m.set_param(rack_of(SY, p.MX_CUT), 200)
    rest = [q.default for q in p.PARAMS[p.MIX0 : p.MUTE0]]
    win.mixer.flatten()
    assert list(m.P[p.MIX0 : p.MUTE0]) == rest and m.P[p.F_COMP] == 0 and m.P[p.level_of(SY)] == level
    m.undo()
    assert m.P[mix_of(SY, p.M_LOW)] == -9 and m.P[rack_of(SY, p.MX_CUT)] == 200


def test_a_click_on_a_strip_shows_the_rest_of_it(win):
    m, desk = win.model, win.mixer
    win.set_view(MIX)
    QApplication.processEvents()
    heads = {h.track: h for h in desk.findChildren(Head)}
    assert set(heads) == set(range(p.N_TRACKS))
    click(heads[SY], heads[SY].rect().center())
    assert desk.track == SY and desk.name.text() == p.TRACK_LABELS[SY] and desk.held.index == p.X_HELD0 + SY
    assert {k: w.q.index for k, w in desk.knobs.items()} == {k: rack_of(SY, k) for k in range(p.RACK_STRIDE)}
    # toucher un bouton d'une autre tranche la montre aussi, et le bouton marche
    fader = next(w for w in desk.findChildren(Fader) if w.q.index == p.level_of(BA))
    click(fader, fader.rect().center())
    assert desk.track == BA and desk.knobs[p.MX_PUMP].isVisible()
    click(heads[0], heads[0].rect().center())
    assert not desk.knobs[p.MX_PUMP].isVisible()  # le kick est ce qui pompe : rien à régler
    # le point s'allume quand la suite s'entend, pas pour une fréquence déplacée à vide
    assert not heads[SY]._state()[1]
    m.set_param(rack_of(SY, p.MX_MIDF), 2000)
    assert not heads[SY]._state()[1]
    m.set_param(rack_of(SY, p.MX_COMP), 0.4)
    assert heads[SY]._state()[1]
    m.set_param(rack_of(BA, p.MX_SAT), 0.4)
    desk.show_track(SY)
    desk.flatten(SY)  # cette tranche seulement
    assert not heads[SY]._state()[1] and heads[BA]._state()[1] and m.P[rack_of(SY, p.MX_MIDF)] == 900


def test_the_curve_is_pulled_by_its_handles(win):
    m, desk = win.model, win.mixer
    win.set_view(MIX)
    QApplication.processEvents()
    desk.show_track(SY)
    c = desk.curve

    def spot(name):
        return c.places()[name].toPoint()

    hz, gain = rack_of(SY, p.MX_MIDF), mix_of(SY, p.M_MID)
    at = spot("Médiums")
    QTest.mousePress(c, LEFT, NONE, at)
    assert (m.P[hz], m.P[gain]) == (900, 0)  # prendre la poignée ne bouge rien
    to = QPoint(round(c._x(2500)), round(c._y(-9)))
    QTest.mouseMove(c, to)
    QTest.mouseRelease(c, LEFT, NONE, to)
    assert m.P[hz] == pytest.approx(2500, rel=0.04) and m.P[gain] == pytest.approx(-9, abs=0.6)
    assert (spot("Médiums") - to).manhattanLength() < 4
    m.undo()  # la fréquence et la force reviennent ensemble
    assert (m.P[hz], m.P[gain]) == (900, 0)
    at = spot("Coupe-bas")
    QTest.mousePress(c, LEFT, NONE, at)
    QTest.mouseMove(c, QPoint(round(c._x(150)), at.y()))
    QTest.mouseRelease(c, LEFT, NONE, at)
    cut = rack_of(SY, p.MX_CUT)
    assert m.P[cut] == pytest.approx(150, rel=0.08)
    QTest.mouseDClick(c, LEFT, NONE, spot("Coupe-bas"))
    assert m.P[cut] == 20
    # la poignée du coupe-bas, poussée contre le bord, revient au repos exact
    m.set_param(cut, 100)
    at = spot("Coupe-bas")
    QTest.mousePress(c, LEFT, NONE, at)
    QTest.mouseMove(c, QPoint(0, at.y()))
    QTest.mouseRelease(c, LEFT, NONE, QPoint(0, at.y()))
    assert m.P[cut] == 20
    # changer de tranche pendant qu'on tient une poignée la lâche
    QTest.mousePress(c, LEFT, NONE, spot("Aigus"))
    desk.show_track(BA)
    assert c.held is None
    QTest.mouseRelease(c, LEFT, NONE, QPoint(5, 5))
    assert not c.grab().isNull()


@pytest.mark.parametrize("track", [SY, 0])
def test_the_curve_tells_the_truth(track):
    """La courbe dessinée est celle que le moteur applique."""
    from test_mixer import measured

    values = {"cut": 90, "low": 7, "lowf": 210, "mid": -11, "midf": 1700, "midq": 5, "high": 6, "highf": 7000}
    hz, heard = measured(track, **values)
    P = {q.index: q.default for q in p.PARAMS} | {
        p.BY_KEY[f"{p.TRACKS[track]}.{k}"].index: v for k, v in values.items()
    }
    assert np.abs(response(P.get, track, hz) - heard).max() < 0.1


def test_the_live_strip_follows_the_instrument(on_stage):
    on_stage.live.mix_pages.setCurrentIndex(1)
    for t in (BA, SY, p.T_BASS2):
        on_stage.live.sixteen.set_track(t)
        assert [w.q.index for w, _ in on_stage.live.line_strip] == [
            mix_of(t, k) for k in (p.M_LOW, p.M_MID, p.M_HIGH, p.M_PAN, p.M_PHASER)
        ]
        assert on_stage.live.line_name.text() == p.TRACK_LABELS[t]
    assert all(isinstance(w, BigKnob) for w, _ in on_stage.live.line_strip) and on_stage.mixer.findChildren(TrackMute)


@pytest.mark.parametrize("view", [LIVE, MOTIF, MIX, SONG])
def test_every_view_fits_the_smallest_window(win, view):
    win.set_view(view)
    for t in (win.lines[t].more for t in p.SYNTHS):
        t.clicked.emit()
    win.resize(win.minimumSize())
    QApplication.processEvents()
    root = win.centralWidget()
    for w in root.findChildren(object):
        if hasattr(w, "mapTo") and w.isVisible():
            assert w.parentWidget().rect().contains(w.geometry()), (type(w).__name__, w.geometry())


def test_labels_of_the_new_choices_fit(on_stage):
    measure = QFontMetrics(th.font(10))
    for c in on_stage.live.sculptor.findChildren(Choice):
        for name, r in zip(c.names, c._cells(), strict=True):
            assert measure.horizontalAdvance(name) <= r.width() + 2, (c.q.key, name)
