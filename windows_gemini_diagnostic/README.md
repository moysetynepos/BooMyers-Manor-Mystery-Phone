# BooMyers Manor Gemini diagnostic for Windows

This is a temporary, standalone diagnostic utility. It does not import the game
engine, access Home Assistant or Asterisk files, or change the installed system.
It uses only Python's standard library; Docker, FFmpeg and administrator access
are not required.

## Run it

1. Download or copy only this `windows_gemini_diagnostic` folder to a Windows
   computer. You may put it on the Desktop.
2. Install Python 3 if it is not already installed:
   <https://www.python.org/downloads/windows/>. In the installer, select **Add
   python.exe to PATH**. A per-user installation is sufficient.
3. Double-click `Run-BooMyers-Diagnostic.bat`.
4. Paste the existing **BooMyers Mysteries** Gemini API key when prompted. The
   entry is hidden. The utility does not save it, print it, or put it in a URL
   or command-line argument. Do not send the key to anyone.
5. Confirm each requested test by typing `y`; press Enter to skip it. The story
   check is one small fictional JSON request. Each voice test is separately
   confirmed. TTS requests are spaced at least 22 seconds apart to respect the
   displayed 3 RPM limit. There are no automatic retries or older-model
   fallbacks. Authentication, billing, quota, and model-availability errors
   stop further tests.
6. Listen to the WAV files using Windows Media Player or another audio player.
   The console prints the exact output folder. When finished, delete the copied
   folder and, if a Windows long-path fallback was used, its
   `%TEMP%\BooMyersDiagnostic` folder. This does not affect the repository or
   Home Assistant.

On Windows, output is normally saved under `diagnostic_output` inside this
folder. If that path would approach the legacy Windows path-length limit, the
utility instead writes to `%TEMP%\BooMyersDiagnostic`; the selected absolute
path is printed before any API key is requested. This avoids creating the
manifest and temporary files under a long downloaded branch-directory name.

To make one additional, owner-confirmed story-only check after the first
diagnostic, open Command Prompt in this folder and run
`py -3 diagnostic.py --story-only` (or `python diagnostic.py --story-only`).
Enter the existing key at the hidden prompt and confirm the single story
request. This mode skips every voice test, never retries, and makes no request
if you decline confirmation. Its single request uses a 120-second timeout and
Gemini's documented low thinking level for a simple response. The same test
report is updated locally.

To compare Gemini 3.1 Flash Lite separately, open Command Prompt in this folder
and run `py -3 diagnostic.py --flash-lite-story-only` (or
`python diagnostic.py --flash-lite-story-only`). This separate mode uses the
documented `gemini-3.1-flash-lite` model with the same small fictional JSON
prompt and low thinking level, a 60-second timeout, and exactly one
owner-confirmed request. It makes no TTS calls or retries and does nothing if
confirmation is declined. The existing diagnostic and `--story-only` mode
remain on Gemini 3.8 Flash. The request uses Google's documented
[Gemini 3.1 Flash-Lite model identifier and JSON output configuration](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite)
and [thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking).

## Experimental three-stage generation pipeline

Assignment 16's authoritative next-phase requirements and backlog are in the
[development baseline](../DEVELOPMENT_BASELINE.md). This three-stage
pipeline is the selected experimental starting point for subsequent work, not
a production fallback. The separate two-request story-foundation experiment
below remains complementary.

This opt-in experiment builds the story first, then its puzzles, then the
complete radio drama. It does not replace or change the existing
single-request diagnostic mode below. Start it from this folder in Command
Prompt with this exact Windows command:

```text
py -3 diagnostic.py --multi-stage-mystery-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

The pipeline uses Google's exact `gemini-3.5-flash-lite` model identifier and
`thinkingConfig.thinkingLevel` set to `high`. The hidden API-key prompt is
unchanged. Before **each** of the three requests, the diagnostic displays the
current stage and asks for a separate `y` confirmation; any other response
cancels the pipeline at that point. Each request is sequential. A successful
run makes exactly three Gemini generation requests: one per stage. There are
no automatic retries, TTS requests, editorial-review requests, or model
fallbacks. Text requests are spaced at least 22 seconds apart, a conservative
three-requests-per-minute ceiling. The default stage timeouts are 600 seconds
for the Story Architect, 600 seconds for the Puzzle Designer, and 900 seconds
for the Radio Drama Writer. Each can be set independently with
`--story-timeout-seconds`, `--puzzle-timeout-seconds`, or
`--script-timeout-seconds` (30-3600 seconds).

1. **Story Architect** creates and structurally validates the complete
   narrative blueprint, including character motivations and voices, the
   opposing force's objective, the five discoveries and their consequences,
   escalation, confrontation, and outcomes. It does not design puzzles.
2. **Puzzle Designer** receives that validated blueprint. It must create
   exactly five deduction puzzles tied to the approved discoveries. The
   standalone [difficulty reference library](PUZZLE_DIFFICULTY_REFERENCE.md)
   defines all five reasoning levels, supplies varied worked examples, and
   selects two distinct mechanisms for this request. A pre-Stage-C gate checks
   evidence and derivation structure, difficulty minimums, and cross-stage
   references; subjective concerns are written to a local review file for
   human inspection. A puzzle that would require rewriting the story should
   be reported as a design problem, not silently retcon the blueprint.
3. **Radio Drama Writer** receives both validated blueprints and writes the
   complete case: speaker-tagged scenes, clues, progressive hints,
   acknowledgements, post-solution transitions, and endings. The diagnostic
   checks that every approved discovery and evidence item has a quoted
   dialogue location and that the script preserves the approved story and
   puzzle plans. A verbatim claim is checked literally. A paraphrase is only
   checked for a quoted location in the dialogue; the report explicitly marks
   its meaning as unverified and requiring human review. No semantic matcher
   is used as proof.

The final writer produces all five investigation scenes, hints, reactions,
and transitions in one response. This standalone diagnostic keeps its own
75-115-word and one-to-six-turn investigation bounds; it does not use the
ordinary production validator, whose hard limit is now 50-200 words with a
70-130-word recommendation. Only whitespace-separated words in each stage's
`dialogue_turns[*].text` count toward the diagnostic bound, not speaker labels,
transitions, hints, or recaps. The diagnostic prompt aims for 85-100 spoken
words to leave a margin without changing its validator's bounds. The word
count is a format check, not a puzzle-difficulty measure.
transitions have no word-count or fixed-format limit, and characters are not
forced into scenes where they do not belong. The response is still a
substantial structured-generation task. No live Gemini call was used to test
completion reliability or literary quality; the configured timeout does not
guarantee that the model will meet every structural requirement.

## Assignment 11A story foundation

The story-foundation experiment adds a canonical story bible and a separate,
non-mutating editorial review without replacing the existing three-request
baseline. Run it from this folder:

```text
py -3 diagnostic.py --story-foundation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

The mode uses Gemini 3.5 Flash Lite at High thinking and makes at most two
sequential text-generation requests: one for the validated story bible and one
for an independent editor report. Each request requires a separate `y`
confirmation. Both requests use versioned `responseJsonSchema` contracts and
local deterministic validation. No retries, TTS, puzzles, radio-drama scenes,
production writes, or telephone operations occur. The mode stops after
editorial review and always requires owner approval; an empty issue list is
not an approval or a quality guarantee.

The story bible includes a stable fact catalog, a five-stage player-knowledge
ledger, each supporting character's opening knowledge, and facts withheld until
the correct answer. The editor can report only concrete, cited issues. It
cannot return replacement facts or mutate the source story. Versioned
schemas, artifact envelopes, the local dependency manifest, the proposed
telephone acknowledgement/readiness/callback state machine, and the separate
story-model/TTS quota analysis are described in
[`MODULAR_GENERATION_FOUNDATION.md`](MODULAR_GENERATION_FOUNDATION.md).
Intermediate artifacts remain local under the output folder printed at
startup (normally the Git-ignored `diagnostic_output`; on Windows long paths,
`%TEMP%\BooMyersDiagnostic`). No live Gemini request was made during
development of the Assignment 11A foundation or this isolation diagnostic.

The Architect still writes all narrative content. During Stage A, the
diagnostic validates the five ordered stage numbers, rejects missing,
duplicate, or conflicting discovery identifiers, then derives `discovery_1`
through `discovery_5` from those stages before running the unchanged strict
Story Bible validator. Fact references, chronology, the knowledge ledger, and
narrative fields are never silently repaired during generation. A successful
Stage A run keeps the original response and any ID
normalization map as separate local development artifacts; Stage B receives
only the normalized Story Bible. The Story Bible, original response,
normalization map, and detailed Editor review may contain spoilers. The
technical run report stays spoiler-free, and the owner and Vicky do not need to
open generated story or review artifacts before playing.

### Assignment 11B targeted Story Foundation corrections

Run this from Windows Command Prompt in `windows_gemini_diagnostic`, replacing
`<run-id>` with the identifier in the original Story Foundation manifest
filename:

```text
py -3 diagnostic.py --story-correction-35-flash-lite --story-bible-manifest "artifact_manifest_<run-id>.json"
```

The correction mode validates and snapshots the original Story Bible, Editor
review, and manifest without editing them. It deterministically rebuilds the
player knowledge and per-character knowledge carry-forward fields from the
validated fact chronology and already-recorded character knowledge; it does not
write narrative prose or invent facts. A character-availability contradiction
requires creative judgment, so one narrowly scoped Gemini patch request may
replace only a cited discovery string, using existing fact IDs. The
correction and a fresh independent Editor review each require a separate `y`
confirmation. No entire-adventure regeneration, puzzle generation, TTS, or
production/telephone operation occurs.

Outputs are versioned and include source hashes, dependency hashes, and a
correction history. Reports remain spoiler-free. Owner approval stays pending;
if the fresh review still reports blocker/major issues, the correction is not
accepted for approval. Minor notes do not block owner review. No live Gemini
requests were made during development or testing.

### Investigate the Story Architect HTTP 400

The owner reported that the Story Architect still returned HTTP 400 after the
three `maxItems: 50` bounds were removed from the API schema. That disproves
the earlier bounds-only hypothesis; the rejected request's provider error body
was not retained, so those removals did not establish the cause. The latest
owner-confirmed isolation results are: minimal JSON returned HTTP 200, the
minimal formal schema returned HTTP 200, and the full Story Bible schema with
a short prompt returned HTTP 400 `INVALID_ARGUMENT`; the exact Story Architect
request (probe 4) was not attempted. This points to the full response schema
or its interaction with structured output, not the long Story Architect
prompt.

The owner then tested the same full Story Bible schema after removing all 11
`minItems`/`maxItems` array constraints from an in-memory copy. That request
returned HTTP 200 in 3.71 seconds (28 prompt tokens, 153 candidate tokens,
1,347 thinking tokens; 1,528 total). This strongly implicates the combined
array-bound constraints or their interaction with the complete schema, but
does not identify any individual constraint as the cause.

The API-facing Story Bible schema now uses that successful configuration: it
retains all 64 nodes, depth 7, 19 top-level properties, 52 required object
properties, and six type-compatible enums (25 values), while omitting every
array-size keyword. The deterministic local validator still requires 1-6
characters, exactly five ordered discoveries and knowledge-ledger entries,
at least three distinct failure endings, and 11-50 story facts. It also checks
the fact catalog, non-empty stage investigation and after-answer discoveries,
character knowledge coverage, discovery fact references, chronology and all
existing exact-field requirements. Invalid or incomplete generated stories
stop the workflow before the editor request; they are quarantined, not
accepted. The Story Editor receives the same validated Story Bible JSON and
its independent response schema now follows the same array-bound-free rule.

Google documents these schema keywords but warns complex schemas can be
rejected without publishing a numeric threshold. The live comparison is
evidence for the combined array bounds, not proof about a specific one. The
checked-in API schema does not weaken local story validation.

The earlier one-request schema-constraint isolation option remains available
as an acceptance probe against the current array-bound-free API schema:

```text
py -3 diagnostic.py --story-schema-constraint-isolation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 3
```

It still requires one explicit confirmation and makes at most one request.
The successful earlier test used exactly this schema configuration. Reports
remain sanitized and contain no request, response, prompt, theme, or
credential.

To retest the complete two-request Story Foundation workflow, run this command
from `windows_gemini_diagnostic` in Windows Command Prompt:

```text
py -3 diagnostic.py --story-foundation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 3
```

Confirm the Story Architect request and, only after its complete response
passes local validation, separately confirm the independent Story Editor.
The mode makes at most these two requests, with no retries, puzzle generation,
or additional stages.

### Story Editor HTTP 400 and Editor-only retest

The first successful Stage A run was followed by an Editor HTTP 400 after
0.49 seconds. The Editor schema was the only API schema still containing array
bounds (`maxItems: 100` on `issues`, `minItems: 1` on `source_paths`), the same
class of keyword that the live isolation test linked to the Story Bible
rejection. No provider error body was retained, so this is a strong but
unconfirmed hypothesis. The two bounds were removed from the API schema; the
local validator still requires at least one source path per issue and at most
100 issues, plus unique IDs, valid categories/severities, known fact IDs and
resolvable JSON Pointers. The Editor request now also keeps sanitised provider
metadata (status, allow-listed reason, schema field names only) if it fails.

To review an already validated Story Bible without repeating Stage A, run from
`windows_gemini_diagnostic` in Windows Command Prompt, replacing the manifest
name with the one from the successful Stage A run:

```text
py -3 diagnostic.py --story-editor-only-35-flash-lite --story-bible-manifest artifact_manifest_<run_id>.json
```

A bare file name is resolved in the output folder printed at startup. Before
asking for confirmation the mode validates the manifest, the Story Bible file's
SHA-256 and envelope, and the full strict Story Bible rules; it rejects missing,
invalid, stale, mismatched, approved/rejected, or already-reviewed artifacts and
makes no request. It then makes exactly one confirmed Editor request (no retry,
model fallback, TTS, or Stage A). The original manifest and Story Bible are
never modified or approved; the review is saved with a new manifest and a
spoiler-free `story_editor_only_report_<run>.json`. Owner approval stays pending.

Run this opt-in isolation mode from the diagnostic folder in Windows Command
Prompt:

```text
py -3 diagnostic.py --story-request-isolation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 3
```

The API key remains hidden. The utility inspects the local Story Bible schema
before offering a request. If inspection finds malformed structure or a
keyword outside its documented subset, it saves a local-only report and makes
zero API calls. Otherwise, each probe is shown separately and requires its own
`y` confirmation; any other input cancels at that probe. The sequence stops
immediately on a failed request or invalid minimal response. It never retries,
never falls back to another model, and cannot issue more than four requests.
Requests use the same `gemini-3.5-flash-lite` generateContent endpoint and High
thinking setting as the failing Story Architect, with at least 22 seconds
between calls. Each request has a 600-second timeout by default.

The probes increase the changed components one at a time:

1. Minimal prompt, JSON mode and High thinking, without a formal response
   schema. This checks basic model/endpoint access and the shared generation
   configuration.
2. The same minimal prompt plus a tiny formal JSON schema. A failure here after
   probe 1 succeeds points to the formal-schema request path, not specifically
   to any Story Bible field.
3. The full Story Bible schema plus a short acceptance prompt. A failure after
   probes 1 and 2 succeed implicates the full schema or its interaction with
   structured-output handling; it does not prove which keyword is responsible.
   The model may still generate a substantial schema-shaped response, so this
   probe can use more output tokens than the first two.
4. The exact Story Architect prompt, full schema, JSON mode and High thinking.
   A failure only here points toward the prompt/request-size/content interaction
   or another difference specific to the full request. Passing all probes
   makes the original rejection un-reproduced; it does not prove the story
   request will always succeed.

The smallest useful owner-controlled run is to confirm probes 1 and 2, then
continue only if they pass. Probe 3 is needed to test the full schema without
the full prompt; probe 4 is needed only if probe 3 passes and the owner wants
to isolate the exact Story Architect request. Review the report after every
probe and stop if Google reports authentication, quota, billing, rate-limit,
model-access, or any unexpected failure. The report distinguishes provider
metadata (an allowlisted Google status/reason or schema field location) from
the diagnostic's own fixed error category and the component-level inference
above. Missing provider metadata is reported as missing, not guessed.

For example, the console reports a failed component without printing Google's
free-form error:

```text
Request-isolation status: failure
Requests made: 3 of 4 maximum.
Only HTTP, timing, token-count, and allowlisted error metadata are saved.
Request isolation failed at story_schema_high. Sanitised category: http_error
```

The saved report may additionally contain an allowlisted
`provider_status`, `provider_reason`, or `schema_field_locations`; these values
appear only if the corresponding structured fields were present in Google's
error response and passed the local allowlist. If all probes pass, the console
reports success and four requests. If confirmation is declined, it reports the
probe where the run was cancelled and the count of requests actually made.

The local inspection reports schema size, nesting depth, array constraints,
and keywords in the documented subset; passing it is not proof that Google's
service accepts the schema. Reports are written under the selected output
folder printed at startup and retain only probe identifiers, statuses,
durations, token counts, schema metrics, and allowlisted provider metadata.
They do not retain API keys, headers, prompts, themes, request/response bodies,
generated story content, or Google's free-form error descriptions. As with all
live Gemini requests, usage and any applicable cost depend on the owner's
current project and quota; the full-schema probes may generate nontrivial
output. No live isolation request was made during development.

The output is saved locally under the selected output folder with a unique run
identifier: `story_blueprint_*.json`, `puzzle_blueprint_*.json`,
`puzzle_quality_review_*.json`, `generated_case_*.json`,
`evidence_review_*.json`, `rejected_stage_b_*.json`,
`rejected_stage_c_*.txt`, `story_architect_original_response_*.txt`,
`story_architect_id_normalization_*.json`, and
`generation_report_*.json`. The story and puzzle blueprints contain private
design material, including answers and proofs; keep them local. The report
contains per-stage request duration, response status, token usage when
provided, validation status, and a sanitized failure category. Story Bible
validation failures also identify the failing JSON Pointer, story stage, and
fixed validation reason; conflicting IDs include the expected stage ID or
related stage when applicable. It records only the normalization count and
separate artifact filenames, not descriptive source IDs. These details never
echo generated narrative values. The report contains no API key,
authentication header, prompt, or generated story text. Runs use
unique filenames and do not overwrite a previous successful case or modify
active game saves.

If a request or validation fails, the pipeline stops without retrying or
requesting a later stage. Previously validated blueprint files are preserved.
Rejected Stage B response text is saved byte-for-byte as extracted from the
model into `rejected_stage_b_*.json` for owner review, but is never saved as an
accepted `puzzle_blueprint_*.json`. Rejected Stage C text is likewise saved
separately and is never saved as a generated case. Both files are inside the
selected output directory; keep them private and do not add them to a PR. The
directory is Git-ignored when it is inside the utility; the Windows long-path
fallback is under `%TEMP%`.
The report names the failed stage and sanitized category. For cross-stage
validation failures, it also records fixed rule identifiers and, when the
identifier matches the safe stage-specific ID format, the affected puzzle
stage, referenced stage, and evidence identifier. It never copies model text,
dependency explanations, prompts, credentials, or generated values into the
report. Story Bible validation failures record the failed field, story stage,
fixed reason, and expected stage ID or related stage when applicable. The
normalization map and original response are separate spoiler-bearing files;
the report never copies their contents. Review the report alongside
quarantined output to identify what needs owner attention.
On success, the local `evidence_review_*.json` pairs each approved
discovery/clue with the quoted spoken text and marks any paraphrase needing
owner review. Reports contain only fixed categories and validation metadata,
not generated story text or error details. If a local file write fails, the
report records that preservation failed. Do not send API keys or
authentication details when asking for help.

The difficulty-3 findings supplied for Assignment 10B describe later puzzles
that mostly copy or concatenate numbers and a `cross_stage_deduction` label
without necessary prior-stage evidence. The reference library uses these as
negative examples. The earlier difficulty-1 findings documented below include
a fifth-stage scene with 71 spoken words; that previous count is not evidence
of the exact stage or word total in the separate live three-stage run.
The live difficulty-1 and difficulty-3 reports and generated attachments were
not present in this checkout, so the exact failing stage/count and the
specific mismatched Stage C theme value could not be inspected. The exact
validator conditions and these limits are documented in
[the difficulty reference notes](PUZZLE_DIFFICULTY_REFERENCE.md).

To compare with the prior one-request full-mystery method, run the same theme
and difficulty separately:

```text
py -3 diagnostic.py --mystery-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

That retained mode makes at most one owner-confirmed full-case request. The
older story-only, 3.1 comparison, default diagnostic, and voice tests also
remain available. Do not run any comparison automatically.

Automated checks enforce required fields and discovery order, exactly five
distinct non-reserved four-digit answers, puzzle-to-story IDs, proof answer
and evidence references, difficulty-specific evidence/step/dependency
minimums, ordered derivation dependencies, cross-stage evidence references
and labels, valid speaker tags and this diagnostic's own dialogue lengths
(75-115 words in one to six turns), The Operator in at least three stages,
three distinct hints, numeric and spoken-digit answer-leakage checks, literal
presence of verbatim claims, and script consistency with the approved
blueprints. They also require quoted dialogue locations for every approved
discovery and evidence item. The pre-Stage-C gate blocks objective structural
weaknesses and writes subjective quality concerns to
`puzzle_quality_review_*.json`; its digit-assembly pattern is only a human
review warning unless the exact digit sequence is present and the proof
explicitly declares concatenation/copying as the method, which blocks the
blueprint. Evidence and step counts are structural heuristics, not proof of
genuine difficulty; do not pad reasoning to satisfy them. Other primary puzzle
styles may cite earlier-stage evidence, while a `cross_stage_deduction` label
must have an actual, valid earlier-stage dependency; whether that dependency
is genuinely necessary remains a human judgment. Paraphrase wording is never
semantically auto-validated; it is explicitly marked for human
comparison in `evidence_review_*.json` and the report. Hint order is prompted
to progress from observation to method, but
hint usefulness is not inferred from word count and remains a human judgment.
Final-case validation reuses the diagnostic's production-compatible
structural checks. These checks cannot prove that a deduction is logically
unique, fair, or genuinely solvable, that a proof is correct, or that a story
is compelling, coherent, or well acted. A model-generated proof is not
verification. Human review of every puzzle and the complete drama is required
before any use.

**Production limits:** the saved final case is a diagnostic case JSON, not a
complete active production save, and direct save loading is not tested. The
Stage C coverage map is kept in the separate local evidence-review file and
removed before saving the case. Existing
diagnostic fields such as `theme`, `difficulty`, `story_arc`, `antagonist`,
`narrative_consequence`, and `success_transition` are not new production
features; see the compatibility notes below. No production gameplay,
telephone integration, Home Assistant, installed system, or Christmas
preparation files are changed.

Future production work remains separate: generate speaker-specific audio;
prerecord and play success transitions; persist transition progress for
pause/resume; support replay and audio caching; prepare all required audio
before Christmas call windows; and plan difficulty-weighted production games
with 5-10 stages. None of those production changes are implemented by this
diagnostic pipeline.

## Existing one-request full-mystery test

This opt-in test is the assignment's full story-generation comparison. In
Command Prompt, from this folder, run exactly:

```text
py -3 diagnostic.py --mystery-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

The test uses Google's exact `gemini-3.5-flash-lite` API model ID with
`thinkingConfig.thinkingLevel` set to `high`. The model page lists thinking and
structured JSON output as supported; Google's Gemini 3 thinking documentation
recommends `thinkingLevel` and defines the High setting:
[model details](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[thinking settings](https://ai.google.dev/gemini-api/docs/generate-content/thinking).
There is no model or thinking-level fallback. The hidden API-key prompt is
unchanged. The utility asks for confirmation immediately before its one API
request. Declining makes no request. No TTS, automatic retries, or editorial
review request is made.
The `--theme` value is fictional and may be any existing or future theme name
(1–100 characters); the default is `BooMyers Manor Mystery`. The five existing
difficulty levels are available with `--difficulty 1` through `--difficulty 5`;
the default is 3. Difficulty 1 remains approachable but still requires
deduction. Difficulty affects reasoning complexity, not story richness. The
selected theme and difficulty are recorded in the case JSON and report.

The default request timeout is 600 seconds. To choose another timeout, run,
for example, `py -3 diagnostic.py --mystery-35-flash-lite --timeout-seconds
900`. Allowed values are 30 through 3600 seconds. A timeout does not retry the
request.

The prompt first plans a connected adventure before deriving its five puzzles:
the central mystery or threat, initial knowledge, cast motivations, stakes,
escalation, and resolution. A solved stage must change what players know or can
do. Theme instructions explicitly support Christmas, detective, pirate,
supernatural, Gothic, wartime, dark-comedy, and future themes without forcing
every story into a murder investigation. It varies story events and puzzle
reasoning without requiring a betrayal, false suspect, reversal, or puzzle-style
distribution.

The recurring Operator is an undisclosed-identity, 1940s British G.P.O.-style
switchboard operator: professional, brisk, authoritative, dryly funny,
occasionally impatient, and increasingly suspicious of strange exchange
activity. She reacts to the scene rather than teaching the puzzle method, and
other characters are not crowded out. Each stage keeps the production dialogue
format, puzzle labels, spoken-clue and four-digit-answer rules, three
progressive hints, wrong-answer reactions, recaps, and endings.

Each stage adds a distinct `narrative_consequence` and a speaker-tagged
`success_transition` array. The transition is the radio-drama scene played
after a correct answer and before the next investigation; the fifth transition
plays before the victory ending. The scene can be a continuation, new caller,
interruption, discovery, warning, failed connection, or quiet revelation, as
the story warrants. No transition type, duration, or sequence is prescribed.
The array is stored with the case so a future player could use prerecorded
multi-character audio; this diagnostic does not generate or play transition
audio.

`story_arc` is a structured outline with `central_mystery`, `initial_knowledge`,
`stakes`, `escalation`, `resolution`, and `character_motivations`. The
diagnostic also records the selected `theme` and `difficulty`. Proofs may state
their four digits contiguously or as an unambiguous ordered digit sequence; the
validator checks that order and appends the equivalent contiguous answer to
the internal proof so the unchanged production proof check accepts it. This
fixes the previous false negative without accepting a different or reordered
answer. The previous failure was caused by the old validator's literal
substring check: a proof that derived `1234` as `1, 2, 3, and 4` was rejected
as `invalid_solvability_proof`. The provided dialogue and proof agreed on the
digits and order, so the reported category was a validator formatting false
negative, not a reasoning or spoken-evidence mismatch. Separately, that
uploaded case's fifth-stage investigation dialogue had 71 words against the
then-current 75-word minimum, so it would still fail with
`dialogue_word_count` after the proof-format issue was corrected. That genuine
structural limit is preserved. The diagnostic still requires every listed
supporting character to speak in the legacy one-request mode; the three-stage
pipeline allows supporting characters to remain off-mic when the scene does
not call for them. Both modes require dialogue speakers to match the declared
cast.

The standalone validator retains production-compatible checks for stage order,
speaker-tagged investigation-dialogue bounds, four-digit unique non-reserved
answers, proof fields, recognized puzzle tags, hints, wrong-guess reactions,
case metadata, and distinct failure endings. It additionally checks story-arc
shape, distinct stage consequences, known dialogue speakers,
speaker-tagged transitions, and that hints do not state the exact answer. The
repository tests also pass the normalized case fixture through the actual
production `validate_case_data` function. Production validation is not imported
at runtime because this Windows utility is intended to run independently from
this folder.

**Compatibility limits:** the diagnostic always requests exactly five stages,
while production accepts five to ten. The new `theme`, `difficulty`,
`story_arc`, `narrative_consequence`, and `success_transition` fields are
diagnostic-only; the current production engine tolerates unknown fields but
does not play transitions or use the story outline/consequence metadata. The
extra `antagonist` object (`name`, `motivation`, `consequences`) is also not a
production case field. Conversely, production validation adds a derived
`caller_speech` field to each stage, and production generation adds
`voice_profiles`; this diagnostic's saved case JSON contains neither. The
diagnostic also requires The Operator in at least three stages and every
listed supporting character to speak, which production validation does not
require. It requires at least four wrong-answer reactions, matching the
strictest production difficulty but exceeding the minimum for easier
difficulties. Normal production generation has no minimum puzzle-style count;
the separate Christmas preparation path currently requires four styles and is
not what this diagnostic tests. The case JSON is not a complete
`case_state.json`; production stores it inside a game-state envelope with
theme, difficulty, lives,
progress, villain, and case metadata. Therefore, a case that passes these
checks may be accepted as production `case_data`, but the saved file cannot
be loaded directly as an active game save without wrapping/populating that
state. Direct gameplay loading is not tested, so full production compatibility
is not claimed.

**Future production work (not part of this assignment):** the engine currently
advances directly from a correct answer to the next stage and consumes only
stage `dialogue_turns`; it has no transition sequence/state. Supporting these
scenes later would require preparing and caching each transition's
speaker-tagged audio, preserving turn order and voice assignments, playing it
after success and before the next clue (including the fifth-stage finale),
and saving a pending/finished transition state so pause/resume does not skip or
replay it incorrectly. Replay would need to reuse cached audio rather than
requesting Gemini again. Christmas preparation would need to pre-render and
validate every transition asset along with existing audio, update its asset
manifest/readiness checks, and keep the case and recordings ready before the
call window. No such production, audio, Christmas, Home Assistant, or Asterisk
changes are made here.

A passing result means **structural validation passed**; it does not establish
that clues are actually sound. **Editorial review is not run** because that
would be another API request and needs separate owner confirmation. **Human
review is still required**; Gemini must not be treated as proof of its own
puzzles. Automated checks cannot establish that the story is compelling,
consequences are meaningful, chronology is coherent, or spoken clues uniquely
support each answer.

To run the optional comparison only after the Gemini 3.5 test succeeds, issue
the same theme and difficulty in this separate command:

```text
py -3 diagnostic.py --mystery-31-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

It uses the same prompt and High thinking with `gemini-3.1-flash-lite`, makes
at most one independently confirmed request, and has the same 600-second
default timeout. The small-response `--flash-lite-story-only` option and all
existing Gemini 3.8 options remain available and unchanged. Compare the saved
cases for story and puzzle quality, and the reports for duration and token
usage. Do not run this option automatically or unless the first test succeeds.

Each run saves `generated_case_*.json` (or a text response if JSON parsing
fails) and `mystery_report_*.json` under the selected output folder printed at
startup. The in-folder output folder is Git-ignored; on Windows, a long source
path redirects output to `%TEMP%\BooMyersDiagnostic`. Reports contain model,
thinking level, configured timeout,
duration, HTTP status, token counts when returned, structural/editorial/human
review status, and a fixed error category. They never contain the API key,
prompt, generated story text, or raw HTTP error body. If the owner accepts both
generation prompts, the expected maximum is two API requests total: one for
each selected model. The first run alone makes at most one.

The assignment notes a 500-request/day free-tier allowance for both models.
Actual availability and whether a request is free depend on the owner's
current project, quota, and billing configuration. This diagnostic does not
change billing. If paid usage applies, cost is token-based and can vary with
input, generated output, and thinking tokens; check Google's current
[Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing) and the
saved usage counts. The request is deliberately bounded to one call and its
timeout, but generated token usage is not predictable in advance.

The script asks for Python 3. No extra packages are installed. If the launcher
reports that Python is missing, install it as above and run the launcher again.

## What it tests

- One small JSON response from `gemini-3.8-flash`, with JSON MIME output and
  low thinking level. The story-only mode uses a 120-second timeout; the
  default full diagnostic retains its 60-second timeout.
- The separately selected Gemini 3.1 Flash Lite comparison uses the same JSON
  request shape and low thinking level, with a 60-second timeout.
- An original Operator sample using the engine's Kore voice and exact Operator
  style profile.
- Samples using the engine's existing Algenib (Brackenreid) and Leda (Ogden)
  profiles, when each is confirmed.
- One explicit two-speaker TTS request using the engine's `multiSpeakerVoiceConfig`
  and per-turn `speechMetadata` structure. A failed multi-speaker request is
  reported as a failure; the utility never claims a single-speaker fallback
  succeeded.

At most five API requests are made in the default full sequence: one story
request and four TTS requests. Skipping tests reduces that count. Every report
records the model per test and the total requests attempted. The displayed AI
Studio limits do not guarantee that a model is available to this API key.
Story-only mode is limited to one story request and makes no TTS requests.

## Recordings and report

Files are written only under the selected output folder printed at startup
(normally `diagnostic_output` inside this folder, or `%TEMP%\BooMyersDiagnostic`
if the Windows source path is too long). Each successful speech test saves:

- An original recording as 24 kHz, mono, 16-bit PCM WAV.
- A telephone-format comparison as 8 kHz, mono, 16-bit PCM WAV. Conversion
  uses the production engine's same FFmpeg filtering, compression, volume and
  8 kHz conversion when FFmpeg is available. Without FFmpeg, it uses the
  engine's standard-library 3:1 average-downsample fallback. FFmpeg and other
  Python packages are not required to run the Windows utility.

`test_report.json` in the selected output folder records local test date/time,
model, success/failure, HTTP response status, sanitised error category,
request/audio durations, actual audio format, request count, and telephone
conversion result.
It contains no key, prompts, generated story text, full request/response bodies,
or HTTP error details. Network timeouts, connection failures, general HTTP
errors, quota exhaustion, rate limits, authentication errors, unavailable
models, and invalid responses receive distinct sanitized categories. The report
is safe to share for review.

## Automated tests and limits

The repository's unit tests mock Gemini responses. They check hidden/API-key
handling, URL/header placement, sequential request pacing and counting, error
classification and quota stopping, audio-format validation and telephone WAV
conversion, plus isolation from Home Assistant paths. Tests and compilation do
not make real Gemini requests.

Actual account authentication, current model availability, rate/quota behavior,
the produced character performances, multi-speaker turn order, and listening
quality remain unverified until the owner runs the tool. No billing is enabled
or changed by this utility.
