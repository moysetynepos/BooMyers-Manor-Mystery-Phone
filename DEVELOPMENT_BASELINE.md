# Assignment 16 — Live rehearsal report and revised development baseline

**Status:** Authoritative documentation baseline for the next development phase
**Rehearsal:** Wednesday 2 December 2026
**Repository reference:** Read-only audit of `main` at commit `7df176e`

This report records owner-provided rehearsal observations and separates them
from findings in the repository audit. It is not a reconstruction of private
game state or call logs. No credentials, puzzle proofs, transcripts, Christmas
plot details, or answer keys are included. Assignment 16 is documentation
only: it does not change production code, runtime configuration, model
settings, Christmas safeguards, or the live Home Assistant installation.

## 1. Confirmed live installation

| Area | Confirmed result |
| --- | --- |
| Adapter | Linksys PAP2-NA; firmware `3.1.9(LSc)`; hardware version `0.03.4`. |
| Adapter access | Advanced administrator interface was accessible without provider unlocking. No factory reset was needed. |
| LAN addresses | PAP2 `192.168.1.252`; Home Assistant `192.168.1.133`. |
| Telephone | Steepletone STP1960 reproduction rotary telephone, connected to `PHONE 1`. |
| Adapter routing | The old proxy setting was replaced with the Home Assistant LAN IP. |
| SIP | Extension `8000` registered successfully. |
| Dialling and media | Rotary pulse-to-DTMF dialling worked; G711a was preferred; AVT was selected for DTMF transmission; four-digit dial plan `(xxxxS0)` was used. |
| Provisioning | Automatic provisioning and firmware upgrade were disabled. |
| Physical result | Mechanical bell ringing and clear telephone audio playback were confirmed. |

A `5V 1.5A` adapter was used during this rehearsal. It is below the documented
`5V 2A` rating and is **not** the recommended permanent power supply. Use a
supply meeting the PAP2's documented rating for permanent installation.

The physical telephone and PAP2 were disconnected after the rehearsal to
preserve the Christmas surprise. Future private playtests should initially use
Linphone with the existing SIP infrastructure; do not reconnect the surprise
telephone for routine testing.

## 2. Successful live software tests

- Dial code `0001` played the prerecorded demonstration successfully.
- Dial code `0202` replayed audio successfully.
- `2101` eventually generated and played an ordinary Level 1 mystery.
- On a later attempt, Gemini 3.8 Flash Medium generation and independent puzzle
  review both succeeded.
- Natural Gemini-generated speech was delivered through the rotary telephone.
- Reported return-call latency was typically approximately 5–15 seconds.
- The owner observed approximately **£0.08** in AI Studio usage for the test
  session. This is one session's observation, not a guaranteed per-game cost.

## 3. Problems observed during the playtest

| ID | Confirmed observation |
| --- | --- |
| F-01 | Initial mystery generation failed with `stage_solvability_proof_invalid`. |
| F-02 | The first demonstration callback was missed because the handset had not been replaced quickly enough. |
| F-03 | The prerecorded demonstration and fallback speech sounded robotic and excessively fast. |
| F-04 | An answer submission of `4260` encountered a timeout. |
| F-05 | Subsequent attempts at `4260` were rejected as incorrect. |
| F-06 | A later hint related to a different puzzle. |
| F-07 | An unexpected additional return call occurred. |
| F-08 | Logs recorded failure to notify Home Assistant that call audio was ready. |

### H-01 — Likely explanation, not a verified reconstruction

The suspected explanation for the `4260` incident is premature game-state
advancement before its response audio was successfully prepared. The
read-only audit at `main@7df176e` found that relevant ordinary-game paths save
hint progress, stage advancement/lives, or terminal state before calling the
renderer (`mystery_phone/engine.py:3297-3378`, `handle_dial`). The queue can
then fall back to an unavailable recording after a rendering exception
(`mystery_phone/server.py:239-356`, `process_queue`). The checked-in README
also records a historical proof-format false negative and cautions that this
error category alone does not identify whether the same issue recurred; no
response from this individual live run is available here. This makes the
suspected failure mode plausible, but does **not** prove what happened in this
game. The available evidence does not reconstruct the exact `4260` state
transitions or establish that this caused the extra call or the failed
Home Assistant notification.

The audit also found that each accepted ordinary `/dial` request gets a new
job ID (`mystery_phone/server.py:774`), while the Home Assistant callback
automation is queued; a unique job ID is correlation, not deduplication.
`send_ready_webhook` retries failed notifications and logs after exhausting
its attempts (`mystery_phone/server.py:115-139`). These facts identify where
future idempotency and recovery work belongs, but do not establish that the
failed notification caused the extra call. The Christmas one-time claim and
answer acknowledgement must not be assumed to protect ordinary calls.

The same audit found that ordinary call processing currently waits
`HANDSET_RELEASE_GRACE_SECONDS = 1` after audio preparation, then sends the
ready webhook (`mystery_phone/server.py:25,339`); the required future minimum
is five seconds after confirmed handset replacement when reliable detection
is available. The current Christmas answer-acknowledgement and one-time-call
controls are separate safeguards and must remain intact.

## 4. Agreed technical requirements

### Transactional game progression and delivery

- Treat an accepted answer, hint, ending, and its audio as a recoverable
  transaction. Failed TTS/audio preparation must not silently consume an
  answer, hint, or ending, or leave the active puzzle out of sync.
- Preserve recoverable narrative audio and clues when a call, notification, or
  playback attempt fails.
- Make repeated accepted answers safe after delivery failure: replay or
  reconcile the same pending result rather than advancing twice or producing
  contradictory state.
- Protect request processing and ready callbacks against duplicates, stale
  jobs, and retries; a duplicate must not cause another state transition or
  unintended return call.
- Recover safely from busy, missed, interrupted, and unanswered calls without
  losing the pending result or making an uncontrolled retry.
- Diagnose `stage_solvability_proof_invalid` from available sanitized evidence;
  do not infer a semantic puzzle defect from the category alone and do not add
  unbounded or silent paid retries.

### Handset and call lifecycle

- Distinguish at least audio preparation, validated audio readiness, call
  origination, answer, and successful playback. A ready file or successful
  origination is not proof that the player heard it.
- Where handset replacement can be detected reliably, wait at least five
  seconds from confirmed replacement before originating the return call.
- Run audio preparation and this handset-replacement delay concurrently; the
  call may proceed only when both conditions are satisfied.
- Investigate physical handset detection in a later implementation
  assignment. Do not treat an Asterisk `Hangup` event alone as confirmation
  that the physical handset has been replaced.
- Retain spoiler-free operational diagnostics: report safe state, sanitized
  error category, and job correlation only. Do not log or expose puzzle
  answers, proofs, dialogue, personalisation data, or Christmas spoilers.
- Preserve existing Christmas safety controls, including disabled-by-default
  automations, the scheduled time window, one-time call latch, authenticated
  answer acknowledgement, cancellation/rehearsal separation, and private
  status reporting. No changes to those controls are authorized by this
  baseline.

## 5. Agreed creative specification

BooMyers Manor is an **interactive radio drama for adults** in which solving
puzzles advances an engaging story. It must not become a telephone quiz with
incidental storytelling.

- Level 1 is intended to take up to 30 minutes. Every difficulty is designed
  for adults; Level 1 still requires genuine observation, reasoning, or
  deduction, and higher levels progressively increase puzzle complexity.
- Preserve existing themes, difficulty selections, and dial codes.
- Normal clues must not explicitly give away the complete answer. Avoid
  repetitive arithmetic and excessive step-by-step instructions. Use varied
  puzzle mechanisms and progressive hints.
- Preserve independent puzzle validation and strengthen difficulty
  assessment. Investigate an answer-blind puzzle review; do not assume that
  the reviewer should receive the canonical answer or proof.
- Correct answers should trigger narrative progression, not repetitive
  Operator confirmation. The story development and next clue may be
  intertwined or presented consecutively in one return call.
- Write genuine character-to-character conversations, reactions, and
  relationships. Vary scene length to suit pacing and use a dedicated narrator
  selectively.
- Give stories meaningful stakes, developments, twists, and satisfying
  endings.
- Retain five lives, silently restore them after a correct answer, and
  communicate remaining lives after an incorrect answer with increasing
  urgency.
- Ordinary mysteries must retain genuinely different successful and
  unsuccessful endings.

### Personalisation

- Spooky Boo and Mister may occasionally appear as fictional characters or be
  referenced subtly, but their inclusion is optional and they must not appear
  in every adventure.
- They are the same age. Preserve established personalisation information
  accurately and allow meaningful involvement in fictional events and clues.
- Never invent observations about their current real-world behaviour. Avoid
  irrelevant comments about telephone cords or cats interfering with
  investigations.
- Inspect the existing private personalisation data and prompt usage in a
  future assignment before making any personalisation changes.

### Audio presentation

- Preserve the currently successful Gemini speech-generation models:
  `gemini-3.8-flash-tts` and the existing `gemini-3.8-flash-lite-tts`
  fallback. Improve presentation without changing model settings as part of
  this assignment.
- Give characters distinct voices and appropriate acting direction. Keep one
  exclusive, consistent Operator voice and use natural pacing.
- Support genuine multi-character scenes. Replace robotic bundled
  demonstration/fallback messages with natural prerecorded Operator audio.
- Add atmospheric sound effects and occasional background music without
  compromising clue intelligibility.
- Build a reusable local audio library, with multiple prerecorded variations
  of commonly repeated phrases where appropriate. Cache story-specific
  dialogue/audio and avoid unnecessary regeneration.
- Use original or appropriately licensed music and sound effects; record
  asset provenance and licensing requirements.
- The future Radio Drama Writer must be able to select approved local audio
  assets by identifier.

## 6. Christmas Eve special requirements

Save Santa must be a classic magical Christmas adventure, not a detective
mystery or pantomime. These are content requirements only; this document does
not reveal the plot, selected villain, puzzle answers, or ending scripts.

- Include Santa Claus, Mrs Claus, elves, and reindeer, plus a recognisable
  Christmas or winter antagonist selected from an approved pool.
- Create magical Christmas atmosphere, meaningful stakes, genuine character
  interaction, and a satisfying climax. Level 1 puzzles remain adult puzzles;
  the final puzzle may be Level 2. Santa personally thanks the players.
- Both successful and unsuccessful outcomes must save Christmas:
  - **Successful:** the players directly help defeat the villain and save
    Christmas.
  - **Alternative:** Santa and his allies overcome the villain; the players'
    contribution is acknowledged accurately and meaningfully even though they
    did not complete the adventure.
- The alternative is uplifting. This is a Christmas Eve-specific exception
  and must not change ordinary mystery failure semantics.
- Prepare and validate both endings fully in advance.

## 7. Revised modular generation direction

Assignment 20 implements an opt-in five-request experimental runtime pipeline:

1. **Story Architect**
2. **Puzzle Designer**
3. **Radio Drama Writer**
4. **Answer-blind puzzle review, followed by an Independent Story Editor**
5. **Existing Audio Producer workflow**

The Windows three-stage experiment documented in
[`windows_gemini_diagnostic/README.md`](windows_gemini_diagnostic/README.md)
and the complementary story-foundation experiment in
[`windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md`](windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md)
provided prior-art contracts for validated story facts, character knowledge,
dependencies, and review gates. The runtime adapter and its contracts are
described in [`MODULAR_RADIO_DRAMA.md`](MODULAR_RADIO_DRAMA.md). The existing
two-request whole-case production generator remains the default and
comparison baseline. A20 adds no repair loop, model fallback, new callbacks,
audio assets, or Christmas story content. Synthetic tests validate structure
and boundaries, not real creative quality.
A20A refines modular-only evidence, repetition history, bounded dialogue, and
structured multi-character endings without changing the production or
Christmas-preparation defaults; see the same architecture document.

## 8. Prioritised development backlog and traceability

The assignment numbers below are traceability labels, not GitHub issue numbers
or authorization to deploy changes. Assignments 15–19 are part of the
confirmed main-branch baseline; later assignments remain separate handoffs.

`F-01`–`F-08` are confirmed rehearsal failures or shortcomings, but not all
are diagnosed code defects. `H-01` is a suspected cause only. Sections 4–7
contain agreed requirements; The Mystery Archives DLC below is deferred
scope.

| Priority / assignment | Scope | Traceability and completion focus |
| --- | --- | --- |
| **Completed — Assignment 17: Transactional progression and audio delivery** | Make answer, hint, and ending transitions recoverable; preserve pending outcomes and audio when preparation or delivery fails. | `F-01`, `F-04`–`F-06`, `F-08`, and hypothesis `H-01`; see [`GAMEPLAY_RECOVERY.md`](GAMEPLAY_RECOVERY.md). |
| **Completed — Assignment 18: Call lifecycle and delivery reliability** | Bound retries, recover missed/interrupted calls, and preserve Christmas safeguards. | `F-02`, `F-07`; see [`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md). Physical handset replacement detection remains a future hardware investigation. |
| **Completed — Assignment 19: Adult story and puzzle quality** | Preserve the selected difficulty, varied reasoning, progressive hints, answer-blind review boundaries, and player-visible clue recovery. | Creative and puzzle contracts in §5 and [`PUZZLE_QUALITY.md`](PUZZLE_QUALITY.md). |
| **Assignment 20 — Modular storytelling and interactive radio drama** | Add structured story-first generation, puzzle/script separation, independent editorial review, narrative fact recovery, and natural correct-answer continuation as an explicit experimental path. Keep production default and existing mechanics unchanged. | Implemented experimentally; architecture and limits in [`MODULAR_RADIO_DRAMA.md`](MODULAR_RADIO_DRAMA.md). Comparative creative quality is not yet established. |
| **Assignment 21 — Character casting and approved personalisation** | Develop detailed casting/voice distinctions and any optional accurate personalisation using approved information only. | Preserve the exclusive Operator voice and all privacy boundaries in §5. Do not invent household or real-world facts. |
| **Assignment 22 — Detailed audio production** | Develop reusable Operator assets, licensed atmosphere/sound assets, mixing, production selection, and asset provenance without compromising clue intelligibility. | Preserve current TTS models, voice configuration, WAV playback, caching, and recovery architecture. |
| **Assignment 23 — Comparative generation testing** | Compare production and modular paths offline and through separately owner-confirmed ordinary-case trials; measure creative quality, puzzle fairness, latency, request/token use, and rejection rates. | Keep production as default until the owner reviews comparative results and approves any change. Never include the real Christmas adventure in comparison fixtures. |
| **Deferred — The Mystery Archives DLC** | Future optional library and replay-prevention features only; not a Christmas prerequisite and not part of the current implementation scope. | Deferred feature list below. Do not expand Assignments 20–23 with archive storage or content packs. |

### Deferred future feature: The Mystery Archives DLC

Potential later features are a validated reusable puzzle database; reusable
story plots and narrative structures; theme-specific story archives;
difficulty-specific puzzle libraries; parameterised puzzle variants; reusable
character and audio assets; game history and repetition prevention;
Gemini-assisted selection, adaptation, and narrative integration; and fully
offline prerecorded classic adventures. This remains deferred future scope.
