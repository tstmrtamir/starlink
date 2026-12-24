"""RAM test fixture. Supply only a virtual pin, clocked feed counter and fake pack.
Load after charger.py. No machine or bus access.
"""

if 'ChargeCycle' not in globals():
    from charger import ChargeCycle, ChargeWorker


class VirtualCharger:
    def __init__(self, now, diff):
        self.now = now
        self.diff = diff
        self.pin30 = 1
        self.levels = []
        self.feeds = []
        self.stages = []

    def disable(self):
        self.pin30 = 1
        self.levels.append(1)
        return True

    def enable(self):
        self.pin30 = 0
        self.levels.append(0)
        return True

    def limits(self):
        return (4190, 4210, 450, 20)

    def cell(self):
        return (3800, 100, 210)

    def safe(self):
        return True

    def configure(self, stage):
        self.stages.append(stage)
        return self.pin30 == 1

    def verify(self, stage):
        if stage == 'running':
            return self.pin30 == 0
        if stage == 'all':
            return self.stages[-5:] == ['reset', 'limits', 'control', 'current', 'timer']
        return self.stages[-1] == stage

    def feed(self):
        self.feeds.append(self.now())
        return self.pin30 == 0

    def ms_since_feed(self):
        return self.diff(self.now(), self.feeds[-1])


class VirtualCycle(ChargeCycle):
    def profile(self, chip):
        return self.virtual if chip == 170 else None


class VirtualWorker(ChargeWorker):
    def new_cycle(self):
        cycle = VirtualCycle()
        cycle.virtual = self.virtual
        return cycle
