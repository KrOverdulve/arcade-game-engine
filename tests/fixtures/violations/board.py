import arcade


class Cell:
    filled: bool

    def __init__(self):
        self.filled = False


class Board:
    cells: list[Cell]

    def __init__(self):
        self.cells = [Cell() for _ in range(4)]
