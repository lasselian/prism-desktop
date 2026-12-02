"""
Home Assistant buttons for the remote power commands.

For every command enabled under Settings > Power Control > Remote commands,
Prism creates a Template Button helper linked to this PC's device in Home
Assistant. Pressing it sends `command_<action>` to this PC's notify service,
exactly like the power switch does for shutdown. Turning a command off only
disables its button, so its entity id, history and the automations that use it
survive; turning the command back on enables it again. Nothing is ever deleted.

Prism only touches config entries it created itself (config['power_control']
['button_entry_ids']), and only when the entry is a Template helper holding a
single button entity.

Needs an administrator token (config flows are admin-only). When it fails, the
buttons are simply left as they are and the next sync tries again.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from core.localization_manager import t
from services.mobile_app import _get_device_name
from services.power_control import (
    POWER_ACTIONS,
    _format_ha_error,
    find_device_id,
    find_logged_in_entity,
    is_action_allowed,
    is_action_supported,
    resolve_notify_service,
)

logger = logging.getLogger(__name__)

ENTRY_IDS_KEY = "button_entry_ids"
# The commands whose buttons were enabled by the last sync that fully worked.
# Missing after a failure, so the next save or connection tries again.
SYNCED_KEY = "button_actions"

# Home Assistant button device classes that fit an action (the others get none).
_DEVICE_CLASSES: dict[str, str] = {"restart": "restart"}


@dataclass
class ButtonSyncResult:
    """What a sync did; `errors` maps an action to why its button could not be synced."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    enabled: list[str] = field(default_factory=list)
    disabled: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


def wanted_actions(config: dict) -> list[str]:
    """The actions that should have a button: enabled and supported on this OS, in settings order."""
    return [a for a in POWER_ACTIONS if is_action_supported(a) and is_action_allowed(config, a)]


def stored_entry_ids(config: dict) -> dict[str, str]:
    """{action: config entry id} of the buttons Prism made, ignoring anything malformed."""
    raw = config.get("power_control", {}).get(ENTRY_IDS_KEY)
    if not isinstance(raw, dict):
        return {}
    return {a: e for a, e in raw.items() if a in POWER_ACTIONS and isinstance(e, str) and e}


def needs_sync(config: dict) -> bool:
    """True when the enabled commands changed since the last good sync, or it failed (no network needed).

    Never true while no command is enabled and Prism has no button: there is nothing to do,
    and syncing would call admin-only endpoints for users who don't use Power Control.
    """
    synced = config.get("power_control", {}).get(SYNCED_KEY)
    if not isinstance(synced, list):
        return bool(wanted_actions(config) or stored_entry_ids(config))
    return set(wanted_actions(config)) != set(synced)


def button_name(device_name: str, action: str) -> str:
    return f"{device_name} {t(f'settings.power.{action}_toggle')}"


def build_button_form_data(
    data_schema: object, *, name: str | None, notify_service: str, action: str, device_id: str
) -> dict[str, Any]:
    """The Template Button config/options form, limited to the fields HA's schema offers."""
    fields = {
        item["name"] for item in data_schema or [] if isinstance(item, dict) and isinstance(item.get("name"), str)
    }

    def offered(key: str) -> bool:
        return not fields or key in fields

    payload: dict[str, Any] = {"press": [{"action": notify_service, "data": {"message": f"command_{action}"}}]}
    if name is not None and offered("name"):
        payload["name"] = name
    # Only when the schema lists it: older Home Assistant versions reject an unknown device_id.
    if device_id and "device_id" in fields:
        payload["device_id"] = device_id
    device_class = _DEVICE_CLASSES.get(action)
    if device_class and offered("device_class"):
        payload["device_class"] = device_class
    return payload


async def _template_entry_ids(ha_client: Any) -> set[str] | None:
    """Ids of Home Assistant's Template config entries; None if they couldn't be listed."""
    status, data = await ha_client.get_config_entries()
    if status != 200 or not isinstance(data, list):
        return None
    return {
        item["entry_id"]
        for item in data
        if isinstance(item, dict) and item.get("domain") == "template" and isinstance(item.get("entry_id"), str)
    }


async def _buttons_by_entry(ha_client: Any, template_entries: set[str]) -> dict[str, dict] | None:
    """{entry id: registry entry of its button} for Template entries that hold exactly one button entity.

    Any other entry is left out, so Prism never disables something that isn't one of its buttons.
    None if the entity registry couldn't be read.
    """
    ok, result = await ha_client.ws_command({"type": "config/entity_registry/list"}, timeout=20)
    if not ok or not isinstance(result, list):
        return None
    by_entry: dict[str, list[dict]] = {}
    for reg in result:
        if isinstance(reg, dict) and reg.get("config_entry_id") in template_entries:
            by_entry.setdefault(reg["config_entry_id"], []).append(reg)
    return {
        entry_id: regs[0]
        for entry_id, regs in by_entry.items()
        if len(regs) == 1
        and regs[0].get("platform") == "template"
        and str(regs[0].get("entity_id")).startswith("button.")
    }


async def _create_button(ha_client: Any, name: str, notify_service: str, action: str, device_id: str):
    """Run the template → button config flow. Returns (entry_id, error)."""
    status, step = await ha_client.start_config_flow("template")
    if status != 200 or not isinstance(step, dict) or not step.get("flow_id"):
        return "", _format_ha_error(status, step, "Could not start Template helper flow")
    flow_id = str(step["flow_id"])
    try:
        if step.get("type") == "menu":
            options = step.get("menu_options")
            if isinstance(options, (list, dict)) and "button" not in options:
                await ha_client.abort_config_flow(flow_id)
                return "", "Home Assistant does not offer a Template Button helper"
            status, step = await ha_client.continue_config_flow(flow_id, {"next_step_id": "button"})
            if status != 200 or not isinstance(step, dict):
                await ha_client.abort_config_flow(flow_id)
                return "", _format_ha_error(status, step, "Could not select Template Button step")
        form = build_button_form_data(
            step.get("data_schema"), name=name, notify_service=notify_service, action=action, device_id=device_id
        )
        status, final = await ha_client.continue_config_flow(flow_id, form)
        if status == 200 and isinstance(final, dict) and final.get("type") == "create_entry":
            result = final.get("result")
            return (str(result.get("entry_id", "")) if isinstance(result, dict) else ""), ""
        await ha_client.abort_config_flow(flow_id)
        return "", _format_ha_error(status, final, "Could not create Home Assistant button")
    except Exception as exc:
        await ha_client.abort_config_flow(flow_id)
        return "", str(exc) or type(exc).__name__


async def _update_button(ha_client: Any, entry_id: str, notify_service: str, action: str, device_id: str) -> str:
    """Refresh an existing button through its options flow. Returns an error, or ''."""
    status, step = await ha_client.start_options_flow(entry_id)
    if status != 200 or not isinstance(step, dict) or not step.get("flow_id"):
        return _format_ha_error(status, step, "Could not open button options flow")
    flow_id = str(step["flow_id"])
    try:
        form = build_button_form_data(
            step.get("data_schema"), name=None, notify_service=notify_service, action=action, device_id=device_id
        )
        status, final = await ha_client.continue_options_flow(flow_id, form)
        if status == 200 and isinstance(final, dict) and final.get("type") == "create_entry":
            return ""
        await ha_client.abort_options_flow(flow_id)
        return _format_ha_error(status, final, "Could not update Home Assistant button")
    except Exception as exc:
        await ha_client.abort_options_flow(flow_id)
        return str(exc) or type(exc).__name__


async def _set_disabled(ha_client: Any, entity_id: str, disabled: bool) -> str:
    """Disable or enable a button entity in the registry. Returns an error, or ''."""
    ok, result = await ha_client.ws_command(
        {"type": "config/entity_registry/update", "entity_id": entity_id, "disabled_by": "user" if disabled else None}
    )
    return "" if ok else str(result or "Could not update the button in Home Assistant")


async def sync_power_buttons(
    ha_client: Any, config: dict, save_config_fn: Callable[[], None], *, refresh: bool = False
) -> ButtonSyncResult:
    """Make Home Assistant's Prism buttons match the enabled remote commands.

    Creates the missing buttons, enables those of enabled commands and disables
    the others. With `refresh`, every Prism button is also updated (notify
    service and device link), for after a new registration with Home Assistant.
    """
    result = ButtonSyncResult()
    webhook_id = config.get("mobile_app", {}).get("webhook_id", "")
    if not webhook_id:
        return result  # not registered yet: no device or notify service to point at

    wanted = wanted_actions(config)
    stored = stored_entry_ids(config)
    if not wanted and not stored:
        return result  # no command enabled and no button made: nothing to ask Home Assistant

    power_cfg = config.setdefault("power_control", {})
    if stored:
        template_entries = await _template_entry_ids(ha_client)
        buttons = await _buttons_by_entry(ha_client, template_entries) if template_entries is not None else None
        if buttons is None:
            result.errors = {a: "Could not read Home Assistant's helpers" for a in set(wanted) | set(stored)}
            _log(result)
            return result
    else:
        # First buttons: nothing to look up, and a refused creation reports Home Assistant's own error.
        buttons = {}

    device_name = config.get("mobile_app", {}).get("device_name") or _get_device_name()
    services = await ha_client.get_services()
    entities = await ha_client.get_entities()
    notify_service = resolve_notify_service(device_name, services)
    logged_in_entity = await find_logged_in_entity(ha_client, webhook_id, device_name, entities)
    device_id = await find_device_id(ha_client, logged_in_entity)

    kept: dict[str, str] = {}
    for action in POWER_ACTIONS:
        entry_id = stored.get(action, "")
        button = buttons.get(entry_id)
        if entry_id and button is None:
            # Deleted in Home Assistant, or not a lone Template button: forget it, never touch it.
            logger.info(f"[PowerButtons] Button for '{action}' is gone from Home Assistant")
        if button is not None:
            kept[action] = entry_id
            if refresh:
                _record(
                    result,
                    result.updated,
                    action,
                    await _update_button(ha_client, entry_id, notify_service, action, device_id),
                )
            is_disabled = button.get("disabled_by") is not None
            if (action in wanted) == is_disabled:
                error = await _set_disabled(ha_client, button["entity_id"], not is_disabled)
                _record(result, result.enabled if is_disabled else result.disabled, action, error)
            continue
        if action not in wanted:
            continue
        entry_id, error = await _create_button(
            ha_client, button_name(device_name, action), notify_service, action, device_id
        )
        if error or not entry_id:
            result.errors[action] = error or "Home Assistant returned no config entry"
            continue
        result.created.append(action)
        kept[action] = entry_id

    before = (power_cfg.get(ENTRY_IDS_KEY), power_cfg.get(SYNCED_KEY))
    power_cfg[ENTRY_IDS_KEY] = kept
    if result.errors:
        power_cfg.pop(SYNCED_KEY, None)
    else:
        power_cfg[SYNCED_KEY] = wanted
    if (power_cfg.get(ENTRY_IDS_KEY), power_cfg.get(SYNCED_KEY)) != before:
        save_config_fn()
    _log(result)
    return result


def _record(result: ButtonSyncResult, done: list[str], action: str, error: str):
    if error:
        result.errors[action] = error
    else:
        done.append(action)


def _log(result: ButtonSyncResult):
    # No device name here: prism.log gets shared in bug reports.
    changes = {
        "created": result.created,
        "updated": result.updated,
        "enabled": result.enabled,
        "disabled": result.disabled,
    }
    done = ", ".join(f"{what} {actions}" for what, actions in changes.items() if actions)
    if done:
        logger.info(f"[PowerButtons] {done}")
    for action, error in result.errors.items():
        logger.warning(f"[PowerButtons] Button for '{action}' not synced: {error}")
