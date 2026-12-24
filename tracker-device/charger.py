"""Bench-only charge sequencing. No production driver or approved pack yet.

A board profile must independently qualify the IC, cell, cutoff and timer.
All driver operations return True only on confirmed success, never raw I2C
return codes. The disable path must work even with a failed bus.
"""


class ChargerReader:
    """Read only the register range sampled by the factory diagnostics."""

    def __init__(self, bus):
        self.bus = bus
        self.addr = bytearray(1)
        self.data = bytearray(1)

    def read(self, reg):
        if not 0 <= reg < 15:
            raise ValueError('register')
        self.addr[0] = reg
        # One byte per transaction. Burst reads on 0635 returned FF padding.
        self.data[0] = 0
        if self.bus.read(0x6a, self.addr, 1, self.data, 1, 0) != 0:
            raise OSError('charger read')
        return self.data[0]

    def identity(self):
        return self.read(3)

    def snapshot(self):
        values = bytearray(15)
        for reg in range(15):
            values[reg] = self.read(reg)
        if values[3] in (0, 255) or values[3] != self.identity():
            raise ValueError('unstable charger ID')
        return values


from charging import approved_profile, pack_limits, pack_safe, qualified


class ChargeCycle:
    def profile(self, chip):
        return approved_profile(chip)

    def __init__(self):
        self.driver = None
        self.services = 0
        self.state = 'idle'
        self.usb = None
        self.read_id = None
        self.chip = None

    def stop(self, reason):
        d = self.driver
        self.state = reason
        if d is not None:
            try:
                if d.disable() is not True:
                    self.state = 'disable unconfirmed'
                    return self.state
            except Exception:
                self.state = 'disable unconfirmed'
                return self.state
            self.driver = None
        return self.state

    def start(self, read_id, usb):
        if self.state != 'idle':
            return self.stop('restart blocked')
        try:
            if usb() != 1:
                return self.stop('no USB')
            chip = read_id()
            if type(chip) is not int or not 0 < chip < 255 or read_id() != chip:
                return self.stop('ID error')
            d = self.profile(chip)
            if d is None:
                return self.stop('unsupported controller or pack')
            self.driver = d
            self.usb, self.read_id, self.chip = usb, read_id, chip
            if d.disable() is not True:
                return self.stop('disable failed')
            if not qualified(d):
                return self.stop('unsafe')
            # A qualified driver must verify each operation before returning.
            for step in ('reset', 'limits', 'control', 'current', 'timer'):
                if usb() != 1:
                    return self.stop('no USB')
                if d.configure(step) is not True or d.verify(step) is not True:
                    return self.stop(step)
            if usb() != 1 or read_id() != chip or not qualified(d):
                return self.stop('preflight failed')
            if d.verify('all') is not True or d.enable() is not True:
                return self.stop('enable blocked')
            self.state = 'active'
            return self.service()
        except Exception:
            return self.stop('communication error')

    def service(self):
        # Call every 10 s. Driver checks USB, identity, limits, temperature,
        # fault flags, feedback and elapsed time before accepting a feed.
        if self.state != 'active':
            return self.state
        d = self.driver
        try:
            if self.services:
                elapsed = d.ms_since_feed()
                if elapsed < 0 or elapsed > 11000:
                    return self.stop('late service')
                if elapsed >= 10000 and self.services >= 30:
                    return self.stop('cycle complete')
            if self.usb() != 1 or self.read_id() != self.chip:
                return self.stop('source changed')
            if not qualified(d) or d.verify('running') is not True:
                return self.stop('unsafe')
            if self.services and elapsed < 10000:
                return self.state
            if d.feed() is not True:
                return self.stop('timer failed')
            self.services += 1
            return self.state
        except Exception:
            return self.stop('communication error')


class ChargeWorker:
    """One USB session. The worker owns all driver calls, including stop.

    No automatic retries after faults. An independent hardware timeout is
    still necessary if the interpreter stalls or the module sleeps.
    """
    def __init__(self, read_id, usb):
        self.read_id = read_id
        self.usb = usb
        self.cancelled = False
        self.started = False
        self.done = False
        self.cycle = None

    def connected(self):
        return 0 if self.cancelled else self.usb()

    def cancel(self):
        self.cancelled = True

    def start(self):
        import _thread
        import utime
        if self.started or self.cancelled:
            raise RuntimeError('worker already used')
        self.started = True
        try:
            return _thread.start_new_thread(self.run, (utime.sleep_ms,))
        except Exception:
            self.done = True
            raise

    def new_cycle(self):
        return ChargeCycle()

    def run(self, sleep):
        try:
            for _cycle in range(241):
                if self.connected() != 1:
                    return
                self.cycle = self.new_cycle()
                state = self.cycle.start(self.read_id, self.connected)
                while state == 'active':
                    # Check detach between feeds. No I2C traffic until due.
                    sleep(250)
                    if self.connected() != 1:
                        self.cycle.stop('source changed')
                        return
                    elapsed = self.cycle.driver.ms_since_feed()
                    if elapsed < 0 or elapsed >= 10000:
                        state = self.cycle.service()
                if state != 'cycle complete':
                    return
                if _cycle == 240:
                    return
                for _ in range(8):
                    sleep(250)
                    if self.connected() != 1:
                        return
        except Exception:
            if self.cycle is not None:
                self.cycle.stop('worker error')
        finally:
            if self.cycle is not None and self.cycle.driver is not None:
                self.cycle.stop('worker stopped')
            self.done = True
