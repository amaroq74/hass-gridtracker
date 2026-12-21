"""Constants for the GridTracker integration."""

DOMAIN = "gridtracker"

CONF_PORT = "port"
CONF_USE_GRIDTRACKER = "use_gridtracker"
CONF_TOPIC = "topic"
CONF_DISTANCE_UNIT = "distance_unit"
CONF_IDLE_TIMEOUT = "idle_timeout"
CONF_WANTED_CALLS = "wanted_calls"
CONF_WANTED_ZONES = "wanted_zones"
CONF_WANTED_STATES = "wanted_states"

DEFAULT_PORT = 2237
DEFAULT_TOPIC = "gridtracker/+/roster"
DEFAULT_DISTANCE_UNIT = "mi"
DEFAULT_IDLE_TIMEOUT = 60  # minutes
SILENCE_S = 60
ROSTER_MAX_AGE_S = 600

SIGNAL_UPDATE = "gridtracker_update_{entry_id}"
EVENT_WANTED = "gridtracker_wanted_station"
