"""ZX910 tracker configuration - edit these values for your deployment."""

# --- HTTP server (your backend endpoint, built in the next step) ---
SERVER_URL = "https://zx.gps.mn"
HTTP_TIMEOUT_S = 30     # seconds before an upload attempt is abandoned

# --- Device ---
DEVICE_ID = ""          # leave "" to auto-use the module IMEI

# --- Security ---
SMS_COMMANDS_ENABLED = True
SMS_ALLOWED_SENDERS = ('80070909', '88889131')  # local or +976 format
ADMIN_PASSWORD = "8899"           # unique strong password; never use the old default

# --- Reporting / movement detection ---
DRIVING_INTERVAL_S = 15     # seconds between reports while driving
WALKING_INTERVAL_S = 30     # seconds between reports while walking
DRIVING_KNOTS = 8           # speed threshold for driving mode (knots)
GNSS_MIN_SATS = 5
GNSS_MAX_HDOP = 3.5
STATIONARY_INTERVAL_S = 600 # minimum between fresh, near-anchor idle reports
MOVE_THRESHOLD_M = 50       # displacement from the last trusted position
MOTION_CONFIRM_S = 10       # quick follow-up before accepting a departure
HANDHELD_IDLE_CAP_S = 120   # maximum delay between idle GPS checks
# --- Accelerometer-assisted stillness (DA215S at I2C 0x26) ---
MOTION_ENABLED = True        # use the accelerometer to confirm the device is still
MOTION_THRESHOLD = 2000      # raw delta counts that count as "moving"
MOTION_STILL_READINGS = 3    # consecutive still samples before trusting the sensor
MOTION_IDLE_INTERVAL_S = 300 # GPS check cadence while the sensor confirms still
GNSS_AID_ENABLED = True  # use synchronized UTC and a recent local fix
GPS_ORBITS_ENABLED = True
GPS_ORBITS_URL = 'NOAA'  # direct, HTTPS mirror URL, or '' for USB snapshots
HEARTBEAT_URL = SERVER_URL  # route hb=1 separately on the server; '' disables
HEARTBEAT_INTERVAL_S = 300
HEARTBEAT_PARKED_INTERVAL_S = 900  # heartbeat while stationary (saves battery)
HEARTBEAT_WIFI_ENABLED = False  # True to scan Wi-Fi with each HTTPS heartbeat
GNSS_FIRST_FIX_MS = 180000
GNSS_REACQUIRE_MS = 120000
GNSS_SEARCH_PAUSE_S = 30
GNSS_MAX_PAUSE_S = 60
BULK_SIZE = 20             # maximum individual queued reports per cycle

# --- Power saving ---
WATCHDOG_TIMEOUT_S = 120  # software watchdog, minimum 120 seconds, 0 disables
GNSS_POWER_CYCLE = True  # power off during stationary and no-fix pauses
# --- Status LEDs ---
LEDS_ENABLED = True        # master switch; False disables all status LEDs
LEDS_CHARGING_ONLY = True  # on battery keep LEDs dark (except low-battery warning)
LED_FULL_PERCENT = 100     # battery level at which "charging" is shown as "full"
LOW_BATTERY_PERCENT = 20

# --- Charging (factory sequence replay; bench-verified) ---
CHARGING_ENABLED = True   # enable the on-device charger driver
CHARGING_FULL_MV = 4180    # stop charging at this TERMINAL voltage (mV). Once the
                           # current stops the cell settles ~80-100 mV lower, so the
                           # reported battery level reads ~83-85% when "full".
CHARGING_RECHARGE_MV = 4050  # top up when the resting voltage sags below this

# --- Cellular data call (defaults are usually fine) ---
PDP_PROFILE = 1
PDP_CID = 0
