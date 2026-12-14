import arcade
from PIL import Image

from board import Cell


class CellView(arcade.Sprite):
    model: Cell

    def __init__(self, model: Cell, size: int = 50):
        super().__init__(width=size, height=size)
        self.model = model

    def refresh(self):
        self.model.filled = True
        self.texture = arcade.Texture(Image.new("RGBA", (50, 50)))

    def draw(self):
        pass
