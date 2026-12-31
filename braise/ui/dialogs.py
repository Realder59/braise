"""Les questions posées à l'utilisateur, avec des boutons qui disent ce qu'ils font."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from .. import APP_NAME
from ..words import tr

Button = QMessageBox.StandardButton


def ask(parent: QWidget, question: str, choices: dict[Button, str]) -> Button:
    """Pose une question. Échap vaut toujours « Annuler »."""
    buttons = Button.NoButton
    for button in choices:
        buttons |= button
    box = QMessageBox(QMessageBox.Icon.NoIcon, APP_NAME, question, buttons, parent)
    for button, label in choices.items():
        box.button(button).setText(label)
    return Button(box.exec())


def sure(parent: QWidget, question: str, yes: str, no: str = "") -> bool:
    """Demande avant d'écraser ou de jeter. `yes` et `no` : ce que disent les deux boutons."""
    return ask(parent, question, {Button.Ok: yes, Button.Cancel: no or tr("Annuler")}) == Button.Ok


def may_replace(parent: QWidget, name: str) -> bool:
    """Demande avant d'écraser un fichier qui existe."""
    question = tr("« {name} » existe déjà dans ce dossier. Le remplacer ?", name=name)
    return sure(parent, question, tr("Remplacer"))
