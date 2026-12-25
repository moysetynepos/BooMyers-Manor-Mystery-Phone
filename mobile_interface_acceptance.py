#!/usr/bin/env python3
"""Provider-free owner acceptance of the prepared-adventure mobile service."""

import argparse
from contextlib import ExitStack
from datetime import datetime
import os
from pathlib import Path
import re
import tempfile
from unittest.mock import patch
import uuid

from mystery_phone import engine, prepared_adventures
from mystery_phone.mobile_interface import (
    APPLICATION_VERSION,
    BooMyersApplication,
    MobileInterfaceError,
)
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package
from mystery_phone.delivery import DeliveryJournal


FIXTURE_ANSWERS = ("2846", "7319")
ALTERNATE_FIXTURE_ID = "a25-mobile-fixture-alt"
LEGACY_SPECIAL_ID = "a25-legacy-special-fixture"


class AcceptanceCheckError(RuntimeError):
    def __init__(self, stage, expected, actual):
        super().__init__(f"{stage}: expected {expected}; received {actual}")
        self.stage = stage
        self.expected = expected
        self.actual = actual


def _desktop_directory():
    if os.name == "nt":
        import ctypes

        desktop_path = ctypes.create_unicode_buffer(32768)
        result = ctypes.windll.shell32.SHGetFolderPathW(
            None, 0x0010, None, 0, desktop_path
        )
        if result != 0 or not desktop_path.value:
            raise OSError("Could not locate the current user's Desktop folder")
        return Path(desktop_path.value)
    return Path.home() / "Desktop"


def _create_report_path(results_root=None):
    root = (
        Path(results_root)
        if results_root is not None
        else _desktop_directory() / "BooMyers-Test-Results"
    )
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(root, 0o700)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    destination = root / f"Assignment25-Mobile-{timestamp}"
    destination.mkdir(mode=0o700)
    if os.name == "posix":
        os.chmod(destination, 0o700)
    return destination / "mobile-interface-report.txt"


def _write_report(path, results, outcome, checks, failure, provider_calls):
    operation = f"Assignment 25/25B provider-free acceptance ({outcome})"
    prepared_adventures.support_report(
        results, path, operation=operation
    )
    lines = [
        f"Outcome: {outcome.upper()}",
        f"Application version: {APPLICATION_VERSION}",
        "Coverage: prepared package import, spoiler-safe catalog, local audio, "
        "Adventure Library to Telephone play/delete, mobile actions, Random "
        "Surprise, three destinations, and paused transport handover.",
        "Provider calls: " + (
            ", ".join(provider_calls) if provider_calls else "0"
        ),
        "",
        "Checks:",
    ]
    lines.extend(f"- PASS: {item}" for item in checks)
    if failure:
        lines.extend([
            "",
            "Failure details:",
            f"Stage: {failure['stage']}",
            f"Expected: {failure['expected']}",
            f"Actual: {failure['actual']}",
            f"Next action: {failure['next_action']}",
        ])
    lines.extend([
        "",
        "This offline run does not verify Home Assistant Supervisor ingress, "
        "Android Companion App playback, Windows owner acceptance, deployment, "
        "or physical telephone delivery.",
        "Fixture answers, story text, credentials, private profile data, and "
        "protected special-event content are excluded.",
        "",
    ])
    existing = path.read_text(encoding="utf-8")
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8", newline="\n") as report:
            report.write(existing)
            report.write("\n")
            report.write("\n".join(lines))
            report.flush()
            os.fsync(report.fileno())
        os.replace(temporary_path, path)
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass


def _provider_failure(calls, name):
    def fail(*args, **kwargs):
        calls.append(name)
        raise AssertionError(f"Provider boundary reached: {name}")

    return fail


def _keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _keys(child)


def run_acceptance(results_root=None):
    report_path = _create_report_path(results_root)
    outcome = "failed"
    stage = "acceptance_setup"
    checks = []
    import_results = []
    provider_calls = []
    failure = None

    def require(condition, label, expected, actual):
        if not condition:
            raise AcceptanceCheckError(stage, expected, actual)
        checks.append(label)

    try:
        with tempfile.TemporaryDirectory(prefix="boomyers-a25-") as directory:
            root = Path(directory)
            data_root = root / "data"
            media_root = data_root / "media"
            output_path = media_root / "mobile-delivery.wav"
            valid_package = build_fixture_package(root / "fixture.zip")
            alternate_package = build_fixture_package(
                root / "alternate-fixture.zip",
                adventure_id=ALTERNATE_FIXTURE_ID,
            )
            legacy_special_package = build_fixture_package(
                root / "legacy-special-fixture.zip",
                adventure_id=LEGACY_SPECIAL_ID,
                event_kind="special",
            )
            invalid_package = build_fixture_package(
                root / "invalid-fixture.zip",
                adventure_id="a25-invalid-fixture",
                missing_event="stage:2",
            )
            asset_root = Path(__file__).resolve().parent / "mystery_phone" / "assets"
            calls = provider_calls

            with ExitStack() as stack:
                for name, value in {
                    "BASE_DIR": str(data_root),
                    "STATE_FILE": str(data_root / "case_state.json"),
                    "HISTORY_FILE": str(data_root / "case_history.json"),
                    "MEDIA_DIR": str(media_root),
                    "OUTPUT_WAV": str(output_path),
                    "FALLBACK_TXT": str(data_root / "last_fallback.txt"),
                    "DEMO_AUDIO": str(asset_root / "demo_message.wav"),
                    "UNAVAILABLE_AUDIO": str(
                        asset_root / "unavailable_message.wav"
                    ),
                }.items():
                    stack.enter_context(patch.object(engine, name, value))
                stack.enter_context(patch.dict(
                    os.environ,
                    {
                        "GEMINI_API_KEY": "",
                        "MYSTERY_EXPERIMENTAL_GENERATION_ENABLED": "false",
                    },
                ))
                for name in (
                    "get_api_key",
                    "gemini_text_json",
                    "gemini_text_plain",
                    "gemini_tts_pcm24k",
                    "gemini_tts_multi_pcm24k",
                    "render_call",
                    "generate_full_case",
                    "_generate_modular_case_state",
                    "synthesize_dialogue_pcm24k",
                ):
                    stack.enter_context(patch.object(
                        engine,
                        name,
                        side_effect=_provider_failure(calls, name),
                    ))
                stack.enter_context(patch.object(
                    engine.urllib.request,
                    "urlopen",
                    side_effect=_provider_failure(calls, "external_http"),
                ))

                application = BooMyersApplication(engine)
                stage = "package_import"
                imported = application.import_packages([
                    ("fixture.zip", valid_package.read_bytes()),
                    ("alternate-fixture.zip", alternate_package.read_bytes()),
                    (
                        "legacy-special-fixture.zip",
                        legacy_special_package.read_bytes(),
                    ),
                    ("invalid-fixture.zip", invalid_package.read_bytes()),
                ])
                import_results = imported["results"]
                require(
                    imported["summary"] == {
                        "imported": 3,
                        "rejected": 1,
                        "incomplete": 0,
                    },
                    "Ordinary and legacy special fixtures published; invalid fixture rejected",
                    "3 imported, 1 rejected, 0 incomplete",
                    str(imported["summary"]),
                )
                store = engine._prepared_store()
                require(
                    len(store.public_adventures()) == 3,
                    "Rejected package did not replace or remove valid content",
                    "3 valid adventures remain",
                    f"{len(store.public_adventures())} valid adventures remain",
                )

                stage = "spoiler_safe_catalog"
                catalog = application.catalog({"status": "all"})
                unsafe_fields = {
                    "answer",
                    "answers",
                    "case",
                    "correct_answer",
                    "hints",
                    "stages",
                }
                found_fields = sorted(
                    str(key)
                    for key in _keys(catalog)
                    if str(key).casefold() in unsafe_fields
                )
                require(
                    not found_fields,
                    "Catalog exposes spoiler-safe adventure summaries only",
                    "no answer, case, hint, or stage fields",
                    ", ".join(found_fields) if found_fields else "none",
                )
                require(
                    catalog["summary"] == {
                        "ready": 3,
                        "unplayed": 3,
                        "played": 0,
                    },
                    "Initial library status counts are accurate",
                    "3 ready, 3 unplayed, 0 played",
                    str(catalog["summary"]),
                )
                require(
                    LEGACY_SPECIAL_ID
                    in {
                        item["adventure_id"]
                        for item in catalog["adventures"]
                    },
                    "Imported legacy special appears in Adventure Library",
                    LEGACY_SPECIAL_ID,
                    "visible" if LEGACY_SPECIAL_ID in {
                        item["adventure_id"] for item in catalog["adventures"]
                    } else "missing",
                )

                stage = "start_and_local_audio"
                before = application.state()
                started = application.act({
                    "action": "start",
                    "action_id": uuid.uuid4().hex,
                    "state_version": before["state_version"],
                    "adventure_id": FIXTURE_ID,
                    "allow_replay": False,
                })
                active = started["state"]["active_adventure"]
                require(
                    started["status"] == "completed" and active["status"] == "active",
                    "Named adventure starts through the shared engine",
                    "active prepared adventure",
                    f"{started['status']} / {active['status']}",
                )
                require(
                    active["revision"] == store.public_adventure(FIXTURE_ID)["revision"],
                    "Active session remains pinned to its selected revision",
                    "selected published revision",
                    str(active["revision"]),
                )
                audio_token = started["audio_url"].rsplit("/", 1)[-1]
                audio_path = application.audio_for_token(audio_token)
                require(
                    audio_path is not None
                    and engine._validate_asterisk_wav(os.fspath(audio_path)),
                    "Prepared local recording is valid and available",
                    "valid local WAV for the pinned session",
                    "valid" if audio_path else "unavailable",
                )
                playback = application.record_playback_event(
                    audio_token, "started"
                )
                require(
                    playback["status"] == "recorded"
                    and playback["acknowledges_human_listening"] is False,
                    "Playback telemetry does not claim human listening",
                    "recorded transport event; no listening claim",
                    str(playback),
                )

                stage = "player_controls_and_lifecycle"

                def act(action, **extra):
                    current = application.state()
                    return application.act({
                        "action": action,
                        "action_id": uuid.uuid4().hex,
                        "state_version": current["state_version"],
                        **extra,
                    })

                hint = act("hint")
                require(
                    hint["status"] == "completed",
                    "Request Hint plays a prepared local recording",
                    "completed local hint action",
                    hint["status"],
                )
                replay = act("replay")
                require(
                    replay["status"] == "completed" and replay["audio_url"],
                    "Replay Scene returns the current prepared recording",
                    "completed action with local audio URL",
                    f"{replay['status']} / {'audio ready' if replay['audio_url'] else 'no audio'}",
                )
                paused = act("pause")
                require(
                    paused["state"]["active_adventure"]["status"] == "paused",
                    "Pause preserves the current adventure",
                    "paused",
                    paused["state"]["active_adventure"]["status"],
                )
                try:
                    application.act({
                        "action": "answer",
                        "action_id": uuid.uuid4().hex,
                        "state_version": paused["state"]["state_version"],
                        "answer": "5555",
                    })
                except MobileInterfaceError as error:
                    require(
                        error.code == "adventure_paused",
                        "Paused answer submission is rejected without a life loss",
                        "adventure_paused",
                        error.code,
                    )
                else:
                    raise AcceptanceCheckError(
                        stage,
                        "paused answer rejected",
                        "answer was accepted while paused",
                    )
                resumed = act("resume")
                require(
                    resumed["state"]["active_adventure"]["status"] == "active",
                    "Resume restores the same active adventure",
                    "active",
                    resumed["state"]["active_adventure"]["status"],
                )
                lives_before = resumed["state"]["active_adventure"]["lives_left"]
                wrong = act("answer", answer="5555")
                lives_after = wrong["state"]["active_adventure"]["lives_left"]
                require(
                    lives_after == lives_before - 1,
                    "Wrong answer updates the shared life count",
                    str(lives_before - 1),
                    str(lives_after),
                )

                stage = "prepared_answer_completion"
                first_answer = act("answer", answer=FIXTURE_ANSWERS[0])
                require(
                    first_answer["status"] == "completed",
                    "First fixture answer advances the prepared story",
                    "completed",
                    first_answer["status"],
                )
                final_answer = act("answer", answer=FIXTURE_ANSWERS[1])
                completed = final_answer["state"]["active_adventure"]
                require(
                    completed["status"] == "completed"
                    and application.adventure(FIXTURE_ID)["played"],
                    "Successful ending records played status",
                    "completed and played",
                    f"{completed['status']} / {'played' if application.adventure(FIXTURE_ID)['played'] else 'unplayed'}",
                )

                stage = "legacy_special_library_to_telephone"
                special_start = act(
                    "start",
                    adventure_id=LEGACY_SPECIAL_ID,
                    allow_replay=False,
                )
                special_active = special_start["state"]["active_adventure"]
                require(
                    special_start["status"] == "completed"
                    and special_active["status"] == "active"
                    and special_active["adventure_id"] == LEGACY_SPECIAL_ID,
                    "Legacy special starts through the standard Telephone action",
                    f"{LEGACY_SPECIAL_ID} active",
                    f"{special_active.get('adventure_id')} / {special_active['status']}",
                )
                act("answer", answer=FIXTURE_ANSWERS[0])
                special_completed = act(
                    "answer", answer=FIXTURE_ANSWERS[1]
                )["state"]["active_adventure"]
                require(
                    special_completed["status"] == "completed",
                    "Legacy special uses the standard prepared ending",
                    "completed",
                    special_completed["status"],
                )
                application.delete_adventure({
                    "adventure_id": LEGACY_SPECIAL_ID,
                    "confirm": True,
                })
                remaining_catalog = application.catalog({"status": "all"})
                require(
                    LEGACY_SPECIAL_ID
                    not in {
                        item["adventure_id"]
                        for item in remaining_catalog["adventures"]
                    },
                    "Delete Adventure removes the legacy special from the library",
                    "not listed",
                    "not listed" if LEGACY_SPECIAL_ID not in {
                        item["adventure_id"]
                        for item in remaining_catalog["adventures"]
                    } else "still listed",
                )
                require(
                    all(
                        entry["adventure_id"] != LEGACY_SPECIAL_ID
                        for entry in store.history_ledger()
                    ),
                    "Legacy special remains excluded from ordinary history",
                    "no special history entries",
                    "no special history entries",
                )

                stage = "random_surprise_and_abandonment"
                random_start = act("random", allow_replay=False)
                random_adventure = random_start["state"]["active_adventure"]
                require(
                    random_adventure["adventure_id"] == ALTERNATE_FIXTURE_ID,
                    "Random Surprise selects the remaining eligible unplayed fixture",
                    ALTERNATE_FIXTURE_ID,
                    str(random_adventure["adventure_id"]),
                )
                abandoned = act("end")
                require(
                    abandoned["state"]["active_adventure"]["status"] == "abandoned",
                    "End Adventure records deliberate abandonment",
                    "abandoned",
                    abandoned["state"]["active_adventure"]["status"],
                )

                stage = "assignment_25b_destination_handover"
                delivery_root = root / "assignment-25b-delivery"
                (delivery_root / "media").mkdir(parents=True, exist_ok=True)
                delivery_store = prepared_adventures.PreparedAdventureStore(
                    delivery_root / "prepared_adventures"
                )
                delivery_store.import_packages([valid_package])
                delivery_journal = DeliveryJournal(
                    delivery_root / "delivery_attempts.json"
                )
                dispatched = []

                def simulated_dispatch(attempt):
                    dispatched.append(attempt)
                    delivery_journal.record_event(
                        attempt["job_id"],
                        attempt["attempt_id"],
                        attempt["transition_id"],
                        "ready_webhook_accepted",
                    )

                with ExitStack() as delivery_stack:
                    for name, value in {
                        "BASE_DIR": str(delivery_root),
                        "STATE_FILE": str(delivery_root / "case_state.json"),
                        "HISTORY_FILE": str(delivery_root / "case_history.json"),
                        "MEDIA_DIR": str(delivery_root / "media"),
                        "OUTPUT_WAV": str(delivery_root / "media" / "delivery.wav"),
                        "FALLBACK_TXT": str(delivery_root / "last_fallback.txt"),
                    }.items():
                        delivery_stack.enter_context(
                            patch.object(engine, name, value)
                        )
                    delivery_stack.enter_context(
                        patch.object(
                            engine,
                            "_prepared_store",
                            return_value=delivery_store,
                        )
                    )
                    delivery_application = BooMyersApplication(
                        engine,
                        delivery_journal,
                        options={
                            "dashboard_telephone_delivery_enabled": True,
                            "physical_telephone_extension": "8000",
                            "linphone_extension": "8002",
                        },
                        delivery_dispatcher=simulated_dispatch,
                    )
                    destinations = delivery_application.state()[
                        "delivery_destinations"
                    ]
                    require(
                        destinations["home_assistant"]["availability"] == "available"
                        and destinations["linphone"]["availability"] == "unknown"
                        and destinations["physical_telephone"]["availability"] == "unknown",
                        "Local Home Assistant play remains independent of unknown SIP endpoints",
                        "local available; both telephone endpoints unknown",
                        str({
                            name: item["availability"]
                            for name, item in destinations.items()
                        }),
                    )
                    before_start = delivery_application.state()
                    local_start = delivery_application.act({
                        "action": "start",
                        "action_id": uuid.uuid4().hex,
                        "state_version": before_start["state_version"],
                        "adventure_id": FIXTURE_ID,
                        "revision": store.public_adventure(FIXTURE_ID)["revision"],
                        "allow_replay": False,
                    })
                    require(
                        local_start["status"] == "completed"
                        and local_start["audio_url"].startswith(
                            "api/boomyers/audio/"
                        )
                        and delivery_journal.all_attempts() == []
                        and dispatched == [],
                        "Home Assistant gameplay starts directly with prepared audio and no delivery handoff",
                        "active fixture; ready local audio; no delivery attempt",
                        str({
                            "status": local_start["status"],
                            "audio_ready": bool(local_start["audio_url"]),
                            "delivery_attempts": len(
                                delivery_journal.all_attempts()
                            ),
                            "dispatches": len(dispatched),
                        }),
                    )
                    hinted = delivery_application.act({
                        "action": "hint",
                        "action_id": uuid.uuid4().hex,
                        "state_version": local_start["state"]["state_version"],
                    })
                    paused = delivery_application.act({
                        "action": "pause",
                        "action_id": uuid.uuid4().hex,
                        "state_version": hinted["state"]["state_version"],
                    })
                    before_handoff = engine.load_state()
                    preserved = {
                        key: before_handoff.get(key)
                        for key in (
                            "prepared_adventure_id",
                            "prepared_revision",
                            "current_stage",
                            "hint_index",
                            "lives_left",
                        )
                    }
                    handoff = delivery_application.initiate_telephone_delivery({
                        "action": "resume",
                        "action_id": uuid.uuid4().hex,
                        "state_version": paused["state"]["state_version"],
                        "destination": "linphone",
                    })
                    after_handoff = engine.load_state()
                    actual = {
                        key: after_handoff.get(key)
                        for key in preserved
                    }
                    attempts = delivery_journal.all_attempts()
                    require(
                        handoff["delivery"]["destination"] == "linphone"
                        and dispatched[-1]["destination_extension"] == "8002"
                        and dispatched[-1]["origin_channel_id"] is None,
                        "Linphone uses its independent allowlisted endpoint without a Linksys origin channel",
                        "Linphone extension 8002; no fabricated origin channel",
                        str({
                            "destination": handoff["delivery"]["destination"],
                            "extension": dispatched[-1]["destination_extension"],
                            "origin_channel": dispatched[-1]["origin_channel_id"],
                        }),
                    )
                    require(
                        actual == preserved
                        and after_handoff.get("active") is True
                        and len(attempts) == 1
                        and attempts[0]["destination"] == "linphone",
                        "Paused transport handover preserves gameplay state and creates only the selected Linphone delivery",
                        str(preserved),
                        str(actual),
                    )

                require(
                    not provider_calls,
                    "No external provider or network boundary was reached during gameplay or delivery",
                    "0 calls",
                    str(provider_calls),
                )
        outcome = "passed"
    except KeyboardInterrupt:
        outcome = "cancelled"
        failure = {
            "stage": stage,
            "expected": "complete provider-free mobile acceptance",
            "actual": "cancelled by the operator",
            "next_action": "Keep the report and rerun the acceptance when ready.",
        }
    except Exception as error:
        outcome = "failed"
        if isinstance(error, AcceptanceCheckError):
            stage = error.stage
            expected = error.expected
            actual = error.actual
        elif isinstance(error, OSError):
            expected = "complete local acceptance operation"
            actual = f"{type(error).__name__}: {error.strerror or 'local I/O failed'}"
        else:
            detail = re.sub(
                r"(?i)\b(api[_ -]?key|token|secret|password)\b(\s*[:=]\s*)\S+",
                r"\1\2[redacted]",
                str(error),
            )
            detail = re.sub(r"\bBearer\s+\S+", "Bearer [redacted]", detail)
            expected = "complete local acceptance operation"
            actual = f"{type(error).__name__}: {detail[:300] or 'no details'}"
        failure = {
            "stage": stage,
            "expected": expected,
            "actual": actual,
            "next_action": (
                "Keep this report. Check the named stage and local package/audio "
                "readiness; do not add credentials or retry any paid operation."
            ),
        }
    finally:
        _write_report(
            report_path,
            import_results,
            outcome,
            checks,
            failure,
            provider_calls,
        )
    return outcome, report_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results-root",
        type=Path,
        help="Optional report folder override for isolated development checks.",
    )
    arguments = parser.parse_args()
    outcome, report_path = run_acceptance(arguments.results_root)
    print(f"Mobile interface acceptance: {outcome.upper()}")
    print(f"Report: {report_path}")
    return 0 if outcome == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
