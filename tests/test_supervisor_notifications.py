import io
import json
import os
import unittest
import urllib.error
from unittest.mock import Mock, patch

from mystery_phone import supervisor_notifications


class SupervisorDiscoveryTests(unittest.TestCase):
    def test_self_discovery_accepts_digit_leading_addon_slug(self):
        response = io.BytesIO(json.dumps({
            "data": {"slug": "7a3f9c1b_boomyers_mystery_phone"}
        }).encode())
        opener = Mock()
        opener.open.return_value = response
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener",
                return_value=opener,
            ):
                result = supervisor_notifications.discover_addon_ingress_base()
        self.assertTrue(result["available"])
        self.assertEqual(
            result["ingress_base"],
            "/7a3f9c1b_boomyers_mystery_phone",
        )
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://supervisor/addons/self/info")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 5)

    def test_self_discovery_falls_back_without_token_or_on_bad_slug(self):
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": ""}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener"
            ) as build_opener:
                result = supervisor_notifications.discover_addon_ingress_base()
        build_opener.assert_not_called()
        self.assertFalse(result["available"])
        self.assertIsNone(result["ingress_base"])

        opener = Mock()
        opener.open.return_value = io.BytesIO(
            b'{"data":{"slug":"../private"}}'
        )
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener",
                return_value=opener,
            ):
                result = supervisor_notifications.discover_addon_ingress_base()
        self.assertFalse(result["available"])
        self.assertIsNone(result["ingress_base"])

    def test_discovers_only_valid_mobile_services(self):
        response = io.BytesIO(json.dumps([
            {"domain": "light", "services": {"mobile_app_not_a_notify_service": {}}},
            {"domain": "notify", "services": {
                "mobile_app_second": {},
                "mobile_app_first": {},
                "mobile_app_": {},
                "mobile_app_bad/name": {},
                "persistent_notification": {},
            }},
        ]).encode())
        opener = Mock()
        opener.open.return_value = response
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener",
                return_value=opener,
            ):
                result = supervisor_notifications.discover_mobile_services()
        self.assertTrue(result["available"])
        self.assertEqual(
            result["services"],
            ["notify.mobile_app_first", "notify.mobile_app_second"],
        )
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://supervisor/core/api/services")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 5)
        self.assertNotIn("test-token", json.dumps(result))

    def test_missing_supervisor_token_falls_back_without_network_access(self):
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": ""}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener"
            ) as build_opener:
                result = supervisor_notifications.discover_mobile_services()
        build_opener.assert_not_called()
        self.assertFalse(result["available"])
        self.assertEqual(result["services"], [])
        self.assertIn("yourself", result["next_action"])

    def test_invalid_supervisor_token_is_never_used_or_disclosed(self):
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "secret\ninvalid"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener"
            ) as build_opener:
                result = supervisor_notifications.discover_mobile_services()
                sent = supervisor_notifications.send_special_notification(
                    "notify.mobile_app_example", "a" * 43,
                    ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                )
        build_opener.assert_not_called()
        self.assertEqual(result["reason"], "supervisor_token_invalid")
        self.assertEqual(sent["notification_diagnostic"], "supervisor_token_invalid")
        self.assertNotIn("secret", json.dumps(result) + json.dumps(sent))

    def test_discovery_failures_return_a_secret_safe_manual_fallback(self):
        cases = [
            urllib.error.URLError("failure mentioning secret-token"),
            TimeoutError("failure mentioning secret-token"),
            b'{"error": "secret-token"}',
            b'not-json-secret-token',
            b"x" * (supervisor_notifications._MAX_RESPONSE_BYTES + 1),
        ]
        for case in cases:
            with self.subTest(case=type(case).__name__):
                opener = Mock()
                if isinstance(case, Exception):
                    opener.open.side_effect = case
                else:
                    opener.open.return_value = io.BytesIO(case)
                with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "secret-token"}):
                    with patch.object(
                        supervisor_notifications.urllib.request, "build_opener",
                        return_value=opener,
                    ):
                        result = supervisor_notifications.discover_mobile_services()
                self.assertFalse(result["available"])
                self.assertEqual(result["services"], [])
                self.assertIn("yourself", result["next_action"])
                self.assertNotIn("secret-token", json.dumps(result))
                opener.open.assert_called_once()

    def test_supervisor_redirects_do_not_forward_authorization(self):
        handler = supervisor_notifications._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "http://elsewhere/"))


class SupervisorNotificationTests(unittest.TestCase):
    def test_default_panel_path_uses_the_modern_sidebar_slug(self):
        self.assertEqual(
            supervisor_notifications.DEFAULT_INGRESS_BASE,
            "/boomyers_mystery_phone",
        )
        payload = supervisor_notifications.special_notification_payload(
            "a" * 43,
            ingress_base=supervisor_notifications.DEFAULT_INGRESS_BASE,
        )
        self.assertEqual(
            payload["data"]["clickAction"],
            f"/boomyers_mystery_phone?notification_ref={'a' * 43}",
        )

    def test_payload_is_high_priority_spoiler_free_and_uses_same_ingress(self):
        reference = "a" * 43
        ingress = "/hassio/ingress/7a3f9c1b_boomyers/"
        payload = supervisor_notifications.special_notification_payload(
            reference, ingress_base=ingress
        )
        data = payload["data"]
        self.assertEqual(payload["title"], "BooMyers Manor")
        self.assertEqual(payload["message"], "Incoming call.")
        self.assertNotIn("subject", data)
        self.assertEqual(data["color"], "#bb9561")
        self.assertEqual(data["ttl"], 0)
        self.assertEqual(data["priority"], "high")
        self.assertEqual(data["channel"], "boomyers_incoming_call")
        self.assertEqual(data["importance"], "high")
        self.assertEqual(data["notification_icon"], "mdi:phone-classic")
        self.assertIs(data["sticky"], True)
        self.assertEqual(data["tag"], "boomyers_special_call")
        self.assertEqual(
            data["clickAction"],
            f"{ingress}?notification_ref={reference}",
        )
        self.assertEqual(data["actions"], [
            {"action": "URI", "title": "Answer", "uri": data["clickAction"]},
            {
                "action": "URI",
                "title": "Decline",
                "uri": f"{data['clickAction']}&action=decline",
            },
        ])
        self.assertNotIn("icon_url", data)
        self.assertNotIn("image", data)
        self.assertNotIn("adventure", json.dumps(payload).lower())

    def test_fixed_panel_paths_are_normalized_and_legacy_paths_are_preserved(self):
        reference = "a" * 43
        paths = (
            ("/7a3f9c1b_boomyers_mystery_phone", "/7a3f9c1b_boomyers_mystery_phone"),
            ("/7a3f9c1b_boomyers_mystery_phone/", "/7a3f9c1b_boomyers_mystery_phone"),
            ("/app/boomyers", "/app/boomyers"),
            ("/app/boomyers/", "/app/boomyers"),
            (
                "/hassio/ingress/boomyers/",
                "/hassio/ingress/boomyers/",
            ),
            (
                "/hassio/ingress/boomyers",
                "/hassio/ingress/boomyers/",
            ),
        )
        for path, expected in paths:
            with self.subTest(path=path):
                self.assertEqual(
                    supervisor_notifications.validate_ingress_base(path),
                    expected,
                )
                payload = supervisor_notifications.special_notification_payload(
                    reference, ingress_base=path
                )
                self.assertEqual(
                    payload["data"]["clickAction"],
                    f"{expected}?notification_ref={reference}",
                )

    def test_local_image_path_is_optional_and_strictly_validated(self):
        for path in (
            "/local/boomyers-emblem.png",
            "/local/nested/call-image.webp",
            "/local/call_24.jpeg",
        ):
            with self.subTest(path=path):
                payload = supervisor_notifications.special_notification_payload(
                    "a" * 43,
                    ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                    image_url=path,
                )
                self.assertEqual(payload["data"]["icon_url"], path)
                self.assertNotIn("image", payload["data"])
        for path in (
            "https://example.test/emblem.png",
            "/hassio/ingress/7a3f9c1b_boomyers/special-call-emblem.png",
            "/local/../secret.png",
            "/local/emblem.svg",
            "/local/" + "a" * 161 + ".png",
        ):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    supervisor_notifications.validate_local_image_url(path)

    def test_invalid_reference_and_ingress_path_are_rejected(self):
        for reference, base in (
            ("short", supervisor_notifications.DEFAULT_INGRESS_BASE),
            ("a" * 43, "https://example.test/"),
            ("a" * 43, "http://example.test/"),
            ("a" * 43, "/api/hassio_ingress/session-token/"),
            ("a" * 43, "/hassio/ingress/boomyers/?unsafe=1"),
            ("a" * 43, "/panel#fragment"),
            ("a" * 43, "/panel with-space"),
            ("a" * 43, "/panel/../other"),
            ("a" * 43, "/.."),
        ):
            with self.subTest(reference=reference, base=base):
                with self.assertRaises(ValueError):
                    supervisor_notifications.special_notification_payload(
                        reference, ingress_base=base
                    )

    def test_notification_and_optional_wake_are_sent_once_each(self):
        response = Mock(status=200)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "secret-token"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener",
                return_value=opener,
            ):
                result = supervisor_notifications.send_special_notification(
                    "notify.mobile_app_example", "a" * 43,
                    ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                    wake_screen=True,
                )
        self.assertEqual(result["notification"], "accepted")
        self.assertEqual(result["wake_screen"], "accepted")
        self.assertIn("does not confirm", result["next_action"])
        self.assertEqual(opener.open.call_count, 2)
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertTrue(all(
            request.full_url == "http://supervisor/core/api/services/notify/mobile_app_example"
            and request.get_header("Authorization") == "Bearer secret-token"
            for request in requests
        ))
        notification = json.loads(requests[0].data)
        wake = json.loads(requests[1].data)
        self.assertEqual(wake["message"], "command_webview")
        self.assertEqual(wake["data"]["command"], notification["data"]["clickAction"])
        self.assertEqual(wake["data"]["ttl"], 0)
        self.assertEqual(wake["data"]["priority"], "high")
        self.assertNotIn("secret-token", json.dumps(result))

    def test_uncertain_notification_is_not_retried_and_does_not_wake(self):
        opener = Mock()
        opener.open.side_effect = TimeoutError("secret-token")
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "secret-token"}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener",
                return_value=opener,
            ):
                result = supervisor_notifications.send_special_notification(
                    "notify.mobile_app_example", "a" * 43,
                    ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                    wake_screen=True,
                )
        self.assertEqual(result["notification"], "uncertain")
        self.assertEqual(result["notification_diagnostic"], "TimeoutError")
        self.assertEqual(result["wake_screen"], "not_sent")
        self.assertIn("may have arrived", result["next_action"])
        self.assertNotIn("secret-token", json.dumps(result))
        opener.open.assert_called_once()

    def test_gateway_timeouts_are_uncertain_and_never_resent(self):
        for status in (408, 504):
            with self.subTest(status=status):
                opener = Mock()
                opener.open.side_effect = urllib.error.HTTPError(
                    "http://supervisor/core/api/services/notify/mobile_app_example",
                    status, "not for display", {}, None,
                )
                with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "secret-token"}):
                    with patch.object(
                        supervisor_notifications.urllib.request, "build_opener",
                        return_value=opener,
                    ):
                        result = supervisor_notifications.send_special_notification(
                            "notify.mobile_app_example", "a" * 43,
                            ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                            wake_screen=True,
                        )
                self.assertEqual(result["notification"], "uncertain")
                self.assertEqual(result["notification_diagnostic"], f"http_{status}")
                self.assertEqual(result["wake_screen"], "not_sent")
                opener.open.assert_called_once()

    def test_missing_token_and_invalid_service_do_not_send(self):
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": ""}):
            with patch.object(
                supervisor_notifications.urllib.request, "build_opener"
            ) as build_opener:
                result = supervisor_notifications.send_special_notification(
                    "notify.mobile_app_example", "a" * 43,
                    ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                )
                self.assertEqual(result["notification"], "not_sent")
                with self.assertRaises(ValueError):
                    supervisor_notifications.send_special_notification(
                        "notify.other/../../service", "a" * 43,
                        ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
                    )
                build_opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
