import random

import arcade
from PIL import Image, ImageDraw

from tellermodel import TellerModel


class DotsView(arcade.Sprite):
    model: TellerModel
    sprite_size: int
    dot_radius: int

    def __init__(self, model: TellerModel, size: int = 100):
        super().__init__(width=size, height=size)
        self.model = model
        self.sprite_size = size
        self.dot_radius = 4
        self.refresh()

    def refresh(self):
        image = Image.new("RGBA", (self.sprite_size, self.sprite_size), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        max_coord = self.sprite_size - self.dot_radius
        for _ in range(self.model.teller):
            x = random.randrange(self.dot_radius, max_coord)
            y = random.randrange(self.dot_radius, max_coord)
            draw.circle((x, y), self.dot_radius, fill="red")
        self.texture = arcade.Texture(image)
