# Repository development standards

These standards apply to every change in this repository:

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
- Test failure handling and recovery alongside successful operation, including
  relevant platform-specific behavior.
- Keep owner-facing recovery usable without programming knowledge, manual JSON
  inspection, or lengthy command-line investigations.
