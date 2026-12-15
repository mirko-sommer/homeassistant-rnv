"""Constants for the RNV Public Transport integration."""

DOMAIN = "rnv"
OAUTH_URL_TEMPLATE = "https://login.microsoftonline.com/{tenantid}/oauth2/token"
CLIENT_API_URL = "https://graphql-sandbox-dds.rnv-online.de/"

# --- Polling and API queries ---

# How often departures are fetched from the API (in seconds, cloud service minimum)
UPDATE_INTERVAL_SECONDS = 60
# The API filters journeys by their *planned* departure time. Query this far
# into the past so delayed journeys whose planned time has passed are still
# returned; the sensors drop them once their realtime departure has passed.
DEPARTURE_LOOKBACK_MINUTES = 30
# How far ahead to look for departures (rare lines, nights)
QUERY_WINDOW_HOURS = 24
# The API rejects page sizes above 50 ("securityProfile.maxFirst")
MAX_JOURNEYS_PER_PAGE = 50
# Upper bound of requests per update, for very busy stations
MAX_PAGES = 5

# --- Sensors ---

# How long a departure stays listed after its (realtime) departure time
RNV_DEPARTED_GRACE_SECONDS = 15
# How long a cached or restored departure stays available without fresh data (in minutes)
RNV_DEPARTURE_VALID_MINUTES = 10
# Capacity (load) levels reported by the API
CAPACITY_LEVELS = {
    "NA": "Nicht vorhanden",
    "I": "I - empty - leer",
    "II": "II - light - mittel-voll",
    "III": "III - full - voll",
}

# Vehicle info cache expiration (in hours)
VEHICLE_INFO_CACHE_HOURS = 24
# Vehicle cache file path (relative to component directory)
VEHICLE_CACHE_FILE = "data/vehicles.json"

# --- Per-station options for the optional "Departures" list sensor ---
CONF_DEPARTURE_LIST = "departure_list"
CONF_DEPARTURE_LIST_SIZE = "departure_list_size"
DEFAULT_DEPARTURE_LIST_SIZE = 25
MAX_DEPARTURE_LIST_SIZE = 50
# Number of departures needed by the next/second/third departure sensors
SINGLE_SENSOR_DEPARTURES = 3
