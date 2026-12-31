"""Le tableau du partenaire : l'inviter, choisir sa façon de répondre, et doser son caractère. En vue Live."""

from __future__ import annotations

from dataclasses import replace
from typing import override

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import params as p
from ..places import CMD
from ..words import Words, tr
from . import theme as th
from .canvas import Canvas, row_color
from .model import Model
from .partner import LEADS

WAYS = Words("Répond", "Duel", "Écho§partenaire", "Miroir", "Comble")
SAID = Words(
    "Répond : il écoute une phrase, puis te répond à la suivante ; vous jouez tous les deux",
    "Duel : chacun son tour ; ta ligne se tait pendant qu'il répond",
    "Écho : il redit ce que tu viens de jouer, une demi-mesure plus tard",
    "Miroir : il joue en même temps que toi, et descend quand tu montes",
    "Comble : il ne joue que là où tu te tais",
)
# le nom de chaque touche, hors de son tableau
NAMES = Words(
    "inviter ou renvoyer", *WAYS.raw, "Autre idée", "Garder", "Son de 303", "ligne écoutée", "hauteur§partenaire"
)
HEIGHTS = Words("Grave", "Même hauteur", "Aigu")
ASK, WAY, IDEA, KEEP, DRESS, LEAD, HEIGHT = 0, 1, 6, 7, 8, 9, 10
KEYS = HEIGHT + 1  # les touches, qu'un contrôleur peut aussi presser
FREEDOM, TALK = KEYS, KEYS + 1  # puis les deux dosages
SPOTS = TALK + 1
LEFT = 0.2  # la part de la largeur que prend la grande touche
SHOWN = 12  # tours pendant lesquels une touche reste allumée


class PartnerBoard(Canvas):
    """La grande touche qui l'invite, ses cinq façons de répondre, ses deux dosages, puis ce qu'on lui demande."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(320, 84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Le partenaire qui te répond"))
        self.drag: int | None = None  # le dosage qu'on tient
        self.lit, self.left = -1, 0  # la touche qu'on vient de presser, et pour combien de tours encore
        self.state: tuple = ()

    def rect_of(self, k: int) -> QRectF:
        """La place de chaque touche."""
        wide, third = self.width(), self.height() / 3
        side = LEFT * wide
        if k == ASK:
            return QRectF(1, 1, side - 4, 2 * third - 4)
        if k < IDEA:
            w = (wide - side) / len(WAYS)
            return QRectF(side + (k - WAY) * w + 1, 1, w - 2, third - 3)
        if k >= FREEDOM:
            w = (wide - side) / 2
            return QRectF(side + (k - FREEDOM) * w + 1, third + 1, w - 2, third - 5)
        w = wide / (KEYS - IDEA)
        return QRectF((LEAD, HEIGHT, IDEA, KEEP, DRESS).index(k) * w + 1, 2 * third + 1, w - 2, third - 2)

    def _at(self, pos: QPointF) -> int | None:
        return next((k for k in range(SPOTS) if self.rect_of(k).contains(pos)), None)

    def tick(self) -> None:
        """À chaque tour de l'écran : est-il là, est-ce son tour ?"""
        q = self.model.partner
        if self.left:
            self.left -= 1
        blink = q.waits and int(self.model.X[p.X_STEP]) % 4 < 2
        state = (q.on, q.waits, blink, q.speaking, q.mode, q.taste, q.lead, self.left > 0, self.engine_plays())
        if state != self.state:
            self.state = state
            self.update()

    def engine_plays(self) -> bool:
        """La lecture tourne-t-elle ?"""
        return bool(self.model.engine.playing)

    # --- la main ---
    def press(self, k: int) -> None:
        """Appuie sur une touche, de l'écran ou d'un contrôleur."""
        q = self.model.partner
        if k == ASK:
            q.toggle()
        elif k < IDEA:
            q.choose(k - WAY)
        elif k == IDEA:
            q.think_again()
        elif k == KEEP:
            q.keep()
        elif k == DRESS:
            q.dress()
            self.model.hint.emit(
                tr("{name} : un son de 303   ({cmd}+Z pour revenir)", name=self._name(q.voice), cmd=CMD)
            )
        elif k == LEAD:
            q.listen_to(LEADS[(LEADS.index(q.lead) + 1) % len(LEADS)])
        else:
            q.taste = replace(q.taste, height=(q.taste.height + 2) % 3 - 1)
        if k in (IDEA, KEEP, DRESS):
            self.lit, self.left = k, SHOWN
        self.update()

    def dose(self, k: int, value: float) -> None:
        """Règle l'un des deux dosages, de 0 à 1."""
        q, value = self.model.partner, round(min(1.0, max(0.0, value)), 2)
        q.taste = replace(q.taste, freedom=value) if k == FREEDOM else replace(q.taste, talk=value)
        self.model.hint.emit(self.about(k))
        self.update()

    def _slide(self, pos: QPointF) -> None:
        if self.drag is not None:
            r = self.rect_of(self.drag)
            self.dose(self.drag, (pos.x() - r.left()) / r.width())

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        k = self._at(e.position())
        if k is None or e.button() != Qt.MouseButton.LeftButton:
            return
        if k >= KEYS:
            self.drag = k
            self._slide(e.position())
        else:
            self.press(k)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag is not None:
            self._slide(e.position())
            return
        k = self._at(e.position())
        self.model.hint.emit("" if k is None else self.about(k))

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.drag = None

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        k = self._at(e.position())
        if k is not None and k >= KEYS:
            self.dose(k, self._dosed(k) + e.angleDelta().y() / 2400)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    def _dosed(self, k: int) -> float:
        taste = self.model.partner.taste
        return taste.freedom if k == FREEDOM else taste.talk

    @staticmethod
    def _name(track: int) -> str:
        return {p.T_BASS: tr("Basse 1"), p.T_SYNTH: tr("Synthé 1")}.get(track, p.TRACK_LABELS[track])

    def about(self, k: int) -> str:
        """Ce que fait cette touche."""
        q = self.model.partner
        lead, voice = self._name(q.lead), self._name(q.voice)
        if WAY <= k < IDEA:
            return SAID[k - WAY]
        return {
            ASK: tr("Le partenaire se tait à la prochaine barre, et {voice} reprend ses notes   ({cmd}+T)", voice=voice, cmd=CMD)
            if q.on
            else tr("Inviter le partenaire : {voice} répond à {lead}   ({cmd}+T)", voice=voice, lead=lead, cmd=CMD),
            IDEA: tr("Une autre idée : il répond autrement, dès maintenant"),
            KEEP: tr("Écrire sa réponse dans le motif, sur {voice}, à la place de ce qui y était", voice=voice),
            DRESS: tr("Donner à {voice} un son de 303, proche du tien sans se confondre avec lui", voice=voice),
            LEAD: tr("Il écoute {lead}, ce qui est écrit comme ce que tu joues ; clic : la ligne suivante", lead=lead),
            HEIGHT: tr("Il joue plus grave que toi, à la même hauteur, ou plus aigu"),
            FREEDOM: tr("Sa liberté, {n} % : à zéro il s'en tient à ce que tu joues ; plus haut, il s'écarte et change d'idée",
                        n=round(100 * q.taste.freedom)),
            TALK: tr("Il parle, {n} % : à la moitié il joue autant que toi, moins en dessous, plus au-dessus",
                     n=round(100 * q.taste.talk)),
        }[k]  # fmt: skip

    # --- dessin ---
    def _key(self, g: QPainter, k: int, text: str, on: bool, color: QColor) -> None:
        r = self.rect_of(k)
        g.setPen(QPen(th.LINE, 1))
        g.setBrush(color if on else th.RAISED)
        g.drawRoundedRect(r, 5, 5)
        g.setPen(th.BG if on else th.TEXT)
        th.write(g, r.adjusted(3, 0, -3, 0), Qt.AlignmentFlag.AlignCenter, text)

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, q = self.painter(), self.model.partner
        self._ask_key(g)
        g.setFont(th.font(11, True))
        for i, name in enumerate(WAYS):
            self._key(g, WAY + i, name, q.mode == i, th.MOSS if q.on else th.mix(th.RAISED2, th.MOSS, 0.5))
        g.setFont(th.font(10))
        for k, name in ((FREEDOM, tr("Liberté")), (TALK, tr("Bavard"))):
            self._gauge(g, k, name)
        color = row_color(q.lead)
        for k, text, on in (
            (LEAD, tr("Écoute {lead}", lead=self._name(q.lead)), False),
            (HEIGHT, HEIGHTS[q.taste.height + 1], False),
            (IDEA, tr("Autre idée"), True),
            (KEEP, tr("Garder"), True),
            (DRESS, tr("Son de 303"), True),
        ):
            self._key(g, k, text, on and self.left > 0 and self.lit == k, color)

    def _ask_key(self, g: QPainter) -> None:
        """La grande touche : il est là ou non, et ce qu'il est en train de faire."""
        q, r, align = self.model.partner, self.rect_of(ASK), Qt.AlignmentFlag
        blink = q.waits and int(self.model.X[p.X_STEP]) % 4 >= 2
        on = q.on and not blink
        g.setPen(QPen(th.LINE, 1))
        g.setBrush(
            (th.MOSS if q.speaking or not self.engine_plays() else th.mix(th.RAISED, th.MOSS, 0.55))
            if on
            else th.RAISED
        )
        g.drawRoundedRect(r, 7, 7)
        g.setPen(th.BG if on else th.TEXT)
        g.setFont(th.font(12, True))
        th.write(g, r.adjusted(4, 0, -4, -13), align.AlignCenter, tr("Partenaire"))
        said = (
            tr("à inviter") if not q.on else tr("prêt§partenaire") if not self.engine_plays() else tr("à la barre") if q.waits
            else tr("répond§partenaire") if q.speaking else tr("écoute§partenaire")
        )  # fmt: skip
        g.setFont(th.font(9))
        g.setPen(th.BG if on else th.DIM)
        th.write(g, r.adjusted(4, 0, -4, -6), align.AlignHCenter | align.AlignBottom, said)

    def _gauge(self, g: QPainter, k: int, name: str) -> None:
        r, x, align = self.rect_of(k), self._dosed(k), Qt.AlignmentFlag
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        g.drawRoundedRect(r, 4, 4)
        g.setBrush(th.mix(th.WELL, th.MOSS, 0.45))
        g.drawRoundedRect(QRectF(r.left(), r.top(), max(8.0, r.width() * x), r.height()), 4, 4)
        g.setPen(th.TEXT)
        g.drawText(r.adjusted(8, 0, -8, 0), align.AlignLeft | align.AlignVCenter, name)
        g.drawText(r.adjusted(8, 0, -8, 0), align.AlignRight | align.AlignVCenter, f"{x * 100:.0f} %")
