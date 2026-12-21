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

_time_ready = False
_time_base_epoch = None   # Unix epoch at _time_base_ticks (NITZ fallback)
_time_base_ticks = None
_last_network_attempt = None
_last_led_status = None
_wdt = None
_pulse_until = None
PULSE_MS = 300   # one-shot "alive" LED pulse duration (ms)
_home_mcc = ''   # cached home PLMN (from IMSI)
_home_mnc = ''
_home_read = False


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
    full = charging and level >= config.LED_FULL_PERCENT
    low = level <= config.LOW_BATTERY_PERCENT
    visible = (not config.LEDS_CHARGING_ONLY) or charging

    # Red = power/charge. Low battery is a warning and stays visible on battery.
    if charging and not full:
        led.set('red', led.ON)      # charging
    elif charging and full:
        led.set('red', led.SLOW)    # fully charged
    elif low:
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
    # Chunk the sleep so the watchdog stays fed during long idle periods
    # (the stationary interval is 600 s, far longer than the 120 s watchdog).
    while milliseconds > 0:
        step = min(60000, milliseconds)
        utime.sleep_ms(step)
        _feed_wdt()
        milliseconds -= step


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


def now_ts():
    """Return compact UTC timestamp YYYYMMDDHHMMSS (e.g. 20261214103000)."""
    if not _time_ready:
        return None
    if _time_base_epoch is not None:
        # NITZ fallback: absolute epoch plus elapsed ticks.
        epoch = _time_base_epoch + utime.ticks_diff(utime.ticks_ms(), _time_base_ticks) // 1000
        t = _epoch_to_utc(epoch)
    else:
        t = utime.localtime()  # UTC (timezone 0 after NTP)
    return "%04d%02d%02d%02d%02d%02d" % (t[0], t[1], t[2], t[3], t[4], t[5])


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
    """Return the current network identity and a roaming flag.

    Returns a dict with:
        roaming (bool)     - True when the SIM is on a non-home network
        home_mcc, home_mnc - home PLMN taken from the IMSI ('' if unknown)
        mcc, mnc           - current serving PLMN ('' if unknown)

    Roaming is read primarily from the registration state: net.getState()[1][0]
    is 1 for "registered home" and 5 for "registered roaming". As a cross-check,
    a mismatch between the home MCC/MNC (from the IMSI) and the current MCC/MNC
    also marks roaming.

    Every value is best-effort and never raises; a missing API or value degrades
    to '' / False. On this firmware net.getNetMode() returns (mode, 'mcc', 'mnc',
    act) and net.operatorName() returns (long, short, 'mcc', 'mnc'), both as
    plain strings. net.getCellInfo()/getMcc()/getMnc() return the same MCC/MNC as
    hex-BCD integers (0x428 == 1064, 0x88 == 136), so they are avoided here.
    """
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

    roaming = False
    try:
        if net.getState()[1][0] == 5:
            roaming = True
    except Exception:
        pass

    if not roaming and home_mcc and cur_mcc and \
            (home_mcc != cur_mcc or home_mnc != cur_mnc):
        roaming = True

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
        "bv": "%.2f" % (battery.get_voltage() / 1000.0),  # battery voltage (V)
        "bt": battery.get_level(),    # battery level (0-100 %)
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
        "sv": config.APP_VERSION,    # software version
    }


def build_status_reply():
    bat = battery.get_level()
    bv = "%.2f" % (battery.get_voltage() / 1000.0)
    pos = gnss.get_position(2000)
    if pos:
        loc = "%.6f,%.6f" % (pos["lat"], pos["lon"])
    else:
        loc = "searching"
    rst = seq.current_boot()
    return "Bat:%d%% %sV\nLoc:%s\nRst:%d\nIMEI:%s" % (bat, bv, loc, rst, get_imei())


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

        # 1) report the received SMS to the server (or buffer if offline)
        text = msg.strip()
        parts = text.split()
        cmd = parts[0].upper() if parts else ''
        # Never forward or log a reboot password.
        event = build_sms_payload(phone, cmd if cmd == 'REBOOT' else msg)
        if not network_ok() or not report(event):
            if not buffer_report(event):
                return  # retain the SMS for later inspection

        # 2) handle the command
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
                    Power.powerRestart()
                else:
                    sms.sendTextMsg(phone, "Wrong password", 'GSM')
                    print("[sms] reboot wrong password from", phone)

        # 3) delete the message to free SIM storage
        sms.deleteMsg(index)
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


def report(payload):
    resp = None
    try:
        data = ujson.dumps(payload)
        headers = {"Content-Type": "application/json"}
        try:
            resp = request.post(config.SERVER_URL, data=data, headers=headers,
                                timeout=config.HTTP_TIMEOUT_S)
        except TypeError:
            # Older QuecPython request builds have no timeout argument.
            resp = request.post(config.SERVER_URL, data=data, headers=headers)
        print("[http] status=%s" % resp.status_code)
        return resp.status_code in (200, 201)
    except Exception as e:
        print("[http] upload failed:", e)
        return False
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception as e:
                print("[http] close failed:", e)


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
    """Retry an inactive PDP profile at most once per minute."""
    global _last_network_attempt
    if network_ok():
        return True
    now = utime.ticks_ms()
    if (_last_network_attempt is not None and
            utime.ticks_diff(now, _last_network_attempt) < 60000):
        return False
    _last_network_attempt = now
    try:
        if net.getState()[1][0] in (1, 5):
            result = dataCall.activate(config.PDP_PROFILE)
            print("[net] activation result:", result)
    except Exception as e:
        print("[net] activation failed:", e)
    return network_ok()


def flush_buffer():
    """Send queued reports oldest-first in a bounded burst.

    Reads the backlog once and removes the successfully-sent prefix in a single
    rewrite, so flushing N items is O(N) flash writes instead of O(N^2).
    """
    try:
        batch = store.read_bulk(config.BULK_SIZE)
    except Exception as e:
        print("[flush] queue read failed:", e)
        return
    if not batch:
        return
    sent = 0
    for item in batch:
        _feed_wdt()
        if not network_ok():
            break
        try:
            if report(item):
                sent += 1
            else:
                print("[flush] server error, stop")
                break
        except Exception as e:
            print("[flush] send failed:", e)
            break
    if sent:
        try:
            store.remove(sent)
        except Exception as e:
            print("[flush] queue update failed:", e)
        print("[flush] sent %d, remaining %d" % (sent, store.count()))


def distance_m(lat1, lon1, lat2, lon2):
    """Approximate distance between two points in meters (equirectangular)."""
    R = 6371000.0
    lat_mid = (lat1 + lat2) / 2.0 * 0.017453292519943295
    dx = (lon2 - lon1) * 0.017453292519943295 * math.cos(lat_mid)
    dy = (lat2 - lat1) * 0.017453292519943295
    return R * math.sqrt(dx * dx + dy * dy)


def _init_watchdog():
    """Enable a hardware watchdog if configured and this build exposes machine.WDT.

    Deliberately defensive and off by default (config.WATCHDOG_ENABLED): builds
    without WDT (or with a different API) leave it a no-op. The timeout is
    generous so a slow cycle cannot trip it; it is fed each loop iteration,
    during the long blocking calls, and during idle sleep (see
    sleep_between_cycles), so it only fires if the loop truly hangs.
    """
    global _wdt
    if not config.WATCHDOG_ENABLED:
        print("[wdt] disabled")
        return
    try:
        from machine import WDT
        _wdt = WDT(120)   # seconds
        print("[wdt] enabled")
    except Exception as e:
        _wdt = None
        print("[wdt] unavailable:", e)


def _feed_wdt():
    try:
        if _wdt is not None:
            _wdt.feed()
    except Exception:
        pass


def _gnss_tick():
    if config.LEDS_ENABLED:
        update_leds()
    _feed_wdt()


def main():
    print("=== ZX910 tracker starting ===")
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
    wait_network()

    ni = get_network_info()
    print("[net] roaming=%s home=%s/%s serving=%s/%s" % (
        ni["roaming"], ni["home_mcc"], ni["home_mnc"], ni["mcc"], ni["mnc"]))

    dev_id = get_device_id()
    print("[main] device_id=%s" % dev_id)

    gnss.init()
    init_sms()
    pm.autosleep(1)   # enable module auto-sleep for battery saving
    print("[main] GNSS enabled (GPIO7 + UART2@115200)")

    last_pos = None   # (lat, lon) of the last known fix
    moving = True     # assume moving until we know otherwise
    gnss_failures = 0

    # --- send restart event once per boot (or buffer if offline) ---
    rp = build_restart_payload(dev_id)
    if network_ok() and report(rp):
        print("[main] restart event sent (rs=%s)" % rp["rs"])
    else:
        if buffer_report(rp):
            print("[main] restart event buffered (rs=%s)" % rp["rs"])

    while True:
        try:
            _feed_wdt()
            online = maintain_network()
            if not _time_ready and online:
                sync_time()
            # --- status LEDs (only if enabled) ---
            update_leds(True)
            pulse_alive()

            # --- flush buffered reports when online ---
            if online:
                flush_buffer()

            # --- GNSS: power on -> get fix -> power off (battery saving) ---
            if config.GNSS_POWER_CYCLE:
                gnss.power_on()
            if leds_visible():
                led.set('blue', led.FAST)
            pos = gnss.get_position(config.GNSS_TIMEOUT_MS, tick=_gnss_tick)
            if pos:
                gnss_failures = 0
                if config.GNSS_POWER_CYCLE:
                    gnss.power_off()
            else:
                gnss_failures += 1
                if config.GNSS_POWER_CYCLE and gnss_failures >= config.GNSS_RETRY_ATTEMPTS:
                    gnss.power_off()
            if leds_visible() and pos:
                led.set('blue', led.SLOW)

            # --- movement detection (adaptive interval) ---
            if pos:
                lat = pos["lat"]
                lon = pos["lon"]
                if last_pos is not None:
                    d = distance_m(last_pos[0], last_pos[1], lat, lon)
                    if d > config.MOVE_THRESHOLD_M and not moving:
                        moving = True
                        print("[main] moving (%.0fm)" % d)
                    elif d <= config.MOVE_THRESHOLD_M and moving:
                        moving = False
                        print("[main] stationary (%.0fm)" % d)
                # Keep a stationary anchor so small movements can accumulate.
                if last_pos is None or moving:
                    last_pos = (lat, lon)

            # --- report or buffer ---
            if pos:
                payload = build_payload(dev_id, pos)
                if online:
                    if report(payload):
                        print("[main] reported lat=%.6f lon=%.6f sats=%s" % (
                            pos["lat"], pos["lon"], pos["sats"]))
                    else:
                        if buffer_report(payload):
                            print("[main] send failed, buffered (total=%d)" % store.count())
                else:
                    if buffer_report(payload):
                        print("[main] offline, buffered (total=%d)" % store.count())
            else:
                print("[main] searching for satellites...")

            # --- sleep (adaptive: short when moving, long when stationary) ---
            if not pos:
                if gnss_failures >= config.GNSS_RETRY_ATTEMPTS:
                    interval = config.GNSS_NO_FIX_INTERVAL_S
                    gnss_failures = 0
                else:
                    interval = config.GNSS_RETRY_DELAY_S
            else:
                interval = config.MOVING_INTERVAL_S if moving else config.STATIONARY_INTERVAL_S
            sleep_between_cycles(interval * 1000)
        except Exception as e:
            print("[main] unexpected error, rebooting:", e)
            utime.sleep_ms(3000)
            try:
                Power.powerRestart()
            except Exception:
                pass


if __name__ == "__main__":
    main()
