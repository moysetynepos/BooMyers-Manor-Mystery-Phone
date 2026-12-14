import tempfile
import unittest
from pathlib import Path

from mystery_phone import supervisor_notifications
from mystery_phone.delivery import (
    DeliveryConflict,
    DeliveryCoordinator,
    DeliveryJournal,
    MAX_CALLBACK_SECONDS,
)


class FakeClock:
    def __init__(self, value=1000):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class FakeTimer:
    instances = []

    def __init__(self, delay, function, args=()):
        self.delay = delay
        self.function = function
        self.args = args
        self.daemon = False
        self.started = False
        self.cancelled = False
        self.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if self.started and not self.cancelled:
            self.function(*self.args)


class DeliveryJournalTests(unittest.TestCase):
    def setUp(self):
        FakeTimer.instances = []
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.clock = FakeClock()
        self.journal = DeliveryJournal(
            Path(self.temporary_directory.name) / "attempts.json",
            clock=self.clock,
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_scheduled_authorized_delivery_is_rejected(self):
        with self.assertRaisesRegex(DeliveryConflict, "Scheduled delivery is disabled"):
            self.journal.create(
                "123456789012",
                "a" * 32,
                initiation_type="scheduled_authorized",
                destination="physical_telephone",
                destination_extension="8000",
            )
        self.assertEqual(self.journal.all_attempts(), [])

    def create_attempt(
        self,
        job_id="123456789012",
        attempt_id="a" * 32,
        transition_id=None,
        channel_id="PJSIP-origin-1",
    ):
        attempt, created = self.journal.create(job_id, attempt_id, channel_id)
        self.assertTrue(created)
        context = {
            "transition_id": transition_id,
            "case_id": "case-1" if transition_id else None,
            "source_stage": 0 if transition_id else None,
            "current_transition_id": transition_id,
            "current_stage": 0 if transition_id else None,
            "action": "correct_answer" if transition_id else None,
        }
        self.journal.prepare_audio(
            job_id,
            attempt_id,
            context,
            "correct_answer_response" if transition_id else "technical_notification",
            False,
        )
        return self.journal.get(job_id)

    def make_ready_for_origination(self, attempt):
        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        self.journal.begin_webhook_dispatch(
            attempt["job_id"], attempt["attempt_id"]
        )
        self.journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt.get("transition_id"),
            "ready_webhook_accepted",
        )

    def test_operational_failure_context_is_safe_and_persisted_with_fallback_audio(self):
        job_id = "123456789012"
        attempt_id = "c" * 32
        attempt, created = self.journal.create(
            job_id, attempt_id, "PJSIP-origin-failure"
        )
        self.assertTrue(created)
        context = {
            "transition_id": None,
            "case_id": None,
            "source_stage": None,
            "current_transition_id": None,
            "current_stage": None,
            "action": None,
        }
        failure = {
            "processing_stage": "adventure_preparation",
            "failure_category": "quota_limit",
        }

        prepared = self.journal.prepare_audio(
            job_id,
            attempt_id,
            context,
            "technical_notification",
            True,
            operational_failure=failure,
        )
        reopened = DeliveryJournal(self.journal.path, clock=self.clock)

        self.assertEqual(prepared["operational_failure"], failure)
        self.assertEqual(
            reopened.get(job_id)["operational_failure"],
            failure,
        )
        with self.assertRaisesRegex(ValueError, "operational failure context"):
            self.journal.prepare_audio(
                job_id,
                attempt_id,
                context,
                "technical_notification",
                False,
                operational_failure=failure,
            )

    def test_audio_ready_before_hangup_waits_until_caller_disconnect(self):
        attempt = self.create_attempt()
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: True,
            clock=self.clock,
            timer_factory=FakeTimer,
        )

        self.assertFalse(coordinator.consider(attempt["job_id"]))
        self.assertEqual(FakeTimer.instances, [])

        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        self.assertTrue(coordinator.consider(attempt["job_id"]))
        self.assertEqual(FakeTimer.instances[-1].delay, 5)

    def test_disconnect_arriving_before_dial_response_is_attached_to_job(self):
        channel_id = "PJSIP-origin-before-response"
        self.assertIsNone(self.journal.caller_hung_up_by_origin(channel_id))
        self.clock.advance(2)

        attempt, created = self.journal.create(
            "123456789012", "a" * 32, channel_id
        )
        self.assertTrue(created)
        self.assertEqual(attempt["origin_hung_up_at"], 1000)
        self.assertEqual(
            attempt["events"][0],
            {"event": "caller_disconnected", "at": 1000},
        )

        context = {
            "transition_id": None,
            "case_id": None,
            "source_stage": None,
            "current_transition_id": None,
            "current_stage": None,
            "action": None,
        }
        self.journal.prepare_audio(
            attempt["job_id"],
            attempt["attempt_id"],
            context,
            "technical_notification",
            False,
        )
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: True,
            clock=self.clock,
            timer_factory=FakeTimer,
        )

        self.assertTrue(coordinator.consider(attempt["job_id"]))
        self.assertEqual(FakeTimer.instances[-1].delay, 3)
        self.clock.advance(3)
        FakeTimer.instances[-1].fire()
        self.assertEqual(callbacks[0]["job_id"], attempt["job_id"])

    def test_restart_discards_unmatched_origin_hangup_events(self):
        channel_id = "PJSIP-origin-pre-restart"
        self.assertIsNone(self.journal.caller_hung_up_by_origin(channel_id))

        recovered = DeliveryJournal(self.journal.path, clock=self.clock)
        recovered.recover_after_restart()
        attempt, created = recovered.create(
            "123456789012", "a" * 32, channel_id
        )

        self.assertTrue(created)
        self.assertIsNone(attempt["origin_hung_up_at"])

    def test_hangup_before_audio_ready_and_five_second_delay_are_concurrent(self):
        attempt, created = self.journal.create(
            "123456789012", "a" * 32, "PJSIP-origin-1"
        )
        self.assertTrue(created)
        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: True,
            clock=self.clock,
            timer_factory=FakeTimer,
        )
        self.assertFalse(coordinator.consider(attempt["job_id"]))

        context = {
            "transition_id": None,
            "case_id": None,
            "source_stage": None,
            "current_transition_id": None,
            "current_stage": None,
            "action": None,
        }
        self.journal.prepare_audio(
            attempt["job_id"],
            attempt["attempt_id"],
            context,
            "technical_notification",
            False,
        )
        self.assertTrue(coordinator.consider(attempt["job_id"]))
        self.assertEqual(FakeTimer.instances[-1].delay, 5)

        self.clock.advance(4.9)
        FakeTimer.instances[-1].fire()
        self.assertEqual(callbacks, [])
        self.assertAlmostEqual(FakeTimer.instances[-1].delay, 0.1)

        self.clock.advance(0.1)
        FakeTimer.instances[-1].fire()
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(
            self.journal.get(attempt["job_id"])["status"],
            "ready_webhook_dispatching",
        )

    def test_delay_cannot_be_configured_below_five_seconds(self):
        with self.assertRaisesRegex(ValueError, "at least five"):
            DeliveryCoordinator(self.journal, 4, lambda _: None, lambda _: True)
        coordinator = DeliveryCoordinator(
            self.journal, 5, lambda _: None, lambda _: True
        )
        self.assertEqual(coordinator.delay_seconds, 5)

    def test_stale_case_suppresses_callback_before_webhook(self):
        attempt = self.create_attempt(transition_id="b" * 32)
        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: False,
            clock=self.clock,
            timer_factory=FakeTimer,
        )
        self.assertTrue(coordinator.consider(attempt["job_id"]))
        self.clock.advance(5)
        FakeTimer.instances[-1].fire()
        self.assertEqual(callbacks, [])
        self.assertEqual(
            self.journal.get(attempt["job_id"])["status"], "cancelled"
        )

    def test_expired_off_hook_call_never_schedules_a_callback(self):
        attempt = self.create_attempt()
        self.journal.expire_origin(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: True,
            clock=self.clock,
            timer_factory=FakeTimer,
        )
        self.assertFalse(coordinator.consider(attempt["job_id"]))
        self.assertEqual(FakeTimer.instances, [])
        self.assertEqual(
            self.journal.get(attempt["job_id"])["status"], "expired"
        )
        self.assertEqual(callbacks, [])

    def test_duplicate_hangup_cannot_dispatch_another_ready_webhook(self):
        attempt = self.create_attempt()
        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        callbacks = []
        coordinator = DeliveryCoordinator(
            self.journal,
            5,
            callbacks.append,
            lambda current: True,
            clock=self.clock,
            timer_factory=FakeTimer,
        )
        self.assertTrue(coordinator.consider(attempt["job_id"]))
        self.clock.advance(5)
        FakeTimer.instances[-1].fire()
        self.assertEqual(len(callbacks), 1)
        self.journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            None,
            "ready_webhook_accepted",
        )
        self.journal.caller_hung_up(
            attempt["job_id"], attempt["origin_channel_id"]
        )
        self.assertFalse(coordinator.consider(attempt["job_id"]))
        self.assertEqual(len(FakeTimer.instances), 1)

    def test_duplicate_origin_request_returns_existing_attempt(self):
        first, created = self.journal.create(
            "123456789012", "a" * 32, "PJSIP-same-channel"
        )
        duplicate, duplicate_created = self.journal.create(
            "123456789013", "b" * 32, "PJSIP-same-channel"
        )
        self.assertTrue(created)
        self.assertFalse(duplicate_created)
        self.assertEqual(duplicate["job_id"], first["job_id"])
        self.assertEqual(len(self.journal.all_attempts()), 1)

    def test_claim_is_single_use_and_blocks_conflicting_callback(self):
        first = self.create_attempt(transition_id="b" * 32)
        self.make_ready_for_origination(first)
        self.journal.claim_origination(
            first["job_id"], first["attempt_id"], first["transition_id"]
        )
        with self.assertRaises(DeliveryConflict):
            self.journal.claim_origination(
                first["job_id"], first["attempt_id"], first["transition_id"]
            )

        second = self.create_attempt(
            "123456789013",
            "c" * 32,
            transition_id="d" * 32,
            channel_id="PJSIP-origin-2",
        )
        self.make_ready_for_origination(second)
        with self.assertRaisesRegex(DeliveryConflict, "Another callback"):
            self.journal.claim_origination(
                second["job_id"], second["attempt_id"], second["transition_id"]
            )

    def test_delayed_ready_webhook_cannot_claim_after_bounded_window(self):
        attempt = self.create_attempt(transition_id="b" * 32)
        self.make_ready_for_origination(attempt)
        self.clock.advance(MAX_CALLBACK_SECONDS + 1)

        expired = self.journal.expire_unclaimed_callback(
            attempt["job_id"], attempt["attempt_id"], attempt["transition_id"]
        )
        self.assertEqual(expired["status"], "expired")
        with self.assertRaises(DeliveryConflict):
            self.journal.claim_origination(
                attempt["job_id"], attempt["attempt_id"], attempt["transition_id"]
            )
        self.assertEqual(
            self.journal.get(attempt["job_id"])["status"], "expired"
        )

        unexpired_attempt = self.create_attempt(
            "123456789013",
            "c" * 32,
            transition_id="d" * 32,
            channel_id="PJSIP-origin-2",
        )
        self.make_ready_for_origination(unexpired_attempt)
        self.clock.advance(MAX_CALLBACK_SECONDS + 1)
        with self.assertRaisesRegex(DeliveryConflict, "has expired"):
            self.journal.claim_origination(
                unexpired_attempt["job_id"],
                unexpired_attempt["attempt_id"],
                unexpired_attempt["transition_id"],
            )
        self.assertEqual(
            self.journal.get(unexpired_attempt["job_id"])["status"],
            "expired",
        )

    def test_delivery_events_are_idempotent_ordered_and_terminal(self):
        attempt = self.create_attempt(transition_id="b" * 32)
        self.make_ready_for_origination(attempt)
        self.journal.claim_origination(
            attempt["job_id"], attempt["attempt_id"], attempt["transition_id"]
        )
        events = (
            "origination_requested",
            "ringing",
            "answered",
            "playback_started",
            "playback_completed",
        )
        for event in events:
            _, applied = self.journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt["transition_id"],
                event,
            )
            self.assertTrue(applied, event)
        completed, applied = self.journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt["transition_id"],
            "playback_completed",
        )
        self.assertFalse(applied)
        self.assertEqual(completed["status"], "playback_completed")
        stale, applied = self.journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt["transition_id"],
            "ringing",
        )
        self.assertFalse(applied)
        self.assertEqual(stale["status"], "playback_completed")
        stale, applied = self.journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt["transition_id"],
            "playback_interrupted",
        )
        self.assertFalse(applied)
        self.assertEqual(stale["status"], "playback_completed")

    def test_busy_unanswered_unavailable_and_playback_failure_outcomes(self):
        cases = (
            ("busy", "ringing"),
            ("unanswered", "ringing"),
            ("unavailable", "origination_requested"),
            ("unregistered", "origination_requested"),
            ("unreachable", "origination_requested"),
            ("origination_failed", "origination_requested"),
            ("playback_failed", "playback_started"),
            ("playback_interrupted", "playback_started"),
        )
        for index, (outcome, preceding) in enumerate(cases, start=1):
            with self.subTest(outcome=outcome):
                job_id = f"{index:012d}"
                attempt_id = f"{index:032x}"
                attempt = self.create_attempt(
                    job_id,
                    attempt_id,
                    transition_id=f"{index + 10:032x}",
                    channel_id=f"PJSIP-origin-{index}",
                )
                self.make_ready_for_origination(attempt)
                self.journal.claim_origination(
                    job_id, attempt_id, attempt["transition_id"]
                )
                self.journal.record_event(
                    job_id,
                    attempt_id,
                    attempt["transition_id"],
                    "origination_requested",
                )
                if preceding == "ringing":
                    self.journal.record_event(
                        job_id,
                        attempt_id,
                        attempt["transition_id"],
                        "ringing",
                    )
                if preceding == "playback_started":
                    self.journal.record_event(
                        job_id,
                        attempt_id,
                        attempt["transition_id"],
                        "answered",
                    )
                    self.journal.record_event(
                        job_id,
                        attempt_id,
                        attempt["transition_id"],
                        "playback_started",
                    )
                updated, applied = self.journal.record_event(
                    job_id, attempt_id, attempt["transition_id"], outcome
                )
                self.assertTrue(applied)
                self.assertEqual(updated["status"], outcome)

    def test_corrupted_delivery_journal_fails_closed_without_reset(self):
        path = Path(self.temporary_directory.name) / "corrupted.json"
        path.write_text("{invalid", encoding="utf-8")

        with self.assertRaisesRegex(
            RuntimeError, "Delivery journal could not be loaded"
        ):
            DeliveryJournal(path, clock=self.clock)

        self.assertEqual(path.read_text(encoding="utf-8"), "{invalid")

    def test_unknown_attempt_identifiers_are_rejected(self):
        attempt = self.create_attempt(transition_id="b" * 32)
        with self.assertRaises(DeliveryConflict):
            self.journal.record_event(
                attempt["job_id"],
                "c" * 32,
                attempt["transition_id"],
                "origination_requested",
            )
        with self.assertRaises(DeliveryConflict):
            self.journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                "d" * 32,
                "origination_requested",
            )

    def test_claim_timeout_and_callback_expiry_are_bounded(self):
        attempt = self.create_attempt(transition_id="b" * 32)
        self.make_ready_for_origination(attempt)
        self.journal.claim_origination(
            attempt["job_id"], attempt["attempt_id"], attempt["transition_id"]
        )
        self.clock.advance(31)
        self.journal.expire_claims()
        self.assertEqual(
            self.journal.get(attempt["job_id"])["status"],
            "origination_failed",
        )

        next_attempt = self.create_attempt(
            "123456789013",
            "c" * 32,
            transition_id="d" * 32,
            channel_id="PJSIP-origin-2",
        )
        self.make_ready_for_origination(next_attempt)
        self.journal.claim_origination(
            next_attempt["job_id"],
            next_attempt["attempt_id"],
            next_attempt["transition_id"],
        )
        self.journal.record_event(
            next_attempt["job_id"],
            next_attempt["attempt_id"],
            next_attempt["transition_id"],
            "origination_requested",
        )
        self.clock.advance(MAX_CALLBACK_SECONDS + 1)
        expired = self.journal.expire_active_call(
            next_attempt["job_id"],
            next_attempt["attempt_id"],
            next_attempt["transition_id"],
        )
        self.assertEqual(expired["status"], "expired")

    def test_restart_cancels_waiting_delivery_and_expires_inflight_call(self):
        waiting = self.create_attempt(transition_id="b" * 32)
        self.journal.caller_hung_up(
            waiting["job_id"], waiting["origin_channel_id"]
        )
        active = self.create_attempt(
            "123456789013",
            "c" * 32,
            transition_id="d" * 32,
            channel_id="PJSIP-origin-2",
        )
        self.make_ready_for_origination(active)
        self.journal.claim_origination(
            active["job_id"], active["attempt_id"], active["transition_id"]
        )
        self.journal.record_event(
            active["job_id"],
            active["attempt_id"],
            active["transition_id"],
            "origination_requested",
        )

        restarted_journal = DeliveryJournal(
            Path(self.temporary_directory.name) / "attempts.json",
            clock=self.clock,
        )
        recovered = restarted_journal.recover_after_restart()
        recovered_by_job = {item["job_id"]: item for item in recovered}
        self.assertEqual(recovered_by_job[waiting["job_id"]]["status"], "cancelled")
        self.assertEqual(recovered_by_job[active["job_id"]]["status"], "expired")
        self.assertTrue(recovered_by_job[waiting["job_id"]]["audio_prepared"])
        self.assertEqual(
            restarted_journal.get(active["job_id"])["recording_file"],
            "123456789013.wav",
        )

    def test_restart_marks_interrupted_special_notification_outcomes_uncertain(self):
        for job_id, attempt_id, terminal in (
            ("123456789012", "a" * 32, False),
            ("123456789013", "b" * 32, True),
        ):
            self.journal.reserve_visual_delivery(
                job_id, attempt_id, request_id=attempt_id, action="start",
                expected_state_version="c" * 32, purpose="special_ring_test",
                notification_service="notify.mobile_app_example", wake_screen=True,
                notification_target="owner",
            )
            self.journal.set_notification_reference(job_id, attempt_id, "d" * 64)
            if terminal:
                self.journal.cancel_visual_delivery(job_id, attempt_id)
                self.journal.claim_special_notification_clear(job_id, attempt_id)

        restarted = DeliveryJournal(self.journal.path, clock=self.clock)
        recovered = restarted.recover_after_restart()
        self.assertEqual(len(recovered), 2)
        for attempt in recovered:
            self.assertEqual(attempt["status"], "cancelled")
            self.assertTrue(attempt["notification_reference_consumed"])
            self.assertEqual(attempt["mobile_notification_request_status"], "uncertain")
            self.assertEqual(attempt["special_notification_result"]["notification_diagnostic"], "interrupted_by_restart")
            self.assertEqual(attempt["special_notification_result"]["wake_screen"], "uncertain")
        terminal = restarted.get("123456789013")
        self.assertEqual(terminal["special_notification_clear"]["status"], "uncertain")
        self.assertIsNone(restarted.claim_special_notification_clear("123456789013", "b" * 32))
        self.assertEqual(restarted.recover_after_restart(), [])

    def test_visual_special_delivery_accepts_uppercase_local_image_extension(self):
        image_url = "/local/boomyers-emblem.PNG"
        validated = supervisor_notifications.validate_local_image_url(image_url)
        attempt, created = self.journal.reserve_visual_delivery(
            "123456789012",
            "a" * 32,
            request_id="a" * 32,
            action="start",
            expected_state_version="b" * 32,
            purpose="special_ring_test",
            notification_service="notify.mobile_app_example",
            wake_screen=False,
            notification_ingress_base="/hassio/ingress/7a3f9c1b_boomyers/",
            special_call_mode="test_ring_only",
            special_notification_image_url=validated,
        )

        self.assertTrue(created)
        self.assertEqual(
            attempt["special_notification_image_url"], image_url
        )
        self.assertEqual(
            self.journal.get("123456789012")["special_notification_image_url"],
            image_url,
        )


if __name__ == "__main__":
    unittest.main()
