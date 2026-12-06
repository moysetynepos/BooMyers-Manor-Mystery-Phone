# Repository development standards

## Current product architecture

[`DEVELOPMENT_BASELINE.md`](../DEVELOPMENT_BASELINE.md) is the authoritative
project specification. Normal gameplay is prepared-adventure-only: use
reviewed, validated local packages through the existing transactional engine.
Never route ordinary play, hints, wrong-answer reactions, transitions,
recaps, endings, pause/resume, or missing-content paths to a provider. Live
generation and synthesis are retained only as disabled-by-default experimental
or advance-production tooling.

Keep package schemas, import validation, registry revisions, and readiness
states explicit and fail closed. Never replace a valid revision after a failed
import; pin active games to their selected revision; keep special events
inactive unless a separately approved readiness phase explicitly activates
them. Preserve existing Asterisk/DeliveryJournal safeguards and do not make
live calls, paid requests, Home Assistant changes, deployments, or Christmas
automation changes during development. Assignment 25's authenticated responsive
interface uses the existing registry, pinned revisions, transactional engine,
and ingress; do not introduce a second game engine, native Android application,
or browser-visible service credentials.
Reuse the permanent responsive frontend and interaction requirements in
`DEVELOPMENT_BASELINE.md` for all dashboard and player changes.

The current theme profile and historical dial assignments remain stable.
Classic Pirates code 21 is retired from normal selection and Random Surprise
and must not be reassigned. Assignment 25 implements the mobile web player and
seven-area dashboard foundation, but not owner deployment or Android
acceptance. Keep Assignment 26's authored-script audio pipeline, large
adventure library, advanced archive/deletion workflows, and Christmas story
content deferred. Do not make paid provider requests or live calls, alter the
owner's Home Assistant installation, or activate Christmas schedules.

These standards apply to every change in this repository:

- **ANTICIPATE FAILURES. DIAGNOSE FAILURES. RECOVER FROM FAILURES. REPORT THE
  FINAL OUTCOME.** Design for unattended operation: identify foreseeable
  failure modes, retain useful secret-safe evidence, recover deterministically
  where safe, bound provider expenditure and elapsed time, and leave a clear
  final success, recoverable, or permanent-failure outcome with an actionable
  next step.
- Anticipate foreseeable failures while implementing each feature; make useful
  diagnostics and recovery part of the feature rather than a later add-on.
- When something fails, report what failed, where it failed, why it failed when
  known, relevant expected and actual values, provider errors, processing stage,
  exception details, and a recommended next action.
- Preserve enough technical evidence to diagnose problems without requiring an
  owner to reproduce them unnecessarily. Automatically save a concise,
  human-readable report in the established local test-results location after
  each test or preparation operation, including failures and cancellations.
- Never include credentials, tokens, or other secrets in diagnostic output.
- Preserve successful work if later processing fails. Never automatically
  repeat a paid provider request; require appropriate, explicit authorization.
- Never infer success from output-file existence. Validate the output content,
  required metadata, and the underlying operation outcome.
- Never discard accepted or recoverable paid work, reset a cumulative request
  ceiling, or increase spending authority implicitly.
- Do not weaken validation to obtain a passing test, and do not introduce
  unbounded retry loops. A billing-uncertain request is not safe to repeat.
- Test failure handling and recovery alongside successful operation, including
  relevant platform-specific behavior.
- Keep owner-facing recovery usable without programming knowledge, manual JSON
  inspection, or lengthy command-line investigations.
- Treat Windows as the primary target from the start. Account for filesystem
  paths (including equivalent short and long names), temporary-file cleanup and
  open handles, subprocess arguments, console input, and cancellation; test
  filesystem behavior rather than assuming path strings are identical.
- Carry resolved CI failures forward as regression cases. Fix compatibility
  assumptions instead of weakening tests to make checks pass.
- Report offline tests, simulated-provider tests, Linux/Windows CI, live-provider
  verification, and owner acceptance as separate evidence; never claim an
  unperformed check.
- Run relevant automated checks before completion. When Windows is unavailable
  locally, use the Windows GitHub check and distinguish CI coverage from owner
  machine testing.
