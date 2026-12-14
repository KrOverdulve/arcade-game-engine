import arcade
from pyglet.event import EVENT_HANDLE_STATE

from tellermodel import TellerModel
from tellerview import TellerView


class GameController(arcade.Window):
    my_model: TellerModel
    my_view: TellerView

    def __init__(self, model: TellerModel, view: TellerView):
        super().__init__(400, 450, "MVC Cirkel", resizable=True, pixel_perfect=True)
        arcade.set_background_color(arcade.color.YELLOW)
        self.my_model = model
        self.my_view = view

    def on_draw(self):
        self.clear()
        self.my_view.draw()

    def on_key_press(self, symbol: int, modifiers: int):
        if symbol == arcade.key.ESCAPE:
            self.my_model.reset()
            self.my_view.refresh()
        else:
            self.my_model.increment()
            self.my_view.refresh()

if __name__ == "__main__":
    model = TellerModel()
    view = TellerView(model)
    controller = GameController(model, view)
    arcade.run()
