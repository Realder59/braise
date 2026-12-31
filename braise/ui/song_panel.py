"""Le cadre du morceau : la frise, la boucle, l'avance et le retour rapides, et ce qu'on fait des mesures choisies."""

from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QTimer, Signal

from .. import params as p
from ..places import CMD
from ..words import tr
from . import theme as th
from .buttons import Skip, Switch, Tag
from .model import Model
from .panels import Panel, caption
from .song_view import SongView

SKIP, SCAN = 4, (2, 4)  # mesures sautées d'un clic ; puis à chaque temps, bouton tenu, d'abord et ensuite
HELD, FASTER = 350, 8  # millisecondes avant de défiler, et temps passés avant d'accélérer
SAME = 0.3  # secondes entre deux sauts qui s'enchaînent


class SongPanel(Panel):
    """Le morceau à l'écran. `deck` dit quelle moitié des boutons est affichée en dessous."""

    pattern_chosen = Signal(int)
    record_wanted = Signal()
    deck_chosen = Signal(int)

    def __init__(self, model: Model, deck: Callable[[], int]) -> None:
        super().__init__(tr("Morceau"), th.SAND)
        self.model, self.engine = model, model.engine
        self.looping = False
        self.way = 1  # le sens où l'on saute : 1 avance, -1 recule
        self.scanned = 0  # les sauts faits depuis que le bouton est tenu
        self.skipped = (0.0, 0)  # le dernier saut demandé : quand, et vers quelle mesure
        self.skipper = QTimer(self)
        self.skipper.timeout.connect(self.skip_on)
        self.view = SongView(model)
        self.view.on_selection = self.apply_loop
        self.view.on_pick_pattern = self.pattern_chosen.emit
        self._fill_head(deck)
        self.box.addWidget(self.view, 1)

    def _fill_head(self, deck: Callable[[], int]) -> None:
        m = self.model
        rec = Tag(
            m,
            tr("Enregistrer mes gestes"),
            tr("Pendant la lecture, retient tout ce que tu fais aux boutons   (R)"),
            th.ALERT,
            lit=lambda: m.recording,
        )
        rec.clicked.connect(self.record_wanted)
        loop = Tag(
            m,
            tr("Boucle"),
            tr("Rejouer le morceau, ou les mesures sélectionnées sur la règle   (B)"),
            th.SAND,
            lit=lambda: self.looping,
        )
        loop.clicked.connect(self.toggle_loop)
        wipe = Tag(
            m,
            tr("Effacer ce mouvement"),
            tr("Le bouton affiché en bas ne bougera plus   ({cmd}+Z pour revenir)", cmd=CMD),
        )
        wipe.clicked.connect(m.clear_lane)
        self.tags = (rec, loop)
        back = tr(
            "Retour rapide : un clic recule de {n} mesures, tenir le bouton fait défiler   (flèche gauche)", n=SKIP
        )
        on = tr("Avance rapide : un clic avance de {n} mesures, tenir le bouton fait défiler   (flèche droite)", n=SKIP)
        self.skips = (Skip(m, -1, tr("Retour rapide"), back), Skip(m, 1, tr("Avance rapide"), on))
        for w in self.skips:
            w.pressed.connect(lambda way=w.way: self.skip(way))
            w.released.connect(self.skipper.stop)
        self.time = caption("", 12)
        decks = Switch(
            m,
            (tr("Basses et synthés"), tr("Batterie, pads, effets")),
            tr("Choisir les boutons affichés sous le morceau"),
            deck,
            size=(132, 22),
        )
        decks.chosen.connect(self.deck_chosen)
        for x in (rec, loop, wipe):
            self.head.addWidget(x)
        self.head.addSpacing(8)
        for x in (*self.skips, self.time):
            self.head.addWidget(x)
        self.head.addStretch(1)
        self.head.addWidget(decks)

    # --- le temps qui passe ---
    def tick(self) -> None:
        """Suit la lecture : le repère sur la frise, et la mesure où l'on en est."""
        self.view.tick()
        size, bar = self.model.song.size, 240.0 / float(self.model.P[p.G_TEMPO])

        def clock(bars: float) -> str:
            return "{}:{:02d}".format(*divmod(int(bars * bar), 60))

        at = self.engine.position
        text = (
            tr("Mesure {bar} sur {size}     {now} / {end}", bar=int(at) + 1, size=size, now=clock(at), end=clock(size))
            if size
            else tr("Morceau vide")
        )
        if text != self.time.text():
            self.time.setText(text)

    def start_over(self) -> None:
        """Un autre morceau vient d'arriver : la frise le montre en entier, depuis le début."""
        self.view.show_selection()
        self.view.zoom = 0.0
        self.view.scroll_to(0)

    # --- où l'on en est de la lecture ---
    def toggle_loop(self) -> None:
        """Boucle sur le morceau, ou sur les mesures choisies."""
        self.looping = not self.looping
        self.apply_loop()
        self.refresh_tags()

    def apply_loop(self) -> None:
        """Dit au moteur quelles mesures rejouer."""
        self.engine.loop(self.looping, *(self.view.selection or ()))

    def refresh_tags(self) -> None:
        """L'enregistrement ou la boucle vient de changer."""
        for tag in self.tags:
            tag.update()

    def rewind(self) -> None:
        """Revient au début."""
        self.engine.seek(0)
        self.view.scroll_to(0)

    def skip(self, way: int) -> None:
        """Avance (1) ou recule (-1) de quelques mesures, puis défile jusqu'à `skipper.stop()`."""
        if not self.model.song.size:
            self.model.hint.emit(tr("Le morceau est vide : pose d'abord des motifs dans la rangée Motifs"))
            return
        self.way, self.scanned = way, 0
        when, bar = self.skipped
        if time.perf_counter() - when > SAME:  # sinon le son n'y est peut-être pas encore : on part d'où il va
            bar = int(self.engine.position) if self.engine.playing else self.engine.cue
        self._skip_to(bar, SKIP)
        self.skipper.start(HELD)

    def skip_on(self) -> None:
        """Le bouton est tenu : un saut de plus, à chaque temps du morceau."""
        if not self.engine.song_mode:
            self.skipper.stop()
            return
        self.scanned += 1
        self._skip_to(self.skipped[1], SCAN[self.scanned > FASTER])
        self.skipper.setInterval(round(60000 / float(self.model.P[p.G_TEMPO])) if self.engine.playing else 120)

    def _skip_to(self, bar: int, by: int) -> None:
        goal = min(self.model.song.size - 1, max(0, bar + self.way * by))
        self.skipped = (time.perf_counter(), goal)
        if goal == bar:  # au bout du morceau, il n'y a plus rien à sauter
            self.skipper.stop()
            return
        self.engine.skip(goal)
        self.view.show_bar(goal)

    # --- les mesures choisies ---
    def _selection(self) -> tuple[int, int] | None:
        if self.engine.song_mode and self.view.selection:
            a, b = self.view.selection
            if a < min(b, self.model.song.size):
                return a, min(b, self.model.song.size)
        if self.engine.song_mode:
            self.model.hint.emit(tr("Sélectionne d'abord des mesures en glissant sur la règle"))
        return None

    def copy_bars(self) -> None:
        """Retient les mesures choisies."""
        if sel := self._selection():
            self.model.copy_bars(*sel)
            n = sel[1] - sel[0]
            self.model.hint.emit(tr("{n} mesures copiées : {cmd}+V les insère au repère de départ", n=n, cmd=CMD))

    def paste_bars(self) -> None:
        """Insère les mesures retenues au repère de départ."""
        at = self.engine.cue
        if n := self.model.paste_bars(at):
            self.view.show_selection(at, at + n)

    def duplicate_bars(self) -> None:
        """Répète les mesures choisies juste après elles."""
        if sel := self._selection():
            self.model.duplicate_bars(*sel)
            self.view.show_selection(sel[1], min(p.MAX_BARS, 2 * sel[1] - sel[0]))

    def delete_bars(self) -> None:
        """Enlève les mesures choisies ; la suite se rapproche."""
        if sel := self._selection():
            self.model.delete_bars(*sel)
            self.view.show_selection()

    def select_all_bars(self) -> None:
        """Choisit le morceau entier."""
        if self.engine.song_mode:
            self.view.show_selection(0, self.model.song.size)
