To simplify the work my students need to do when developing applications for python arcade, I want to write a 'game engine' tool which is essentially a drag and drop application to create a game, bind keystrokes, etc. Everything needs to be code generation driven. So the created user interface should generate beautiful, readable, object oriented code that, when run, gives the view like the student created it. The student should also be able to edit code and these code edits should be kept. Put the parts where students are allowed to edit code between specific comment start/end statements to avoid overwriting such code. Ideally there should be a way to integrate with pycharm as an extension.

First of all. How should the code generated look like. The environment is python >=3.13 and arcade-dev 0.0.7 for the graphics. The code should be structured like this. Parts of this explanation is in Dutch. The code should be structured in the model-view-controller format

Model
is het belangrijkste!
“Goed begonnen is half gewonnen.”

View
Weerspiegelt het model
Haalt gegevens op uit het model
Doet voor de rest niks zelfstandigs

Controller
Is vooral een soort coördinator
Vangt acties van de gebruiker op
Verandert de toestand van het model
Verwittigt de view zodat die zich kan updaten

Model is basis waarop alles gebouwd wordt
Bevat probleemdomein en –logica
 huidige toestand
 methodes om toestand aan te passen
 “spelregels”
 fysische/chemische/bouwkundige/… regels
De gouden regel van het model 
Model weet niet en wil niet weten hoe het getoond zal worden!!
Het Model weet dus niets van Arcade of Pillow (strikte onafhankelijkheid) 
In de modelklassen (Cirkel, Bord, ...) komt geen enkele import arcade of import PIL voor. 
Het Model werkt met pure Python-types en domeincoördinaten (bijv. rij/kolom of wiskundige eenheden), nooit met pixels of kleuren. 

View moet het Model visualiseren
Is dus een visuele versie van het model
Niet meer, niet minder.

Heeft het model als data member

De gouden regel van de view:
Code om de toestand of spelregels van het programma aan te passen, hoort niet thuis in de View. 
De View leest enkel gegevens uit het Model om te bepalen wat er getoond moet worden, en beslist zelf hoe dat getoond wordt. 
Bv. Vakjes op schaak- of dambord krijgen 50x50 pixels.

Heeft altijd het model nodig om informatie op te vragen
Heeft twee verplichte methodes
refresh		zet de grafische voorstelling klaar in het geheugen
draw		tekent die écht
Nodig om schermupdates zo efficiënt mogelijk te krijgen


class XxxView:
  model: XxxModel
  
  def __init__(self, model: XxxModel):
    self.model = model
    
  def refresh(self):
    pass  # TODO
  
  def draw(self):
    pass  # TODO

Controller verwerkt gebruikersevents

Beslist wat wanneer moet gebeuren
Wanneer = welke events op welke controls
Wat = acties op model 
Gevolg = view zichzelf laten updaten

Heeft model én view als data member

Gouden regel van de controller:
Zo weinig mogelijk logica in de Controller

Beheert het hoofdvenster, vangt interacties op en reageert daar op
Moet daarom erven van arcade.Window
En heeft model én view als data members (maar my_view ipv view!)
Basisgeraamte
class GameController(arcade.Window):
  my_model: XxxModel
  my_view: XxxView
  
  def __init__(self, model: XxxModel, view: XxxView):
    super().__init__(600, 400, "My MVC", resizable=True, pixel_perfect=True)
    self.my_model = model
    self.my_view = view 

Moet on_draw() herdefiniëren
Anders blijft het scherm leeg
Moet daarnaast event-handlers implementeren


Het Window fungeert als Controller en coördinator 
De Controller erft van Window en beheert het Model en de Hoofdview (en niet de Subviews). 
Gebruikersinvoer (on_key_press, on_mouse_press) komt hier binnen, wordt vertaald naar een methode-oproep op het Model, en triggert daarna het bijwerken van de Hoofdview. 
Lezen vs. Muteren 
De View mag publieke data members van het Model rechtstreeks uitlezen, maar de Controller wijzigt het Model uitsluitend via methodes zodat het Model de kans heeft om de interne toestand consistent te houden (zie ook 6.4.4 en 7.3).

class XxxController(arcade.Window):
  my_model: XxxModel
  my_view: XxxView
  
  def __init__(self, model: XxxModel, view: XxxView):
    super().__init__(600, 400, "My MVC", resizable=True, pixel_perfect=True)
    self.my_model = model
    self.my_view = view
    
  def on_draw(self):
    self.clear()
    self.my_view.draw()
  
  def on_key_press(self, symbol: int, modifiers: int):
    self.my_model.update()
    self.my_view.refresh()

main functie:

Eerst model maken
Doorgeven aan de view
En dan samen doorgeven aan de controller

Geraamte

if __name__ == "__main__":
  model = XxxModel()
  view = XxxView(model)
  controller = XxxController(model, view)
  arcade.run() 

Kijk naar de parameter symbol van de key_press

def on_key_press(self, symbol: int, modifiers: int):
  if symbol == arcade.key.ESCAPE:
  	...
  else:
    ...    
  self.my_view.refresh()

When drawing primitives, e.g. 

class SubView(arcade.Sprite):
  model: SubModel
  
  def __init__(self, model: SubModel):
    super().__init__(width=600, height=400)
    self.model = model # eventueel extra stappen in instellingen
    self.refresh()
  
  def refresh(self):
    image = Image.new("RGBA", (breedte, hoogte), (255, 255, 255, 255))
    draw = ImageDraw.Draw(image) # pas tekenprimitieven (circle, rectangle, …) toe op draw-object

    ... Hier code om primitieven te tekenen op scherm

    # converteer de figuur naar een texture voor de Spritex        
    self.texture = arcade.Texture(image)

Met meerdere subviews ziet code er zo uit

class XxxViewMetVeelSubViews:
 . model: XxxModel
   sprites: arcade.SpriteList
   
   def __init__(self, model: XxxModel):
     self.model = model
     self.sprites = arcade.SpriteList()
     
     # maak alle subviews en voeg die toe aan sprites
     # met sprites.append(subview)

  def refresh(self):
    # delegeer naar alle sprites
    for s in self.sprites:
      s.refresh()
  
  def draw(self):
    # delegeer naar de spriteList
    self.sprites.draw() 
  
  These are the code templates that can be generated.

So what do I want visually. You can create an arcade application/window with specific properties (mostly
dimensions, background color and some properties). Then you can create gameobjects with a name, and then you can add data properties for the model depicting the game object state. When doing this you see a sort of bounding box of the newly created view on a certain position. You can then move and resize this box to position it. The model part of the game object becomes <Name> and the view part is <Name>View as class names. When you select a game object, you see some properties such as background and such, you can specify initial model values and you can either choose an image for the sprite or you can drag primitives into the view. On the game window you can also bind keypress events to actions visually and then code is generated. All actions you do change the code of the project which is the main driver and people can edit the code. You can nest views by dragging views into other views on the hierarchy panel.  
