"""Le nom du son d'un instrument, et la liste où en choisir un autre."""

from __future__ import annotations

from functools import partial
from typing import override

from PySide6.QtCore import QEvent, QFile, QRectF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPaintEvent
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox, QWidget

from .. import sounds
from ..factory import kind_of
from ..words import WordMap, tr
from . import theme as th
from .canvas import Canvas, entry
from .dialogs import sure
from .model import Model

WHAT = WordMap(
    {"batterie": "cette batterie", "basse": "ce son de basse", "synthe": "ce son de synthé", "pads": "ce jeu de pads"}
)


class SoundButton(Canvas):
    """Clic : la liste. Survoler un nom le fait déjà entendre ; il n'est gardé que si on le choisit."""

    def __init__(
        self, model: Model, track: int, color: QColor, size: tuple[int, int] = (132, 20), parent: QWidget | None = None
    ) -> None:
        super().__init__(model, parent)
        self.track, self.color, self.kind = track, color, kind_of(track)
        self.setFixedSize(*size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Choisir {what}", what=WHAT[self.kind]))
        self.hover = False
        self.said = ("", True)
        model.reloaded.connect(lambda: self._refresh(True))
        model.edited.connect(lambda: self._refresh(False))
        self._refresh(True)

    def _refresh(self, search: bool) -> None:
        said = self.model.sound_name(self.track, search)
        if said != self.said:
            self.said = said
            self.update()

    # --- la liste ---
    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.menu().popup(self.mapToGlobal(self.rect().bottomLeft()))

    def menu(self) -> QMenu:
        """La liste des sons, et de quoi garder ou jeter les siens."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        mine = self._names(menu, self.said[0] if self.said[1] else "")
        menu.addSeparator()
        menu.addAction(tr("Garder ce son...") if self.kind != "pads" else tr("Garder ce jeu de pads..."), self.keep)
        if mine:
            sub = menu.addMenu(tr("Jeter"))
            for n in mine:
                entry(sub, n, partial(self.throw_away, n))
        if self.kind != "pads":  # un jeu de pads apporte ses fichiers : trop lourd pour un simple survol
            self._audible(menu)
        return menu

    def _names(self, menu: QMenu, now: str) -> list[str]:
        """Tous les sons, sous le nom de leur machine s'ils en ont une, puis ceux qu'on a gardés. Rend ces derniers."""
        mine = sounds.saved(self.kind)
        for title, listed in (*sounds.groups(self.kind).items(), (tr("Mes sons"), mine)):
            names = listed if listed is mine else [n for n in listed if n not in mine]
            if names:
                menu.addSection(title)
            for n in names:
                entry(menu, sounds.shown(self.kind, n), partial(self.choose, n), n == now).setData(n)
        return mine

    def _audible(self, menu: QMenu) -> None:
        menu.hovered.connect(lambda a: self.listen(a.data()))
        menu.aboutToHide.connect(self.stop_listening)

    def listen(self, name: str | None) -> None:
        """Fait entendre un son sans le choisir."""
        self.stop_listening()
        if name:
            try:
                values, _ = sounds.load(self.kind, name)
            except (OSError, ValueError):
                return
            self.model.audition(self.track, values)

    def stop_listening(self) -> None:
        """Fin de l'essai : le son en place revient."""
        self.model.audition(self.track, None)

    def choose(self, name: str) -> None:
        """Garde ce son, ou dit pourquoi il est illisible."""
        self.stop_listening()
        try:
            self.model.use_sound(self.track, name)
            self.model.hint.emit(tr("Son : {name}", name=sounds.shown(self.kind, name)))
        except (OSError, ValueError) as e:
            QMessageBox.warning(
                self.window(), "Braise", tr("Impossible de lire « {name} » : {error}", name=name, error=e)
            )

    def keep(self) -> None:
        """Demande un nom, et garde le son en place."""
        name, ok = QInputDialog.getText(
            self.window(),
            "Braise",
            tr("Un nom pour {what} :", what=WHAT[self.kind]),
            text=sounds.shown(self.kind, self.said[0]),
        )
        name = sounds.clean_name(name)
        if not ok or not name:
            return
        old = sounds.twin(self.kind, name)
        if old and not sure(self.window(), tr("Remplacer « {name} » ?", name=old), tr("Remplacer")):
            return
        try:
            self.model.save_sound(self.track, name)
            self.model.hint.emit(tr("« {name} » est gardé : tu le retrouveras dans tous tes projets", name=name))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self.window(), "Braise", tr("Impossible de garder ce son : {error}", error=e))

    def throw_away(self, name: str) -> None:
        """Met un de ses sons à la corbeille, après confirmation."""
        if sure(self.window(), tr("Mettre « {name} » à la corbeille ?", name=name), tr("Jeter")):
            done = QFile.moveToTrash(str(sounds.path_of(self.kind, name)))
            self.model.hint.emit(
                tr("« {name} » est dans la corbeille", name=name)
                if done
                else tr("Impossible de jeter « {name} »", name=name)
            )

    # --- dessin ---
    def title(self) -> str:
        """Le petit mot écrit au-dessus."""
        return tr("Son")

    def placeholder(self) -> str:
        """Ce qui s'écrit quand aucun son connu n'est en place."""
        return tr("Jeux") if self.kind == "pads" else tr("Sons")

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover = True
        name, exact = self.said
        name = sounds.shown(self.kind, name)
        said = (
            tr("Sons")
            if not name
            else tr("Son : {name}", name=name)
            if exact
            else tr("Son : {name}, modifié", name=name)
        )
        self.model.hint.emit(said + tr("   (clic : en choisir un autre, ou garder celui-ci)"))
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.hover = False
        self.model.hint.emit("")
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        (name, exact), align = self.said, Qt.AlignmentFlag
        tall = self.height() > 30
        r = QRectF(self.rect())
        if tall:  # sous un titre, comme les autres choix du panneau
            g.setPen(th.DIM)
            g.setFont(th.font(10))
            g.drawText(QRectF(0, -1, r.width(), 13), align.AlignCenter, self.title())
            r = r.adjusted(1, 13, -1, -1)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.RAISED2 if self.hover else th.RAISED)
        g.drawRoundedRect(r, 4, 4)
        g.setPen(self.color if exact and name else th.TEXT)
        g.setFont(th.font(10 if tall else 11, not tall))
        text = sounds.shown(self.kind, name) + ("" if exact or not name else " *") or self.placeholder()
        if tall:
            text = g.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 4))
            g.drawText(r.adjusted(0, 2, 0, -12), align.AlignCenter, text)
            g.setPen(th.DIM)
            g.drawText(r.adjusted(0, 12, 0, -1), align.AlignCenter, "▾")
        else:
            g.drawText(
                r.adjusted(8, 0, -18, 0),
                align.AlignVCenter | align.AlignLeft,
                g.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 28)),
            )
            g.setPen(th.DIM)
            g.drawText(r.adjusted(0, 0, -7, 0), align.AlignVCenter | align.AlignRight, "▾")


class GoalButton(SoundButton):
    """Le second son d'une ligne, celui vers lequel mène le fondu."""

    def __init__(
        self, model: Model, track: int, color: QColor, size: tuple[int, int] = (132, 20), parent: QWidget | None = None
    ) -> None:
        super().__init__(model, track, color, size, parent)
        self.setAccessibleName(tr("Choisir le second son du fondu"))

    def _refresh(self, _search: bool) -> None:
        said = self.model.goal_name(self.track), True
        if said != self.said:
            self.said = said
            self.update()

    @override
    def menu(self) -> QMenu:
        menu, m = QMenu(self), self.model
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("Le son que j'entends"), lambda: self._hold())
        if self.said[0]:
            menu.addAction(tr("Aucun"), lambda: m.drop_goal(self.track))
        self._names(menu, self.said[0])
        self._audible(menu)
        return menu

    def _hold(self) -> None:
        self.model.hold_goal(self.track)
        self.model.hint.emit(tr("Second son retenu : change le premier, puis passe de l'un à l'autre avec le fondu"))

    @override
    def choose(self, name: str) -> None:
        self.stop_listening()
        try:
            self.model.use_goal(self.track, name)
            self.model.hint.emit(
                tr("Second son : {name}. Glisse le fondu pour y aller", name=sounds.shown(self.kind, name))
            )
        except (OSError, ValueError) as e:
            QMessageBox.warning(
                self.window(), "Braise", tr("Impossible de lire « {name} » : {error}", name=name, error=e)
            )

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover, name = True, sounds.shown(self.kind, self.said[0]) or tr("aucun")
        self.model.hint.emit(
            tr("Second son : {name}   (clic : en choisir un ; le fondu y mène, tous les boutons à la fois)", name=name)
        )
        self.update()

    @override
    def title(self) -> str:
        return tr("Vers")

    @override
    def placeholder(self) -> str:
        return tr("Aucun") if self.height() > 30 else tr("Second son")
