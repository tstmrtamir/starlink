"""ZX910 tracker configuration - edit these values for your deployment."""

# --- HTTP server (your backend endpoint, built in the next step) ---
SERVER_URL = "https://example.com"
HTTP_TIMEOUT_S = 30     # seconds before an upload attempt is abandoned

# --- Device ---
DEVICE_ID = ""          # leave "" to auto-use the module IMEI

# --- App ---
APP_VERSION = "1.0.1"   # software version, bump on each update

# --- Security ---
SMS_COMMANDS_ENABLED = False
SMS_ALLOWED_SENDERS = ()  # local or +976 format
ADMIN_PASSWORD = ""           # unique strong password; never use the old default

# --- Reporting / movement detection ---
MOVING_INTERVAL_S = 60      # seconds between reports while moving
STATIONARY_INTERVAL_S = 600 # seconds between reports while stationary
MOVE_THRESHOLD_M = 50       # move more than this many meters to be "moving"
GNSS_TIMEOUT_MS = 40000   # ~40s; shorter saves battery when there is no fix
GNSS_RETRY_ATTEMPTS = 2    # keep GNSS powered for this many attempts
GNSS_RETRY_DELAY_S = 15    # brief pause between powered attempts
GNSS_NO_FIX_INTERVAL_S = 300  # power off after retries before trying again
BULK_SIZE = 20             # maximum individual queued reports per cycle

# --- Power saving ---
GNSS_POWER_CYCLE = True  # power off GNSS between reports (big battery saving)
# --- Status LEDs ---
LEDS_ENABLED = True        # master switch; False disables all status LEDs
LEDS_CHARGING_ONLY = True  # on battery keep LEDs dark (except low-battery warning)
LED_FULL_PERCENT = 100     # battery level at which "charging" is shown as "full"
LOW_BATTERY_PERCENT = 20

# --- Cellular data call (defaults are usually fine) ---
PDP_PROFILE = 1
PDP_CID = 0

