"""Le choix d'une machine, les modulations et les macros, à la souris."""

import pytest
from hands import LEFT, NONE, click, run
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest

from braise import params as p
from braise import project
from braise.ui.knobs import Knob
from braise.ui.machine_view import MachineSwitch
from braise.ui.panels import MOTIF

SY, CUT = p.T_SYNTH, p.S_CUT


def norm(m, i):
    return p.PARAMS[i].to_norm(m.P[i])


@pytest.fixture
def two(on_stage):
    on_stage.live.sixteen.set_track(SY)
    run(on_stage, 0.05)
    return on_stage


def page(win):
    return win.live.sculptor.pages[SY]


def live_knob(win, index):
    return next(k for k in page(win).findChildren(Knob) if k.q.index == index and k.isVisible())


def turn(widget, up):
    c = widget.rect().center()
    QTest.mousePress(widget, LEFT, NONE, c)
    QTest.mouseMove(widget, c - QPoint(0, up))
    QTest.mouseRelease(widget, LEFT, NONE, c - QPoint(0, up))


def choose(win, switch, machine):
    QTest.mouseClick(switch, LEFT, NONE, switch.cells()[machine].center().toPoint())
    run(win, 0.05)


# --- les machines ---


def test_a_machine_brings_its_five_knobs(two):
    m, switch = two.model, page(two).machines
    for machine in range(1, len(p.MACHINES)):
        choose(two, switch, machine)
        assert m.P[p.S_MACHINE] == machine
        shown = {k.q.index for k in page(two).findChildren(Knob) if k.isVisible()}
        assert (
            set(p.knobs_of(SY, machine)) <= shown and p.S_LEV1 not in shown and {p.S_SUB, p.S_NOISE, p.S_BRUTE} <= shown
        )
        turn(live_knob(two, p.knobs_of(SY, machine)[1]), 20)
        assert norm(m, p.knobs_of(SY, machine)[1]) > p.PARAMS[p.knobs_of(SY, machine)[1]].to_norm(
            p.PARAMS[p.knobs_of(SY, machine)[1]].default
        )
    m.undo()
    m.undo()
    assert m.P[p.S_MACHINE] == len(p.MACHINES) - 2
    choose(two, switch, 0)
    assert live_knob(two, p.S_LEV1)


def test_the_pattern_view_follows(win):
    m = win.model
    assert win.view == MOTIF
    switch = next(w for w in win.lines[SY].findChildren(MachineSwitch))
    choose(win, switch, 2)
    source = win.lines[SY].source
    assert source.currentIndex() == 1 and [k.q.index for k in source.knobs] == list(p.knobs_of(SY, 2))
    assert source.wave.name == "Voyelle" and not any(w.isEnabled() for w in source.idle)
    m.use_sound(SY, "Braise")
    run(win, 0.05)
    assert source.currentIndex() == 0 and source.wave.name == "" and all(w.isEnabled() for w in source.idle)
    m.use_sound(SY, "Tôle")
    assert source.now == p.MACHINES.index("Ferraille")


def test_every_knob_of_every_machine_can_be_reached(win):
    seen = set()
    for track in p.SYNTHS:
        for machine in range(len(p.MACHINES)):
            win.model.set_param(p.S_MACHINE + p.offset(track), machine)
            win.model.reloaded.emit()
            if machine:
                seen |= {k.q.index for k in win.lines[track].source.knobs}
        panel = win.wires_of(track)
        seen |= {w.q.index for w in (*panel.pickers, *panel.knobs, *panel.choices)}
        seen |= {w.q.index for w in win.lines[track].findChildren(MachineSwitch)}
    seen |= {k.q.index for k in win.live.macros.knobs}
    new = {i for t in p.SYNTHS for i in range(p.S_MACHINE + p.offset(t), p.S_END + 1 + p.offset(t))} | {
        p.MACRO0 + k for k in range(p.N_MACROS)
    }
    assert seen == new


def test_the_window_did_not_grow(win):
    assert win.minimumWidth() <= 1340 and win.minimumHeight() <= 844


# --- les modulations ---


def test_wiring_a_modulation(two):
    m, panel = two.model, two.wires_of(SY)
    m.set_param(p.S_MACHINE, 2)
    panel.open_under(two.live.sculptor)
    assert not panel.used()
    source, to = panel.pickers[:2]
    names = [a.text() for a in to.menu().actions() if a.text()]
    assert names[-5:] == ["Voyelle", "Taille", "Râle", "Souffle", "Foule"]
    source.choose(p.MOVERS.index("Contour 3"))
    to.choose(names.index("Voyelle"))
    turn(panel.knobs[0], 40)
    assert (m.P[p.S_FROM], m.P[p.S_TO]) == (3, 9) and m.P[p.S_AMOUNT] > 0.2 and panel.used()
    assert panel.says[0].text().startswith("+")
    panel.hide()
    m.undo(), m.undo(), m.undo()
    assert not panel.used() and m.P[p.S_AMOUNT] == 0


# --- les macros ---


def test_linking_knobs_to_a_macro(two):
    m, board = two.model, two.live.macros
    knob, before = live_knob(two, CUT), norm(two.model, CUT)
    m.set_param(p.MACRO0, 0.2)
    click(board.tags[0], board.tags[0].rect().center())
    assert m.linking == 0 and m.P[p.MACRO0] == 1.0
    turn(knob, 30)
    turn(live_knob(two, p.S_REVERB), 20)
    way = m.reach(CUT)
    assert way > 0.05 and norm(m, CUT) == pytest.approx(before)  # le bouton n'a pas bougé : il est lié
    run(two, 0.05)
    assert two.engine.LINK[0, CUT] == pytest.approx(way)
    click(board.tags[0], board.tags[0].rect().center())
    assert m.linking is None and m.P[p.MACRO0] == pytest.approx(0.2)
    # tourner la macro mène la coupure là où on l'avait mise
    m.set_param(p.MACRO0, 1.0)
    assert p.PARAMS[CUT].to_norm(m.sounding(CUT)) == pytest.approx(before + way)
    m.set_param(p.MACRO0, 0.5)
    assert p.PARAMS[CUT].to_norm(m.sounding(CUT)) == pytest.approx(before + way / 2)
    assert m.pushed_by(CUT) == [0] and "macro" in knob.describe()


def test_a_double_click_unlinks(two):
    m, knob = two.model, live_knob(two, CUT)
    two.live.macros.link(1)
    turn(knob, 30)
    turn(live_knob(two, p.S_RES), 30)
    QTest.mouseDClick(knob, LEFT, NONE, knob.rect().center())
    assert m.reach(CUT) is None and m.reach(p.S_RES) is not None
    m.clear_macro(1)
    assert not m.song.macros and not two.engine.LINK.any()


def test_links_can_be_undone(two):
    m, knob = two.model, live_knob(two, CUT)
    two.live.macros.link(0)
    turn(knob, 30)
    way = m.reach(CUT)
    two.live.macros.link(0)
    m.undo()
    assert m.reach(CUT) is None and not two.engine.LINK.any()
    m.redo()
    assert m.reach(CUT) == pytest.approx(way) and two.engine.LINK[0, CUT] == pytest.approx(way)


def test_a_macro_says_what_it_does(two):
    m, knob = two.model, two.live.macros.knobs[0]
    assert knob.name == "Macro 1" and "Lier" in knob.describe()
    two.live.macros.link(0)
    turn(live_knob(two, CUT), 30)
    assert knob.name == "Coupure"
    turn(live_knob(two, p.S_RES), 10)
    assert knob.name == "Coupure + 1"
    two.live.macros.link(0)
    m.name_macro(0, "Ouverture")
    assert knob.name == "Ouverture" and "Coupure" in knob.describe()
    assert [a.text() for a in knob.menu().actions() if a.text()][-1] == "Tout délier"
    m.undo()
    assert knob.name == "Coupure + 1"


def test_linking_stops_when_leaving(two, tmp_path):
    m = two.model
    m.set_param(p.MACRO0, 0.3)
    two.live.macros.link(0)
    assert m.snapshot()[0][p.MACRO0] == pytest.approx(0.3)  # ce qui se sauve n'est pas la macro à fond
    turn(two.live.macros.knobs[0], 10)  # tourner la macro elle-même : on a fini de la régler
    assert m.linking is None
    two.live.macros.link(0)
    two.set_view(MOTIF)
    assert m.linking is None


def test_macros_are_saved_with_the_project(two, tmp_path):
    m = two.model
    two.live.macros.link(2)
    turn(live_knob(two, CUT), 30)
    two.live.macros.link(2)
    way, path = m.reach(CUT), tmp_path / "a.braise"
    project.save(path, *m.snapshot())
    m.clear_macro(2)
    m.load(*project.load(path))
    assert m.reach(CUT) == pytest.approx(way, abs=1e-4) and two.engine.LINK[2, CUT] == pytest.approx(way, abs=1e-4)


def test_a_macro_can_loop_like_any_knob(two):
    assert p.can_link(CUT) and not p.can_link(p.MACRO0) and not p.can_link(p.S_MACHINE)
    from braise.song import can_loop

    assert can_loop(p.MACRO0)
