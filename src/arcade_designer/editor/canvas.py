"""The canvas: the game window with every sprite the main view draws.

Arcade measures y upwards from the bottom of the window, Qt downwards from the
top; this module is the only place that converts between the two.
"""

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsObject, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QStyleOptionGraphicsItem, QWidget)

from ..drawing import X_SLOTS, Y_SLOTS, Primitive
from ..preview import PreviewSprite

HANDLE = 10
MIN_SIZE = 4
PRIMITIVE_MIME = "application/x-arcade-primitive"
SHAPE_HANDLE = 8  # the handles of the selected shape, in item pixels
SHAPE_GRID = 5  # shapes snap to 5 image pixels while snapping is on
EDGE_REACH = 8  # screen pixels: this close to the parent's border, an edge lands exactly on it
MIN_SHAPE = 20  # a shape is at least this big on the canvas (item pixels), so it can be clicked


def snap_to_edges(start: float, size: float, limit: float, reach: float) -> float | None:
    """A new start so that an edge lies on 0 or ``limit``, when one is within ``reach``; else None."""
    if abs(start) <= reach:
        return 0.0
    if abs(start + size - limit) <= reach:
        return limit - size
    return None


def snap_to_border(value: float, limit: float, reach: float) -> float | None:
    """0 or ``limit`` when ``value`` is within ``reach`` of it; else None."""
    if abs(value) <= reach:
        return 0.0
    if abs(value - limit) <= reach:
        return float(limit)
    return None


class SpriteItem(QGraphicsObject):
    """One sprite: its image, a dashed box around it, and a resize handle when selected."""

    def __init__(self, canvas: "Canvas", sprite: PreviewSprite):
        super().__init__()
        self.canvas = canvas
        self.sprite = sprite
        self.placement = sprite.placement
        self.item_width = max(sprite.width, MIN_SIZE)
        self.item_height = max(sprite.height, MIN_SIZE)
        self.pixmap = QPixmap(str(sprite.image)) if sprite.image else QPixmap()
        self.movable = bool(self.placement and self.placement.movable)
        self.resizable = self.movable and bool(self.placement and self.placement.resizable)
        self._resizing = False
        self._press_size = (self.item_width, self.item_height)
        self.primitives: list[Primitive] = []  # the shapes refresh() draws, shown while selected
        self.primitive_bounds: list[tuple[float, float, float, float] | None] = []  # in image pixels
        self.highlighted: int | None = None
        self._shape_drag: dict | None = None  # moving or resizing one shape

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, self.movable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setPos(canvas.to_scene_top_left(sprite.center_x, sprite.center_y, self.item_width, self.item_height))
        self.setToolTip(self._tooltip())
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.movable else Qt.CursorShape.ArrowCursor)

    def _tooltip(self) -> str:
        where = f"{self.sprite.file}:{self.sprite.line}" if self.sprite.file else "unknown line"
        if self.placement is None:
            return f"{self.sprite.class_name}\nNot created by the main view ({where})."
        if not self.movable:
            return f"{self.sprite.class_name}\nThe position is computed in code ({where}): change it there."
        return (f"{self.sprite.class_name}\nPlaced at {where}. Drag to move.\n"
                "Once selected, drag a shape inside it to move that shape (Shift-drag moves the sprite).")

    # ------------------------------------------------------------ geometry

    def boundingRect(self) -> QRectF:
        return QRectF(-1, -18, self.item_width + HANDLE + 2, self.item_height + HANDLE + 20)

    def shape(self):
        from PySide6.QtGui import QPainterPath

        path = QPainterPath()
        path.addRect(QRectF(0, 0, self.item_width + HANDLE / 2, self.item_height + HANDLE / 2))
        return path

    def _handle_rect(self) -> QRectF:
        return QRectF(self.item_width - HANDLE / 2, self.item_height - HANDLE / 2, HANDLE, HANDLE)

    def center(self) -> tuple[float, float]:
        return self.canvas.to_arcade_center(self.pos(), self.item_width, self.item_height)

    # ------------------------------------------------------------ painting

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        rect = QRectF(0, 0, self.item_width, self.item_height)
        if not self.pixmap.isNull():
            painter.drawPixmap(rect, self.pixmap, QRectF(self.pixmap.rect()))

        selected = self.isSelected()
        color = QColor("#1e6fd9") if selected else QColor(90, 90, 90, 180)
        pen = QPen(color, 2 if selected else 1, Qt.PenStyle.SolidLine if selected else Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        if selected:
            self._paint_primitives(painter)

        label = self.sprite.class_name + ("" if self.movable else "  \N{LOCK}")
        painter.setFont(QFont(painter.font().family(), 9))
        # A light label background keeps the name readable on any window colour.
        text_rect = painter.fontMetrics().boundingRect(label).adjusted(-3, -1, 3, 1)
        text_rect.moveBottomLeft(QPointF(0, -2).toPoint())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 200))
        painter.drawRect(text_rect)
        painter.setPen(QPen(color))
        painter.drawText(QPointF(0, -4), label)

        if selected and self.resizable:
            painter.setBrush(QBrush(color))
            painter.drawRect(self._handle_rect())

    def image_scale(self) -> tuple[float, float]:
        """Item pixels per image pixel (the image is stretched over the sprite's size)."""
        if self.pixmap.isNull() or self.pixmap.width() == 0 or self.pixmap.height() == 0:
            return 1.0, 1.0
        return self.item_width / self.pixmap.width(), self.item_height / self.pixmap.height()

    def image_size(self) -> tuple[float, float]:
        """The sprite's image in its own pixels: the border shapes snap to."""
        if self.pixmap.isNull():
            return self.item_width, self.item_height
        return float(self.pixmap.width()), float(self.pixmap.height())

    def to_image(self, local: QPointF) -> tuple[float, float]:
        sx, sy = self.image_scale()
        return local.x() / sx, local.y() / sy

    def to_item(self, x: float, y: float) -> QPointF:
        sx, sy = self.image_scale()
        return QPointF(x * sx, y * sy)

    def _display_rect(self, index: int) -> QRectF | None:
        """Where shape ``index`` is, in item pixels: where the preview saw it drawn, or where a drag puts it."""
        if index >= len(self.primitive_bounds) or self.primitive_bounds[index] is None:
            return None
        left, top, right, bottom = self.primitive_bounds[index]
        rect = QRectF(self.to_item(min(left, right), min(top, bottom)), self.to_item(max(left, right), max(top, bottom)))
        # A flat line, or a circle whose radius is 0 right now (count * 5 with count 0):
        # still visible and easy to grab.
        grow_x, grow_y = max(0.0, MIN_SHAPE - rect.width()) / 2, max(0.0, MIN_SHAPE - rect.height()) / 2
        return rect.adjusted(-grow_x, -grow_y, grow_x, grow_y)

    def _empty(self, index: int) -> bool:
        """Drawn with no size at all: the model makes it 0 at the start (or it was not drawn)."""
        box = self.primitive_bounds[index]
        return box is not None and abs(box[2] - box[0]) < 1 and abs(box[3] - box[1]) < 1 \
            and self.primitives[index].kind != "text"

    def _line_points(self, index: int) -> tuple[QPointF, QPointF] | None:
        """A line's two ends, when both are plain numbers (a line may go up or down)."""
        values = self._values(index)
        if all(name in values for name in ("x1", "y1", "x2", "y2")):
            return self.to_item(values["x1"], values["y1"]), self.to_item(values["x2"], values["y2"])
        return None

    def _values(self, index: int) -> dict[str, float]:
        """The plain-number slots of a shape, with the drag applied while one is going on."""
        if self._shape_drag is not None and self._shape_drag["index"] == index:
            return self._shape_drag["values"]
        slots = self.primitives[index].slots if index < len(self.primitives) else None
        return {n: float(s.value) for n, s in (slots or {}).items() if s.plain and n != "text"}

    def _paint_primitives(self, painter: QPainter) -> None:
        for index in range(len(self.primitive_bounds)):
            rect = self._display_rect(index)
            if rect is None:
                continue
            highlighted = index == self.highlighted
            pen = QPen(QColor("#d01b84") if highlighted else QColor(208, 27, 132, 110),
                       2 if highlighted else 1, Qt.PenStyle.DotLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QColor(208, 27, 132, 40) if self._shape_drag and highlighted else Qt.BrushStyle.NoBrush)
            points = self._line_points(index) if self.primitives[index].kind == "line" else None
            if self._empty(index):
                # Nothing to see in the game right now; show where it is, so it can be found.
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawEllipse(rect)
                painter.drawLine(rect.center() - QPointF(3, 0), rect.center() + QPointF(3, 0))
                painter.drawLine(rect.center() - QPointF(0, 3), rect.center() + QPointF(0, 3))
                painter.setFont(QFont(painter.font().family(), 8))
                painter.drawText(rect.bottomRight() + QPointF(2, 0), "size 0")
            elif points:
                painter.drawLine(*points)
            else:
                painter.drawRect(rect)
            if highlighted:
                painter.setPen(QPen(QColor("#d01b84"), 1))
                painter.setBrush(QColor("white"))
                for handle in self._shape_handles(index).values():
                    painter.drawRect(handle)

    # ------------------------------------------------------------ shapes

    def _shape_handles(self, index: int) -> dict[str, QRectF]:
        """The resize handles of a shape: only for corners (or a radius) that are plain numbers in the code."""
        if index >= len(self.primitives) or not self.primitives[index].editable:
            return {}
        kind = self.primitives[index].kind
        values = self._values(index)
        points: dict[str, tuple[float, float]] = {}
        if kind == "circle":
            box = self.primitive_bounds[index]
            if "radius" in values and box is not None:
                points["radius"] = (box[2], (box[1] + box[3]) / 2)  # the circle's right side
        elif kind in ("rectangle", "ellipse", "line"):
            first, second = (("x1", "y1"), ("x2", "y2")) if kind == "line" else (("left", "top"), ("right", "bottom"))
            for name, (x, y) in (("start", first), ("end", second)):
                if x in values and y in values:
                    points[name] = (values[x], values[y])
        handles = {}
        for name, (x, y) in points.items():
            point = self.to_item(x, y)
            handles[name] = QRectF(point.x() - SHAPE_HANDLE / 2, point.y() - SHAPE_HANDLE / 2,
                                   SHAPE_HANDLE, SHAPE_HANDLE)
        return handles

    def shape_at(self, local: QPointF) -> int | None:
        """The shape under ``local`` (item pixels): the selected one first, then the smallest.

        A shape that fills the whole sprite, like a background, only counts once it is selected
        (in the shape list), so the sprite itself stays easy to drag.
        """
        if self.highlighted is not None:
            rect = self._display_rect(self.highlighted)
            if rect is not None and rect.contains(local):
                return self.highlighted
        best, best_area = None, None
        for index in range(len(self.primitive_bounds)):
            rect = self._display_rect(index)
            if rect is None or not rect.contains(local):
                continue
            if rect.width() >= self.item_width - 1 and rect.height() >= self.item_height - 1:
                continue  # covers the sprite: selecting it would make the sprite impossible to drag
            area = rect.width() * rect.height()
            if best_area is None or area < best_area:
                best, best_area = index, area
        return best

    def _start_shape_drag(self, event) -> bool:
        if not self.isSelected() or self.placement is None:
            return False
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier or event.button() != Qt.MouseButton.LeftButton:
            return False
        local = event.pos()
        mode, index = None, None
        if self.highlighted is not None:
            for name, handle in self._shape_handles(self.highlighted).items():
                if handle.adjusted(-2, -2, 2, 2).contains(local):
                    mode, index = name, self.highlighted
        if mode is None:
            index = self.shape_at(local)
            if index is None:
                return False
            mode = "move" if index < len(self.primitives) and self.primitives[index].movable else "select"
        if index != self.highlighted:
            self.highlighted = index
            self.canvas.primitive_selected.emit(self.placement, index)
        values = self._values(index)
        self._shape_drag = dict(index=index, mode=mode, start=self.to_image(local), values=dict(values),
                                original=dict(values), bounds=self.primitive_bounds[index])
        self.update()
        return True

    def _drag_shape(self, local: QPointF) -> None:
        drag = self._shape_drag
        if drag["mode"] == "select":
            return  # computed from the model: selected, but the code decides where it is
        grid = SHAPE_GRID if self.canvas.snap > 1 else 1
        x, y = self.to_image(local)
        original, values = drag["original"], dict(drag["original"])
        left, top, right, bottom = drag["bounds"]
        width, height = self.image_size()
        scale_x, scale_y = self.image_scale()
        reach_x, reach_y = self.canvas.reach() / scale_x, self.canvas.reach() / scale_y  # in image pixels
        if drag["mode"] == "move":
            # Snap the first x and y value (a corner, the centre or where text starts), keep the size.
            first_x = next(n for n in ("left", "x1", "x") if n in original)
            first_y = next(n for n in ("top", "y1", "y") if n in original)
            dx = round((original[first_x] + x - drag["start"][0]) / grid) * grid - original[first_x]
            dy = round((original[first_y] + y - drag["start"][1]) / grid) * grid - original[first_y]
            # Near the sprite's border an edge of the shape lands exactly on it, grid or not.
            raw_dx, raw_dy = x - drag["start"][0], y - drag["start"][1]
            edge_x = snap_to_edges(left + raw_dx, right - left, width, reach_x)
            edge_y = snap_to_edges(top + raw_dy, bottom - top, height, reach_y)
            dx = dx if edge_x is None else edge_x - left
            dy = dy if edge_y is None else edge_y - top
            for name in original:
                values[name] = original[name] + (dx if name in X_SLOTS else dy if name in Y_SLOTS else 0)
            box = (left + dx, top + dy, right + dx, bottom + dy)
        elif drag["mode"] == "radius":
            cx, cy = (left + right) / 2, (top + bottom) / 2
            raw = max(abs(x - cx), abs(y - cy))
            radius = max(1, round(raw / grid) * grid)
            # The circle touches a border of the sprite when it gets close to it.
            touching = [d for d in (cx, width - cx, cy, height - cy) if d >= 1 and abs(raw - d) <= max(reach_x, reach_y)]
            if touching:
                radius = min(touching, key=lambda d: abs(raw - d))
            values["radius"] = radius
            box = (cx - radius, cy - radius, cx + radius, cy + radius)
        else:  # a corner or an end
            edge_x, edge_y = snap_to_border(x, width, reach_x), snap_to_border(y, height, reach_y)
            x = round(x / grid) * grid if edge_x is None else edge_x
            y = round(y / grid) * grid if edge_y is None else edge_y
            kind = self.primitives[drag["index"]].kind
            names = {("line", "start"): ("x1", "y1"), ("line", "end"): ("x2", "y2")}.get(
                (kind, drag["mode"]), ("left", "top") if drag["mode"] == "start" else ("right", "bottom"))
            values[names[0]], values[names[1]] = x, y
            corners = [(left, top), (right, bottom)]
            corners[0 if drag["mode"] == "start" else 1] = (x, y)
            (x0, y0), (x1, y1) = corners
            box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        drag["values"] = values
        self.primitive_bounds[drag["index"]] = tuple(float(v) for v in box)
        self.update()

    def _finish_shape_drag(self) -> None:
        drag, self._shape_drag = self._shape_drag, None
        self.update()
        changed = {n: round(v) for n, v in drag["values"].items() if round(v) != round(drag["original"].get(n, v))}
        if changed:
            self.canvas.primitive_edited.emit(self.placement, drag["index"], changed)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            x, y = value.x(), value.y()
            if self.canvas.snap > 1:
                grid = self.canvas.snap
                # Snap the sprite's centre, the value that ends up in the code.
                x = round((value.x() + self.item_width / 2) / grid) * grid - self.item_width / 2
                y = round((value.y() + self.item_height / 2) / grid) * grid - self.item_height / 2
            # Near the window's border an edge lands exactly on it, grid or not.
            reach = self.canvas.reach()
            edge_x = snap_to_edges(value.x(), self.item_width, self.canvas.window_width, reach)
            edge_y = snap_to_edges(value.y(), self.item_height, self.canvas.window_height, reach)
            return QPointF(x if edge_x is None else edge_x, y if edge_y is None else edge_y)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        self._press_pos = QPointF(self.pos())
        self._press_size = (self.item_width, self.item_height)
        if self._start_shape_drag(event):
            event.accept()
            return
        if self.isSelected() and self.resizable and self._handle_rect().contains(event.pos()):
            self._resizing = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._shape_drag is not None:
            self._drag_shape(event.pos())
            return
        if not self._resizing:
            super().mouseMoveEvent(event)
            return
        grid = max(self.canvas.snap, 1)
        width = max(MIN_SIZE, round(event.pos().x() / grid) * grid)
        height = max(MIN_SIZE, round(event.pos().y() / grid) * grid)
        # Dragged onto the window's border: the sprite reaches exactly to it.
        reach, left, top = self.canvas.reach(), self.pos().x(), self.pos().y()
        right = snap_to_border(left + event.pos().x(), self.canvas.window_width, reach)
        bottom = snap_to_border(top + event.pos().y(), self.canvas.window_height, reach)
        if right is not None and right - left >= MIN_SIZE:
            width = right - left
        if bottom is not None and bottom - top >= MIN_SIZE:
            height = bottom - top
        if self.placement is not None and self.placement.square:
            width = height = max(width, height)
        self.prepareGeometryChange()
        self.item_width, self.item_height = width, height
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._shape_drag is not None:
            self._finish_shape_drag()
            event.accept()
            return
        was_resizing, self._resizing = self._resizing, False
        super().mouseReleaseEvent(event)
        changed = was_resizing and (self.item_width, self.item_height) != self._press_size
        moved = self.pos() != self._press_pos
        if changed or moved:
            x, y = self.center()
            self.canvas.edited.emit(self.placement, x, y, self.item_width, self.item_height)


class Canvas(QGraphicsView):
    """Shows the game window; reports the sprites the student selects, moves and resizes."""

    selection_changed = Signal(object)  # Placement or None
    edited = Signal(object, float, float, float, float)  # placement, center x, center y, width, height
    primitive_dropped = Signal(object, str, float, float)  # placement, kind, x and y in the sprite's image
    primitive_selected = Signal(object, int)  # placement, index of the shape clicked inside it
    primitive_edited = Signal(object, int, object)  # placement, index, {slot name: new number}

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setBackgroundBrush(QColor("#d9dce1"))
        self.window_width = 800.0
        self.window_height = 600.0
        self.snap = 10
        self.items_by_variable: dict[str, SpriteItem] = {}
        self._fitted_size: tuple[float, float] | None = None
        self.scene().selectionChanged.connect(self._on_selection_changed)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ coordinates

    def to_scene_top_left(self, center_x: float, center_y: float, width: float, height: float) -> QPointF:
        return QPointF(center_x - width / 2, self.window_height - center_y - height / 2)

    def to_arcade_center(self, top_left: QPointF, width: float, height: float) -> tuple[float, float]:
        return top_left.x() + width / 2, self.window_height - (top_left.y() + height / 2)

    # ------------------------------------------------------------ content

    def show_scene(self, width: float, height: float, background: QColor | None,
                   sprites: list[PreviewSprite], select_variable: str | None = None) -> None:
        scene = self.scene()
        scene.blockSignals(True)
        scene.clear()
        self.items_by_variable.clear()
        self.window_width, self.window_height = width, height

        frame = QGraphicsRectItem(0, 0, width, height)
        frame.setBrush(QBrush(background or QColor("white")))
        if background is None:
            frame.setBrush(QBrush(QColor("white"), Qt.BrushStyle.Dense6Pattern))
        frame.setPen(QPen(QColor("#555"), 0))
        frame.setZValue(-1)
        scene.addItem(frame)

        for z, sprite in enumerate(sprites):
            if not sprite.visible:
                continue
            item = SpriteItem(self, sprite)
            item.setZValue(z)
            scene.addItem(item)
            if sprite.placement is not None and sprite.placement.variable:
                self.items_by_variable.setdefault(sprite.placement.variable, item)

        margin = 40
        scene.setSceneRect(QRectF(-margin, -margin, width + 2 * margin, height + 2 * margin)
                           .united(scene.itemsBoundingRect().adjusted(-margin, -margin, margin, margin)))
        if self._fitted_size != (width, height):
            self._fitted_size = (width, height)
            self.zoom_to_fit()
        scene.blockSignals(False)
        if select_variable and select_variable in self.items_by_variable:
            self.items_by_variable[select_variable].setSelected(True)
        else:
            self.selection_changed.emit(None)

    def select_variable(self, variable: str | None) -> None:
        self.scene().clearSelection()
        if variable and variable in self.items_by_variable:
            self.items_by_variable[variable].setSelected(True)

    def _on_selection_changed(self) -> None:
        selected = [i for i in self.scene().selectedItems() if isinstance(i, SpriteItem)]
        self.selection_changed.emit(selected[0].placement if len(selected) == 1 else None)

    def set_primitives(self, variable: str | None, primitives: list[Primitive], highlighted: int | None = None) -> None:
        """Outline the shapes of the selected sprite, so they can be clicked and dragged."""
        for name, item in self.items_by_variable.items():
            if item._shape_drag is not None:
                continue  # never pull a shape away from under the mouse
            item.primitives = list(primitives) if name == variable else []
            item.primitive_bounds = [item.sprite.drawn_at(p.line) or p.extent for p in item.primitives]
            item.highlighted = highlighted if name == variable else None
            item.update()

    # ------------------------------------------------------------ dropping shapes

    def _sprite_at(self, position) -> "SpriteItem | None":
        for item in self.items(position):
            if isinstance(item, SpriteItem) and item.placement is not None:
                return item
        return None

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(PRIMITIVE_MIME):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(PRIMITIVE_MIME):
            if self._sprite_at(event.position().toPoint()) is not None:
                event.acceptProposedAction()
            else:
                event.ignore()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if not event.mimeData().hasFormat(PRIMITIVE_MIME):
            super().dropEvent(event)
            return
        item = self._sprite_at(event.position().toPoint())
        if item is None:
            event.ignore()
            return
        kind = bytes(event.mimeData().data(PRIMITIVE_MIME)).decode()
        local = item.mapFromScene(self.mapToScene(event.position().toPoint()))
        x, y = item.to_image(local)
        event.acceptProposedAction()
        self.primitive_dropped.emit(item.placement, kind, x, y)

    # ------------------------------------------------------------ zoom

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            self.scale(factor, factor)
        else:
            super().wheelEvent(event)

    def reach(self) -> float:
        """How close (in scene pixels) an edge must come to a border to snap to it: the same on screen at any zoom."""
        scale = self.transform().m11() or 1.0
        return EDGE_REACH / scale

    def zoom_to_fit(self) -> None:
        """Show the whole window and every sprite, also those outside the window."""
        self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


def primitive_mime(kind: str) -> QMimeData:
    data = QMimeData()
    data.setData(PRIMITIVE_MIME, kind.encode())
    return data
