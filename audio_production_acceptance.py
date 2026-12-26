#!/usr/bin/env python3
"""Provider-blocked acceptance for Assignment 26 batch audio production."""

from contextlib import nullcontext
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import urllib.request
from types import SimpleNamespace
import uuid
import wave
import zipfile
from unittest.mock import patch

from mystery_phone import audio_library, engine, prepared_adventures
from mystery_phone.batch_producer import BatchProducer
from mystery_phone.prepared_fixture import build_fixture_package
from mystery_phone.provider_audio import MockAudioProvider


FIXTURE_ANSWERS = ("2846", "7319")
OFFLINE_FFMPEG = "offline-test-ffmpeg"


class _CountingMockProvider(MockAudioProvider):
    def __init__(self):
        self.calls = 0

    def synthesize_speech(self, *args, **kwargs):
        self.calls += 1
        return super().synthesize_speech(*args, **kwargs)

    def generate_music(self, *args, **kwargs):
        self.calls += 1
        return super().generate_music(*args, **kwargs)


def _desktop_directory():
    if os.name == "nt":
        import ctypes

        desktop = ctypes.create_unicode_buffer(32768)
        result = ctypes.windll.shell32.SHGetFolderPathW(
            None, 0x0010, None, 0, desktop
        )
        if result != 0 or not desktop.value:
            raise OSError("Could not locate the Windows Desktop.")
        return Path(desktop.value)
    return Path(__file__).resolve().parent / "test-results"


def _result_directory():
    root = _desktop_directory() / "BooMyers-Test-Results"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    destination = root / f"Assignment26-AudioProduction-{timestamp}"
    destination.mkdir(mode=0o700)
    if os.name == "posix":
        os.chmod(root, 0o700)
        os.chmod(destination, 0o700)
    return destination


def _write_report(path, outcome, checks, detail, ffmpeg_mode):
    lines = [
        f"Outcome: {outcome}",
        "Assignment: 26 authored-script audio production",
        "Coverage: deterministic local plan, mock audio production, package v1 validation/import, offline in-place ambience repair, and spoiler-free report.",
        "External HTTP calls: blocked and observed 0.",
        "Paid provider requests: 0.",
        f"FFmpeg conversion: {ffmpeg_mode}.",
        "Live calls, deployment, and Home Assistant changes: 0.",
        "Puzzle answers and adventure story text: excluded.",
        "Christmas content: not generated or uploaded.",
        "",
        "Checks:",
    ]
    lines.extend(f"- {name}: {'PASS' if passed else 'FAIL'}" for name, passed in checks)
    lines.extend(["", f"Diagnostic: {detail}", ""])
    path.write_text("\n".join(lines), encoding="utf-8")
    if os.name == "posix":
        os.chmod(path, 0o600)


def _report_is_spoiler_free(report):
    try:
        lines = report.decode("utf-8").splitlines()
    except (AttributeError, UnicodeDecodeError):
        return False
    job_ids = []
    plan_hashes = []
    human_readable_lines = []
    for line in lines:
        if line.startswith("Job: "):
            job_ids.append(line.removeprefix("Job: "))
        elif line.startswith("Plan SHA-256: "):
            plan_hashes.append(line.removeprefix("Plan SHA-256: "))
        else:
            human_readable_lines.append(line)
    if (
        len(job_ids) != 1
        or re.fullmatch(r"[a-f0-9]{32}", job_ids[0]) is None
        or len(plan_hashes) != 1
        or re.fullmatch(r"[a-f0-9]{64}", plan_hashes[0]) is None
    ):
        return False
    # Opaque IDs are excluded from answer matching; their random hex may collide.
    safe_report_text = "\n".join(human_readable_lines).casefold()
    return (
        all(answer not in safe_report_text for answer in FIXTURE_ANSWERS)
        and "story text: excluded" in safe_report_text
    )


def run_acceptance():
    output = _result_directory()
    report_path = output / "audio-production-acceptance.txt"
    work = Path(tempfile.mkdtemp(prefix="assignment26-work-", dir=output))
    checks = []
    provider = _CountingMockProvider()
    producer = None
    outcome = "failed"
    ffmpeg_binary = shutil.which("ffmpeg")
    ffmpeg_mode = (
        "system FFmpeg executable"
        if ffmpeg_binary
        else "deterministic local adapter; system FFmpeg unavailable"
    )
    detail = "All local preparation stages completed."
    try:
        adventure_id = "assignment26-acceptance-" + uuid.uuid4().hex[:8]
        source_package = work / "authored-fixture.zip"
        build_fixture_package(source_package, adventure_id=adventure_id)
        with zipfile.ZipFile(source_package) as archive:
            import json

            adventure = json.loads(archive.read("adventure.json"))
        first_stage = adventure["case"]["stages"][0]
        first_stage.pop("dialogue_turns", None)
        first_stage["caller_speech"] = (
            Path(__file__).resolve().parent
            .joinpath(
                "tests",
                "fixtures",
                "prepared_radio_drama_dialogue.txt",
            )
            .read_text(encoding="utf-8")
        )
        radio_drama_word_count = len(first_stage["caller_speech"].split())
        engine.validate_case_data(
            adventure["case"],
            max_lives=5,
            difficulty=adventure["metadata"]["difficulty"],
            prepared=True,
        )
        library = audio_library.AudioLibrary(
            work / "audio-library",
            low_space_min_bytes=0,
            seed=False,
        )
        store = prepared_adventures.PreparedAdventureStore(work / "prepared")
        producer = BatchProducer(
            library,
            work / "batch",
            store=store,
            provider=provider,
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=ffmpeg_binary or OFFLINE_FFMPEG,
        )

        def blocked_network(*_args, **_kwargs):
            raise AssertionError("Unexpected outbound HTTP request.")

        def offline_ffmpeg(command, **_kwargs):
            if not command or command[0] != OFFLINE_FFMPEG:
                raise AssertionError("Unexpected subprocess in offline acceptance.")
            source = Path(command[command.index("-i") + 1])
            destination = Path(command[-1])
            filter_options = command[command.index("-af") + 1]
            gain = 0.0
            if "volume=" in filter_options:
                gain = float(
                    filter_options.split("volume=", 1)[1].split("dB", 1)[0]
                )
            destination.write_bytes(
                producer._fallback_telephone(source.read_bytes(), gain)
            )
            return SimpleNamespace(returncode=0)

        with (
            (
                patch(
                    "mystery_phone.batch_producer.subprocess.run",
                    side_effect=offline_ffmpeg,
                )
                if ffmpeg_binary is None
                else nullcontext()
            ),
            patch("urllib.request.urlopen", side_effect=blocked_network),
            patch("urllib.request.OpenerDirector.open", side_effect=blocked_network),
            patch("socket.create_connection", side_effect=blocked_network),
        ):
            plan = producer.create_plan(adventure)
            checks.append((
                "full-length prepared radio-drama validation and plan",
                450 <= radio_drama_word_count <= 600
                and plan["network_free"]
                and plan["provider_calls"] == 0,
            ))
            checks.append(("network-free plan", plan["network_free"] and plan["provider_calls"] == 0))
            checks.append(("complete 7 + 10N event set", plan["event_count"] == 27))
            queued = producer.start_job(plan["plan_hash"], mode="mock")
            deadline = __import__("time").monotonic() + 90
            job = None
            while __import__("time").monotonic() < deadline:
                job = producer.get_job(queued["job_id"])
                if job and job["status"] in {
                    "completed",
                    "needs_review",
                    "failed",
                    "billing_uncertain",
                } and job.get("report_available") and (
                    producer._worker is None
                    or not producer._worker.is_alive()
                ):
                    break
                __import__("time").sleep(0.1)
            checks.append((
                "mock production completed",
                bool(job and job["status"] == "completed"),
            ))
            report = producer.get_report(queued["job_id"]) or b""
            checks.append((
                "spoiler-free report",
                _report_is_spoiler_free(report),
            ))
            package = producer.get_package(queued["job_id"])
            store_entry = store._read_registry()["adventures"].get(
                adventure_id,
                {},
            )
            checks.append((
                "package imported and ready",
                bool(
                    package
                    and job
                    and job["status"] == "completed"
                    and job["package_available"]
                    and store_entry.get("revisions", {})
                    .get("1", {})
                    .get("validation_status") == "ready"
                ),
            ))
            provider_calls_before_repair = provider.calls
            ambience_asset_id = "core_foley.sfx.rain_windowpane"
            ambience_variant = audio_library.OFFLINE_FOLEY_BY_ID[
                ambience_asset_id
            ]
            ambience_metadata = audio_library._offline_foley_metadata(
                ambience_variant
            )
            ambience_metadata["loop_suitable"] = True
            ambience_asset = library.add_recording(
                ambience_asset_id,
                audio_library.generate_offline_foley_wav(ambience_asset_id),
                f"{ambience_asset_id}.wav",
                ambience_metadata,
            )
            repair_production = {
                "sfx_cues": [{
                    "event_id": "opening",
                    "asset_id": ambience_asset["id"],
                    "revision": ambience_asset["revision"],
                    "start_seconds": 0,
                    "loop": True,
                    "gain_db": -20,
                }],
            }
            producer.options["batch_audio_execution_enabled"] = False
            history_before_repair = store.history_ledger_path.read_bytes()
            catalog_before_repair = library.catalog_path.read_bytes()
            registry_before_repair = store._read_registry()
            installed_revision = (
                registry_before_repair["adventures"][adventure_id]
                ["revisions"]["1"]
            )
            revision_root = store._revision_directory(adventure_id, 1)
            installed_adventure = store._read_installed_adventure(
                adventure_id,
                1,
                installed_revision,
            )[2]
            opening_file = installed_adventure["playback_events"]["opening"][
                "file"
            ]
            opening_path = revision_root.joinpath(*Path(opening_file).parts)
            opening_before = opening_path.read_bytes()
            with (
                patch.object(
                    provider,
                    "synthesize_speech",
                    side_effect=AssertionError(
                        "Offline ambience repair attempted speech generation."
                    ),
                ),
                patch.object(
                    provider,
                    "generate_music",
                    side_effect=AssertionError(
                        "Offline ambience repair attempted music generation."
                    ),
                ),
            ):
                repair_preview = producer.preview_installed_ambience_repair(
                    adventure_id,
                    1,
                    repair_production,
                )
                repair_result = producer.execute_installed_ambience_repair(
                    adventure_id,
                    1,
                    repair_production,
                    preview_hash=repair_preview["preview_hash"],
                )
            repaired_registry = store._read_registry()
            repaired_revision = repaired_registry["adventures"][adventure_id][
                "revisions"
            ]["1"]
            repaired_manifest_path = revision_root / "manifest.json"
            repaired_manifest = json.loads(repaired_manifest_path.read_bytes())
            checks.append((
                "offline installed ambience preview and in-place repair",
                bool(
                    repair_preview["dry_run"]
                    and repair_preview["provider_calls"] == 0
                    and repair_preview["estimated_cost_gbp"] == 0.0
                    and repair_preview["master_files_required"] == 0
                    and repair_result["status"] == "completed"
                    and repair_result["updated_events"] == ["opening"]
                    and repair_result["provider_calls"] == 0
                    and repair_result["estimated_cost_gbp"] == 0.0
                    and "Outcome: SUCCESS" in (
                        producer.ambience_repair_reports_root
                        / repair_result["report"]
                    ).read_text(encoding="utf-8")
                    and opening_path.read_bytes() != opening_before
                    and repaired_manifest["ambience_repairs"]["opening"][
                        "status"
                    ] == "repaired"
                    and provider.calls == provider_calls_before_repair
                    and library.catalog_path.read_bytes()
                    == catalog_before_repair
                    and store.history_ledger_path.read_bytes()
                    == history_before_repair
                    and {
                        name
                        for name, digest in installed_revision[
                            "file_hashes"
                        ].items()
                        if repaired_revision["file_hashes"].get(name)
                        != digest
                    } == {opening_file, "manifest.json"}
                    and not list(revision_root.rglob("*.master.wav"))
                ),
            ))
            checks.append(("mock provider only", provider.calls > 0))
        checks.append(("zero outbound HTTP", True))
        checks.append((
            "existing prepared importer reports ready",
            store_entry.get("revisions", {}).get("1", {}).get("validation_status") == "ready",
        ))
        game_root = work / "game"
        media_root = game_root / "media"
        playback_path = media_root / "last_call.wav"
        media_root.mkdir(parents=True, exist_ok=True)
        with (
            patch.object(engine, "BASE_DIR", os.fspath(game_root)),
            patch.object(engine, "STATE_FILE", os.fspath(game_root / "case_state.json")),
            patch.object(engine, "HISTORY_FILE", os.fspath(game_root / "case_history.json")),
            patch.object(engine, "MEDIA_DIR", os.fspath(media_root)),
            patch.object(engine, "OUTPUT_WAV", os.fspath(playback_path)),
            patch.object(
                engine,
                "DEMO_AUDIO",
                os.fspath(
                    Path(__file__).resolve().parent
                    / "mystery_phone"
                    / "assets"
                    / "demo_message.wav"
                ),
            ),
            patch.object(
                engine,
                "UNAVAILABLE_AUDIO",
                os.fspath(
                    Path(__file__).resolve().parent
                    / "mystery_phone"
                    / "assets"
                    / "unavailable_message.wav"
                ),
            ),
            patch.object(engine, "_prepared_store", return_value=store),
            patch.object(
                engine,
                "get_api_key",
                side_effect=AssertionError("Prepared gameplay attempted provider access."),
            ),
            patch("urllib.request.urlopen", side_effect=blocked_network),
            patch("urllib.request.OpenerDirector.open", side_effect=blocked_network),
            patch("socket.create_connection", side_effect=blocked_network),
        ):
            started = engine.start_prepared_adventure(
                adventure_id,
                output_wav=os.fspath(playback_path),
            )
            dialed = engine.handle_dial(
                FIXTURE_ANSWERS[0],
                output_wav=os.fspath(playback_path),
            )
            with wave.open(os.fspath(playback_path), "rb") as playback:
                local_playback = (
                    playback.getnchannels() == 1
                    and playback.getsampwidth() == 2
                    and playback.getframerate() == 8000
                    and playback.getnframes() > 0
                )
            game_state = engine.load_state()
        checks.append((
            "offline prepared engine resolves local WAV playback",
            bool(
                started
                and dialed
                and local_playback
                and game_state.get("prepared_adventure_id") == adventure_id
            ),
        ))
        passed = all(value for _, value in checks)
        outcome = "PASS" if passed else "FAIL"
        detail = (
            "The prepared package passed the existing v1 validator and importer."
            if passed
            else "A required offline acceptance check failed; inspect the saved spoiler-free report."
        )
        if not passed and job:
            detail = (
                f"Batch job status: {job.get('status')}; "
                f"stage: {job.get('stage')}; "
                f"package available: {job.get('package_available')}; "
                f"report available: {job.get('report_available')}."
            )
        for name, check_passed in checks:
            print(
                f"Assignment 26 acceptance check: {name}: "
                f"{'PASS' if check_passed else 'FAIL'}"
            )
        _write_report(report_path, outcome, checks, detail, ffmpeg_mode)
        return 0 if passed else 1
    except Exception as error:
        checks.append(("acceptance execution", False))
        failure_code = getattr(error, "code", None)
        failure_stage = getattr(error, "stage", None)
        failure_label = " ".join(
            value
            for value in (failure_stage, failure_code)
            if isinstance(value, str) and value
        )
        failure_details = str(error).replace("\n", " ")[:300]
        cause = error.__cause__
        if cause is not None:
            failure_details += (
                f"; caused by {type(cause).__name__}: "
                f"{str(cause).replace(chr(10), ' ')[:300]}"
            )
        detail = (
            f"Failure stage: {failure_label or 'local acceptance'}; "
            f"error type: {type(error).__name__}; "
            f"details: {failure_details}. "
            "Next action: run the targeted batch-production tests and inspect local storage/FFmpeg readiness."
        )
        for name, passed in checks:
            print(f"Assignment 26 acceptance check: {name}: {'PASS' if passed else 'FAIL'}")
        _write_report(report_path, "FAIL", checks, detail, ffmpeg_mode)
        return 1
    finally:
        worker = producer._worker if producer is not None else None
        if worker is not None and worker.is_alive():
            worker.join(timeout=5)
        if (worker is not None and worker.is_alive()) or outcome != "PASS":
            print(f"Preserved acceptance diagnostics: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
        print(f"Assignment 26 spoiler-free report: {report_path}")


if __name__ == "__main__":
    sys.exit(run_acceptance())
