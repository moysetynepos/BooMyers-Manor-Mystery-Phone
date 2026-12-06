# Repository development standards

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
