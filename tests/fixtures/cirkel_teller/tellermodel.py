class TellerModel:
    teller: int

    def __init__(self):
        self.teller = 5

    def increment(self):
        self.teller += 1

    def reset(self):
        self.teller = 0
