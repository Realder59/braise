"""La vue du morceau : une règle, les motifs, les pistes et le mouvement d'un bouton."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import project
from ..params import (
    MAX_BARS,
    MUTE0,
    N_TRACKS,
    PARAMS,
    ROWS,
    T_BASS,
    T_BASS2,
    T_PADS,
    T_SYNTH,
    T_SYNTH2,
    TRACK_LABELS,
    full_name,
)
from ..song import is_steps, value_at
from ..words import comma, tr
from . import theme as th
from .canvas import Canvas, Hit, row_color
from .model import Model

# de haut en bas : la batterie, les basses, les synthés, les pads
ORDER = (*range(T_BASS), T_BASS, T_BASS2, T_SYNTH, T_SYNTH2, T_PADS)


def lane_color(index: int) -> QColor:
    """La couleur de la piste à qui appartient ce réglage."""
    owner = PARAMS[index].key.split(".")[0]
    return row_color(ROWS.index(owner)) if owner in ROWS else th.SAND


class SongView(Canvas):
    """La vue Morceau : la chaîne des motifs, les pistes et les courbes de mouvement."""

    GUTTER, RULER, CHAIN, ROW, LIST = 134, 20, 28, 14, 15
    TRACKS_Y = RULER + CHAIN + 5
    LANE_Y = TRACKS_Y + ROW * N_TRACKS + 8

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(self.LANE_Y + 70)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName(tr("Morceau"))
        self.selection: tuple[int, int] | None = None
        self.on_selection = lambda: None
        self.on_pick_pattern = lambda _i: None
        self.zoom = 0.0  # largeur d'une mesure ; 0 : tout le morceau tient dans la vue
        self.frozen = 0.0
        self.first = 0.0  # première mesure visible
        self.list_top = 0
        self.drag: Hit | None = None  # ce que tient la main
        self.hot: int | None = None  # le point sous la souris
        self.head = -1.0
        self.cache: QPixmap | None = None
        for signal in (model.reloaded, model.song_edited, model.steps_edited):
            signal.connect(self.refresh)
        model.lane_picked.connect(self._reveal)

    # --- géométrie ---
    def _w(self) -> float:
        if self.frozen or self.zoom:  # la vue ne bouge pas sous la souris pendant qu'elle tire
            return self.frozen or self.zoom
        size = self.model.song.size
        return max(8.0, (self.width() - self.GUTTER - 6) / max(16, size + max(4, size // 12)))

    def x_of(self, bar: float) -> float:
        """Où tombe cette mesure à l'écran."""
        return self.GUTTER + (bar - self.first) * self._w()

    def bar(self, x: float) -> float:
        """La mesure qui se trouve à cet endroit."""
        return self.first + (x - self.GUTTER) / self._w()

    def visible_bars(self) -> float:
        """Combien de mesures tiennent à l'écran."""
        return (self.width() - self.GUTTER) / self._w()

    def scroll_to(self, first: float) -> None:
        """Fait commencer la vue à cette mesure, sans dépasser la fin du morceau."""
        self.first = max(
            0.0, min(first, MAX_BARS - self.visible_bars(), max(0.0, self.model.song.size + 8 - self.visible_bars()))
        )
        self.refresh()

    def show_bar(self, bar: int) -> None:
        """Fait voir cette mesure, sans bouger la vue si elle y est déjà."""
        if not self.first <= bar < self.first + self.visible_bars():
            self.scroll_to(bar - 1)
        self.update()

    def _lane_box(self) -> QRectF:
        return QRectF(self.GUTTER, self.LANE_Y, self.width() - self.GUTTER, self.height() - self.LANE_Y)

    def lane_y(self, value: float) -> float:
        """La hauteur à l'écran d'une valeur de mouvement (0 à 1)."""
        box = self._lane_box()
        return box.bottom() - 7 - value * (box.height() - 14)

    def _lane_value(self, y: float) -> float:
        box = self._lane_box()
        value = min(1.0, max(0.0, (box.bottom() - 7 - y) / (box.height() - 14)))
        q = PARAMS[self.model.lane]
        return q.to_norm(q.from_norm(value)) if q.curve == "int" else value

    def _names(self) -> list[int]:
        """Les boutons à lister : ceux qui bougent, et celui qu'on regarde."""
        lanes = sorted(self.model.song.lanes)
        return lanes if self.model.lane in lanes else [self.model.lane, *lanes]

    def _rows(self) -> int:
        return max(1, int((self.height() - self.LANE_Y) // self.LIST))

    def _reveal(self) -> None:
        """Fait défiler la liste jusqu'au bouton choisi."""
        k, rows = self._names().index(self.model.lane), self._rows()
        self.list_top = min(k, max(self.list_top, k - rows + 1))
        self.refresh()

    def refresh(self) -> None:
        """Redessine tout : le morceau a changé."""
        self.cache = None
        rows = self._rows()
        self.list_top = max(0, min(self.list_top, len(self._names()) - rows))
        self.update()

    @override
    def resizeEvent(self, _e: QResizeEvent) -> None:
        self.scroll_to(self.first)
        self._reveal()

    def show_selection(self, a: int | None = None, b: int | None = None) -> None:
        """Choisit les mesures de `a` à `b` ; sans elles, plus rien n'est choisi."""
        self.selection = (a, b) if a is not None and b is not None and b > a else None
        self.on_selection()
        self.update()

    # --- souris ---
    def _near_point(self, pos: QPointF) -> int | None:
        best, found = 8.0, None
        for k, (bar, y) in enumerate(self.model.song.lanes.get(self.model.lane, [])):
            d = max(abs(self.x_of(bar) - pos.x()), abs(self.lane_y(y) - pos.y()))
            if d < best:
                best, found = d, k
        return found

    def _hit(self, pos: QPointF) -> Hit | None:
        x, y, bar = pos.x(), pos.y(), int(self.bar(pos.x()) // 1)
        size = self.model.song.size
        if x < self.GUTTER:
            if self.TRACKS_Y <= y < self.TRACKS_Y + self.ROW * N_TRACKS:
                return ("name", ORDER[int((y - self.TRACKS_Y) // self.ROW)])
            k = int((y - self.LANE_Y) // self.LIST) + self.list_top
            return ("list", self._names()[k]) if y >= self.LANE_Y and k < len(self._names()) else None
        if not 0 <= bar < MAX_BARS:
            return None
        if y < self.RULER:
            return ("end",) if size and abs(x - self.x_of(size)) < 6 else ("ruler", bar)
        if y < self.RULER + self.CHAIN:
            return ("chain", bar)
        if self.TRACKS_Y <= y < self.TRACKS_Y + self.ROW * N_TRACKS:
            return ("track", bar, ORDER[int((y - self.TRACKS_Y) // self.ROW)]) if bar < size else None
        return ("lane", self._near_point(pos)) if y >= self.LANE_Y and size else None

    def _lane_bar(self, e: QMouseEvent) -> float:
        """La mesure visée dans le mouvement, calée sur le temps ; Maj pour viser librement."""
        bar = min(float(self.model.song.size), max(0.0, self.bar(e.position().x())))
        return bar if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else round(bar * 4) / 4

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        hit, m, song = self._hit(e.position()), self.model, self.model.song
        right = e.button() == Qt.MouseButton.RightButton
        if not hit:
            return
        self.frozen = self._w()
        kind = hit[0]
        if kind == "name":
            m.toggle_mute(hit[1])
        elif kind == "list":
            m.pick_lane(hit[1])
        elif kind == "ruler":
            self.drag = ("ruler", hit[1], False)
        elif kind == "end":
            m.checkpoint()
            self.drag = ("end", song.copy())
        elif kind == "chain":
            if right:
                if hit[1] < song.size:
                    self.on_pick_pattern(int(song.chain[hit[1]]))
                return
            m.checkpoint()
            self.drag = ("chain", hit[1])
            song.put(hit[1], m.pattern)
            m.song_changed()
        elif kind == "track":
            m.checkpoint()
            _, bar, track = hit
            value = not song.mute[bar, track]
            self.drag = ("track", bar, track, value)
            song.mute[bar, track] = value
            m.song_changed()
        elif kind == "lane":
            self._press_lane(hit[1], e)

    def _press_lane(self, k: int | None, e: QMouseEvent) -> None:
        """Un clic dans le mouvement : prend le point `k`, ou en pose un ; le clic droit l'enlève."""
        m, song = self.model, self.model.song
        if e.button() == Qt.MouseButton.RightButton:
            if k is not None:
                m.checkpoint()
                song.drop_point(m.lane, k)
                self.hot = None
                m.song_changed()
            return
        m.checkpoint()
        if k is None:
            k = song.add_point(m.lane, self._lane_bar(e), self._lane_value(e.position().y()))
            if k is None:
                m.hint.emit(tr("Ce mouvement a déjà le plus grand nombre de points possible"))
                return
            m.song_changed()
        self.drag = ("lane", k)
        self.hot = k
        self._say_point(k)

    def _say_point(self, k: int) -> None:
        bar, y = self.model.song.lanes[self.model.lane][k]
        q = PARAMS[self.model.lane]
        self.model.hint.emit(
            tr(
                "{name} : {value}, mesure {bar}",
                name=full_name(self.model.lane),
                value=q.text(q.from_norm(y)),
                bar=comma(f"{bar + 1:g}"),
            )
            + tr("   (glisser : déplacer, Maj : sans caler sur le temps, clic droit : enlever)")
        )

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        m, song = self.model, self.model.song
        bar = min(MAX_BARS - 1, max(0, int(self.bar(max(e.position().x(), self.GUTTER)) // 1)))
        if self.drag:
            kind = self.drag[0]
            if kind == "ruler":
                start = self.drag[1]
                if bar != start or self.drag[2]:
                    self.drag = ("ruler", start, True)
                    self.show_selection(min(start, bar), min(song.size, max(start, bar) + 1))
            elif kind == "end":
                size = max(1, round(self.bar(e.position().x())))
                if size != song.size:
                    # on repart du morceau entier : raccourcir trop puis revenir ne vide pas les mesures traversées
                    song = m.song = self.drag[1].copy()
                    song.resize(size)
                    m.song_changed()
                m.hint.emit(tr("Longueur du morceau : {n} mesures", n=song.size))
            elif kind == "chain" and bar != self.drag[1]:
                last = self.drag[1]
                for b in range(min(last, bar), max(last, bar) + 1):
                    song.put(b, m.pattern)
                self.drag = ("chain", bar)
                m.song_changed()
            elif kind == "track" and bar != self.drag[1]:
                _, last, track, value = self.drag
                song.mute[min(last, bar) : min(song.size, max(last, bar) + 1), track] = value
                self.drag = ("track", bar, track, value)
                m.song_changed()
            elif kind == "lane":
                song.move_point(m.lane, self.drag[1], self._lane_bar(e), self._lane_value(e.position().y()))
                m.song_changed()
                self._say_point(self.drag[1])
            return
        hit = self._hit(e.position())
        hot = hit[1] if hit and hit[0] == "lane" else None
        if hot != self.hot:
            self.hot = hot
            self.refresh()
        shape = Qt.CursorShape
        self.setCursor(
            shape.ArrowCursor
            if not hit
            else shape.SizeHorCursor
            if hit[0] == "end"
            else shape.CrossCursor
            if hit[0] == "lane" and hot is None
            else shape.PointingHandCursor
        )
        m.hint.emit(self._describe(hit, e))

    def _describe(self, hit: Hit | None, e: QMouseEvent) -> str:
        m, song = self.model, self.model.song
        if not hit:
            return ""
        kind = hit[0]
        if kind == "name":
            return tr("{name} : clic pour couper ou rétablir la piste partout", name=TRACK_LABELS[hit[1]])
        if kind == "list":
            return tr("Voir le mouvement : {name}", name=full_name(hit[1]))
        if kind == "ruler":
            return tr("Mesure {n}   (clic : partir d'ici, glisser : sélectionner des mesures)", n=hit[1] + 1)
        if kind == "end":
            return tr("Fin du morceau   (glisser pour allonger ou raccourcir)")
        if kind == "chain":
            now = tr("motif {n}", n=song.chain[hit[1]] + 1) if hit[1] < song.size else tr("vide")
            return tr(
                "Mesure {n}, {now}   (clic ou glisser : poser le motif {pattern}, clic droit : prendre ce motif)",
                n=hit[1] + 1,
                now=now,
                pattern=m.pattern + 1,
            )
        if kind == "track":
            state = tr("coupé") if song.mute[hit[1], hit[2]] else tr("joue")
            return tr(
                "{name}, mesure {n} : {state}   (clic ou glisser pour changer)",
                name=TRACK_LABELS[hit[2]],
                n=hit[1] + 1,
                state=state,
            )
        if hit[1] is not None:
            bar, y = song.lanes[m.lane][hit[1]]
        else:
            bar, y = self._lane_bar(e), self._lane_value(e.position().y())
        q = PARAMS[m.lane]
        what = tr("glisser : déplacer, clic droit : enlever") if hit[1] is not None else tr("clic : poser un point")
        return (
            tr(
                "{name} : {value}, mesure {bar}",
                name=full_name(m.lane),
                value=q.text(q.from_norm(y)),
                bar=comma(f"{bar + 1:g}"),
            )
            + f"   ({what})"
        )

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.drag and self.drag[0] == "ruler" and not self.drag[2]:
            self.show_selection()
            if self.drag[1] < self.model.song.size:
                self.model.engine.seek(self.drag[1])
                self.update()
        self.drag = None
        self.frozen = 0.0
        self.scroll_to(self.first)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        if self.hot is not None and not self.drag:
            self.hot = None
            self.refresh()
        self.model.hint.emit("")

    @override
    def contextMenuEvent(self, e: QContextMenuEvent) -> None:
        e.accept()

    def _zoom_by(self, factor: float, x: float) -> None:
        bar = self.bar(x)
        self.zoom = min(120.0, max(4.0, self._w() * factor))
        self.scroll_to(bar - (x - self.GUTTER) / self.zoom)

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta() / 4
        pos = e.position()
        if pos.x() < self.GUTTER:
            self.list_top -= (d.y() > 0) - (d.y() < 0)
            self.refresh()
        elif e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._zoom_by(1.01 ** d.y(), pos.x())
        else:
            self.scroll_to(self.first - (d.x() if abs(d.x()) > abs(d.y()) else d.y()) / self._w())
        e.accept()

    @override
    def event(self, e: QEvent) -> bool:
        if isinstance(e, QNativeGestureEvent) and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self._zoom_by(1.0 + e.value(), max(self.GUTTER, e.position().x()))
            return True
        return super().event(e)

    # --- lecture ---
    def tick(self) -> None:
        """À chaque tour de l'écran : avance la tête de lecture, et la garde en vue."""
        engine = self.model.engine
        head = engine.position if self.model.song_playing else -1.0
        if head != self.head:
            old, self.head = self.head, head
            if head >= 0 and not self.drag and not self.first <= head < self.first + self.visible_bars():
                self.scroll_to(head - 1)
            for bar in (old, head):
                if bar >= 0:
                    self.update(QRect(int(self.x_of(bar)) - 4, 0, 9, self.height()))
            take = self.model.take(self.model.lane)
            if take:
                left = int(self.x_of(take[max(0, len(take) - 4)][0])) - 3
                self.update(QRect(left, self.LANE_Y, int(self.x_of(head)) - left + 6, self.height() - self.LANE_Y))

    # --- dessin ---
    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        ratio = self.devicePixelRatioF()
        if self.cache is None or self.cache.devicePixelRatio() != ratio:
            self.cache = QPixmap(self.size() * ratio)
            self.cache.setDevicePixelRatio(ratio)
            g = QPainter(self.cache)
            g.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._draw(g)
            g.end()
        g = self.painter()
        g.drawPixmap(0, 0, self.cache)
        g.setClipRect(QRectF(self.GUTTER - 6, 0, self.width() - self.GUTTER + 6, self.height()))
        if self.selection:
            a, b = (self.x_of(v) for v in self.selection)
            c = QColor(th.SAND)
            c.setAlpha(46)
            g.fillRect(QRectF(a, 0, b - a, self.LANE_Y - 4), c)
            g.setPen(QPen(th.SAND, 1.2))
            g.drawLine(QPointF(a, 0), QPointF(a, self.LANE_Y - 4))
            g.drawLine(QPointF(b, 0), QPointF(b, self.LANE_Y - 4))
        if self.model.song.size:
            x = self.x_of(self.model.engine.cue)
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.SAND)
            g.drawPolygon(QPolygonF([QPointF(x - 5, 9), QPointF(x + 5, 9), QPointF(x, 18)]))
        take = self.model.take(self.model.lane)
        if len(take) > 1:
            g.setPen(QPen(th.ALERT, 2.2))
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawPolyline(QPolygonF([QPointF(self.x_of(b), self.lane_y(y)) for b, y in take]))
        if self.head >= 0:
            x = self.x_of(self.head)
            g.fillRect(QRectF(x - 0.8, 0, 1.6, self.height()), th.TEXT)

    def _draw(self, g: QPainter) -> None:
        g.fillRect(self.rect(), th.PANEL)
        song, left, right = self.model.song, self.GUTTER, self.width()
        bars = range(int(self.first), min(MAX_BARS, int(self.first + self.visible_bars()) + 2))
        self._draw_names(g)
        g.setClipRect(QRectF(left, 0, right - left, self.height()))
        self._draw_ruler(g, bars)
        self._draw_chain(g)
        self._draw_tracks(g, bars)
        self._draw_lane(g, bars)
        if song.size:
            g.fillRect(QRectF(self.x_of(song.size) - 1, 2, 2, self.height() - 2), th.DIM)
        else:
            g.setPen(th.TEXT)
            g.setFont(th.font(13))
            g.drawText(
                QRectF(left, self.TRACKS_Y, right - left, self.ROW * N_TRACKS),
                Qt.AlignmentFlag.AlignCenter,
                tr("Choisis un motif (touches 1 à 8), puis clique et glisse dans la rangée Motifs pour le poser."),
            )

    def _draw_names(self, g: QPainter) -> None:
        """La colonne de gauche : les pistes, puis les réglages qu'on peut faire bouger."""
        m, left, align = self.model, self.GUTTER, Qt.AlignmentFlag
        g.setFont(th.font(10))
        g.setPen(th.DIM)
        g.drawText(QRectF(0, 0, left - 10, self.RULER), align.AlignVCenter | align.AlignRight, tr("Mesures"))
        g.drawText(QRectF(0, self.RULER, left - 10, self.CHAIN), align.AlignVCenter | align.AlignRight, tr("Motifs"))
        for k, t in enumerate(ORDER):
            y = self.TRACKS_Y + k * self.ROW
            muted = bool(m.P[MUTE0 + t])
            g.setPen(th.ALERT if muted else th.TEXT)
            g.drawText(
                QRectF(0, y, left - 10, self.ROW),
                align.AlignVCenter | align.AlignRight,
                TRACK_LABELS[t] + (tr(" (coupé)") if muted else ""),
            )
        for k, index in enumerate(self._names()[self.list_top :]):
            r = QRectF(0, self.LANE_Y + k * self.LIST, left - 6, self.LIST)
            if r.bottom() > self.height() + 2:
                break
            if index == m.lane:
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(lane_color(index))
                g.drawRoundedRect(r.adjusted(0, 0.5, 0, -0.5), 3, 3)
            g.setPen(th.BG if index == m.lane else lane_color(index))
            g.drawText(r.adjusted(4, 0, -4, 0), align.AlignVCenter | align.AlignRight, full_name(index))

    def _draw_ruler(self, g: QPainter, bars: range) -> None:
        song, w, right = self.model.song, self._w(), self.width()
        every = next((n for n in (1, 2, 4, 8, 16, 32) if n * w >= 30), 64)
        for b in bars:
            if b % every == 0:
                g.setPen(th.TEXT if b < song.size else th.DIM)
                if self.x_of(b) + 26 < right:
                    g.drawText(QRectF(self.x_of(b) + 7, 0, 40, self.RULER), Qt.AlignmentFlag.AlignVCenter, str(b + 1))
                g.fillRect(QRectF(self.x_of(b), 4, 1, self.RULER - 4), th.LINE)

    def _draw_chain(self, g: QPainter) -> None:
        """Les motifs : une barre par suite de mesures identiques."""
        m, song, w = self.model, self.model.song, self._w()
        left, right, align = self.GUTTER, self.width(), Qt.AlignmentFlag
        y = self.RULER
        g.fillRect(QRectF(left, y + 2, right - left, self.CHAIN - 4), th.WELL)
        b = 0
        while b < song.size:
            end = b + 1
            while end < song.size and song.chain[end] == song.chain[b]:
                end += 1
            r = QRectF(self.x_of(b) + 0.8, y + 2, (end - b) * w - 1.6, self.CHAIN - 4)
            if r.right() >= left and r.left() <= right:
                on = song.chain[b] == m.pattern
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(th.EMBER if on else th.RAISED2)
                g.drawRoundedRect(r, 3, 3)
                g.setPen(th.BG if on else th.TEXT)
                g.setFont(th.font(12 if w > 11 else 10, True))
                text = f"{song.chain[b] + 1}" + (f"  ×{end - b}" if r.width() > 46 and end - b > 1 else "")
                inside = r.adjusted(max(0.0, left - r.left()), 0, 0, 0)
                g.drawText(
                    inside.adjusted(7, 0, 0, 0) if r.width() > 26 else inside,
                    align.AlignVCenter | (align.AlignLeft if r.width() > 26 else align.AlignHCenter),
                    text,
                )
            b = end

    def _draw_tracks(self, g: QPainter, bars: range) -> None:
        """Ce que joue chaque piste, mesure par mesure."""
        m, song, w = self.model, self.model.song, self._w()
        used = project.used(m.PAT)
        used[:, T_PADS] = used[:, T_PADS:].any(axis=1)  # les seize pads partagent une piste
        g.setPen(Qt.PenStyle.NoPen)
        gap = 1.0 if w >= 6 else 0.0
        for k, t in enumerate(ORDER):
            y, color = self.TRACKS_Y + k * self.ROW, row_color(t)
            off = bool(m.P[MUTE0 + t])
            for b in bars:
                if b >= song.size:
                    break
                plays, muted = used[song.chain[b], t], song.mute[b, t]
                shade = th.WELL if muted else th.mix(th.RAISED, color, (0.25 if off else 0.72) if plays else 0.0)
                r = QRectF(self.x_of(b) + gap / 2, y + 1, w - gap, self.ROW - 2)
                g.fillRect(r, shade)
                if muted and plays:  # coupé alors qu'il aurait joué : un trait le rappelle
                    g.fillRect(QRectF(r.left(), r.center().y() - 0.7, r.width(), 1.4), th.mix(th.WELL, color, 0.5))
        for b in bars:
            if b % 4 == 0 and b <= song.size:
                g.fillRect(QRectF(self.x_of(b) - 0.5, self.TRACKS_Y, 1, self.ROW * N_TRACKS), th.BG)

    def _draw_lane(self, g: QPainter, bars: range) -> None:
        m, song, box = self.model, self.model.song, self._lane_box()
        color, index = lane_color(m.lane), m.lane
        g.fillRect(box, th.WELL)
        for b in bars:
            if b % 4 == 0:
                g.fillRect(QRectF(self.x_of(b) - 0.5, box.top(), 1, box.height()), th.RAISED if b % 16 else th.RAISED2)
        for v in (0.0, 0.5, 1.0):
            g.fillRect(QRectF(box.left(), self.lane_y(v), box.width(), 1), th.LINE)
        pts, steps = song.lanes.get(index), is_steps(index)
        g.setFont(th.font(11))
        align = Qt.AlignmentFlag
        if not pts:
            if song.size:
                g.setPen(QPen(th.mix(th.WELL, color, 0.5), 1.4, Qt.PenStyle.DashLine))
                y = self.lane_y(m.rest(index))
                g.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
                g.setPen(th.DIM)
                g.drawText(
                    box,
                    align.AlignCenter,
                    tr(
                        "{name} ne bouge pas. Clique ici pour poser un point, "
                        "ou enregistre ton geste pendant la lecture (R).",
                        name=full_name(index),
                    ),
                )
            return
        line = [QPointF(self.x_of(self.first), self.lane_y(value_at(pts, self.first, steps)))]
        for bar, y in pts:
            if bar < self.first:
                continue
            if steps:
                line.append(QPointF(self.x_of(bar), line[-1].y()))
            line.append(QPointF(self.x_of(bar), self.lane_y(y)))
        line.append(QPointF(box.right(), line[-1].y() if pts[-1][0] >= self.first else self.lane_y(pts[-1][1])))
        fill = QColor(color)
        fill.setAlpha(38)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(fill)
        g.drawPolygon(QPolygonF([QPointF(line[0].x(), box.bottom()), *line, QPointF(line[-1].x(), box.bottom())]))
        g.setPen(QPen(color, 1.8))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawPolyline(QPolygonF(line))
        for k, (bar, y) in enumerate(pts):
            hot = k == self.hot
            g.setPen(QPen(th.WELL, 1.2))
            g.setBrush(th.TEXT if hot else color)
            size = 5.0 if hot else 3.4
            g.drawEllipse(QPointF(self.x_of(bar), self.lane_y(y)), size, size)
