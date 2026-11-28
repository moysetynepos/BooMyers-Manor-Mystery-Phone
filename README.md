# BooMyers Manor Mystery Phone - Gemini source package

This package extracts the **original, uncorrected** proposed code and configuration from the supplied Word guide. It is for GitHub Copilot review, **not for direct deployment**.

## Contents
- `engine.py`: original Python game engine, including all themes and game rules.
- `asterisk/extensions.conf`: proposed Asterisk dial and ring contexts (snippets, not the full installed file).
- `homeassistant/configuration_snippet.yaml`: proposed `shell_command` snippet, not a complete Home Assistant configuration.
- `homeassistant/ring_mystery_phone.yaml`: proposed ring script.
- `homeassistant/mystery_phone_automation.yaml`: proposed webhook automation.
- `homeassistant/christmas_eve_2026.yaml`: proposed one-time Christmas automation.
- `ORIGINAL_GEMINI_SETUP_GUIDE.docx`: complete original document, including installation steps and optional sound effects.

## Important
The extraction preserves the document's code text; it does **not** validate the design or fix bugs. In particular, do not assume the API model IDs, Asterisk media mounts, cross-container webhook URL, Home Assistant shell-command runtime, or ring-back behaviour are correct.

No real API key is included. Do not commit secrets, credentials, private Home Assistant backups or personally identifying files. Use a separate **private** repository, unrelated to Tyne POS.

## Suggested first Copilot goal
Review the extracted code against the guide and produce a minimal, testable phone -> Asterisk -> prerecorded audio -> ring-back path. Keep the original game content for later integration. Do not deploy unverified changes to Home Assistant.
