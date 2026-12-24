"""Manual ZX910 bench trial. Run with the tracker application stopped.

On the device with gnss.py and aid_trial.py in /usr:
    import aid_trial
    aid_trial.run(False)  # control
    aid_trial.run(True)   # UTC only
    aid_trial.run(True, (lat, lon))  # optional recent, known nearby location

Do not compare consecutive warm starts as if they were cold starts.
"""
import utime
import gnss


from gnss import _time, _position, _send


def run(assisted=False, nearby=None):
    position = _position(*nearby) if nearby is not None else None
    if assisted:
        import ntptime
        if ntptime.settime() not in (0, None) or utime.setTimeZone(0) not in (0, None):
            raise OSError('UTC sync failed, assistance skipped')
    elif position is not None:
        raise ValueError('Control trial does not accept a position')

    start = utime.ticks_ms()
    try:
        gnss.init()
        utime.sleep_ms(1500)
        if assisted:
            _send(gnss._uart, _time(utime.localtime()))
        utime.sleep_ms(100)
        if position is not None:
            _send(gnss._uart, position)
        fix = gnss.get_position(180000)
        print('[trial] assisted=%s position_hint=%s fix=%s elapsed_ms=%d sats=%d' % (
            assisted, position is not None, bool(fix),
            utime.ticks_diff(utime.ticks_ms(), start), fix['sats'] if fix else 0))
        return bool(fix)
    finally:
        gnss.power_off()
