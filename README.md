# BooMyers Manor Mystery Phone

BooMyers is an interactive audio-adventure platform. Ordinary gameplay uses
complete, reviewed, validated, locally prepared adventures. It does not need
an AI provider, API key, or Internet connection. The current authoritative
architecture, phased requirements, safety decisions, and unverified
installation assumptions are in
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

## Current Assignment 24 foundation

- `mystery_phone/`: Home Assistant add-on, existing transactional game engine,
  local prepared-adventure registry, and Asterisk/telephone delivery.
- `schemas/`: versioned prepared-adventure package contracts.
- `mystery_phone/prepared_fixture.py`: reproducible synthetic technical fixture;
  its tones are not production dialogue or accepted sound quality.
- `prepared_adventure_acceptance.py` and
  `Run-Assignment24-PreparedAcceptance.bat`: provider-free owner rehearsal.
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

## Offline owner acceptance

On Windows, run `Run-Assignment24-PreparedAcceptance.bat`. It needs Python
available through the `py` launcher but no Gemini key. It imports deterministic
valid and invalid packages through the real import path, exercises prepared
gameplay through the shared engine, forces provider boundaries to fail if
called, and writes a spoiler-conscious report under
`Desktop\BooMyers-Test-Results`.

For development, from the repository root run:

```powershell
py -3 -m unittest discover -s tests -q
py -3 -m compileall -q .
```

CI runs the offline suite on Linux and Windows. CI, fixture playback, and
repository tests are not proof of creative quality, human listening, owner
machine acceptance, Home Assistant deployment, Android playback, or physical
telephone acceptance. No owner installation or configuration is changed by
these checks.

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
- [`INSTALLATION.md`](INSTALLATION.md): read-only preflight and Assignment 24
  acceptance instructions; it does not authorize deployment.
