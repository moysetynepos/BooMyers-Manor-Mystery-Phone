#!/usr/bin/env python3
"""Plan or run an explicitly requested local authored-script audio batch."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

from mystery_phone import audio_library, engine, prepared_adventures
from mystery_phone.batch_producer import BatchProducer, BatchProductionError


def _read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise BatchProductionError(
            "input_unreadable",
            "A local JSON input could not be read.",
            stage="input",
        ) from None
    if not isinstance(value, dict):
        raise BatchProductionError(
            "input_invalid",
            "A local JSON input must contain an object.",
            stage="input",
        )
    return value


def _parser():
    parser = argparse.ArgumentParser(
        description=(
            "Produce reviewed prepared-adventure audio locally. Planning and mock "
            "mode are offline; live provider execution is never the default."
        )
    )
    parser.add_argument("adventure", type=Path, help="Reviewed authored adventure JSON.")
    parser.add_argument(
        "--production",
        type=Path,
        help="Optional local production-instructions JSON.",
    )
    parser.add_argument(
        "--audio-script",
        type=Path,
        help="Optional authored event-script JSON preserved as sources/audio_script.json.",
    )
    parser.add_argument(
        "--mode",
        choices=("plan", "mock", "offline-assets", "execute"),
        default="plan",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path(getattr(engine, "BASE_DIR", Path.home() / ".boomyers")),
    )
    parser.add_argument(
        "--library-root",
        type=Path,
        help="Defaults to <data-root>/audio_library.",
    )
    parser.add_argument(
        "--plan-hash",
        "--approved-plan-hash",
        dest="plan_hash",
        help="Exact plan hash explicitly approved for paid execution.",
    )
    parser.add_argument(
        "--max-requests",
        "--hard-request-limit",
        dest="max_requests",
        type=int,
        default=None,
        help="Hard ceiling for provider request attempts.",
    )
    parser.add_argument(
        "--approve-paid-spend",
        "--confirm-spend",
        dest="approve_paid_spend",
        action="store_true",
        help="Explicitly approve paid provider requests for the matching plan.",
    )
    parser.add_argument(
        "--enable-provider-execution",
        action="store_true",
        help="Explicitly enable live provider calls for this invocation.",
    )
    return parser


def run(argv=None):
    arguments = _parser().parse_args(argv)
    if arguments.mode == "execute" and not arguments.enable_provider_execution:
        print(
            "Live execution is disabled. Pass --enable-provider-execution together "
            "with --approve-paid-spend, --plan-hash, and --max-requests.",
            file=sys.stderr,
        )
        return 2
    try:
        adventure = _read_json(arguments.adventure)
        production = _read_json(arguments.production) if arguments.production else {}
        if arguments.audio_script:
            if "audio_script" in production:
                raise BatchProductionError(
                    "audio_script_duplicate",
                    "Supply the authored audio script either in production JSON or with --audio-script, not both.",
                    stage="input",
                )
            production["audio_script"] = _read_json(arguments.audio_script)
        data_root = arguments.data_root.resolve()
        library_root = (
            arguments.library_root.resolve()
            if arguments.library_root
            else data_root / "audio_library"
        )
        library = audio_library.AudioLibrary(library_root)
        store = prepared_adventures.PreparedAdventureStore(
            data_root / "prepared_adventures"
        )
        producer = BatchProducer(
            library,
            data_root,
            store=store,
        )
        plan = producer.create_plan(adventure, production)
        if arguments.mode == "plan":
            print(json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=2))
            print(
                f"Spoiler-free plan report: "
                f"{producer.reports_root / ('plan-' + plan['plan_hash'] + '.txt')}"
            )
            return 0
        job = producer.start_job(
            plan["plan_hash"],
            mode=arguments.mode,
            confirm_spend=arguments.approve_paid_spend,
            approved_plan_hash=arguments.plan_hash,
            hard_request_limit=arguments.max_requests,
        )
        while True:
            progress = producer.get_job(job["job_id"])
            if progress is None:
                raise BatchProductionError(
                    "job_disappeared",
                    "The local batch job checkpoint could not be read.",
                    stage="progress",
                )
            print(json.dumps(progress, ensure_ascii=False, sort_keys=True))
            if progress["status"] in {
                "completed",
                "needs_review",
                "failed",
                "billing_uncertain",
                "cancelled",
                "paused",
            }:
                break
            time.sleep(0.5)
        if progress["status"] == "completed":
            return 0
        return 1
    except BatchProductionError as error:
        print(
            json.dumps({
                "outcome": "failed",
                "code": error.code,
                "stage": error.stage,
                "error": str(error),
                "next_action": "Review the local spoiler-free production report.",
            }),
            file=sys.stderr,
        )
        return 1
    except (OSError, RuntimeError, ValueError):
        print(
            json.dumps({
                "outcome": "failed",
                "code": "local_processing_failure",
                "stage": "cli",
                "error": "The local production operation could not be completed.",
                "next_action": "Check the local source, storage, and audio-library configuration.",
            }),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(run())
