"""Home Assistant Supervisor service discovery for the authenticated panel."""

import http.client
import json
import os
import re
import urllib.error
import urllib.request


_SERVICES_URL = "http://supervisor/core/api/services"
_SELF_INFO_URL = "http://supervisor/addons/self/info"
_SERVICE_NAME = re.compile(r"mobile_app_[A-Za-z0-9_]{1,80}\Z")
_FULL_SERVICE_NAME = re.compile(r"notify\.mobile_app_[A-Za-z0-9_]{1,80}\Z")
_REFERENCE = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_PANEL_BASE = re.compile(r"/([A-Za-z0-9_.-]{1,120})/?\Z")
_APP_PANEL_BASE = re.compile(r"/app/([A-Za-z0-9_.-]{1,120})/?\Z")
_LEGACY_INGRESS_BASE = re.compile(
    r"/hassio/ingress/([A-Za-z0-9_.-]{1,120})/?\Z"
)
_LOCAL_IMAGE = re.compile(r"/local/[A-Za-z0-9._/-]{1,160}\.(?:png|jpg|jpeg|webp)\Z", re.IGNORECASE)
_ADDON_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}\Z")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]{1,4096}={0,4}\Z")
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_INGRESS_BASE = "/boomyers_mystery_phone"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener():
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect()
    )


def _discovery_unavailable(reason):
    return {
        "available": False,
        "services": [],
        "reason": reason,
        "message": "Home Assistant could not provide its mobile services.",
        "next_action": "Enter the mobile notification service name yourself, or check the add-on connection.",
    }


def _supervisor_token():
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    return token if _TOKEN.fullmatch(token) else None


def validate_ingress_base(ingress_base):
    """Validate a fixed Home Assistant panel path and return its canonical form."""
    if not isinstance(ingress_base, str) or ".." in ingress_base:
        raise ValueError("A valid Home Assistant panel path is required.")
    legacy = _LEGACY_INGRESS_BASE.fullmatch(ingress_base)
    if legacy and legacy.group(1) != ".":
        return f"/hassio/ingress/{legacy.group(1)}/"
    app_panel = _APP_PANEL_BASE.fullmatch(ingress_base)
    if app_panel and app_panel.group(1) != ".":
        return f"/app/{app_panel.group(1)}"
    panel = _PANEL_BASE.fullmatch(ingress_base)
    if panel and panel.group(1) != ".":
        return f"/{panel.group(1)}"
    raise ValueError("A valid Home Assistant panel path is required.")


def discover_addon_ingress_base():
    """Best-effort fixed ingress path from Supervisor's add-on self endpoint."""
    token = _supervisor_token()
    if not token:
        return {
            "available": False,
            "ingress_base": None,
            "reason": "supervisor_token_unavailable",
            "next_action": "Use the fixed ingress path shown in your Home Assistant address bar.",
        }
    request = urllib.request.Request(
        _SELF_INFO_URL,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with _opener().open(request, timeout=5) as response:
            data = response.read(64 * 1024 + 1)
        if len(data) > 64 * 1024:
            raise ValueError("Add-on response exceeds the size limit.")
        value = json.loads(data)
        addon = value.get("data") if isinstance(value, dict) else None
        slug = addon.get("slug") if isinstance(addon, dict) else None
        if not isinstance(slug, str) or not _ADDON_SLUG.fullmatch(slug):
            raise ValueError("Supervisor returned an invalid add-on slug.")
    except urllib.error.HTTPError:
        return {"available": False, "ingress_base": None, "reason": "supervisor_rejected_request", "next_action": "Use the fixed ingress path shown in your Home Assistant address bar."}
    except (ValueError, UnicodeError):
        return {"available": False, "ingress_base": None, "reason": "invalid_addon_response", "next_action": "Use the fixed ingress path shown in your Home Assistant address bar."}
    except (OSError, http.client.HTTPException, urllib.error.URLError):
        return {"available": False, "ingress_base": None, "reason": "supervisor_connection_failed", "next_action": "Use the fixed ingress path shown in your Home Assistant address bar."}
    return {
        "available": True,
        "ingress_base": f"/{slug}",
        "reason": None,
        "next_action": "Use the fixed sidebar panel path; do not enter a temporary session link.",
    }


def discover_mobile_services():
    """Return service names, or a safe manual-entry fallback without credentials."""
    token = _supervisor_token()
    if token is None:
        if not os.environ.get("SUPERVISOR_TOKEN", ""):
            return _discovery_unavailable("supervisor_token_unavailable")
        return _discovery_unavailable("supervisor_token_invalid")
    request = urllib.request.Request(
        _SERVICES_URL,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with _opener().open(request, timeout=5) as response:
            data = response.read(_MAX_RESPONSE_BYTES + 1)
            if len(data) > _MAX_RESPONSE_BYTES:
                raise ValueError("Service response exceeds the size limit.")
        domains = json.loads(data)
        if not isinstance(domains, list):
            raise ValueError("Service response is not a list.")
        names = set()
        for domain in domains:
            if not isinstance(domain, dict):
                raise ValueError("Service response contains an invalid domain.")
            if domain.get("domain") != "notify":
                continue
            services = domain.get("services")
            if not isinstance(services, dict):
                raise ValueError("Notification service list is invalid.")
            names.update(
                f"notify.{name}"
                for name in services
                if isinstance(name, str) and _SERVICE_NAME.fullmatch(name)
            )
    except urllib.error.HTTPError:
        return _discovery_unavailable("supervisor_rejected_request")
    except (ValueError, UnicodeError):
        return _discovery_unavailable("invalid_services_response")
    except (OSError, http.client.HTTPException, urllib.error.URLError):
        return _discovery_unavailable("supervisor_connection_failed")
    return {
        "available": True,
        "services": sorted(names),
        "message": "Mobile notification services are available.",
        "next_action": "Choose a service, or enter its name yourself.",
    }


def validate_local_image_url(image_url):
    if image_url in (None, ""):
        return None
    if (
        not isinstance(image_url, str)
        or not _LOCAL_IMAGE.fullmatch(image_url)
        or any(part in {".", ".."} for part in image_url.split("/"))
    ):
        raise ValueError("Use a Home Assistant /local image path ending in PNG, JPG, JPEG, or WEBP.")
    return image_url


def special_notification_payload(
    reference, *, ingress_base, image_url=None
):
    """Build a spoiler-free notification for an already reserved incoming call."""
    if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
        raise ValueError("A valid incoming-call reference is required.")
    ingress_base = validate_ingress_base(ingress_base)
    image_url = validate_local_image_url(image_url)
    call_url = f"{ingress_base}?notification_ref={reference}"
    payload = {
        "title": "BooMyers Manor",
        "message": "Incoming call.",
        "data": {
            "ttl": 0,
            "priority": "high",
            "channel": "boomyers_incoming_call",
            "importance": "high",
            "color": "#bb9561",
            "notification_icon": "mdi:phone-classic",
            "sticky": True,
            "tag": "boomyers_special_call",
            "clickAction": call_url,
            "actions": [
                {"action": "URI", "title": "Answer", "uri": call_url},
                {
                    "action": "URI",
                    "title": "Decline",
                    "uri": f"{call_url}&action=decline",
                },
            ],
        },
    }
    if image_url:
        payload["data"]["icon_url"] = image_url
    return payload


def _send_service_payload(service, payload, token):
    request = urllib.request.Request(
        "http://supervisor/core/api/services/notify/"
        + service.removeprefix("notify."),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with _opener().open(request, timeout=5) as response:
            if not 200 <= response.status < 300:
                status = response.status
                outcome = "rejected" if 400 <= status < 500 and status != 408 else "uncertain"
                return outcome, f"http_{status}"
    except urllib.error.HTTPError as error:
        outcome = (
            "rejected" if 400 <= error.code < 500 and error.code != 408
            else "uncertain"
        )
        return outcome, f"http_{error.code}"
    except (OSError, http.client.HTTPException, urllib.error.URLError) as error:
        return "uncertain", type(error).__name__
    return "accepted", None


def send_special_notification(
    service, reference, *, ingress_base, wake_screen=False, image_url=None
):
    """Send once; never infer device delivery or repeat an uncertain request."""
    if not isinstance(service, str) or not _FULL_SERVICE_NAME.fullmatch(service):
        raise ValueError("Enter a valid notify.mobile_app_* service name.")
    if type(wake_screen) is not bool:
        raise ValueError("The wake-screen choice must be on or off.")
    payload = special_notification_payload(
        reference, ingress_base=ingress_base, image_url=image_url
    )
    token = _supervisor_token()
    if token is None:
        raw_token = os.environ.get("SUPERVISOR_TOKEN", "")
        return {
            "notification": "not_sent",
            "notification_diagnostic": (
                "supervisor_token_invalid" if raw_token else "supervisor_token_unavailable"
            ),
            "wake_screen": "not_sent",
            "wake_screen_diagnostic": None,
            "next_action": "Check the add-on's Home Assistant connection before requesting a new call.",
        }
    notification, notification_diagnostic = _send_service_payload(
        service, payload, token
    )
    wake = "not_requested"
    wake_diagnostic = None
    if wake_screen and notification == "accepted":
        wake, wake_diagnostic = _send_service_payload(
            service,
            {
                "message": "command_webview",
                "data": {
                    "command": payload["data"]["clickAction"],
                    "ttl": 0,
                    "priority": "high",
                },
            },
            token,
        )
    elif wake_screen:
        wake = "not_sent"
    if notification == "accepted" and wake in {"accepted", "not_requested"}:
        next_action = "Check the phone; Home Assistant acceptance does not confirm delivery or playback."
    else:
        next_action = "Check the phone and Home Assistant before trying again; the previous request may have arrived."
    return {
        "notification": notification,
        "notification_diagnostic": notification_diagnostic,
        "wake_screen": wake,
        "wake_screen_diagnostic": wake_diagnostic,
        "next_action": next_action,
    }


def clear_special_notification(service):
    """Clear the sticky notification once without sending another call."""
    if not isinstance(service, str) or not _FULL_SERVICE_NAME.fullmatch(service):
        raise ValueError("Enter a valid notify.mobile_app_* service name.")
    token = _supervisor_token()
    if token is None:
        return "not_sent", "supervisor_token_unavailable" if not os.environ.get("SUPERVISOR_TOKEN", "") else "supervisor_token_invalid"
    return _send_service_payload(
        service,
        {"message": "clear_notification", "data": {"tag": "boomyers_special_call"}},
        token,
    )
