"""Couleurs et polices."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

BG = QColor("#171413")
PANEL = QColor("#221E1C")
WELL = QColor("#1A1715")  # creux : grilles et boutons éteints
RAISED = QColor("#332D2A")
RAISED2 = QColor("#3F3834")  # un temps sur deux, pour lire les quatre temps
LINE = QColor("#3A3330")
TEXT = QColor("#F1E8DF")
DIM = QColor("#A99C91")
EMBER = QColor("#FF7B3A")  # batterie, transport
MOSS = QColor("#5CC8A4")  # basse
IRIS = QColor("#A3ABFF")  # synthé
SAND = QColor("#E3C9A4")  # effets et général
ALERT = QColor("#FF5A4F")


def font(size: float, bold: bool = False) -> QFont:
    """La police de Braise, à cette taille en pixels."""
    f = QFont()
    f.setPixelSize(round(size))
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def write(g: QPainter, r: QRectF, flags: Qt.AlignmentFlag, text: str, room: float = 0.0) -> None:
    """Écrit dans ce rectangle en serrant les lettres si la place manque : d'une langue à l'autre, les mots s'allongent."""
    room, f = room or r.width(), g.font()
    over = g.fontMetrics().horizontalAdvance(text) - room
    if over > 0:
        tight = QFont(f)
        if over > len(text):  # plus d'un point par lettre : des lettres plus petites, elles resteront lisibles
            tight.setPixelSize(max(8, int(f.pixelSize() * room / (room + over))))
            over = QFontMetricsF(tight).horizontalAdvance(text) - room
        tight.setLetterSpacing(
            QFont.SpacingType.AbsoluteSpacing, f.letterSpacing() - max(0.0, min(1.0, over / max(1, len(text))))
        )
        g.setFont(tight)
    g.drawText(r, flags, text)
    g.setFont(f)


def mix(a: QColor, b: QColor, t: float) -> QColor:
    """Une couleur entre `a` et `b`, selon `t` de 0 à 1."""
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )
