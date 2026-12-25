"""ZX910 GPS tracker - reads GNSS and reports position over HTTP.

Runs on QuecPython (Quectel EG800Z-EU). Depends on gnss.py and config.py.

GNSS wiring: enable = GPIO7 (HIGH), NMEA = UART2 @ 115200 baud.
"""

import utime
import ujson
import sim
import net
import dataCall
import modem
import request
import sys

# Ensure /usr is importable (where gnss.py and config.py are stored).
if '/usr' not in sys.path:
    sys.path.append('/usr')

import gnss
import config
import battery
import seq
import store
import led
import sms
import pm
import math
from misc import Power

APP_VERSION = "1.1.0"   # software version; bump this on each code change

_time_ready = False
_time_base_epoch = None   # Unix epoch at _time_base_ticks (NITZ fallback)
_time_base_ticks = None
_last_network_attempt = None
_upload_errors = 0
_last_led_status = None
_sleep_on_battery = None   # cached autosleep state (True = on battery)
_wdt = None
_pulse_until = None
PULSE_MS = 300   # one-shot "alive" LED pulse duration (ms)
_home_mcc = ''   # cached home PLMN (from IMSI)
_home_mnc = ''
_home_read = False
_last_fix = None   # (lat, lon, acquisition ticks), replaced atomically


def leds_visible():
    """Return True when the full status display should be lit.

    With LEDS_CHARGING_ONLY, the LEDs stay dark while on battery (saving power)
    and light up while charging, which is when the driver is looking at the
    device. The low-battery warning is handled separately in update_leds and is
    shown even when this returns False.
    """
    if not config.LEDS_ENABLED:
        return False
    if config.LEDS_CHARGING_ONLY:
        return battery.charge_status() == 1
    return True


def _apply_sleep_policy():
    """Stay awake while charging; auto-sleep on battery to save power."""
    global _sleep_on_battery
    on_battery = battery.charge_status() != 1
    if on_battery == _sleep_on_battery:
        return
    _sleep_on_battery = on_battery
    try:
        pm.autosleep(1 if on_battery else 0)
    except Exception as exc:
        print('[pm] autosleep failed:', exc)


def update_leds(force=False):
    """Advance blinks and periodically refresh network and power indications."""
    global _last_led_status, _pulse_until
    if not config.LEDS_ENABLED:
        return
    now = utime.ticks_ms()
    led.update()
    # End a one-shot "alive" pulse once it has been on for PULSE_MS.
    if _pulse_until is not None and utime.ticks_diff(now, _pulse_until) >= 0:
        led.set('yellow', led.OFF)
        _pulse_until = None
    if (not force and _last_led_status is not None and
            utime.ticks_diff(now, _last_led_status) < 10000):
        return
    _last_led_status = now

    usb = battery.charge_status()
    level = battery.get_level()
    charging = usb == 1
    low = level <= config.LOW_BATTERY_PERCENT
    visible = (not config.LEDS_CHARGING_ONLY) or charging

    # Red = low-battery warning only. Charge state is shown on the big RGB LED
    # (driven by charging.py: red while charging, green when full).
    if low:
        led.set('red', led.FAST)    # low-battery warning
    else:
        led.set('red', led.OFF)

    # Yellow = network, blue = GPS. Only shown while the display is visible.
    if visible:
        try:
            state = net.getState()[1][0]
        except Exception:
            state = None
        led.set('yellow', led.SLOW if state in (1, 5) else
                led.FAST if state == 2 else led.ON)
    else:
        led.set('yellow', led.OFF)
        led.set('blue', led.OFF)


def pulse_alive():
    """Emit a one-shot "alive" pulse while LEDs are dark on battery.

    Called once at the start of each tracking cycle; update_leds() turns the
    pulse back off after PULSE_MS. Gives a driver a visible sign that the device
    is running without continuously draining the battery.
    """
    global _pulse_until
    if not config.LEDS_ENABLED or leds_visible():
        return
    now = utime.ticks_ms()
    led.set('yellow', led.ON)
    _pulse_until = utime.ticks_add(now, PULSE_MS)


def sleep_with_leds(milliseconds):
    if not leds_visible():
        utime.sleep_ms(milliseconds)
        _feed_wdt()
        return
    while milliseconds > 0:
        update_leds()
        _feed_wdt()
        step = min(100, milliseconds)
        utime.sleep_ms(step)
        milliseconds -= step


def sleep_between_cycles(milliseconds):
    """Turn indicators off while waiting for the next tracking cycle."""
    if config.LEDS_ENABLED:
        for color in ('red', 'yellow', 'blue'):
            led.set(color, led.OFF)
    # A slow upload may already have used part of the watchdog period.
    _feed_wdt()
    while milliseconds > 0:
        step = min(60000, milliseconds)
        utime.sleep_ms(step)
        _feed_wdt()
        milliseconds -= step
        # A USB plug-in wakes the module from light sleep; end the nap so
        # charging (and the red LED) start immediately instead of next cycle.
        if _sleep_on_battery and battery.charge_status() == 1:
            break
        # Wake promptly when the accelerometer notices movement (on battery).
        if _sleep_on_battery and _stationary and _motion is not None and _motion_moving():
            break


def get_device_id():
    if config.DEVICE_ID:
        return config.DEVICE_ID
    try:
        return modem.getDevImei()
    except Exception:
        return "zx910-unknown"


def get_imei():
    try:
        return modem.getDevImei()
    except Exception:
        return ""


def _epoch_to_utc(epoch):
    """Convert Unix epoch seconds to (year, month, day, hour, minute, second) UTC.

    Pure function (Howard Hinnant's civil_from_days), so it also runs on the
    host for tests. Only valid for non-negative epochs (i.e. after 1970).
    """
    days = epoch // 86400
    secs = epoch % 86400
    z = days + 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    y += 1 if m <= 2 else 0
    return (y, m, d, secs // 3600, (secs % 3600) // 60, secs % 60)


def sync_time():
    global _time_ready, _time_base_epoch, _time_base_ticks
    _feed_wdt()
    # 1) NTP (primary): sets the RTC, after which utime.localtime() returns UTC.
    try:
        import ntptime
        result = ntptime.settime()
        if result not in (None, 0):
            raise ValueError('NTP synchronization failed: %s' % result)
        result = utime.setTimeZone(0)
        if result not in (None, 0):
            raise ValueError('UTC timezone setting failed: %s' % result)
        _time_base_epoch = None
        _time_ready = True
        return True
    except Exception as e:
        print("[time] ntp sync failed:", e)
    # 2) NITZ fallback: derive UTC from the network-provided absolute epoch.
    try:
        nitz = net.nitzTime()
        if nitz and len(nitz) >= 2 and isinstance(nitz[1], int) and nitz[1] > 1000000000:
            _time_base_epoch = nitz[1]
            _time_base_ticks = utime.ticks_ms()
            _time_ready = True
            print("[time] using NITZ time fallback")
            return True
    except Exception as e:
        print("[time] nitz fallback failed:", e)
    return False


def _utc():
    if not _time_ready:
        return None
    if _time_base_epoch is not None:
        # NITZ fallback: absolute epoch plus elapsed ticks.
        epoch = _time_base_epoch + utime.ticks_diff(utime.ticks_ms(), _time_base_ticks) // 1000
        t = _epoch_to_utc(epoch)
    else:
        t = utime.localtime()  # UTC (timezone 0 after NTP)
    return t


def now_ts():
    """Return compact UTC timestamp YYYYMMDDHHMMSS."""
    t = _utc()
    if t is None:
        return None
    return "%04d%02d%02d%02d%02d%02d" % (t[0], t[1], t[2], t[3], t[4], t[5])


_HINT_FILE = '/usr/gnss-hint.json'
_hint_saved = None


def _hint_seconds(t):
    # Only differences matter. Use the same clock for RTC and NITZ.
    return utime.mktime(tuple(t[:6]) + (0, 0))


def _save_hint(pos):
    global _hint_saved
    if not _time_ready or not getattr(config, 'GNSS_AID_ENABLED', True):
        return
    try:
        now = _hint_seconds(_utc())
        if _hint_saved is not None and 0 <= now - _hint_saved < 600:
            return
        # A torn write simply invalidates the optional hint at next boot.
        with open(_HINT_FILE, 'w') as f:
            f.write(ujson.dumps([now, pos['lat'], pos['lon']]))
        _hint_saved = now
    except Exception as exc:
        print('[aid] cache unavailable:', exc)


def _assist(uart):
    t = _utc()
    if t is None:
        return
    gnss._send(uart, gnss._time(t))
    print('[aid] UTC sent')
    _position_hint(uart, t)
    if getattr(config, 'GPS_ORBITS_ENABLED', True):
        try:
            import orbits
            orbits.inject(uart, t)
        except (ImportError, OSError) as exc:
            print('[aid] GPS orbits unavailable:', exc)


def _position_hint(uart, t):
    if _last_fix is not None:
        lat, lon, when = _last_fix
        age = utime.ticks_diff(utime.ticks_ms(), when) / 1000
    else:
        try:
            with open(_HINT_FILE, 'r') as f:
                saved, lat, lon = ujson.loads(f.read())
        except (OSError, ValueError, TypeError):
            return
        age = _hint_seconds(t) - saved
    # Drivers can move far between shifts. Never use a stale or future fix.
    if 0 <= age <= 1800:
        utime.sleep_ms(100)
        gnss._send(uart, gnss._position(lat, lon))
        print('[aid] position sent age_s=%d' % int(age))


def wait_network(timeout_s=60):
    """Wait for SIM ready, network registration, and an active data call."""
    print("[net] waiting for network...")
    deadline = utime.ticks_add(utime.ticks_ms(), timeout_s * 1000)

    # 1) SIM ready
    while utime.ticks_diff(deadline, utime.ticks_ms()) > 0:
        try:
            if sim.getStatus() == 1:
                break
        except Exception:
            pass
        sleep_with_leds(1000)

    # 2) registered on the network
    while utime.ticks_diff(deadline, utime.ticks_ms()) > 0:
        try:
            if net.getState()[1][0] in (1, 5):
                break
        except Exception:
            pass
        sleep_with_leds(1000)

    # 3) data call up
    try:
        info = dataCall.getInfo(config.PDP_PROFILE, config.PDP_CID)
        if info[2][0] != 1:
            dataCall.activate(config.PDP_PROFILE)
            sleep_with_leds(3000)
    except Exception as e:
        print("[net] data call error:", e)

    ready = network_ok()
    print("[net] ready=%s" % ready)
    if ready:
        sync_time()
    return ready


def _home_plmn():
    """Return the cached home MCC/MNC from the IMSI ('' when unknown).

    The IMSI (and therefore the home PLMN) never changes during a boot, so it is
    read once and cached instead of issuing a modem query on every report.
    """
    global _home_mcc, _home_mnc, _home_read
    if not _home_read:
        try:
            imsi = sim.getImsi()
            if isinstance(imsi, str) and len(imsi) >= 5 and imsi[:5].isdigit():
                _home_mcc = imsi[0:3]
                # The IMSI does not record whether the MNC is 2 or 3 digits;
                # assume 2 (the common case). Registration state is the
                # authoritative roaming signal, so a wrong MNC length only
                # affects the cross-check.
                _home_mnc = imsi[3:5]
                _home_read = True
        except Exception:
            pass
    return _home_mcc, _home_mnc


def get_network_info():
    # Registration state 1 (home) or 5 (roaming) overrides PLMN inference.
    # Use string MCC/MNC to preserve leading zeros. Integer APIs return BCD.
    home_mcc, home_mnc = _home_plmn()

    cur_mcc = cur_mnc = ''
    try:
        mode = net.getNetMode()
        if isinstance(mode, (tuple, list)) and len(mode) >= 3 and \
                isinstance(mode[1], str) and isinstance(mode[2], str):
            cur_mcc, cur_mnc = mode[1], mode[2]
    except Exception:
        pass
    if not cur_mcc or not cur_mnc:
        try:
            op = net.operatorName()
            if isinstance(op, (tuple, list)) and len(op) >= 4 and \
                    isinstance(op[2], str) and isinstance(op[3], str):
                cur_mcc, cur_mnc = op[2], op[3]
        except Exception:
            pass

    try:
        state = net.getState()[1][0]
    except Exception:
        state = None
    roaming = state == 5
    if state not in (1, 5) and home_mcc and cur_mcc:
        roaming = home_mcc != cur_mcc or (len(cur_mnc) == 2 and home_mnc != cur_mnc)

    return {
        'roaming': roaming,
        'home_mcc': home_mcc,
        'home_mnc': home_mnc,
        'mcc': cur_mcc,
        'mnc': cur_mnc,
    }


def build_payload(dev_id, pos):
    # format lat/lon as fixed-precision strings to avoid float artifacts like 0.9709999999
    lat = pos.get("lat")
    lon = pos.get("lon")
    alt = pos.get("alt")
    spd = pos.get("speed")
    lat = "%.6f" % lat if lat is not None else None
    lon = "%.6f" % lon if lon is not None else None
    alt = "%.1f" % alt if alt is not None else None
    spd = int(round(spd)) if spd is not None else 0
    ni = get_network_info()
    try:
        csq = net.csqQueryPoll()   # cellular signal 0-31
    except Exception:
        csq = None
    mv = battery.get_voltage()
    return {
        "id": dev_id,
        "sq": seq.next_seq(),      # sequence number 1-9999, wraps to 1
        "ts": now_ts(),
        "la": lat,
        "lo": lon,
        "fx": pos.get("fix"),
        "sa": pos.get("sats"),
        "al": alt,
        "sp": spd,                 # integer (knots -> rounded)
        "cs": csq,                 # cellular signal 0-31 (None if unavailable)
        "ro": 1 if ni["roaming"] else 0,   # 1 = roaming (non-home network)
        "mc": ni["mcc"],           # current MCC (e.g. "428")
        "mn": ni["mnc"],           # current MNC (e.g. "88")
        "bv": "%.2f" % (mv / 1000.0),  # battery voltage (V)
        "bt": battery.get_level(mv),    # battery level (0-100 %)
    }


def build_restart_payload(dev_id):
    imsi = ""
    iccid = ""
    try:
        imsi = sim.getImsi()
    except Exception:
        pass
    try:
        iccid = sim.getIccid()
    except Exception:
        pass
    ni = get_network_info()
    return {
        "id": dev_id,
        "rs": seq.next_boot(),       # restart count 1-9999, wraps
        "ts": now_ts(),
        "bt": battery.get_level(),   # battery level %
        "im": imsi,                  # SIM IMSI
        "ic": iccid,                 # SIM ICCID
        "ro": 1 if ni["roaming"] else 0,   # 1 = roaming (non-home network)
        "mc": ni["mcc"],             # current MCC (e.g. "428")
        "mn": ni["mnc"],             # current MNC (e.g. "88")
        "sv": APP_VERSION,           # software version
    }


def build_status_reply():
    mv = battery.get_voltage()
    bat = battery.get_level(mv)
    bv = "%.2f" % (mv / 1000.0)
    # Use the cached fix instead of re-acquiring GNSS: the receiver is often
    # powered off between cycles, and reading the UART here would block the SMS
    # callback and race the main loop.
    fix = _last_fix
    if fix is not None:
        age = utime.ticks_diff(utime.ticks_ms(), fix[2]) // 1000
        elapsed = "age unknown" if age < 0 else (
            "%ds ago" % age if age < 60 else "%dm ago" % (age // 60))
        loc = "%.6f,%.6f\nLast fix: %s" % (fix[0], fix[1], elapsed)
    else:
        loc = "searching"
    rst = seq.current_boot()
    return "Bat:%d%% %sV\nLoc:%s\nRst:%d\nIMEI:%s\nVer:%s" % (bat, bv, loc, rst, get_imei(), APP_VERSION)


def build_sms_payload(phone, text):
    return {
        "id": get_device_id(),
        "ph": phone,
        "tx": text,
        "ts": now_ts(),
    }


def normalize_sms_number(number):
    """Normalize Mongolian 8-digit numbers and their +976/00976 forms."""
    if not isinstance(number, str):
        return None
    number = number.strip()
    for char in (' ', '-', '(', ')'):
        number = number.replace(char, '')
    if number.startswith('+'):
        number = number[1:]
    elif number.startswith('00'):
        number = number[2:]
    if not number or not all('0' <= ch <= '9' for ch in number):
        return None
    if len(number) == 11 and number.startswith('976'):
        return number[3:]
    return number


def sms_sender_allowed(phone):
    normalized = normalize_sms_number(phone)
    return (normalized is not None and
            any(normalized == normalize_sms_number(allowed)
                for allowed in config.SMS_ALLOWED_SENDERS))


def sms_callback(args):
    try:
        index = args[1]
        result = sms.searchTextMsg(index)
        if result == -1:
            return
        phone, msg, msgLen = result

        if (not config.SMS_COMMANDS_ENABLED or not config.SMS_ALLOWED_SENDERS
                or not sms_sender_allowed(phone)):
            print("[sms] ignored untrusted sender")
            sms.deleteMsg(index)
            return

        # Do not block local control on an HTTP request or a full queue.
        text = msg.strip()
        parts = text.split()
        cmd = parts[0].upper() if parts else ''
        # Never forward or log a reboot password.
        restart = False
        if parts:
            if cmd == "STATUS":
                reply = build_status_reply()
                sms.sendTextMsg(phone, reply, 'GSM')
                print("[sms] replied STATUS to", phone)
            elif cmd == "REBOOT":
                pwd = parts[1] if len(parts) > 1 else ""
                if config.ADMIN_PASSWORD and pwd == config.ADMIN_PASSWORD:
                    sms.sendTextMsg(phone, "Rebooting...", 'GSM')
                    print("[sms] reboot command from", phone)
                    restart = True
                else:
                    sms.sendTextMsg(phone, "Wrong password", 'GSM')
                    print("[sms] reboot wrong password from", phone)

        if cmd in ('STATUS', 'REBOOT'):
            buffer_report(build_sms_payload(phone, cmd))
        elif not buffer_report(build_sms_payload(phone, msg)):
            return
        deleted = sms.deleteMsg(index)
        if restart and deleted != -1:
            Power.powerRestart()
    except Exception as e:
        print("[sms] error:", e)


def init_sms():
    if not config.SMS_COMMANDS_ENABLED:
        print("[sms] disabled")
        return
    try:
        sms.setCallback(sms_callback)
        print("[sms] handler registered")
    except Exception as e:
        print("[sms] init failed:", e)


def report(payload, url=None):
    global _upload_errors
    _feed_wdt()
    resp = None
    try:
        data = ujson.dumps(payload)
        headers = {"Content-Type": "application/json"}
        try:
            resp = request.post(url or config.SERVER_URL, data=data, headers=headers,
                                timeout=8 if url else config.HTTP_TIMEOUT_S)
        except TypeError as exc:
            # Never replay a POST on an internal TypeError.
            if 'unexpected keyword' not in str(exc) or 'timeout' not in str(exc):
                raise
            if url:
                return False
            resp = request.post(config.SERVER_URL, data=data, headers=headers)
        if not url:
            _upload_errors = 0
        print("[http] status=%s" % resp.status_code)
        return resp.status_code in (200, 201)
    except Exception as e:
        if not url and isinstance(e, OSError) and _upload_errors < 3:
            _upload_errors += 1
        print("[http] upload failed:", e)
        return False
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception as e:
                print("[http] close failed:", e)


def report_live(payload, url=None):
    """Send a live report, piggybacking queued records in the same POST.

    When the report targets the shared endpoint and records are queued, the
    report and the backlog go out as one JSON array (one TLS handshake); on
    success the backlog is removed. A separate endpoint (a distinct heartbeat
    URL) is sent alone.
    """
    if url is not None:
        return report(payload, url)
    try:
        backlog = store.read_bulk(config.BULK_SIZE)
    except Exception as exc:
        print("[store] queue read failed:", exc)
        backlog = []
    if not backlog:
        return report(payload, url)
    if report([payload] + backlog, url):
        try:
            store.remove(len(backlog))
        except Exception as exc:
            print("[store] queue update failed:", exc)
        print("[main] sent report + %d queued" % len(backlog))
        return True
    return False


def buffer_report(payload):
    try:
        store.append(payload)
        return True
    except Exception as e:
        print("[store] FAILED to buffer report:", e)
        return False


def network_ok():
    """Return True if registered and the data call is up."""
    try:
        if net.getState()[1][0] not in (1, 5):
            return False
        info = dataCall.getInfo(config.PDP_PROFILE, config.PDP_CID)
        return info[2][0] == 1
    except Exception:
        return False


def maintain_network():
    # One reconnect per outage. Only an HTTP response re-arms it.
    global _last_network_attempt, _upload_errors
    online = network_ok()
    if online and _upload_errors != 3:
        return True
    now = utime.ticks_ms()
    if (_last_network_attempt is not None and
            utime.ticks_diff(now, _last_network_attempt) < 60000):
        return online
    try:
        if net.getState()[1][0] in (1, 5):
            _last_network_attempt = now
            if _upload_errors == 3:
                _upload_errors = 4
            if online:
                if not hasattr(dataCall, 'deactivate') or not hasattr(dataCall, 'activate'):
                    return True
                if dataCall.deactivate(config.PDP_PROFILE) != 0:
                    return network_ok()
            result = dataCall.activate(config.PDP_PROFILE)
            print("[net] activation result:", result)
    except Exception as e:
        print("[net] activation failed:", e)
    return network_ok()


def flush_buffer():
    """Send the queued backlog as a single batched POST (a JSON array).

    The batch is atomic: the server must accept every record and return 200/201
    only when none failed, so the device removes the whole prefix on success and
    retries the whole batch on any error.
    """
    try:
        batch = store.read_bulk(config.BULK_SIZE)
    except Exception as e:
        print("[flush] queue read failed:", e)
        return
    if not batch:
        return
    _feed_wdt()
    if not network_ok():
        return
    try:
        if report(batch):
            try:
                store.remove(len(batch))
            except Exception as e:
                print("[flush] queue update failed:", e)
            else:
                print("[flush] sent %d, remaining %d" % (len(batch), store.count()))
        else:
            print("[flush] server error, stop")
    except Exception as e:
        print("[flush] send failed:", e)


def distance_m(lat1, lon1, lat2, lon2):
    """Approximate distance between two points in meters (equirectangular)."""
    R = 6371000.0
    lat_mid = (lat1 + lat2) / 2.0 * 0.017453292519943295
    dx = (lon2 - lon1) * 0.017453292519943295 * math.cos(lat_mid)
    dy = (lat2 - lat1) * 0.017453292519943295
    return R * math.sqrt(dx * dx + dy * dy)


class MotionFilter:
    """Keep a fixed reference through drift and signal loss. Times are ticks_ms."""
    def __init__(self):
        self.anchor = None
        self.pending = None
        self.quiet = 0
        self.moving = False
        self.lost = False

    def accept(self, point, now, moving):
        self.anchor = point
        self.observed_at = self.sent_at = now
        self.pending = None
        self.quiet = 0
        self.moving = moving
        return True

    def observe(self, pos, now):
        if not pos:
            self.lost = True
            self.pending = None
            self.moving = False
            self.quiet = 0
            return False
        point = (pos['lat'], pos['lon'])
        reacquired = self.lost
        self.lost = False
        if self.anchor is None:
            return self.accept(point, now, False)

        speed = pos.get('speed') or 0
        radius = getattr(config, 'HANDHELD_THRESHOLD_M', min(30, config.MOVE_THRESHOLD_M))
        distance = distance_m(self.anchor[0], self.anchor[1], point[0], point[1])
        elapsed = utime.ticks_diff(now, self.observed_at) / 1000
        # Speed alone is unreliable near windows. Allow shorter steps with
        # corroborating speed, particularly on an established walking trip.
        threshold = min(radius, 12 if self.moving else 20) if speed >= 1 else radius
        if distance < threshold:
            self.pending = None
            self.observed_at = now
            self.quiet = 0 if reacquired else min(6, self.quiet + 1)
            if self.quiet >= 3:
                self.moving = False
            # Only report a fresh nearby fix, never replay the anchor.
            if (self.quiet >= 3 and distance <= 10 and speed < 1 and
                    utime.ticks_diff(now, self.sent_at) >= config.STATIONARY_INTERVAL_S * 1000):
                self.sent_at = now
                return True
            return False

        # Already moving: hold implausible jumps for another measurement.
        # Allow braking, GPS noise and a missed speed sentence.
        if (self.moving and self.quiet == 0 and 0 < elapsed <= 90 and
                distance <= 30 + elapsed * min(65, max(4, speed * 1.2))):
            return self.accept(point, now, True)

        if self.pending:
            previous, before, previous_distance, prior_speed, attempts = self.pending
            gap = utime.ticks_diff(now, before) / 1000
            step = distance_m(previous[0], previous[1], point[0], point[1])
            # Confirm outward progress or a stable relocation after a gap.
            consistent = (0 < gap <= 120 and
                          step <= 20 + gap * min(65, max(3, max(speed, prior_speed) * 1.2)))
            progress = max(6, gap * 0.5)
            # RMC speed can be missing. Two long, aligned legs can still
            # establish a drive. Reject a jump followed by a return.
            if (0 < gap <= 120 and previous_distance >= 60
                    and 60 <= step <= 20 + 65 * gap
                    and distance >= previous_distance + 0.8 * step):
                return self.accept(point, now, True)
            if (consistent and min(distance, previous_distance) >= 2 * radius
                    and step <= 20 and speed < 1):
                # A new stop can be real even if we missed the entire trip.
                return self.accept(point, now, False)
            if consistent and (
                    (distance >= previous_distance + progress and
                     step <= 2 * (distance - previous_distance) + 5) or
                    (speed >= 1 and prior_speed >= 1 and step >= progress and
                     distance >= previous_distance - 5 and step <= distance)):
                return self.accept(point, now, True)
            if attempts >= 2:
                # Repeated inconclusive jumps must not force continuous GPS.
                self.pending = None
                self.quiet = min(6, self.quiet + 1)
                return False
        else:
            attempts = 0
        self.pending = (point, now, distance, speed, attempts + 1)
        self.moving = False
        return False


def report_interval(pos, quiet):
    if quiet >= 3:
        return min(config.STATIONARY_INTERVAL_S, getattr(config, 'HANDHELD_IDLE_CAP_S', 120),
                   60 if quiet < 5 else 120)
    # RMC speed is in knots. Start driving mode at about 15 km/h.
    if (pos.get('speed') or 0) >= getattr(config, 'DRIVING_KNOTS', 8):
        return getattr(config, 'DRIVING_INTERVAL_S', 15)
    return getattr(config, 'WALKING_INTERVAL_S', 30)


def _init_watchdog():
    # QuecPython software watchdog. Only the tracking thread feeds it.
    global _wdt
    _wdt = None
    seconds = getattr(config, 'WATCHDOG_TIMEOUT_S', 120)
    if not seconds:
        print("[wdt] disabled")
        return
    try:
        from machine import WDT
        _wdt = WDT(max(120, seconds))
        _feed_wdt()
        print("[wdt] enabled", max(120, seconds))
    except Exception as e:
        _stop_watchdog()
        print("[wdt] unavailable:", e)


def _stop_watchdog():
    global _wdt
    if _wdt is not None:
        try:
            if _wdt.stop() not in (0, None):
                raise RuntimeError('stop rejected')
        except Exception as exc:
            print('[wdt] stop failed:', exc)
        else:
            _wdt = None


def _shutdown():
    print('[battery] critical mV', battery.millivolts)
    _stop_watchdog()
    try:
        gnss.power_off()
        for color in ('red', 'yellow', 'blue'):
            led.set(color, led.OFF)
    except Exception:
        pass
    # Never resume tracking or enter the normal error/restart path.
    while True:
        try:
            Power.powerDown()
        except Exception as exc:
            print('[battery] power down failed', exc)
        utime.sleep_ms(10000)


def _feed_wdt():
    battery.check(_shutdown)
    if _wdt is not None and _wdt.feed() not in (0, None):
        raise RuntimeError('watchdog feed rejected')


_heartbeat_at = None
_stationary = False
_motion = None   # DA215S accelerometer (created at boot when MOTION_ENABLED)


def _arm_heartbeat(now):
    global _heartbeat_at
    seconds = (getattr(config, 'HEARTBEAT_PARKED_INTERVAL_S', 900) if _stationary
               else getattr(config, 'HEARTBEAT_INTERVAL_S', 300))
    _heartbeat_at = utime.ticks_add(now, seconds * 1000)


def _motion_moving():
    """Poll the accelerometer once; return True if it detected movement."""
    global _motion
    if _motion is None:
        return False
    try:
        return _motion.moving()
    except Exception:
        return False


def _strongest_wifi(rows):
    best = {}
    for addr, signal in rows:
        addr = addr.upper().replace('-', ':')
        parts = addr.split(':')
        if (len(parts) != 6 or any(len(p) != 2 for p in parts)
                or any(c not in '0123456789ABCDEF' for c in ''.join(parts))
                or addr == '00:00:00:00:00:00' or int(parts[0], 16) & 1
                or not -127 <= signal < 0):
            continue
        best[addr] = max(signal, best.get(addr, -128))
    ranked = sorted([(rssi, addr) for addr, rssi in best.items()])
    return ['%s;%d' % (addr, rssi) for rssi, addr in ranked[-5:][::-1]]


def _scan_wifi():
    _feed_wdt()
    import wifiScan
    if hasattr(wifiScan, 'support') and not wifiScan.support():
        return None
    previous = wifiScan.getCfgParam()
    if not isinstance(previous, tuple):
        return None
    enabled = wifiScan.getState()
    if not enabled and wifiScan.control(1) != 0:
        return None
    try:
        # This EU module returned empty scans with cellular priority.
        if wifiScan.setCfgParam(12, 3, 30, 1) != 0:
            return None
        result = wifiScan.start()
        if isinstance(result, tuple):
            return _strongest_wifi(result[1])
    finally:
        try:
            wifiScan.setCfgParam(*previous)
        finally:
            if not enabled:
                wifiScan.control(0)


def _heartbeat():
    global _heartbeat_at
    url = getattr(config, 'HEARTBEAT_URL', '')
    if not url or _heartbeat_at is None:
        return
    now = utime.ticks_ms()
    if utime.ticks_diff(now, _heartbeat_at) < 0:
        return
    _arm_heartbeat(now)
    if not network_ok():
        return
    try:
        wifi = None
        enabled = getattr(config, 'HEARTBEAT_WIFI_ENABLED',
                          getattr(config, 'STATIONARY_WIFI_ENABLED', True))
        if enabled and not (0 < battery.millivolts < 3650) and url.startswith('https://'):
            try:
                wifi = _scan_wifi()
            except Exception as exc:
                print('[heartbeat] Wi-Fi unavailable:', exc)
        now = utime.ticks_ms()
        fix = _last_fix
        age = utime.ticks_diff(now, fix[2]) // 1000 if fix else -1
        last = None
        if age >= 0:
            last = {'la': fix[0], 'lo': fix[1], 'ag': age}
        ni = get_network_info()
        event = {'id': get_device_id(), 'ts': now_ts(), 'fx': 0,
                 'ro': int(ni['roaming']), 'mc': ni['mcc'], 'mn': ni['mnc'],
                 'ch': battery.charge_status(),  # USB presence, not charge current
                 'bt': battery.get_level(), 'cs': net.csqQueryPoll(),
                 'lf': last, 'hb': 1, 'st': _stationary}
        if wifi is not None:
            event['wf'] = wifi
        # The shared endpoint recognizes status by the existing boot count.
        shared = url == config.SERVER_URL
        if shared:
            event['rs'] = seq.current_boot()
        sent = report_live(event, None if shared else url)
        print('[heartbeat] sent=%s wifi_count=%s' % (sent, len(wifi) if wifi is not None else 'skipped'))
        return sent
    except Exception as exc:
        print('[heartbeat] skipped:', exc)


def _gnss_tick():
    # Keep the UART reader responsive. A due heartbeat stays due until
    # get_position returns, even if the search runs to its timeout.
    if config.LEDS_ENABLED:
        update_leds()
    _feed_wdt()


def main():
    global _last_fix, _heartbeat_at, _stationary, _motion
    print("=== ZX910 tracker starting ===")
    battery.check(_shutdown, True)
    _init_watchdog()
    if config.LEDS_ENABLED:
        led.init()
        for color in ('red', 'yellow', 'blue'):
            led.set(color, led.ON)
        utime.sleep_ms(1000)
        for color in ('red', 'yellow', 'blue'):
            led.set(color, led.OFF)
        led.set('blue', led.FAST)
        update_leds(True)
    # Let the receiver acquire satellites during cellular registration.
    gnss.init()
    receiver_on = True
    powered_at = utime.ticks_ms()
    wait_network()

    ni = get_network_info()
    print("[net] roaming=%s home=%s/%s serving=%s/%s" % (
        ni["roaming"], ni["home_mcc"], ni["home_mnc"], ni["mcc"], ni["mnc"]))

    dev_id = get_device_id()
    print("[main] device_id=%s version=%s" % (dev_id, APP_VERSION))

    init_sms()
    _apply_sleep_policy()   # auto-sleep only on battery; stay awake while charging

    charger = None
    if getattr(config, 'CHARGING_ENABLED', False):
        import charging
        charger = charging.Charger()
        charger.tick()   # enable charging at boot if USB is present

    motion = MotionFilter()
    first_ms = getattr(config, 'GNSS_FIRST_FIX_MS', 180000)
    reacquire_ms = getattr(config, 'GNSS_REACQUIRE_MS', 120000)
    retry_s = getattr(config, 'GNSS_SEARCH_PAUSE_S', 30)
    max_pause_s = getattr(config, 'GNSS_MAX_PAUSE_S', 60)
    gnss_failures = 0
    _heartbeat_at = None
    _stationary = False
    if getattr(config, 'HEARTBEAT_URL', ''):
        _arm_heartbeat(utime.ticks_ms())
    _motion = None
    if getattr(config, 'MOTION_ENABLED', True):
        try:
            import motion as motion_module
            _motion = motion_module.Motion(getattr(config, 'MOTION_THRESHOLD', 2000))
        except Exception as exc:
            print('[motion] unavailable:', exc)

    # --- send restart event once per boot (or buffer if offline) ---
    rp = build_restart_payload(dev_id)
    if network_ok() and report_live(rp):
        print("[main] restart event sent (rs=%s)" % rp["rs"])
    else:
        if buffer_report(rp):
            print("[main] restart event buffered (rs=%s)" % rp["rs"])

    while True:
        try:
            _feed_wdt()
            _apply_sleep_policy()
            if charger is not None:
                charger.tick()
            cycle_start = utime.ticks_ms()
            # --- status LEDs (only if enabled) ---
            update_leds(True)
            pulse_alive()

            if not receiver_on:
                gnss.power_on()
                receiver_on = True
                powered_at = utime.ticks_ms()
            assist = None
            if powered_at is not None and _time_ready and getattr(config, 'GNSS_AID_ENABLED', True):
                delay = 1500 - utime.ticks_diff(utime.ticks_ms(), powered_at)
                if delay > 0:
                    sleep_with_leds(delay)
                assist = _assist
                powered_at = None
            if leds_visible():
                led.set('blue', led.FAST)
            try:
                timeout = first_ms if _last_fix is None else reacquire_ms
                pos = gnss.get_position(timeout, tick=_gnss_tick, assist=assist)
            except Exception:
                if config.GNSS_POWER_CYCLE:
                    gnss.power_off()
                    receiver_on = False
                raise
            publish = motion.observe(pos, utime.ticks_ms())
            idle = motion.quiet >= 3 and not motion.pending
            _stationary = idle
            if publish:
                _last_fix = (pos["lat"], pos["lon"], utime.ticks_ms())
                _save_hint(pos)
            if pos:
                gnss_failures = 0
            else:
                gnss_failures += 1
            # Preserve lock across walking, driving and brief traffic stops.
            if config.GNSS_POWER_CYCLE and (not pos or idle):
                gnss.power_off()
                receiver_on = False
            if leds_visible() and pos:
                led.set('blue', led.SLOW)

            # Network work counts toward the pause, including on a failed fix.
            pause_start = utime.ticks_ms()
            # Timestamp before backfill.
            online = maintain_network()
            if not _time_ready and online:
                sync_time()
            payload = build_payload(dev_id, pos) if publish else None
            if online and not publish:
                flush_buffer()

            # --- report or buffer ---
            if publish:
                if online:
                    if report_live(payload):
                        print("[main] reported lat=%.6f lon=%.6f sats=%s" % (
                            pos["lat"], pos["lon"], pos["sats"]))
                    else:
                        if buffer_report(payload):
                            print("[main] send failed, buffered (total=%d)" % store.count())
                else:
                    if buffer_report(payload):
                        print("[main] offline, buffered (total=%d)" % store.count())
            elif pos:
                print('[motion] confirming' if motion.pending else '[motion] stationary')
            else:
                print("[main] searching for satellites...")

            # Service any overdue heartbeat before optional orbit downloads.
            _heartbeat()
            url = getattr(config, 'GPS_ORBITS_URL', 'NOAA')
            # Avoid slow downloads while driving. A moving receiver stays on.
            if (online and url and not (0 < battery.millivolts < 3500)
                    and getattr(config, 'GPS_ORBITS_ENABLED', True)
                    and (not pos or idle)):
                try:
                    _feed_wdt()
                    import orbits
                    orbits.refresh(url, _utc())
                except Exception as exc:
                    print('[aid] refresh skipped:', exc)
            # --- sleep (adaptive: short when moving, long when stationary) ---
            if not pos:
                interval = min(retry_s * gnss_failures, max_pause_s)
            else:
                interval = (getattr(config, 'MOTION_CONFIRM_S', 10) if motion.pending
                            else report_interval(pos, motion.quiet))
                # Include normal acquisition time without immediately retrying a long search.
                if not idle:
                    pause_start = cycle_start
                elif (_motion is not None and _sleep_on_battery
                        and _motion.quiet >= getattr(config, 'MOTION_STILL_READINGS', 3)):
                    # The accelerometer confirms the device is parked: skip the
                    # frequent idle GPS checks and poll the sensor instead.
                    interval = getattr(config, 'MOTION_IDLE_INTERVAL_S', 300)
            elapsed = utime.ticks_diff(utime.ticks_ms(), pause_start)
            remaining = max(0, interval * 1000 - elapsed)
            if pos and remaining == 0:
                remaining = 1000
            if not pos:
                print('[gnss] retry in %dms' % remaining)
            if _heartbeat_at is not None:
                deadline = utime.ticks_add(utime.ticks_ms(), remaining)
                _heartbeat()
                until = utime.ticks_diff(_heartbeat_at, utime.ticks_ms())
                if 0 < until <= utime.ticks_diff(deadline, utime.ticks_ms()):
                    sleep_between_cycles(until)
                    _heartbeat()
                remaining = max(0, utime.ticks_diff(deadline, utime.ticks_ms()))
            sleep_between_cycles(remaining)
        except Exception as e:
            print("[main] unexpected error, rebooting:", e)
            utime.sleep_ms(3000)
            try:
                Power.powerRestart()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        # A deliberate USB REPL interrupt pauses tracking during a PC update.
        _stop_watchdog()
        raise
