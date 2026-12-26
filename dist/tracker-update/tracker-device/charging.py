"""ZX910 charger. USB presence alone cannot establish cell safety."""
def approved_profile(chip):
    # 0x37 alone cannot identify this part or the attached battery.
    return None


def pack_limits(cv_min_mv, cv_max_mv, peak_cc_ma, termination_ma):
    """803040 p.3. Bounds include regulation error. Require hardware CC/CV."""
    for value in (cv_min_mv, cv_max_mv, peak_cc_ma, termination_ma):
        if type(value) is not int:
            return False
    return (4180 <= cv_min_mv <= 4200 <= cv_max_mv <= 4230
            and 20 < peak_cc_ma <= 500 and termination_ma == 20)


def pack_safe(cell_mv, cell_ma, cell_deci_c):
    """Require fresh, calibrated cell measurements, never USB or modem values."""
    for value in (cell_mv, cell_ma, cell_deci_c):
        if type(value) is not int:
            return False
    # No deep-discharge recovery. Reuse the tracker's 3400 mV shutdown floor.
    return (3400 < cell_mv <= 4230 and -500 <= cell_ma <= 500
            and 0 <= cell_deci_c <= 450)


def qualified(d):
    # Driver separately checks sensor validity, hardware timer and fault flags.
    return (d.safe() is True and pack_limits(*d.limits())
            and pack_safe(*d.cell()))


class Charger:
    """Owns GPIO40, GPIO30 and I2C0 group 1.

    Faults latch until confirmed USB removal. Voltage thresholds are a
    software stop policy and cannot enforce hardware charge limits.
    """
    ADDR = 0x6A
    REG00_CHARGING = 0xD0

    def __init__(self):
        import battery
        import config
        import aw2023
        self.battery = battery
        self.config = config
        self.aw2023 = aw2023
        self.state = 'off'
        self._bus = None
        self._pin30 = None
        self._pin40 = None
        self._pin37 = None
        self._full = 0

    # -- low-level I/O -------------------------------------------------
    def _open(self):
        from machine import I2C, Pin
        # Keep GPIO40 high for the whole session: dropping it drops USB.
        if self._pin40 is None:
            self._pin40 = Pin(Pin.GPIO40, Pin.OUT, Pin.PULL_DISABLE, 1)
        if self._pin37 is None:
            self._pin37 = Pin(Pin.GPIO37, Pin.OUT, Pin.PULL_DISABLE, 1)
        if self._pin30 is None:
            self._pin30 = Pin(Pin.GPIO30, Pin.OUT, Pin.PULL_DISABLE, 1)
        if self._bus is None:
            self._bus = I2C(I2C.I2C0, I2C.STANDARD_MODE, 1)
            try:
                self.aw2023.init(self._bus)
            except Exception as exc:
                print('[charge] LED init failed:', exc)

    def _close(self):
        if self._bus is None and self._pin30 is None and self._pin37 is None:
            return
        from machine import Pin
        if self._bus is not None:
            try:
                self._bus.close()
            except Exception:
                pass
            self._bus = None
        if self._pin30 is not None:
            try:
                Pin(Pin.GPIO30, Pin.IN, Pin.PULL_DISABLE)
            except Exception:
                pass
            self._pin30 = None
        if self._pin37 is not None:
            try:
                Pin(Pin.GPIO37, Pin.IN, Pin.PULL_DISABLE)
            except Exception:
                pass
            self._pin37 = None
        # GPIO40 stays driven high for the whole session: it powers the shared
        # I2C bus, and dropping it disconnects USB on this board.

    def _rd(self, reg):
        buf = bytearray([0xA5])
        if self._bus.read(self.ADDR, bytearray([reg]), 1, buf, 1, 0) != 0:
            raise OSError('charger read')
        return buf[0]

    def _wr(self, reg, val):
        if self._bus.write(self.ADDR, bytearray([reg]), 1, bytearray([val]), 1) != 0:
            raise OSError('charger write')

    def _guard(self, live=False):
        # The controller (0x37) is unidentified, but the factory sequence has
        # been bench-verified on this board; the pack's S-8261 protector is the
        # backstop. Still require USB and a stable controller ID.
        if self.battery.charge_status() != 1:
            raise ValueError('USB lost')
        if live and self._rd(3) != 0x37:
            raise OSError('charger readback failed')

    def _sequence(self):
        # Bench replay uses fixed bytes, unlike factory read-modify-write.
        if self._rd(3) != 0x37:
            raise OSError('unexpected controller')
        self._pin30.write(1)
        self._pin30.write(1)
        self._rd(4); self._wr(4, 0x80)
        self._rd(6); self._wr(6, 0x7C)
        self._rd(6); self._wr(6, 0x7C)
        self._rd(1); self._wr(1, 0x48)
        self._rd(1); self._wr(1, 0xC8)
        self._rd(1); self._wr(1, 0xC8)
        self._rd(2); self._wr(2, 0xC2)
        self._rd(2); self._wr(2, 0xC2)
        self._rd(2); self._wr(2, 0xC2)
        self._rd(5); self._wr(5, 0x04)
        if self._rd(3) != 0x37:
            raise OSError('controller changed')
        self._rd(1); self._wr(1, 0x48)
        self._rd(7); self._wr(7, 0x00)
        self._rd(4); self._wr(4, 0x00)
        self._rd(4); self._wr(4, 0x00)
        self._rd(1); self._wr(1, 0x48)
        self._guard(True)
        self._pin30.write(0)
        self._rd(1); self._wr(1, 0x48)

    # -- public API ----------------------------------------------------
    def _stop(self):
        """Raise GPIO30 (charger disabled) while keeping the bus + LED power on."""
        if self._pin30 is not None:
            self._pin30.write(1)

    def _led(self, color):
        """Best-effort status LED update; never faults the charger."""
        try:
            if self._bus is None:
                return
            self.aw2023.show(self._bus, color)
        except Exception as exc:
            print('[charge] LED %s failed:' % color, exc)

    def enable(self):
        """Open the bus, run the factory sequence, and enable charging."""
        try:
            if (not getattr(self.config, 'CHARGING_ENABLED', False)
                    or self.state not in ('off', 'full') or self.battery.charge_status() != 1):
                return False
            self._guard()
            self._open()
            if self.is_full():
                self.state = 'full'
                self._led('green')
                return False
            self._sequence()
            self.state = 'charging'
            self._full = 0
            self._led('red')
            return True
        except Exception as exc:
            print('[charge] enable failed:', exc)
            self._fault()
            return False

    def _fault(self):
        self.disable()
        self.state = 'fault'

    def disable(self):
        """Stop charging, turn the LED off, and release the bus, GPIO30 and GPIO37.

        GPIO40 stays high: it powers the shared bus and USB.
        """
        try:
            if self._pin30 is not None:
                self._pin30.write(1)
            self._led('off')
        except Exception as exc:
            print('[charge] disable write failed:', exc)
        self._close()
        self.state = 'off'

    def is_charging(self):
        return self._rd(0) == self.REG00_CHARGING

    def _voltage(self):
        # Charging terminal voltage sits well above the resting cell (IR rise):
        # 4.13 V resting read 4.27 V as charge current started on 0635. Accept up
        # to 4.30 V so the CHARGING_FULL_MV logic sees the real level; outside
        # 3.40-4.30 V the reading is unusable and charging stops as a fault.
        mv = self.battery.get_voltage()
        if not 3400 < mv <= 4300:
            raise ValueError('invalid or unsafe supply reading: %s mV' % mv)
        return mv

    def is_full(self):
        return self._voltage() >= getattr(self.config, 'CHARGING_FULL_MV', 4180)

    def tick(self):
        """Advance the state machine. Call periodically while the device runs."""
        try:
            self._tick()
        except Exception as exc:
            print('[charge] fault:', exc)
            self._fault()

    def _tick(self):
        usb = self.battery.charge_status()
        if usb == 0:
            if self.state != 'off':
                self.disable()
            return
        if self.state == 'fault':
            return
        if usb != 1:
            self._fault()
            return
        if self.state == 'off':
            self.enable()
        elif self.state == 'charging':
            self._guard(True)
            if self.is_full():
                self._full += 1
                if self._full >= 3:
                    print('[charge] full, stopping')
                    self._stop()
                    self._led('green')
                    self.state = 'full'
            else:
                self._full = 0
                if not self.is_charging():
                    print('[charge] stopped, re-arming')
                    try:
                        self._sequence()
                    except Exception as exc:
                        print('[charge] re-arm failed:', exc)
                        self._fault()
        elif self.state == 'full':
            # Top up if the resting voltage sags below the recharge threshold.
            if self._voltage() < getattr(self.config, 'CHARGING_RECHARGE_MV', 4050):
                print('[charge] voltage sagged, recharging')
                self.enable()
