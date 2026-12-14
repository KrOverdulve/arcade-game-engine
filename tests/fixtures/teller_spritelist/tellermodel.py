class TellerModel:
    teller: int
    elapsed_time: float

    def __init__(self):
        self.teller = 5
        self.elapsed_time = 0.0

    def increment(self):
        self.teller += 1

    def reset(self):
        self.teller = 0

    def tick(self, delta_time: float) -> bool:
        self.elapsed_time += delta_time
        if self.elapsed_time >= 1.0:
            self.elapsed_time -= 1.0
            self.increment()
            return True
        return False
