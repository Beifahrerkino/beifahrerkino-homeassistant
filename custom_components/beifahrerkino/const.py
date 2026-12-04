"""Constants of the Beifahrer-Kino integration."""

DOMAIN = "beifahrerkino"
DEFAULT_SERVER = "https://beifahrerkino.de"
CONF_SERVER = "server"
CONF_KEY = "key"
CONF_ENTITIES = "entities"
CONF_LABELS = "labels"
CONF_TRACKER = "tracker"
CONF_RADIUS = "radius"
CONF_GUARD = "guard"
CONF_LOGBOOK = "logbook"
DEFAULT_RADIUS = 300

# What the car may do per kind of device, and the numbers an action may carry
# (name: (min, max)). Kinds without actions are only shown. The server checks the
# same list; this side has the last word.
ACTIONS: dict[str, dict[str, dict[str, tuple[float, float]] | None]] = {
    "switch": {"toggle": None, "turn_on": None, "turn_off": None},
    "input_boolean": {"toggle": None, "turn_on": None, "turn_off": None},
    "light": {"toggle": None, "turn_on": {"brightness_pct": (1, 100)}, "turn_off": None},
    "fan": {"toggle": None, "turn_on": None, "turn_off": None, "set_percentage": {"percentage": (0, 100)}},
    "cover": {
        "open_cover": None,
        "close_cover": None,
        "stop_cover": None,
        "toggle": None,
        "set_cover_position": {"position": (0, 100)},
    },
    "climate": {"turn_on": None, "turn_off": None, "set_temperature": {"temperature": (5, 35)}},
    "lock": {"lock": None, "unlock": None, "open": None},
    "button": {"press": None},
    "input_button": {"press": None},
    "scene": {"turn_on": None},
    "script": {"turn_on": None},
    "sensor": {},
    "binary_sensor": {},
    "camera": {},
}

# Gates, garages, doors and locks: these actions can be limited to "near home".
RISKY_COVER_CLASSES = {"garage", "gate", "door"}
SAFE_ACTIONS = {"close_cover", "stop_cover", "lock"}

LABELS_DE = {
    "open_cover": "geöffnet",
    "close_cover": "geschlossen",
    "stop_cover": "gestoppt",
    "toggle": "umgeschaltet",
    "turn_on": "eingeschaltet",
    "turn_off": "ausgeschaltet",
    "unlock": "aufgeschlossen",
    "lock": "abgeschlossen",
    "open": "geöffnet",
    "press": "gedrückt",
    "set_cover_position": "Position gesetzt",
    "set_percentage": "Stufe gesetzt",
    "set_temperature": "Temperatur gesetzt",
}
