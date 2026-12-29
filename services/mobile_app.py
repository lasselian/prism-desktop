"""
Mobile App Integration for Prism Desktop
Registers Prism as an HA mobile app to expose a native notify service.
"""

import asyncio
import platform
import socket
import uuid
import logging
import aiohttp
import psutil
from typing import Callable, Optional

from core.build_info import APP_VERSION
from services import system_sensors

APP_DISPLAY_NAME = 'Prism Desktop'

psutil.cpu_percent(interval=None)  # prime baseline; first real call always returns 0.0 otherwise

logger = logging.getLogger(__name__)

# Prism's app identifier (stable — must not change between versions)
APP_ID = "io.prism.desktop"

# Sensors exposed under the Prism Desktop device in HA.
# To add a new sensor: append a dict here — no other changes needed.
SENSORS = [
    {
        "type": "sensor",
        "unique_id": "logged_in",
        "name": "Logged In",
        "icon": "mdi:account-check",
        "state": "logged-out",  # initial/default state sent at registration — not a mutable field
    },
    {
        "type": "sensor",
        "unique_id": "cpu_usage",
        "name": "CPU Usage",
        "icon": "mdi:cpu-64-bit",
        "state": 0,
        "unit_of_measurement": "%",
        "state_class": "measurement",
    },
    {
        "type": "sensor",
        "unique_id": "ram_usage",
        "name": "RAM Usage",
        "icon": "mdi:memory",
        "state": 0,
        "unit_of_measurement": "%",
        "state_class": "measurement",
    },
    *system_sensors.SENSOR_DEFS,
]


def get_system_metrics() -> dict:
    """Return current CPU and RAM usage as percentages."""
    return {
        "cpu_usage": round(psutil.cpu_percent(interval=None), 1),
        "ram_usage": round(psutil.virtual_memory().percent, 1),
    }


APP_NAME = APP_DISPLAY_NAME
MANUFACTURER = "lasselian"
MODEL = APP_DISPLAY_NAME
OS_VERSION = platform.version()


def _get_device_name() -> str:
    """Return a human-readable device name based on hostname."""
    try:
        return socket.gethostname()
    except OSError:
        return APP_DISPLAY_NAME


def _get_or_create_device_id(config: dict) -> str:
    """Return a stable device ID, creating one if absent."""
    mobile_app_cfg = config.setdefault("mobile_app", {})
    device_id = mobile_app_cfg.get("device_id", "")
    if not device_id:
        device_id = str(uuid.uuid4()).replace("-", "")
        mobile_app_cfg["device_id"] = device_id
    return device_id


async def register_mobile_app(
    ha_url: str,
    ha_token: str,
    config: dict,
    save_config_fn,
) -> Optional[str]:
    """
    Register Prism as a Mobile App with Home Assistant if not already done.

    Returns the webhook_id on success, or None on failure.
    Saves the webhook_id into config['mobile_app']['webhook_id'] via save_config_fn.
    """
    mobile_app_cfg = config.setdefault("mobile_app", {})

    # Already registered — verify the webhook is still valid on HA side
    existing_webhook_id = mobile_app_cfg.get("webhook_id", "")
    if existing_webhook_id:
        logger.info(f"[MobileApp] Already registered (webhook_id={existing_webhook_id[:8]}...)")
        still_valid = await _update_registration(ha_url, existing_webhook_id)
        if still_valid:
            return existing_webhook_id
        # Webhook is dead (device deleted in HA) — clear and re-register below
        logger.warning("[MobileApp] Registration lost — HA no longer recognises this webhook. Re-registering...")
        mobile_app_cfg.pop("webhook_id", None)
        save_config_fn()

    if not ha_url or not ha_token:
        logger.warning("[MobileApp] Missing HA URL or token — skipping registration")
        return None

    device_id = _get_or_create_device_id(config)
    device_name = _get_device_name()

    payload = {
        "device_id": device_id,
        "app_id": APP_ID,
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "device_name": device_name,
        "manufacturer": MANUFACTURER,
        "model": MODEL,
        "os_name": platform.system(),
        "os_version": OS_VERSION,
        "supports_encryption": False,
        # Required: tells HA to create notify.mobile_app_* and enable WS delivery
        "app_data": {
            "push_websocket_channel": True,
        },
    }

    headers = {
        "Authorization": f"Bearer {ha_token}",
        "Content-Type": "application/json",
    }

    url = ha_url.rstrip("/") + "/api/mobile_app/registrations"

    try:
        async with (
            aiohttp.ClientSession(headers=headers) as session,
            session.post(url, json=payload, timeout=10) as response,
        ):
            if response.status in (200, 201):
                data = await response.json()
                webhook_id = data.get("webhook_id", "")
                if webhook_id:
                    mobile_app_cfg["webhook_id"] = webhook_id
                    mobile_app_cfg["device_id"] = device_id
                    mobile_app_cfg["device_name"] = device_name
                    save_config_fn()
                    logger.info(
                        f"[MobileApp] Registered successfully as '{device_name}' (webhook_id={webhook_id[:8]}...)"
                    )
                    return webhook_id
                else:
                    logger.error("[MobileApp] Registration response missing webhook_id")
                    return None
            elif response.status == 409:
                # Already registered — HA returned conflict
                # We lost our local webhook_id. Reset and re-register on next start.
                logger.warning(
                    "[MobileApp] HA reports device already registered (409). "
                    "Clearing local registration and will retry on next startup."
                )
                mobile_app_cfg.pop("webhook_id", None)
                save_config_fn()
                return None
            else:
                text = await response.text()
                logger.error(f"[MobileApp] Registration failed: HTTP {response.status} — {text}")
                return None
    except asyncio.TimeoutError:
        logger.error("[MobileApp] Registration timed out")
        return None
    except Exception:
        logger.exception("[MobileApp] Registration error")
        return None


async def send_location_update(ha_url: str, webhook_id: str, location: dict) -> bool:
    """
    POST an update_location action to the HA mobile app webhook.

    location should be: {"gps": [lat, lon], "gps_accuracy": metres}
    The webhook endpoint is unauthenticated — no Authorization header needed.
    Returns True on success (HTTP 200/201).
    """
    url = ha_url.rstrip("/") + f"/api/webhook/{webhook_id}"
    payload = {"type": "update_location", "data": location}
    try:
        async with aiohttp.ClientSession() as session, session.post(url, json=payload, timeout=10) as response:
            if response.status in (200, 201):
                logger.info("[MobileApp] Location update sent successfully")
                return True
            else:
                logger.warning(f"[MobileApp] Location update returned HTTP {response.status}")
                return False
    except asyncio.TimeoutError:
        logger.warning("[MobileApp] Location update timed out")
        return False
    except Exception as e:
        logger.warning(f"[MobileApp] Location update error: {e}")
        return False


def build_notification_action_event_data(
    action: str,
    action_data: Optional[dict],
    device_id: str,
    device_name: str,
) -> dict:
    """Build event_data for a mobile_app_notification_action event.

    Merges the notification's shared action_data (if any) with the clicked
    action id and device identity; reserved keys win over action_data collisions.
    """
    event_data = dict(action_data) if isinstance(action_data, dict) else {}
    event_data.update(
        {
            "action": action,
            "device_id": device_id,
            "device_name": device_name,
        }
    )
    return event_data


async def fire_notification_action_event(ha_url: str, webhook_id: str, event_data: dict) -> bool:
    """
    POST a fire_event action to the HA mobile app webhook so HA fires a
    mobile_app_notification_action event — same contract as the companion apps,
    so existing actionable-notification automations work unchanged.
    Returns True on success (HTTP 200/201).
    """
    url = ha_url.rstrip("/") + f"/api/webhook/{webhook_id}"
    payload = {
        "type": "fire_event",
        "data": {
            "event_type": "mobile_app_notification_action",
            "event_data": event_data,
        },
    }
    try:
        async with aiohttp.ClientSession() as session, session.post(url, json=payload, timeout=10) as response:
            if response.status in (200, 201):
                logger.info(f"[MobileApp] Notification action '{event_data.get('action')}' sent")
                return True
            else:
                logger.warning(f"[MobileApp] Notification action returned HTTP {response.status}")
                return False
    except asyncio.TimeoutError:
        logger.warning("[MobileApp] Notification action event timed out")
        return False
    except Exception as e:
        logger.warning(f"[MobileApp] Notification action event error: {e}")
        return False


async def register_sensors(ha_url: str, webhook_id: str, current_states: Optional[Callable[[], dict]] = None) -> None:
    """
    Register all sensors in SENSORS with the HA mobile app webhook.
    HA accepts re-registration, but it takes the state sent with it:
    `current_states` returns {unique_id: value} for whatever must not fall back to
    its default. It is called right before each request, as a state can change meanwhile.
    """
    url = ha_url.rstrip("/") + f"/api/webhook/{webhook_id}"
    # Hardware/OS-dependent sensors are only registered if this machine can read
    # them (e.g. no battery sensors on a desktop). The probe reading doubles as
    # the initial state.
    optional_ids = [s["unique_id"] for s in SENSORS if s["unique_id"] in system_sensors.COLLECTORS]
    probed = await asyncio.get_running_loop().run_in_executor(None, system_sensors.collect, optional_ids)
    try:
        async with aiohttp.ClientSession() as session:
            for sensor in SENSORS:
                uid = sensor["unique_id"]
                states = current_states() if current_states else {}
                if uid in system_sensors.COLLECTORS:
                    if uid not in probed:
                        logger.info(f"[MobileApp] Sensor '{uid}' not available on this machine — skipping")
                        continue
                    sensor = {**sensor, "state": probed[uid]}
                if uid in states:
                    sensor = {**sensor, "state": states[uid]}
                payload = {"type": "register_sensor", "data": sensor}
                async with session.post(url, json=payload, timeout=10) as resp:
                    if resp.status in (200, 201):
                        logger.info(f"[MobileApp] Sensor '{sensor['unique_id']}' registered (HTTP {resp.status})")
                    else:
                        logger.warning(
                            f"[MobileApp] Sensor '{sensor['unique_id']}' registration returned HTTP {resp.status}"
                        )
    except Exception as e:
        logger.warning(f"[MobileApp] Sensor registration error (non-critical): {e}")


def build_sensor_state_payload(states: dict) -> list:
    """Build the 'data' list for an update_sensor_states webhook call from a {unique_id: value} dict."""
    sensor_type_map = {s["unique_id"]: s["type"] for s in SENSORS}
    return [
        {"type": sensor_type_map[uid], "unique_id": uid, "state": val}
        for uid, val in states.items()
        if uid in sensor_type_map
    ]


async def update_sensor_states(ha_url: str, webhook_id: str, states: dict) -> bool:
    """
    Push sensor state updates to HA.

    states: {unique_id: new_state_value}, e.g. {"logged_in": True}
    Returns True on success.
    """
    data = build_sensor_state_payload(states)
    if not data:
        return False

    url = ha_url.rstrip("/") + f"/api/webhook/{webhook_id}"
    payload = {"type": "update_sensor_states", "data": data}
    try:
        async with aiohttp.ClientSession() as session, session.post(url, json=payload, timeout=10) as resp:
            if resp.status in (200, 201):
                logger.debug(f"[MobileApp] Sensor states updated: {states}")
                return True
            else:
                logger.warning(f"[MobileApp] Sensor state update returned HTTP {resp.status}")
                return False
    except Exception as e:
        logger.warning(f"[MobileApp] Sensor state update error: {e}")
        return False


async def _update_registration(ha_url: str, webhook_id: str) -> bool:
    """
    Update an existing mobile app registration via the webhook POST endpoint
    to ensure push_websocket_channel is enabled (required for notify service creation).

    Returns True if the webhook is still valid, False if HA no longer
    recognises it (device was deleted → 404/410/etc.).
    """
    url = ha_url.rstrip("/") + f"/api/webhook/{webhook_id}"
    payload = {
        "type": "update_registration",
        "data": {
            "app_version": APP_VERSION,
            "device_name": _get_device_name(),
            "manufacturer": MANUFACTURER,
            "model": MODEL,
            "os_version": OS_VERSION,
            "app_data": {
                "push_websocket_channel": True,
            },
        },
    }
    try:
        async with aiohttp.ClientSession() as session, session.post(url, json=payload, timeout=10) as response:
            if response.status in (200, 201):
                logger.info("[MobileApp] Registration updated (push_websocket_channel=True)")
                return True
            elif response.status in (404, 410):
                logger.warning(f"[MobileApp] Webhook gone (HTTP {response.status})")
                return False
            else:
                # Other errors (e.g. 500) — assume still valid, don't wipe registration
                logger.warning(f"[MobileApp] Registration update returned HTTP {response.status}")
                return True
    except Exception as e:
        # Network error — don't assume the registration is lost
        logger.warning(f"[MobileApp] Registration update error (non-critical): {e}")
        return True
