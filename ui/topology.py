"""Interactive (inferred) topology map with zoom, pan and draggable nodes."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from core.controller import Controller
from core.topology import TopoNode, build_nodes
from ui import theme
from ui.widgets import Badge, label

NODE_RADIUS = 30.0
HUB_RADIUS = 34.0
BRANCH_RADIUS = 27.0


class TopologyView(QWidget):
    nodeActivated = Signal(int)
    nodeSelected = Signal(object)
    positionsChanged = Signal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.nodes: list[TopoNode] = []
        self._scale = 1.0
        self._offset = QPointF(0, 0)
        self._drag_node: TopoNode | None = None
        self._drag_origin = QPointF()
        self._drag_offset = QPointF()
        self._panning = False
        self._pan_start = QPointF()
        self._hover: TopoNode | None = None
        self._selected: TopoNode | None = None
        self._pressed_screen = QPointF()
        self._moved = False
        self._auto_fit = True
        self.setMouseTracking(True)
        self.setMinimumHeight(360)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------- data
    def set_nodes(self, nodes: list[TopoNode], fit: bool = False) -> None:
        selected_key = self._selected.key if self._selected else None
        self.nodes = nodes
        if selected_key:
            self._selected = next((n for n in nodes if n.key == selected_key), None)
        if fit or self._auto_fit:
            self.fit()
        self.update()

    def reset_positions(self) -> None:
        self._auto_fit = True
        self.fit()

    def fit_view(self) -> None:
        """Re-enable automatic fitting (used by the Fit button)."""
        self._auto_fit = True
        self.fit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._auto_fit and self.nodes:
            self.fit()

    def fit(self) -> None:
        if not self.nodes:
            return
        left = min(n.x for n in self.nodes) - 80
        right = max(n.x for n in self.nodes) + 80
        top = min(n.y for n in self.nodes) - 55
        bottom = max(n.y for n in self.nodes) + 90
        width = max(right - left, 1)
        height = max(bottom - top, 1)
        margin = 24
        scale = min(
            (self.width() - margin * 2) / width, (self.height() - margin * 2) / height
        )
        self._scale = max(0.35, min(1.4, scale))
        self._offset = QPointF(
            self.width() / 2 - (left + width / 2) * self._scale,
            self.height() / 2 - (top + height / 2) * self._scale,
        )
        self.update()

    def zoom(self, factor: float, center: QPointF | None = None) -> None:
        self._auto_fit = False
        center = center or QPointF(self.width() / 2, self.height() / 2)
        new_scale = max(0.25, min(2.6, self._scale * factor))
        ratio = new_scale / self._scale
        self._offset = QPointF(
            center.x() - (center.x() - self._offset.x()) * ratio,
            center.y() - (center.y() - self._offset.y()) * ratio,
        )
        self._scale = new_scale
        self.update()

    def _to_screen(self, node: TopoNode) -> QPointF:
        return QPointF(node.x * self._scale + self._offset.x(), node.y * self._scale + self._offset.y())

    def _radius(self, node: TopoNode) -> float:
        if node.kind in ("internet", "router"):
            base = HUB_RADIUS
        elif node.kind in ("segment", "switch"):
            base = BRANCH_RADIUS
        else:
            base = NODE_RADIUS
        return base * self._scale

    def _node_at(self, position: QPointF) -> TopoNode | None:
        for node in reversed(self.nodes):
            center = self._to_screen(node)
            radius = self._radius(node) + 4
            if (position.x() - center.x()) ** 2 + (position.y() - center.y()) ** 2 <= radius * radius:
                return node
        return None

    # ------------------------------------------------------------- events
    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta:
            self.zoom(1.12 if delta > 0 else 1 / 1.12, QPointF(event.position()))
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        position = QPointF(event.position())
        self._pressed_screen = position
        self._moved = False
        if event.button() == Qt.MouseButton.LeftButton:
            node = self._node_at(position)
            if node:
                self._drag_node = node
                self._drag_offset = self._to_screen(node) - position
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            else:
                self._panning = True
                self._drag_node = None
                self._pan_start = position - self._offset
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        position = QPointF(event.position())
        if (position - self._pressed_screen).manhattanLength() > 4:
            self._moved = True
            self._auto_fit = False
        if self._drag_node is not None:
            target = position + self._drag_offset
            self._drag_node.x = (target.x() - self._offset.x()) / self._scale
            self._drag_node.y = (target.y() - self._offset.y()) / self._scale
            self.update()
            return
        if self._panning:
            self._offset = position - self._pan_start
            self.update()
            return
        node = self._node_at(position)
        if node is not self._hover:
            self._hover = node
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if node else Qt.CursorShape.ArrowCursor
            )
            self.update()
            if node:
                tip = [node.label, node.sublabel, f"Status: {node.status}"]
                if node.guest:
                    tip.append("Guest / downstream router")
                if node.branch and node.branch not in (node.label, node.sublabel):
                    tip.append(f"Branch: {node.branch}")
                if node.is_pc:
                    tip.append("Type: PC")
                if node.is_random_mac:
                    tip.append("MAC: randomised / private")
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    "\n".join(tip),
                    self,
                )

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_node is not None:
            if self._moved:
                self.positionsChanged.emit({n.key: (n.x, n.y) for n in self.nodes})
            elif not self._moved:
                self._select(self._drag_node)
        elif self._panning:
            if not self._moved:
                self._select(None)
        self._drag_node = None
        self._panning = False
        self.setCursor(
            Qt.CursorShape.OpenHandCursor if self._hover else Qt.CursorShape.ArrowCursor
        )
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        node = self._node_at(QPointF(event.position()))
        if node and node.device_id:
            self.nodeActivated.emit(node.device_id)
        event.accept()

    def _select(self, node: TopoNode | None) -> None:
        self._selected = node
        self.nodeSelected.emit(node)
        self.update()

    # -------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme.qcolor(theme.BG))
        self._paint_grid(painter)
        if not self.nodes:
            painter.setPen(theme.qcolor(theme.DIM))
            painter.setFont(theme.ui_font(10))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Run a scan to map the network")
            return

        by_key = {node.key: node for node in self.nodes}
        for node in self.nodes:
            parent = by_key.get(node.parent) if node.parent else None
            if parent is not None:
                self._paint_link(painter, parent, node)

        for node in self.nodes:
            self._paint_node(painter, node)

        painter.setFont(theme.ui_font(8))
        painter.setPen(theme.qcolor(theme.DIM))
        painter.drawText(
            self.rect().adjusted(14, 0, -14, -10),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom),
            "Logical map inferred from ARP + gateway data — not physical switch ports",
        )

    def _paint_grid(self, painter: QPainter) -> None:
        painter.setPen(QPen(theme.qcolor(theme.BORDER_SOFT, 120), 1))
        spacing = 26 * self._scale
        if spacing < 12:
            return
        start_x = self._offset.x() % spacing
        start_y = self._offset.y() % spacing
        x = start_x
        while x < self.width():
            painter.drawPoint(QPointF(x, 0))
            painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            x += spacing
        y = start_y
        while y < self.height():
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
            y += spacing

    def _edge_points(
        self,
        start: QPointF,
        end: QPointF,
        start_radius: float,
        end_radius: float,
    ) -> tuple[QPointF, QPointF]:
        """Trim a centre-to-centre line so it stops at the node outlines."""
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        return (
            QPointF(start.x() + ux * start_radius, start.y() + uy * start_radius),
            QPointF(end.x() - ux * end_radius, end.y() - uy * end_radius),
        )

    def _paint_link(self, painter: QPainter, parent: TopoNode, node: TopoNode) -> None:
        start, end = self._edge_points(
            self._to_screen(parent),
            self._to_screen(node),
            self._radius(parent),
            self._radius(node),
        )
        if node.kind == "segment":
            color = theme.VIOLET if parent.guest else theme.MUTED
            style = Qt.PenStyle.DashLine
            width = max(1.0, 1.4 * self._scale)
        elif node.kind in ("router", "switch"):
            if node.guest:
                color = theme.VIOLET
            else:
                color = theme.ACCENT if node.kind == "router" else theme.VIOLET
            style = Qt.PenStyle.SolidLine
            width = max(1.1, 1.8 * self._scale)
        else:
            color = theme.status_color(node.status)
            style = Qt.PenStyle.SolidLine if node.status != "offline" else Qt.PenStyle.DashLine
            width = max(1.0, 1.6 * self._scale)
        painter.setPen(QPen(theme.qcolor(color, 110 if node.status == "online" else 70), width, style))
        painter.drawLine(start, end)

        # small pulse dot travelling along links for online end devices
        if node.kind == "device" and node.status == "online":
            middle = QPointF((start.x() + end.x()) / 2, (start.y() + end.y()) / 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor(theme.status_color(node.status), 150))
            painter.drawEllipse(middle, 2.0 * max(self._scale, 0.7), 2.0 * max(self._scale, 0.7))

    def _paint_node(self, painter: QPainter, node: TopoNode) -> None:
        center = self._to_screen(node)
        radius = self._radius(node)
        selected = self._selected is node

        # glow
        if node.status == "online" and radius > 10:
            glow = QRadialGradient(center, radius * 2.1)
            glow.setColorAt(0.0, theme.qcolor(theme.status_color(node.status), 55))
            glow.setColorAt(1.0, theme.qcolor(theme.status_color(node.status), 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(center, radius * 2.1, radius * 2.1)

        painter.setBrush(theme.qcolor(theme.CARD))
        pen = QPen(theme.qcolor(theme.status_color(node.status)), max(1.6, 2.2 * self._scale))
        if node.kind == "internet":
            pen.setColor(theme.qcolor(theme.ACCENT, 235))
        elif node.kind == "router":
            pen.setColor(theme.qcolor(theme.VIOLET if node.guest else theme.ACCENT, 230))
        elif node.kind == "switch":
            pen.setColor(theme.qcolor(theme.VIOLET, 230))
        elif node.kind == "segment":
            pen.setColor(theme.qcolor(theme.MUTED, 220))
            pen.setStyle(Qt.PenStyle.DashLine)
        elif node.status == "offline":
            pen.setColor(theme.qcolor(theme.OFFLINE, 220))
        if selected:
            pen.setWidthF(max(2.4, 3.2 * self._scale))
        painter.setPen(pen)
        painter.drawEllipse(center, radius, radius)

        # inner disc
        painter.setPen(Qt.PenStyle.NoPen)
        inner_color = theme.MUTED if node.kind == "segment" else theme.status_color(node.status)
        painter.setBrush(theme.qcolor(inner_color, 40))
        painter.drawEllipse(center, radius * 0.58, radius * 0.58)

        if node.guest:
            ring = QPen(
                theme.qcolor(theme.VIOLET, 150),
                max(1.0, 1.4 * self._scale),
                Qt.PenStyle.DashLine,
            )
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, radius + 7 * max(self._scale, 0.7), radius + 7 * max(self._scale, 0.7))

        # classification arcs: cyan = PC, violet = randomised MAC
        if node.is_pc or node.is_random_mac:
            ring = QRectF(
                center.x() - radius - 6,
                center.y() - radius - 6,
                (radius + 6) * 2,
                (radius + 6) * 2,
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if node.is_pc:
                arc = QPen(theme.qcolor(theme.PC, 235), max(1.4, 1.8 * self._scale))
                arc.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(arc)
                painter.drawArc(ring, 25 * 16, 130 * 16)
            if node.is_random_mac:
                arc = QPen(theme.qcolor(theme.RANDOM_MAC, 235), max(1.4, 1.8 * self._scale))
                arc.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(arc)
                painter.drawArc(ring, 205 * 16, 130 * 16)

        icon = ""
        icon_color = theme.MUTED
        if node.kind == "internet":
            icon, icon_color = theme.ICON["globe"], theme.ACCENT
        elif node.kind == "router":
            icon, icon_color = theme.ICON["wifi"], theme.VIOLET if node.guest else theme.ACCENT
        elif node.kind == "switch":
            icon, icon_color = theme.ICON["route"], theme.VIOLET
        elif node.kind == "segment":
            icon, icon_color = theme.ICON["topology"], theme.MUTED

        if icon:
            painter.setFont(theme.icon_font(max(8, (13 if node.kind in ("internet", "router") else 11) * self._scale)))
            painter.setPen(theme.qcolor(icon_color))
            painter.drawText(
                QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2),
                Qt.AlignmentFlag.AlignCenter,
                icon,
            )
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            dot_color = theme.PC if node.is_pc else theme.status_color(node.status)
            painter.setBrush(theme.qcolor(dot_color))
            painter.drawEllipse(center, radius * 0.25, radius * 0.25)

        if node.favorite:
            painter.setFont(theme.icon_font(max(7, 9 * self._scale)))
            painter.setPen(theme.qcolor(theme.WARN))
            painter.drawText(
                QRectF(center.x() + radius * 0.35, center.y() - radius * 1.25, 16, 16),
                Qt.AlignmentFlag.AlignCenter,
                theme.ICON["star_filled"],
            )

        if self._scale >= 0.45:
            font = theme.ui_font(max(7.0, 8.6 * min(self._scale, 1.25)))
            painter.setFont(font)
            metrics = QFontMetrics(font)
            max_width = 150 * min(self._scale, 1.3)
            title = metrics.elidedText(node.label, Qt.TextElideMode.ElideRight, int(max_width))

            mono = theme.mono_font(max(6.6, 7.4 * min(self._scale, 1.2)))
            mono_metrics = QFontMetrics(mono)
            sub = mono_metrics.elidedText(node.sublabel, Qt.TextElideMode.ElideRight, int(max_width))

            def plate(rect: QRectF, text_width: int, height: float) -> None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.qcolor(theme.BG, 215))
                painter.drawRoundedRect(
                    QRectF(rect.left() - 4, rect.top(), text_width + 8, height), 4, 4
                )

            if node.is_pc:
                title_color = theme.qcolor(theme.PC)
            elif node.kind == "segment":
                title_color = theme.qcolor(theme.TEXT_SOFT)
            elif node.guest:
                title_color = theme.qcolor(theme.VIOLET)
            elif node.status == "offline" and node.kind == "device":
                title_color = theme.qcolor(theme.MUTED)
            else:
                title_color = theme.qcolor(theme.TEXT)
            sub_color = theme.qcolor(theme.RANDOM_MAC if node.is_random_mac else theme.DIM)

            if node.kind in ("internet", "router"):
                # Keep the vertical spine clear: hub labels sit beside the node.
                left = center.x() + radius + 10
                title_rect = QRectF(left, center.y() - 16, max_width, 16)
                sub_rect = QRectF(left, center.y() + 1, max_width, 14)
                painter.setFont(font)
                plate(title_rect, metrics.horizontalAdvance(title), 16)
                painter.setPen(title_color)
                painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
                painter.setFont(mono)
                plate(sub_rect, mono_metrics.horizontalAdvance(sub), 14)
                painter.setPen(sub_color)
                painter.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)
            else:
                title_rect = QRectF(center.x() - max_width / 2, center.y() + radius + 6, max_width, 16)
                title_width = metrics.horizontalAdvance(title)
                painter.setFont(font)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.qcolor(theme.BG, 215))
                painter.drawRoundedRect(
                    QRectF(center.x() - title_width / 2 - 5, title_rect.top() - 1, title_width + 10, 16),
                    4,
                    4,
                )
                painter.setPen(title_color)
                painter.drawText(title_rect, Qt.AlignmentFlag.AlignHCenter, title)

                sub_rect = QRectF(center.x() - max_width / 2, center.y() + radius + 20, max_width, 14)
                sub_width = mono_metrics.horizontalAdvance(sub)
                painter.setFont(mono)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.qcolor(theme.BG, 215))
                painter.drawRoundedRect(
                    QRectF(center.x() - sub_width / 2 - 4, sub_rect.top(), sub_width + 8, 14),
                    4,
                    4,
                )
                painter.setPen(sub_color)
                painter.drawText(sub_rect, Qt.AlignmentFlag.AlignHCenter, sub)


class TopologyPage(QWidget):
    nodeActivated = Signal(int)

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._build()
        self._connect()
        self._refresh_nodes(fit=True)

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._refresh_live)
        self._timer.start()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.caption = label(
            "Internet → router → downstream / guest router → subnet → devices (inferred).",
            "SectionHint",
        )
        header.addWidget(self.caption)
        header.addStretch(1)

        self.legend = Badge("0 nodes", "muted")
        header.addWidget(self.legend)

        def tool_button(text: str, slot) -> QPushButton:
            button = QPushButton(text)
            button.setObjectName("Ghost")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            return button

        header.addWidget(tool_button("Zoom in", lambda: self.view.zoom(1.2)))
        header.addWidget(tool_button("Zoom out", lambda: self.view.zoom(1 / 1.2)))
        header.addWidget(tool_button("Fit", lambda: self.view.fit_view()))
        header.addWidget(tool_button("Auto arrange", self._auto_arrange))
        layout.addLayout(header)

        self.class_legend = QLabel(
            f'<span style="color:{theme.PC}">●</span> PC&nbsp;&nbsp;'
            f'<span style="color:{theme.RANDOM_MAC}">●</span> Randomised MAC&nbsp;&nbsp;'
            f'<span style="color:{theme.VIOLET}">◈</span> Guest / downstream router&nbsp;&nbsp;'
            f'<span style="color:{theme.MUTED}">◇</span> Inferred segment'
        )
        self.class_legend.setTextFormat(Qt.TextFormat.RichText)
        self.class_legend.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.6pt;")
        self.class_legend.setToolTip(
            "Cyan marks computers. Violet marks locally administered (random/private) MAC "
            "addresses and configured guest/downstream routers. Dashed subnet nodes are "
            "inferred because physical switch ports are not visible without SNMP/LLDP."
        )
        legend_row = QHBoxLayout()
        legend_row.addStretch(1)
        legend_row.addWidget(self.class_legend)
        layout.addLayout(legend_row)

        self.view = TopologyView()
        self.view.setObjectName("Card")
        self.view.nodeActivated.connect(self.nodeActivated.emit)
        self.view.nodeSelected.connect(self._on_selected)
        self.view.positionsChanged.connect(self._on_positions)
        layout.addWidget(self.view, 1)

        self.info_card = QFrame()
        self.info_card.setObjectName("Card")
        self.info_card.setFixedWidth(300)
        info_layout = QVBoxLayout(self.info_card)
        info_layout.setContentsMargins(14, 12, 14, 12)
        info_layout.setSpacing(6)
        self.info_title = label("", "SectionTitle")
        self.info_sub = label("", "Mono")
        self.info_status = label("", "SectionHint")
        self.info_button = QPushButton("Open details")
        self.info_button.setObjectName("Ghost")
        self.info_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.info_button.clicked.connect(self._open_selected)
        info_layout.addWidget(self.info_title)
        info_layout.addWidget(self.info_sub)
        info_layout.addWidget(self.info_status)
        info_layout.addWidget(self.info_button)
        self.info_card.hide()

        info_wrap = QHBoxLayout()
        info_wrap.addWidget(self.info_card, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(info_wrap)

    def _connect(self) -> None:
        self.controller.devices_changed.connect(lambda: self._refresh_nodes())
        self.controller.probe_batch.connect(lambda _: None)
        self.controller.settings_changed.connect(lambda _: self._refresh_nodes())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_nodes()

    def _refresh_nodes(self, fit: bool = False) -> None:
        positions = self.controller.topology_positions()
        statuses = {
            device_id: self.controller.visible_status(device_id)
            for device_id in self.controller.devices
        }
        nodes = build_nodes(
            self.controller.devices.values(),
            positions,
            self.controller.gateway_ip,
            statuses,
            width=1100.0,
            subnet_prefix=self.controller.interface.prefix if self.controller.interface else None,
            branch_routers=self.controller.branch_routers(),
        )
        self.view.set_nodes(nodes, fit=fit or not self.view.nodes)
        devices = sum(1 for node in nodes if node.device_id)
        online = sum(1 for node in nodes if node.status == "online" and node.device_id)
        offline = sum(1 for node in nodes if node.status == "offline" and node.device_id)
        self.legend.setText(f"{devices} devices · {online} online · {offline} offline")

    def _refresh_live(self) -> None:
        if self.isVisible():
            for node in self.view.nodes:
                if node.device_id:
                    node.status = self.controller.visible_status(node.device_id)
            self.view.update()
            if self.view._selected:
                self._on_selected(self.view._selected)

    def _auto_arrange(self) -> None:
        self.controller.save_topology_positions({})
        self._refresh_nodes(fit=True)

    def _on_positions(self, positions: dict) -> None:
        existing = self.controller.topology_positions()
        existing.update(positions)
        self.controller.save_topology_positions(existing)

    def _on_selected(self, node) -> None:
        if not node:
            self.info_card.hide()
            return
        if not node.device_id:
            self.info_title.setText(node.label)
            self.info_sub.setText(node.sublabel)
            kind = {
                "segment": "Inferred subnet segment",
                "switch": "Switch / access point",
                "router": "Guest / downstream router" if node.guest else "Router",
                "internet": "Internet uplink",
            }.get(node.kind, node.kind.title())
            if node.guest:
                segment_keys = {
                    child.key for child in self.view.nodes if child.parent == node.key
                }
                clients = sum(
                    1
                    for child in self.view.nodes
                    if child.parent in segment_keys and child.device_id
                )
                detail = f"{kind} · {clients} client(s)"
                if not clients:
                    detail += " · assign clients in Device details"
            else:
                connected = sum(1 for child in self.view.nodes if child.parent == node.key)
                detail = f"{kind} · {connected} connected node(s)"
            self.info_status.setText(detail)
            self.info_button.hide()
            self.info_card.show()
            return
        device = self.controller.device(node.device_id)
        if not device:
            self.info_card.hide()
            return
        self.info_title.setText(device.display_name)
        self.info_sub.setText(device.ip_address or "—")
        parts = [device.manufacturer or "Unknown vendor"]
        if node.guest:
            parts.insert(0, "Guest / downstream router")
            segment_keys = {child.key for child in self.view.nodes if child.parent == node.key}
            clients = sum(
                1
                for child in self.view.nodes
                if child.parent in segment_keys and child.device_id
            )
            if clients:
                parts.append(f"{clients} client(s)")
            else:
                parts.append("assign clients in Device details")
        else:
            children = sum(1 for child in self.view.nodes if child.parent == node.key)
            if children:
                parts.append(f"{children} branch node(s)")
        if node.branch:
            parts.append(node.branch)
        if device.is_pc:
            parts.append("PC")
        if device.is_random_mac:
            parts.append("Randomised MAC")
        parts.append(self.controller.visible_status(device.id).title())
        self.info_status.setText("  ·  ".join(parts))
        self.info_button.show()
        self.info_card.show()

    def _open_selected(self) -> None:
        node = self.view._selected
        if node and node.device_id:
            self.nodeActivated.emit(node.device_id)
