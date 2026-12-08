# BooMyers Manor Mystery Phone

BooMyers is an interactive audio-adventure platform. Ordinary gameplay uses
complete, reviewed, validated, locally prepared adventures. It does not need
an AI provider, API key, or Internet connection. The current authoritative
architecture, phased requirements, safety decisions, and unverified
installation assumptions are in
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

## Assignment 25 implementation

- `mystery_phone/`: Home Assistant add-on, existing transactional game engine,
  local prepared-adventure registry, and Asterisk/telephone delivery.
- `mystery_phone/boomyers.html`, `boomyers.css`, and `boomyers.js`: responsive
  authenticated ingress interface for mobile gameplay and seven dashboard
  areas.
- `mystery_phone/mobile_interface.py`: spoiler-safe catalog, pinned-session
  actions, local audio access, prepared-package import, and support reports.
- `schemas/`: versioned prepared-adventure package contracts.
- `mystery_phone/prepared_fixture.py`: reproducible synthetic technical fixture;
  its tones are not production dialogue or accepted sound quality.
- `prepared_adventure_acceptance.py` and
  `Run-Assignment24-PreparedAcceptance.bat`: provider-free owner rehearsal.
- `mobile_interface_acceptance.py` and
  `Run-Assignment25-MobileAcceptance.bat`: provider-free acceptance of mobile
  gameplay through the shared engine.
- `mobile_interface_preview.py` and
  `Run-Assignment25-MobilePreview.bat`: isolated loopback-only browser preview
  with temporary data and external HTTP blocked.
- `tests/`: offline Python `unittest` suite.

The package contract is described in
[`schemas/prepared-adventure-manifest-v1.schema.json`](schemas/prepared-adventure-manifest-v1.schema.json)
and
[`schemas/prepared-adventure-v1.schema.json`](schemas/prepared-adventure-v1.schema.json).
Imports are staged and validated before publication. Revisions are immutable;
ordinary play pins its selected revision. A missing or invalid adventure
produces a local unavailable-content response, never a generation fallback.

The retained production and modular generation code is optional experimental
or advance-production infrastructure. It is disabled by default and is not an
ordinary gameplay route. Its earlier architecture notes remain for historical
context; [`MODULAR_RADIO_DRAMA.md`](MODULAR_RADIO_DRAMA.md) labels their scope.
The local Sound Archive and audio production tools are likewise not required
for gameplay.

## Owner controls in 0.1.18

Christmas readiness can be rehearsed with generic local switchboard test audio;
the soundcheck does not open or play the selected special package. The Control
Room also offers an offline twin-bell browser ringtone and a per-browser
**Ring on** preference. Optional partner notifications use the
`partner_mobile_notification_service` add-on option with a validated
`notify.mobile_app_*` service name; the option defaults to blank. The Adventure
Library supports themed confirmation before deletion, blocks removal of active,
paused, or armed adventures, and preserves shared Audio Library assets.

## Provider-free owner acceptance

On Windows, run `Run-Assignment24-PreparedAcceptance.bat` for the prepared
package and gameplay foundation, or `Run-Assignment25-MobileAcceptance.bat`
for the mobile service. To inspect the actual UI, run
`Run-Assignment25-MobilePreview.bat`, import the built-in deterministic test
fixture, and use the rendered player. All three use Python through the `py`
launcher and need no Gemini key. The Assignment 25 workflow independently imports two valid and one
invalid synthetic package, checks spoiler-safe metadata and local audio,
exercises mobile actions through the shared engine, and forces provider and
external HTTP boundaries to fail if reached. Each run writes an actionable,
spoiler-safe report under `Desktop\BooMyers-Test-Results`.

The Assignment 25 fixture answers are kept separately in
[`ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md`](ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md);
they are not included in support reports.

For development, from the repository root run:

```powershell
py -3 -m unittest discover -s tests -q
py -3 -m compileall -q .
```

CI runs the offline suite on Linux and Windows. CI, fixture playback, local
browser review, and repository tests are not proof of creative quality, human
listening, Windows owner acceptance, Home Assistant Supervisor ingress, Android
Companion App playback, or physical telephone acceptance. Assignment 24 owner
acceptance does not extend to Assignment 25. No owner installation or
configuration is changed by these checks.

## Historical references

The following documents describe retained systems or decisions that remain
useful within their clearly labeled scope. They do not override the current
prepared-only gameplay architecture:

- [`CREATIVE_FRAMEWORK.md`](CREATIVE_FRAMEWORK.md): canonical creative resource
  identities and retired theme compatibility.
- [`AUDIO_PRODUCTION.md`](AUDIO_PRODUCTION.md): existing advance-production
  and audio-library capabilities; not a runtime gameplay dependency.
- [`MODULAR_RADIO_DRAMA.md`](MODULAR_RADIO_DRAMA.md): retained experimental
  generation implementation.
- [`INSTALLATION.md`](INSTALLATION.md): read-only preflight and provider-free
  Assignment 24/25 acceptance instructions; it does not authorize deployment.
- [`FRONTEND_CONTROL_INVENTORY.md`](FRONTEND_CONTROL_INVENTORY.md): visible
  control actions and verification boundaries for the seven dashboard areas.
- [`docs/assignment25/visual-review/INDEX.md`](docs/assignment25/visual-review/INDEX.md):
  rendered Assignment 25 mobile and desktop screenshots, plus a downloadable
  collection.
