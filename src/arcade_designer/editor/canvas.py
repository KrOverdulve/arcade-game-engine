"""The canvas: the game window with every sprite the main view draws.

Arcade measures y upwards from the bottom of the window, Qt downwards from the
top; this module is the only place that converts between the two.
"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsObject, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QStyleOptionGraphicsItem, QWidget)

from ..preview import PreviewSprite

HANDLE = 10
MIN_SIZE = 4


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
        return f"{self.sprite.class_name}\nPlaced at {where}. Drag to move."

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

        label = self.sprite.class_name + ("" if self.movable else "  \N{LOCK}")
        painter.setFont(QFont(painter.font().family(), 9))
        painter.drawText(QPointF(0, -4), label)

        if selected and self.resizable:
            painter.setBrush(QBrush(color))
            painter.drawRect(self._handle_rect())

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
        if self.isSelected() and self.resizable and self._handle_rect().contains(event.pos()):
            self._resizing = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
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
