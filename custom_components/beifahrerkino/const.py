"""Constants of the Beifahrer-Kino integration."""

DOMAIN = "beifahrerkino"
DEFAULT_SERVER = "https://beifahrerkino.de"
CONF_SERVER = "server"
CONF_KEY = "key"
CONF_CODE = "code"
CONF_ENTITIES = "entities"
CONF_LABELS = "labels"

# What the car may do per kind of device. The server checks the same list;
# this side has the last word.
ACTIONS: dict[str, set[str]] = {
    "switch": {"toggle", "turn_on", "turn_off"},
    "light": {"toggle", "turn_on", "turn_off"},
    "fan": {"toggle", "turn_on", "turn_off"},
    "input_boolean": {"toggle", "turn_on", "turn_off"},
    "cover": {"open_cover", "close_cover", "stop_cover", "toggle"},
    "lock": {"lock", "unlock", "open"},
    "button": {"press"},
    "input_button": {"press"},
    "scene": {"turn_on"},
    "script": {"turn_on"},
}
