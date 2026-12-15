"""The canvas: the game window with every sprite the main view draws.

Arcade measures y upwards from the bottom of the window, Qt downwards from the
top; this module is the only place that converts between the two.
"""

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsObject, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QStyleOptionGraphicsItem, QWidget)

from ..drawing import Primitive
from ..preview import PreviewSprite

HANDLE = 10
MIN_SIZE = 4
PRIMITIVE_MIME = "application/x-arcade-primitive"
SHAPE_HANDLE = 8  # the handles of the selected shape, in item pixels
SHAPE_GRID = 5  # shapes snap to 5 image pixels while snapping is on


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

    def to_image(self, local: QPointF) -> tuple[float, float]:
        sx, sy = self.image_scale()
        return local.x() / sx, local.y() / sy

    def to_item(self, x: float, y: float) -> QPointF:
        sx, sy = self.image_scale()
        return QPointF(x * sx, y * sy)

    def _extent_rect(self, index: int) -> QRectF | None:
        """Where shape ``index`` is, in item pixels; also while it is being dragged."""
        if index >= len(self.primitives) or self.primitive_bounds[index] is None:
            return None
        primitive = self.primitives[index]
        extent = primitive.extent
        bounds = self.primitive_bounds[index]
        if extent is None:
            return None
        if primitive.bounds is not None and bounds != primitive.bounds:
            # Dragging: the extent follows the bounds being edited.
            original = primitive.bounds
            if primitive.kind == "text":
                dx, dy = bounds[0] - original[0], bounds[1] - original[1]
                extent = (extent[0] + dx, extent[1] + dy, extent[2] + dx, extent[3] + dy)
            else:
                left, top, right, bottom = bounds
                extent = (min(left, right), min(top, bottom), max(left, right), max(top, bottom))
        rect = QRectF(self.to_item(extent[0], extent[1]), self.to_item(extent[2], extent[3]))
        if rect.width() < 6 or rect.height() < 6:
            rect.adjust(-3, -3, 3, 3)  # a flat line: still visible and easy to grab
        return rect

    def _paint_primitives(self, painter: QPainter) -> None:
        for index in range(len(self.primitive_bounds)):
            rect = self._extent_rect(index)
            if rect is None:
                continue
            highlighted = index == self.highlighted
            pen = QPen(QColor("#d01b84") if highlighted else QColor(208, 27, 132, 110),
                       2 if highlighted else 1, Qt.PenStyle.DotLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QColor(208, 27, 132, 40) if self._shape_drag and highlighted else Qt.BrushStyle.NoBrush)
            if index < len(self.primitives) and self.primitives[index].kind == "line":
                left, top, right, bottom = self.primitive_bounds[index]
                painter.drawLine(self.to_item(left, top), self.to_item(right, bottom))
            else:
                painter.drawRect(rect)
            if highlighted:
                painter.setPen(QPen(QColor("#d01b84"), 1))
                painter.setBrush(QColor("white"))
                for handle in self._shape_handles(index).values():
                    painter.drawRect(handle)

    # ------------------------------------------------------------ shapes

    def _shape_editable(self, index: int) -> bool:
        return (index < len(self.primitives) and self.primitives[index].editable
                and self.primitive_bounds[index] is not None)

    def _shape_handles(self, index: int) -> dict[str, QRectF]:
        """The resize handles of a shape: the corners its code stores, so dragging one keeps the other."""
        if not self._shape_editable(index) or self.primitives[index].kind == "text":
            return {}
        left, top, right, bottom = self.primitive_bounds[index]
        corners = {"end": (right, bottom)}
        if self.primitives[index].kind != "circle":  # a circle grows from its top-left corner
            corners["start"] = (left, top)
        handles = {}
        for name, (x, y) in corners.items():
            point = self.to_item(x, y)
            handles[name] = QRectF(point.x() - SHAPE_HANDLE / 2, point.y() - SHAPE_HANDLE / 2,
                                   SHAPE_HANDLE, SHAPE_HANDLE)
        return handles

    def shape_at(self, local: QPointF) -> int | None:
        """The editable shape under ``local`` (item pixels): the selected one first, then the smallest.

        A shape that fills the whole sprite, like a background, only counts once it is selected
        (in the shape list), so the sprite itself stays easy to drag.
        """
        if self.highlighted is not None and self._shape_editable(self.highlighted):
            rect = self._extent_rect(self.highlighted)
            if rect is not None and rect.contains(local):
                return self.highlighted
        best, best_area = None, None
        for index in range(len(self.primitive_bounds)):
            if not self._shape_editable(index):
                continue
            rect = self._extent_rect(index)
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
            mode = "move"
        if index != self.highlighted:
            self.highlighted = index
            self.canvas.primitive_selected.emit(self.placement, index)
        self._shape_drag = dict(index=index, mode=mode, start=self.to_image(local),
                                bounds=self.primitive_bounds[index])
        self.update()
        return True

    def _drag_shape(self, local: QPointF) -> None:
        drag = self._shape_drag
        grid = SHAPE_GRID if self.canvas.snap > 1 else 1
        x, y = self.to_image(local)
        left, top, right, bottom = drag["bounds"]
        kind = self.primitives[drag["index"]].kind
        if drag["mode"] == "move":
            # Snap the shape's first corner (for text: where it starts), keep its size.
            dx = round((left + x - drag["start"][0]) / grid) * grid - left
            dy = round((top + y - drag["start"][1]) / grid) * grid - top
            bounds = (left + dx, top + dy, right + dx, bottom + dy)
        else:
            x, y = round(x / grid) * grid, round(y / grid) * grid
            if drag["mode"] == "start":
                bounds = (x, y, right, bottom)
            elif kind == "circle":
                size = max(MIN_SIZE, abs(x - left), abs(y - top))
                bounds = (left, top, left + size, top + size)
            else:
                bounds = (left, top, x, y)
        self.primitive_bounds[drag["index"]] = tuple(float(v) for v in bounds)
        self.update()

    def _finish_shape_drag(self) -> None:
        drag, self._shape_drag = self._shape_drag, None
        bounds = self.primitive_bounds[drag["index"]]
        self.update()
        if bounds != drag["bounds"]:
            self.canvas.primitive_edited.emit(self.placement, drag["index"], tuple(round(v) for v in bounds))

    # ------------------------------------------------------------ interaction

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.canvas.snap > 1:
            grid = self.canvas.snap
            # Snap the sprite's centre, the value that ends up in the code.
            cx = round((value.x() + self.item_width / 2) / grid) * grid
            cy = round((value.y() + self.item_height / 2) / grid) * grid
            return QPointF(cx - self.item_width / 2, cy - self.item_height / 2)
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
    primitive_edited = Signal(object, int, object)  # placement, index, new (left, top, right, bottom)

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
            item.primitive_bounds = [p.bounds for p in item.primitives]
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

    def zoom_to_fit(self) -> None:
        """Show the whole window and every sprite, also those outside the window."""
        self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


def primitive_mime(kind: str) -> QMimeData:
    data = QMimeData()
    data.setData(PRIMITIVE_MIME, kind.encode())
    return data
