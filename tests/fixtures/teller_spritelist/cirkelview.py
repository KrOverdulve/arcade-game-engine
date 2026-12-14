import arcade
from PIL import Image, ImageDraw

from tellermodel import TellerModel


class CirkelView(arcade.Sprite):
    model: TellerModel
    sprite_width: int
    sprite_height: int

    def __init__(self, model: TellerModel, width: int = 400, height: int = 450):
        super().__init__(width=width, height=height)
        self.model = model
        self.sprite_width = width
        self.sprite_height = height
        self.refresh()

    def refresh(self):
        image = Image.new("RGBA", (self.sprite_width, self.sprite_height), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        draw.circle((self.sprite_width / 2, self.sprite_height / 2), self.model.teller * 2, fill="blue")
        self.texture = arcade.Texture(image)
