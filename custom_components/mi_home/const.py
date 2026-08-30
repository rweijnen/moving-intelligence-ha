"""Constants for the Moving Intelligence integration."""

DOMAIN = "mi_home"

# Session-based API (primary)
SESSION_API_BASE = "https://app.movingintelligence.com"
# Live push channel. The endpoint is SockJS, not a raw WebSocket: GET
# {SESSION_API_BASE}/app/info returns {"websocket":true,"cookie_needed":true},
# which is how to confirm the endpoint type. SockJS demands a per-connection
# path — a bare /app/websocket is answered with HTTP 400.
SOCKJS_PREFIX = "app"
SOCKJS_PATH_TEMPLATE = "{prefix}/{server_id}/{session_id}/websocket"
SOCKJS_SERVER_ID_DIGITS = 3
SOCKJS_SESSION_ID_LENGTH = 8
REQUEST_TIMEOUT = 30  # seconds
SESSION_API_LOGIN = "rest/v1/account/logindtowithclientandversion"
SESSION_API_IS_LOGGED_IN = "rest/v1/account/isloggedin"
SESSION_API_LOGOUT = "rest/v1/account/logout"
SESSION_API_GET_CONTEXT = "rest/v1/account/get-context"
SESSION_API_LIVE = "rest/v1/live/light/get"
SESSION_API_MIBLOCK_GET = "rest/v1/miblock/get"
SESSION_API_MIBLOCK_BLOCK = "rest/v1/miblock/block"
SESSION_API_MIBLOCK_UNBLOCK = "rest/v1/miblock/unblock"
SESSION_API_ALARM_BLOCK_GET = "rest/v1/alarmblock/get"
SESSION_API_ALARM_BLOCK_SET = "rest/v1/alarmblock/setperiod"
SESSION_API_ALARM_BLOCK_UNSET = "rest/v1/alarmblock/unset"
SESSION_API_ALARM_MESSAGES = "rest/v1/pushalarm/get"
SESSION_API_BATTERY = "rest/v1/entity/getbatteryvoltage"

# Official REST API (optional, HMAC-signed)
REST_API_BASE = "https://api-app.movingintelligence.com"
REST_API_OBJECTS = "/v1/objects"
REST_API_PERSONS = "/v1/persons"
REST_API_TRIP_CLASSIFICATIONS = "/v1/tripclassifications"
REST_API_TRIP_PERIODS = "/v1/tripperiods"
REST_API_DETAILED_TRIPS = "/v1/object/{object_id}/detailedtrips"
REST_API_ODOMETER = "/v1/object/{object_id}/odometer"

# Config keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_API_KEY = "api_key"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_JOURNEY_RECORDING = "journey_recording"
CONF_MAX_JOURNEYS = "max_journeys"

# Defaults
DEFAULT_SCAN_INTERVAL = 60  # seconds
DEFAULT_MAX_JOURNEYS = 100
DEFAULT_JOURNEY_RECORDING = True

# Client identification (mimics mobile app)
CLIENT_PLATFORM = "android"
CLIENT_VERSION = "2.2.1"
CLIENT_OS_VERSION = "14"

# Coordinator
COORD_LIVE = "live"
COORD_CONTEXT = "context"
COORD_BATTERY_INTERVAL = 300  # seconds between battery/miblock polls
COORD_FALLBACK_INTERVAL = 300  # slow REST poll when STOMP push is active

# Coordinate scale factor (API returns microdegrees)
COORD_SCALE = 1_000_000

# Journey track densification.
# The live endpoint (rest/v1/live/light/get) returns a decimated summary track
# — roughly one point per 100m — which renders as a line cutting every corner.
# We buffer the individual live positions we receive between journey
# boundaries and merge them into the recorded journey.
MAX_TRACK_POINTS = 2000  # live-position buffer cap per active journey

# GeoJSON rendering.
# The budget is not a hard limit: HA's 16KB cap (recorder MAX_STATE_ATTRS_BYTES)
# applies to all *recorded* attributes of a state combined, and every geometry
# attribute here is in _unrecorded_attributes, so it never reaches that check.
# What the budget protects is websocket payload size, frontend parse cost and
# Leaflet render cost. 12KB leaves headroom for the rest of the state.
GEOJSON_BUDGET_BYTES = 12_000
GEOJSON_BYTES_PER_COORD = 23  # rough size of "[6.123456,51.123456],"
GEOJSON_BYTES_PER_FEATURE = 250  # type/properties wrapper
MAX_ROUTE_POINTS = 500  # hard cap on points per rendered LineString
ROUTE_SIMPLIFY_TOLERANCE_M = 5.0  # Douglas-Peucker tolerance in metres
# Escalated in order when a run does not fit its byte quota. Raising the
# tolerance keeps corners; uniform downsampling (the last resort) does not.
ROUTE_SIMPLIFY_ESCALATION_M = (5.0, 10.0, 20.0, 40.0)

# Speed-coloured route layers.
# ha-map-card styles a whole layer with one colour, so colour has to come from
# separate attributes: one MultiLineString per speed band, each pointed at by
# its own geojson source in the card config.
# (lo, hi, attribute, label) — half-open [lo, hi); hi=None is unbounded.
SPEED_BUCKETS = (
    (0, 30, "geojson_speed_0_30", "0-30 km/h"),
    (30, 50, "geojson_speed_30_50", "30-50 km/h"),
    (50, 80, "geojson_speed_50_80", "50-80 km/h"),
    (80, 120, "geojson_speed_80_120", "80-120 km/h"),
    (120, None, "geojson_speed_120_plus", "120+ km/h"),
)
SPEED_POINTS_ATTRIBUTE = "geojson_speed_points"

GEOJSON_SPEED_LINES_BUDGET_BYTES = 8_000  # ~350 coordinates across all bands
GEOJSON_SPEED_POINTS_BUDGET_BYTES = 6_000  # ~50 labels
GEOJSON_BYTES_PER_SPEED_LAYER = 160  # Feature + MultiLineString wrapper
GEOJSON_BYTES_PER_LINE = 4  # the "[...]," around each run
GEOJSON_BYTES_PER_POINT = 115  # a Point Feature carrying one property
MAX_SPEED_RUNS = 60  # cap on coloured line segments per rendered set
MIN_RUN_SEGMENTS = 3  # runs shorter than this are merged away (escalates)
SPEED_POINTS_MAX = 50

# STOMP topics
STOMP_TOPIC_POSITION_EVENT = "/user/topic/positionEvent"
STOMP_TOPIC_LIVE_ROUTE = "/user/topic/liveRouteEvent"
STOMP_TOPIC_ENTITY_CHANGED = "/user/topic/entityChanged"
STOMP_HEARTBEAT_MS = 4000
STOMP_RECONNECT_DELAY = 5  # seconds

# Platforms
PLATFORMS = [
    "device_tracker",
    "sensor",
    "binary_sensor",
    "switch",
    "calendar",
    "date",
]
