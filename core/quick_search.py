"""Entity quick search: which Home Assistant entities can be triggered, and how.

Pure helpers for the dashboard's quick search bar; no Qt here.
"""

from __future__ import annotations

DEFAULT_QUICK_SEARCH_SHORTCUT = '<ctrl>+k'
# High enough to list every actionable entity of a large setup; QListWidget
# handles a few thousand rows without lag.
MAX_RESULTS = 2000

# Domains where a press flips the entity on/off with homeassistant.toggle.
_TOGGLE_DOMAINS = frozenset(
    {
        'light',
        'switch',
        'fan',
        'input_boolean',
        'humidifier',
        'siren',
        'remote',
        'group',
        'climate',
    }
)

# Domains with their own press action, as tile-style click configs that
# ServiceDispatcher already knows how to run.
_DOMAIN_ACTIONS = {
    'cover': {'type': 'curtain'},
    'lock': {'type': 'lock'},
    'scene': {'type': 'scene'},
    'script': {'type': 'script'},
    'automation': {'type': 'automation', 'action': 'trigger'},
    'button': {'service': 'button.press'},
    'input_button': {'service': 'input_button.press'},
    'valve': {'service': 'valve.toggle'},
    'media_player': {'type': 'media_player'},
    'vacuum': {'type': 'vacuum'},
    'lawn_mower': {'type': 'lawn_mower'},
}

# Entity domains offered for each tile type (types not listed accept any entity)
ENTITY_DOMAINS = {
    'alarm_control_panel': {'alarm_control_panel'},
    'automation': {'automation'},
    'calendar': {'calendar'},
    'switch': {'light', 'switch', 'input_boolean', 'button', 'input_button'},
    'widget': {'sensor', 'binary_sensor', 'number'},
    'input_number': {'input_number', 'number'},  # after 'widget': a number is a tile that can set it
    'climate': {'climate'},
    'curtain': {'cover'},
    'fan': {'fan'},
    'humidifier': {'humidifier'},
    'media_player': {'media_player'},
    'script': {'script'},
    'scene': {'scene'},
    'select': {'select', 'input_select'},
    'timer': {'timer'},
    'person': {'person'},
    'camera': {'camera', 'image'},
    'weather': {'weather'},
    'lock': {'lock'},
    'lawn_mower': {'lawn_mower'},
    'vacuum': {'vacuum'},
    'water_heater': {'water_heater'},
    'sun': {'sun'},
}

TYPE_BY_DOMAIN = {domain: btn_type for btn_type, domains in ENTITY_DOMAINS.items() for domain in domains}

# Opened in the camera picture-in-picture window instead of a service call.
CAMERA_DOMAIN = 'camera'


def entity_domain(entity_id: str) -> str:
    return entity_id.split('.', 1)[0]


def is_actionable(entity_id: str) -> bool:
    domain = entity_domain(entity_id)
    return domain in _TOGGLE_DOMAINS or domain in _DOMAIN_ACTIONS or domain == CAMERA_DOMAIN


def entity_label(entity: dict) -> str:
    """The friendly name, or a readable form of the object id."""
    entity_id = entity.get('entity_id', '')
    name = (entity.get('attributes') or {}).get('friendly_name')
    if name:
        return str(name)
    name = entity_id.split('.', 1)[-1].replace('_', ' ')
    return name[:1].upper() + name[1:]


def click_config(entity: dict) -> dict | None:
    """A button-click config that triggers the entity, or None if it can't be."""
    entity_id = entity.get('entity_id', '')
    domain = entity_domain(entity_id)
    if domain in _TOGGLE_DOMAINS:
        action = {'type': 'switch'}
    elif domain in _DOMAIN_ACTIONS:
        action = dict(_DOMAIN_ACTIONS[domain])
    else:
        return None
    return {**action, 'entity_id': entity_id, 'label': entity_label(entity)}


def _match_rank(query: str, name: str, entity_id: str) -> int | None:
    """Lower is better; None when some query word is missing."""
    haystack = f'{name} {entity_id}'
    words = query.split()
    if not all(word in haystack for word in words):
        return None
    if name.startswith(query):
        return 0
    if any(part.startswith(words[0]) for part in name.split()):
        return 1
    if words[0] in name:
        return 2
    return 3


def search_entities(entities: list[dict], query: str, accepts=is_actionable, limit: int = MAX_RESULTS) -> list[dict]:
    """Entities whose id is accepted and that match every word of the query, best matches first."""
    query = ' '.join(query.lower().split())
    ranked = []
    for entity in entities:
        entity_id = entity.get('entity_id', '')
        if not accepts(entity_id):
            continue
        name = entity_label(entity).lower()
        rank = _match_rank(query, name, entity_id.lower()) if query else 0
        if rank is not None:
            ranked.append((rank, name, entity_id, entity))
    ranked.sort(key=lambda item: item[:3])
    return [item[3] for item in ranked[:limit]]


# Default MDI icon per domain: a name, or (icon when active, icon otherwise).
_DOMAIN_ICONS = {
    'light': ('lightbulb', 'lightbulb-off'),
    'switch': ('toggle-switch-variant', 'toggle-switch-variant-off'),
    'input_boolean': ('toggle-switch-variant', 'toggle-switch-variant-off'),
    'fan': ('fan', 'fan-off'),
    'humidifier': 'air-humidifier',
    'siren': 'bullhorn',
    'remote': 'remote',
    'group': 'google-circles-communities',
    'climate': 'thermometer',
    'cover': ('blinds-open', 'blinds'),
    'lock': ('lock-open-variant', 'lock'),
    'scene': 'palette',
    'script': 'script-text',
    'automation': 'robot',
    'button': 'gesture-tap-button',
    'input_button': 'gesture-tap-button',
    'valve': ('valve-open', 'valve-closed'),
    'media_player': 'speaker',
    'vacuum': 'robot-vacuum',
    'lawn_mower': 'robot-mower',
    'camera': 'cctv',
    # Never triggered, but offered when adding a tile
    'sensor': 'gauge',
    'binary_sensor': 'radiobox-marked',
    'number': 'ray-vertex',
    'input_number': 'ray-vertex',
    'weather': 'weather-partly-cloudy',
    'sun': 'white-balance-sunny',
    'calendar': 'calendar-blank',
    'alarm_control_panel': 'shield-home',
    'image': 'image',
    'timer': 'timer-outline',
    'select': 'form-dropdown',
    'input_select': 'form-dropdown',
    'water_heater': 'water-boiler',
    'person': 'account',
}
# States that pick the "active" icon of a pair (an unlocked lock counts as active).
_ACTIVE_STATES = frozenset({'on', 'open', 'opening', 'unlocked', 'unlocking'})


def is_active(entity: dict) -> bool:
    return entity.get('state') in _ACTIVE_STATES


def entity_icon_name(entity: dict) -> str:
    """The entity's own MDI icon if it has one, else its domain's default."""
    custom = (entity.get('attributes') or {}).get('icon')
    if isinstance(custom, str) and custom.startswith('mdi:'):
        return custom[4:]
    icon = _DOMAIN_ICONS.get(entity_domain(entity.get('entity_id', '')), 'help-circle-outline')
    if isinstance(icon, tuple):
        return icon[0] if is_active(entity) else icon[1]
    return icon
