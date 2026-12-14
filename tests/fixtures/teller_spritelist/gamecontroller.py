import arcade

from hoofdview import HoofdView
from tellermodel import TellerModel


class GameController(arcade.Window):
    my_model: TellerModel
    my_view: HoofdView

    def __init__(self, model: TellerModel, view: HoofdView):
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
        elif symbol == arcade.key.UP:
            self.my_model.increment()
        self.my_view.refresh()

    def on_mouse_press(self, x: int, y: int, button: int, modifiers: int):
        if button == arcade.MOUSE_BUTTON_LEFT:
            self.my_model.increment()
            self.my_view.refresh()

    def on_update(self, delta_time: float):
        if self.my_model.tick(delta_time):
            self.my_view.refresh()


if __name__ == "__main__":
    model = TellerModel()
    view = HoofdView(model)
    controller = GameController(model, view)
    arcade.run()
