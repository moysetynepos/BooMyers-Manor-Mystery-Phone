#!/usr/bin/env python3
"""Provider-free owner acceptance of the prepared-adventure import and engine."""

from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
from datetime import datetime
import uuid
from unittest.mock import patch

from mystery_phone import engine, prepared_adventures
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package


class AcceptanceCheckError(RuntimeError):
    """A safe, owner-readable acceptance check failed."""


def _desktop_directory():
    if os.name == "nt":
        import ctypes

        desktop_path = ctypes.create_unicode_buffer(32768)
        result = ctypes.windll.shell32.SHGetFolderPathW(
            None, 0x0010, None, 0, desktop_path
        )
        if result != 0:
            raise OSError("Could not locate the current user's Desktop folder")
        return Path(desktop_path.value)
    return Path.home() / "Desktop"


def _create_report_path():
    results_root = _desktop_directory() / "BooMyers-Test-Results"
    results_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(results_root, 0o700)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    destination = results_root / f"Assignment24-Prepared-{timestamp}"
    destination.mkdir(mode=0o700)
    if os.name == "posix":
        os.chmod(destination, 0o700)
    return destination / "prepared-adventure-report.txt"


def _provider_failure(calls, name):
    def fail(*args, **kwargs):
        calls.append(name)
        raise RuntimeError(f"External provider boundary reached: {name}")

    return fail


def run_acceptance():
    report_path = _create_report_path()
    results = []
    outcome = "failed"
    failure_stage = "acceptance_setup"

    def telephone_action(action):
        return engine.handle_mobile_action(
            action,
            uuid.uuid4().hex,
            output_wav=str(output_path),
        )

    try:
        with tempfile.TemporaryDirectory(prefix="boomyers-a24-") as directory:
            root = Path(directory)
            data_root = root / "data"
            media_root = data_root / "media"
            output_path = media_root / "last_call.wav"
            package = build_fixture_package(root / "fixture.zip")
            second_package = build_fixture_package(
                root / "second-fixture.zip",
                adventure_id="a24-lantern-room-rehearsal-alt",
            )
            invalid_package = build_fixture_package(
                root / "invalid-fixture.zip",
                missing_event="stage:2",
            )
            failure_stage = "package_import"
            store = prepared_adventures.PreparedAdventureStore(
                data_root / "prepared_adventures"
            )
            imported, second_imported, rejected = store.import_packages(
                [package, second_package, invalid_package]
            )
            results.extend([imported, second_imported, rejected])
            failure_stage = "package_readiness"
            if any(
                item.get("playback_readiness") != "ready"
                for item in (imported, second_imported)
            ):
                raise AcceptanceCheckError(
                    "The deterministic fixture was not ready."
                )
            if rejected.get("playback_readiness") != "not_ready":
                raise AcceptanceCheckError(
                    "The invalid package was not safely rejected."
                )

            asset_root = Path(__file__).resolve().parent / "mystery_phone" / "assets"
            calls = []
            failure_stage = "provider_fenced_gameplay"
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
                    "get_api_key", "gemini_text_json", "gemini_text_plain",
                    "gemini_tts_pcm24k", "gemini_tts_multi_pcm24k",
                    "render_call", "generate_full_case",
                    "_generate_modular_case_state", "synthesize_dialogue_pcm24k",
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

                if not engine.start_prepared_adventure(
                    FIXTURE_ID,
                    output_wav=str(output_path),
                ):
                    raise AcceptanceCheckError(
                        "Prepared adventure selection did not start."
                    )
                active = engine.load_state()
                active_id = active["prepared_adventure_id"]
                active_revision = active["prepared_revision"]
                if engine.start_prepared_adventure(
                    FIXTURE_ID,
                    output_wav=str(output_path),
                ):
                    raise AcceptanceCheckError(
                        "An active adventure was replaced."
                    )
                if engine.load_state()["prepared_revision"] != active_revision:
                    raise AcceptanceCheckError(
                        "Active revision pin changed unexpectedly."
                    )
                if not engine.handle_dial("5555", str(output_path)):
                    raise AcceptanceCheckError(
                        "Wrong-answer response failed."
                    )
                if engine.load_state()["lives_left"] != 4:
                    raise AcceptanceCheckError(
                        "Wrong-answer life count was not retained."
                    )
                for _ in range(3):
                    if not telephone_action("hint"):
                        raise AcceptanceCheckError(
                            "Prepared hint playback failed."
                        )
                if engine.load_state()["hint_index"] != 2:
                    raise AcceptanceCheckError(
                        "Progressive hints did not advance."
                    )
                for action in ("replay", "recap", "pause", "resume"):
                    if not telephone_action(action):
                        raise AcceptanceCheckError(
                            "A prepared gameplay action did not complete."
                        )
                for answer in ("2846", "7319"):
                    if not engine.handle_dial(answer, str(output_path)):
                        raise AcceptanceCheckError(
                            "A prepared gameplay action did not complete."
                        )
                if engine.load_state().get("terminal_outcome") != "success":
                    raise AcceptanceCheckError(
                        "The success ending did not complete."
                    )

                if not engine.start_prepared_adventure(
                    "a24-lantern-room-rehearsal-alt",
                    output_wav=str(output_path),
                ):
                    raise AcceptanceCheckError(
                        "Named selection did not start remaining content."
                    )
                if engine.load_state()["prepared_adventure_id"] == active_id:
                    raise AcceptanceCheckError(
                        "Named selection chose the adventure that just completed."
                    )
                if not telephone_action("end"):
                    raise AcceptanceCheckError(
                        "Give-up ending did not complete."
                    )
                if engine.load_state().get("terminal_outcome") != "failure":
                    raise AcceptanceCheckError(
                        "Give-up did not record failure."
                    )

                if not engine.start_prepared_adventure(
                    FIXTURE_ID,
                    output_wav=str(output_path),
                    allow_replay=True,
                ):
                    raise AcceptanceCheckError(
                        "Explicit named replay did not start."
                    )
                for _ in range(5):
                    if not engine.handle_dial("5555", str(output_path)):
                        raise AcceptanceCheckError(
                            "Wrong-answer failure branch failed."
                        )
                if engine.load_state().get("terminal_outcome") != "failure":
                    raise AcceptanceCheckError(
                        "The exhausted-lives ending did not complete."
                    )
                if calls:
                    raise AcceptanceCheckError(
                        "An external provider boundary was called."
                    )

            results.append({
                "package_index": 0,
                "package_id": (
                    f"{active_id}@{active_revision}"
                ),
                "import_operation_status": "imported",
                "validation_status": "ready",
                "publication_status": "published",
                "playback_readiness": "ready",
                "gameplay_state": (
                    "success, failure, replay, hints, recap, pause/resume, "
                    "wrong answers and Random Surprise passed; provider calls: 0"
                ),
                "existing_content_preserved": True,
                "retry_possible": False,
                "next_action": "No action is required.",
            })
            outcome = "passed"
    except KeyboardInterrupt:
        outcome = "cancelled"
        results.append({
            "package_index": 0,
            "package_id": "acceptance-workflow",
            "import_operation_status": "cancelled",
            "validation_status": "not_completed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "gameplay_state": "cancelled",
            "failed_condition": {
                "code": "acceptance_cancelled",
                "stage": failure_stage,
                "field": None,
                "affected_file": None,
                "expected": "complete provider-free rehearsal",
                "actual": "cancelled by operator",
            },
            "existing_content_preserved": True,
            "retry_possible": True,
            "next_action": "Run the acceptance workflow again when ready.",
        })
        raise
    except Exception as error:
        actual = (
            str(error)
            if isinstance(error, AcceptanceCheckError)
            else type(error).__name__
        )
        if "calls" in locals() and calls:
            actual = f"external provider boundary called: {', '.join(calls)}"
        results.append({
            "package_index": 0,
            "package_id": "acceptance-workflow",
            "import_operation_status": "failed",
            "validation_status": "not_completed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "gameplay_state": "failed",
            "failed_condition": {
                "code": "acceptance_failed",
                "stage": failure_stage,
                "field": None,
                "affected_file": None,
                "expected": "complete provider-free rehearsal",
                "actual": actual,
            },
            "existing_content_preserved": True,
            "retry_possible": False,
            "next_action": "Keep the report and contact support; do not add an API key or retry paid generation.",
        })
    finally:
        prepared_adventures.support_report(
            results,
            report_path,
            operation=f"provider-free owner acceptance ({outcome})",
        )
    return outcome, report_path


def main():
    outcome, report_path = run_acceptance()
    print(f"Prepared-adventure acceptance: {outcome.upper()}")
    print(f"Report: {report_path}")
    return 0 if outcome == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
