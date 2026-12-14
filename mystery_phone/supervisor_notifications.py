"""Home Assistant Supervisor service discovery for the authenticated panel."""

import http.client
import json
import os
import re
import urllib.error
import urllib.request


_SERVICES_URL = "http://supervisor/core/api/services"
_SERVICE_NAME = re.compile(r"mobile_app_[A-Za-z0-9_]{1,80}\Z")
_FULL_SERVICE_NAME = re.compile(r"notify\.mobile_app_[A-Za-z0-9_]{1,80}\Z")
_REFERENCE = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_INGRESS_BASE = re.compile(r"/hassio/ingress/[a-z][a-z0-9_-]{1,63}/\Z")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]{1,4096}={0,4}\Z")
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_INGRESS_BASE = "/hassio/ingress/boomyers_mystery_phone/"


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


def discover_mobile_services():
    """Return service names, or a safe manual-entry fallback without credentials."""
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    if not token:
        return _discovery_unavailable("supervisor_token_unavailable")
    if not _TOKEN.fullmatch(token):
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


def special_notification_payload(reference, *, ingress_base=DEFAULT_INGRESS_BASE):
    """Build a spoiler-free notification for an already reserved incoming call."""
    if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
        raise ValueError("A valid incoming-call reference is required.")
    if not isinstance(ingress_base, str) or not _INGRESS_BASE.fullmatch(ingress_base):
        raise ValueError("A valid Home Assistant ingress panel path is required.")
    call_url = f"{ingress_base}?notification_ref={reference}"
    emblem_url = f"{ingress_base}special-call-emblem.png"
    return {
        "title": "BooMyers Manor Exchange",
        "message": "There is an incoming call.",
        "data": {
            "ttl": 0,
            "priority": "high",
            "channel": "boomyers_incoming_call",
            "importance": "high",
            "sticky": True,
            "tag": "boomyers_special_call",
            "icon_url": emblem_url,
            "image": emblem_url,
            "clickAction": call_url,
            "actions": [{"action": "URI", "title": "Answer Call", "uri": call_url}],
        },
    }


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
    service, reference, *, ingress_base=DEFAULT_INGRESS_BASE, wake_screen=False
):
    """Send once; never infer device delivery or repeat an uncertain request."""
    if not isinstance(service, str) or not _FULL_SERVICE_NAME.fullmatch(service):
        raise ValueError("Enter a valid notify.mobile_app_* service name.")
    if type(wake_screen) is not bool:
        raise ValueError("The wake-screen choice must be on or off.")
    payload = special_notification_payload(reference, ingress_base=ingress_base)
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    if not token or not _TOKEN.fullmatch(token):
        return {
            "notification": "not_sent",
            "notification_diagnostic": (
                "supervisor_token_invalid" if token else "supervisor_token_unavailable"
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
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    if not token or not _TOKEN.fullmatch(token):
        return "not_sent", "supervisor_token_unavailable" if not token else "supervisor_token_invalid"
    return _send_service_payload(
        service,
        {"message": "clear_notification", "data": {"tag": "boomyers_special_call"}},
        token,
    )
