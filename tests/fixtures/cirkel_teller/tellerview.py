from tellermodel import TellerModel
from cirkelview import CirkelView
import arcade


class TellerView:
    model: TellerModel
    sprite: CirkelView

    def __init__(self, model: TellerModel, width: int = 400, height: int = 450):
        self.model = model
        self.sprite = CirkelView(model, width, height)
        self.sprite.center_x = width / 2
        self.sprite.center_y = height / 2

    def refresh(self):
        self.sprite.refresh()

    def draw(self):
        arcade.draw_sprite(self.sprite)