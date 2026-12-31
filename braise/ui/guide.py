"""Les fenêtres d'aide : les raccourcis, les appareils MIDI, la version."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from .. import APP_NAME, VERSION
from ..places import CMD, WINDOWS
from ..words import tr
from . import keys
from .keymap import KEY_DOWN, KEY_ERASE, KEY_GESTURES, KEY_UP, pad_rows


def shortcuts(parent: QWidget) -> None:
    """Les raccourcis des vues Motif, Morceau et Mixage."""
    whites, blacks, rows = keys.row(keys.WHITES, " "), keys.row(keys.BLACKS, " "), pad_rows()
    down, up = keys.letter(KEY_DOWN), keys.letter(KEY_UP)
    QMessageBox.information(
        parent,
        tr("Raccourcis"),
        (
            tr(
                "Espace : lecture ou arrêt ; {cmd}+R : enregistrer ce que tu joues\n"
                "1 à 8, ou {cmd}+1 à {cmd}+8 : choisir un motif ; 9 et 0 : les huit motifs d'avant, les huit d'après\n"
                "Tab : le clavier joue la basse, le synthé ou les pads\n\n"
                "Basse et synthé :\n"
                "{whites} : notes blanches ; {blacks} : dièses\n"
                "{down} et {up} : octave en dessous, au-dessus\n\n"
                "Pads : seize touches en carré, {rows} ; Maj pour accentuer\n"
                "Mes sons : dépose des fichiers audio sur les pads, ou {cmd}+I\n"
                "Clic droit sur un pad : ses options\n\n"
                "{cmd}+K : la table de mixage, un aller-retour ; clic droit sur un haut-parleur : cette piste seule\n"
                "{cmd}+L : passer du motif au morceau ; B : boucle ; Retour : revenir au début\n"
                "Flèches gauche et droite : retour et avance rapides dans le morceau ; tenir la touche fait défiler\n"
                "Glisser sur la règle : sélectionner des mesures, puis {cmd}+C, {cmd}+V, {cmd}+D ou Effacer\n"
                "{cmd}+molette ou pincer : agrandir le morceau\n\n"
                "Synthé en Poly : clic pour ajouter une note, clic droit pour poser un accord,\n"
                "Maj+glisser pour déplacer tout l'accord, glisser sur Lié pour le prolonger\n\n"
                "Boutons : glisser vers le haut ou le bas, Maj pour affiner, double-clic pour revenir au départ\n"
                "Pas : clic pour poser, Maj+clic ou clic droit pour accentuer\n"
                "{cmd}+clic sur un pas : le régler à part (chance, coups, décalage, et tous les boutons de l'instrument)\n"
                "+ à côté de la mesure 1 : allonger le motif, jusqu'à quatre mesures\n\n"
                "Le projet en cours est gardé automatiquement et revient au prochain lancement.",
                cmd=CMD,
                whites=whites,
                blacks=blacks,
                down=down,
                up=up,
                rows=rows,
            )
        ),
    )


def live_shortcuts(parent: QWidget) -> None:
    """Les raccourcis de la vue Live."""
    high, low = keys.row(keys.SIXTEEN[:8], " "), keys.row(keys.SIXTEEN[8:], " ")
    write, loop, play, shift, mute, ground, launch = map(keys.letter, keys.MODES)
    root, first, last = map(keys.letter, (keys.SIXTEEN[8], keys.STAGE[0], keys.STAGE[-1]))
    gestures, erase = keys.letter(KEY_GESTURES), keys.letter(KEY_ERASE)
    QMessageBox.information(
        parent,
        tr("Raccourcis de la vue Live"),
        (
            tr(
                "{cmd}+J : ouvrir ou quitter la vue Live ; Espace : lecture ou arrêt ; Échap : tout lâcher\n"
                "1 à 8 : lancer un motif ; 9 et 0 : les huit motifs d'avant, les huit d'après\n"
                "{cmd}+K : la table de mixage, un aller-retour\n"
                "Flèches gauche et droite : l'instrument ; haut et bas : la rangée ; Tab : Notes, Pistes ou Pads\n\n"
                "Les seize touches {high} et {low} changent de rôle :\n"
                "{write}, Poser : les pas de la rangée choisie (Maj pour accentuer)\n"
                "{loop}, Boucler : les pas tenus tournent seuls tant que tu les tiens\n"
                "{play}, Jouer : des notes de la gamme, ou les percussions ; enregistrées si le bouton rouge est allumé\n"
                "{shift}, Transposer : toute la séquence change de hauteur ; {root} la rend telle qu'elle est écrite\n"
                "{mute}, Couper : couper et rétablir les pistes\n"
                "{ground}, Le sol : l'accord change sous la note que tu tiens ; la même touche le ramène\n"
                "{launch}, Lancer : choisis des pistes, puis un motif (1 à 8) : elles seules le jouent ; Échap les ramène\n\n"
                "Rangée du bas, {first} à {last} : les huit effets de scène, tant que tu les tiens\n\n"
                "{gestures}  boucler mes gestes : tourne un bouton pendant la lecture, son mouvement se répète avec le motif\n"
                "{erase}  effacer les gestes du motif ; clic droit sur un bouton : le sien seulement\n"
                "Fondu, en haut de l'instrument : choisis un second son à droite, puis glisse de l'un à l'autre ;\n"
                "chaque bouton règle toujours le son le plus proche\n"
                "Revenir : retrouver le son qu'avait l'instrument en arrivant dans la vue Live\n\n"
                "Grille : clic pour poser, glisser pour dessiner, Maj+clic pour accentuer, Alt+clic pour boucler la rangée ici",
                cmd=CMD,
                high=high,
                low=low,
                write=write,
                loop=loop,
                play=play,
                shift=shift,
                root=root,
                mute=mute,
                ground=ground,
                launch=launch,
                first=first,
                last=last,
                gestures=gestures,
                erase=erase,
            )
            + _partner_help()
            + _keeping_help()
            + _pressure_help()
        ),
    )


def midi(parent: QWidget) -> None:
    """Comment brancher un clavier ou un contrôleur."""
    QMessageBox.information(
        parent,
        tr("Appareils MIDI"),
        (
            tr(
                "Branche un clavier ou un contrôleur : Braise le reconnaît aussitôt.\n\n"
                "Les touches jouent l'instrument affiché, les pads jouent les seize pads. Tout s'enregistre dans le motif "
                "quand le bouton rouge est allumé, comme au clavier de l'ordinateur.\n"
                "La molette de hauteur dévie la note d'un ton, la pédale la tient.\n"
                "La molette de modulation mène au second son de l'instrument, ou ouvre son filtre s'il n'en a pas.\n\n"
                "Associer un bouton ({cmd}+Maj+A) : clique sur un bouton de l'écran, puis tourne celui de ton contrôleur. "
                "En vue Live, il suivra l'instrument affiché. Échap pour finir.\n"
                "Un bouton physique ne prend la main qu'en passant par la position affichée : le son ne saute jamais.\n\n"
                "Synthés et boîtes à rythmes : dans Appareils MIDI ({cmd}+Maj+M), choisis la machine que joue chaque piste, "
                "celles qui reçoivent l'horloge, ou celle dont Braise suit le tempo.",
                cmd=CMD,
            )
        ),
    )


def about(parent: QWidget) -> None:
    """Le nom et la version."""
    QMessageBox.about(
        parent,
        tr("À propos de {app}", app=APP_NAME),
        (
            f"{APP_NAME} {VERSION}\n\n"
            + tr("Groovebox : batteries, basses et synthés calculés en direct, et tes propres sons sur les pads.")
        ),
    )


def _partner_help() -> str:
    """La 303 qui répond à celle qu'on joue."""
    said = tr(
        "Le partenaire ({cmd}+T) : une seconde basse écoute la tienne et lui répond. L'onglet du bas choisit comment, "
        "et ce qu'il se permet ; « Garder » écrit sa réponse dans le motif",
        cmd=CMD,
    )
    return f"\n\n{said}"


def _keeping_help() -> str:
    """Ce qu'on garde après l'avoir joué : tout un passage, ou quelques mesures sur un pad."""
    impro = tr(
        "Garder l'impro ({cmd}+G) : ce que tu viens de jouer devient un morceau modifiable, sans rien arrêter ; "
        "{cmd}+Maj+G l'ouvre. Clic droit sur le bouton : choisir combien, ou un passage d'avant",
        cmd=CMD,
    )
    grab = tr(
        "Reprendre ({cmd}+P) : les dernières mesures que tu viens d'entendre vont sur un pad. L'onglet du bas choisit "
        "combien, et de quel instrument ; « Entrée » écoute le micro",
        cmd=CMD,
    )
    return f"\n\n{impro}\n\n{grab}"


def _pressure_help() -> str:
    """Ce qui ne vaut que sur un Mac."""
    if WINDOWS:
        return ""
    return "\n\n" + tr(
        "Pression : en tenant un bouton, appuie plus fort sur le trackpad, jusqu'au deuxième clic. "
        "Il monte avec ton doigt, puis revient.\n"
        "Les niveaux n'y réagissent pas. Le bouton « Pression », en haut de l'instrument : "
        "clic pour la couper ou la remettre, glisser pour régler sa force"
    )
