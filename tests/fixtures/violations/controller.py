import arcade

from board import Board
from boardview import BoardView


class BoardController(arcade.Window):
    my_model: Board
    my_view: BoardView

    def __init__(self, model: Board, view: BoardView):
        super().__init__(200, 50, "Board")
        self.my_model = model
        self.view = view

    def on_key_press(self, symbol: int, modifiers: int):
        self.my_model.cells = []
