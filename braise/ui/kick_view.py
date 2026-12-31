"""La suite des boutons du kick, dans une petite fenêtre qui se referme d'un clic à côté."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QHideEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from .. import params as p
from . import theme as th
from .knobs import Knob
from .model import Model


class KickPanel(QFrame):
    """Le panneau du kick, ouvert depuis son bouton."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.model = model
        self.setObjectName("kick")
        self.setStyleSheet(f"#kick {{ background: {th.PANEL.name()}; border: 1px solid {th.RAISED2.name()}; }}")
        box = QHBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 8)
        box.setSpacing(8)
        self.knobs = [Knob(model, i, th.EMBER) for i in range(p.KICK0, p.KICK_END)]
        for k in self.knobs:
            box.addWidget(k)

    def used(self) -> bool:
        """Un de ces boutons a-t-il quitté sa position neutre ?"""
        return any(self.model.P[i] != p.PARAMS[i].default for i in range(p.KICK0, p.KICK_END))

    def open_under(self, button: QWidget) -> None:
        """S'ouvre juste sous ce bouton."""
        for k in self.knobs:
            k.update()
        self.adjustSize()
        self.move(button.mapToGlobal(QPoint(0, button.height() + 4)))
        self.show()

    @override
    def hideEvent(self, e: QHideEvent) -> None:
        if button := self.parentWidget():
            button.update()  # le bouton s'allume quand le kick n'est plus neutre
        super().hideEvent(e)
