import arcade

from board import Board
from cellview import CellView


class BoardView:
    model: Board
    sprites: arcade.SpriteList

    def __init__(self, model: Board):
        self.model = model
        self.sprites = arcade.SpriteList()
        for i, cell in enumerate(model.cells):
            cell_view = CellView(cell)
            cell_view.center_x = 25 + i * 50
            self.sprites.append(cell_view)
        forgotten = CellView(model.cells[0], 30)
        forgotten.center_x = 10
        forgotten.center_y = 10

    def refresh(self):
        pass
