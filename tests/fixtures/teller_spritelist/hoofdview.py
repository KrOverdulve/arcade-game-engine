import arcade

from cirkelview import CirkelView
from dotsview import DotsView
from tellermodel import TellerModel


class HoofdView:
    model: TellerModel
    sprites: arcade.SpriteList

    def __init__(self, model: TellerModel):
        self.model = model
        self.sprites = arcade.SpriteList()

        cirkelview = CirkelView(self.model, 400, 400)
        cirkelview.center_x = 200
        cirkelview.center_y = 200
        self.sprites.append(cirkelview)

        dotsview = DotsView(model)
        dotsview.center_x = 200
        dotsview.center_y = -10.5
        self.sprites.append(dotsview)

    def refresh(self):
        for s in self.sprites:
            s.refresh()

    def draw(self):
        self.sprites.draw()
