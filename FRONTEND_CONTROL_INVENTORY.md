# Assignment 25 frontend control inventory

This inventory covers the Assignment 25 web application and the existing
Sound Archive management page it links to. It describes actual controls, not
future category mock-ups.

## Evidence boundary

The local fixture-backed browser preview was exercised at 320, 360, 390, 412,
768, 1024, and 1440 CSS pixels, plus mobile landscape at 844×390. The review
included real clicks, custom selections, navigation, gameplay, import success
and rejection, report downloads, and responsive overflow checks. The preview
simulates ingress paths; it is not the Home Assistant Supervisor, Android
Companion App, or Windows owner installation.

Automated evidence is `python -m unittest tests.test_mobile_interface -q` and
`python mobile_interface_acceptance.py --results-root <temporary-folder>`.
These cover authorization, same-origin action protection, local audio ranges,
stale/duplicate actions, prepared gameplay, invalid-package preservation, and
zero provider/external-HTTP calls. The existing Sound Archive preparation UI
contains explicit paid or external-production actions; none was started during
Assignment 25 verification.

The 18 required mobile screens and three desktop examples are available as
PNGs, with state and viewport details, in
[`docs/assignment25/visual-review/INDEX.md`](docs/assignment25/visual-review/INDEX.md)
and the adjacent downloadable ZIP.

## Shared shell and dashboard

| Control | Action and processing | Success, failure, and disabled behavior | Verification evidence |
| --- | --- | --- | --- |
| BooMyers wordmark | Navigates to Main Dashboard; client view changes only. | Active engine state is loaded from the server and is not reset. | Browser navigation and dashboard render. |
| Sections | Opens the custom BooMyers navigation dialog; selecting a destination closes it and navigates. | Close, Escape, and safe outside dismissal return to the prior page; current destination is identified. | Open/close and destination navigation exercised repeatedly; active game state remained intact. |
| Main Dashboard — Adventure Library | Opens the prepared catalog. | Readiness status is displayed; loading/error states provide retry rather than false zero counts. | Browser navigation and library loading. |
| Main Dashboard — The Telephone | Opens the mobile player/current adventure view. | No active game offers the library and local test keypad; an active/paused game opens the existing player and does not expose a competing test dial. Physical-call availability is not implied. | Browser navigation, test keypad and player state. |
| Main Dashboard — Random Surprise | Opens a custom theme/difficulty sheet using eligible unplayed entries. | No matches disable Play on Mobile and explain how to change the selection; no generation fallback. | Custom sheet and selection opened; randomized local start exercised. |
| Main Dashboard — Resume Adventure | Opens an existing safely paused game. | Disabled with “No resumable adventure” when no paused game exists. | Dashboard state and disabled state inspected. |
| Main Dashboard — Christmas Eve | Opens protected readiness information. | Not-available/inactive status; no start, schedule, rehearsal, or delivery action. | Actual page and screenshot reviewed. |
| Main Dashboard — The Archives | Opens management navigation to Sound Archive, Production Office, and Control Room. | These areas remain below everyday gameplay controls. | Navigation and destination clicks. |
| Shared notifications — Dismiss | Hides the current message. | Success may expire after 4.5 seconds; important warning/error messages persist until dismissed and are not replaced by routine processing/success notices. Toast text does not block underlying page actions. | Rejected import warning remained after report download; the report button remained clickable while the warning was visible. |
| Shared custom dialogs | Cancel/Close returns to the previous view. Confirmation actions show processing state and prevent duplicate submission. | Cancel is the safe default; destructive dialogs do not close by Escape or outside click. A failed action re-enables Confirm and keeps an inline error. | Gameplay end confirmation and import-result dialog exercised; no JavaScript `alert`, `confirm`, or `prompt` was invoked. |

## Adventure Library and information

| Control | Action and processing | Success, failure, and disabled behavior | Verification evidence |
| --- | --- | --- | --- |
| Played status segmented control | Filters Unplayed, Played, or All; reloads the actual catalog. | Active option is announced with `aria-pressed`; errors show a retry page. | Unplayed filter and empty result state exercised. |
| Theme tiles | Toggle a theme filter and update actual results/counts. | Selected tile is identified; empty results show Clear Filters and Import Adventures. | Theme selected and empty state screenshot reviewed. |
| Theme, Difficulty, Length selectors | Open custom option dialogs; selection applies immediately. | No native `<select>` or Android choice dialog is used in the mobile library. | Theme/difficulty custom selector opened and selection exercised. |
| Title search | Debounced server query; preserves focus/caret while results refresh. | Search is length-limited; request failure keeps the page and offers retry. | Filter/search flows and empty result reviewed. |
| Clear Filters | Resets all additional filters and reloads the library. | Remains available in the empty-state card where filters caused no matches. | Empty-state action inspected. |
| Adventure card | Opens spoiler-safe information for that adventure. | If detail fetch fails, explains unavailable content and offers Back to Adventure Library. | Card-to-detail navigation exercised. |
| Back to Adventure Library | Returns to the catalog without modifying the current game. | Uses the same pinned revision and played status. | Detail navigation exercised. |
| Play on Mobile | Starts the selected prepared revision through the shared engine. | Shows processing; duplicate submissions are blocked. Existing active sessions open a custom conflict choice; failure remains visible and the control recovers. | Start, stale-action, duplicate-action and provider-fence tests; browser player start. |
| Ring the Physical Telephone | Opens an explanation of the required originating Asterisk context. | No browser call is attempted; existing correlated telephone route is unchanged. | Availability text and action path inspected; no call made. |
| Mark as Played / Unplayed | Opens a custom confirmation and updates only the played marker with an expected-status guard. | Active/paused adventures cannot be overridden; conflict is reported, not silently applied. | Compare-and-set and repeated-update behavior covered by focused automated tests. |

## Mobile player and keypad

| Control | Action and processing | Success, failure, and disabled behavior | Verification evidence |
| --- | --- | --- | --- |
| Custom transmission play/pause | Uses the local HTML audio element; reports actual playback state and position. | Browser playback failure preserves the game and shows a persistent actionable message; play requires a user gesture. | A missing local audio token triggered the media error path; lives, status, revision, and state version were unchanged. Replay Scene restored a valid recording URL and ready state. |
| Playback position | Seeks within the current recording only when duration is known. | Disabled before media metadata is available. | Player position and responsive layout inspected. |
| ENTER ANSWER | Opens the dedicated three-column telephone keypad. | Disabled unless the game is active or while an action/transport is recovering. | Keypad navigation exercised. |
| Request Hint / Replay Scene | Sends one identified local action through the engine. | Processing prevents repeats; backend failure preserves state and shows a persistent error. | Automated action tests and browser actions. |
| Pause / Resume Adventure | Sends pause or resume action; only the relevant control label changes. | Disabled in invalid states; local audio is paused on pause. A physical delivery in flight blocks mobile resume. | Automated lifecycle and transport-conflict tests; the in-flight delivery simulation rejected resume without changing the pinned revision, stage, or lives. Browser pause/resume also passed. |
| End Adventure | Opens destructive custom confirmation; Cancel is safe default. | Confirm explicitly abandons and marks played; failure returns an inline dialog error and re-enables the action. | Confirmation, cancellation, and abandonment exercised. |
| Keypad digits 0–9 | Appends one digit, preserving leading zeroes; never auto-submits. | Disabled after four digits, while locked, or outside an active game. | Four-digit entry, leading-zero retention, and draft navigation checked in browser. |
| Keypad `*` and `#` | No action; displayed disabled because puzzle answers are four digits. | Always disabled for answer entry. | Accessible labels and disabled state inspected. |
| Back to Adventure | Returns without evaluating or consuming a life. | Draft remains available on ordinary back-and-forth navigation. | Draft retention and return navigation exercised. |
| Delete / Clear | Removes the last digit or entire draft. | Disabled when the draft is empty. | Keypad editing exercised. |
| Submit Answer | Enabled only for exactly four digits; submits explicitly and clears on confirmed response. | Wrong answer updates lives; stale/failed response retains the draft and reports the outcome. | Correct/wrong answer and life behavior verified in browser and backend acceptance. |
| Direct Dial Code Keypad | Opens from The Telephone only when no adventure or physical transport is active; submits one four-digit code to the existing test-dial ingress route. | Uses the same themed 3×4 keypad; `*`/`#` are disabled. The server allowlists non-destructive local codes, checks state version and duplicate identity, and never originates a phone call. Ambiguous failures retain the same action identity for safe recovery. | An intentionally disallowed request returned HTTP 400, kept the input available, and displayed an error; a subsequent valid local request returned 200. No call was placed. |

## The Sound Archive

| Control | Action and processing | Success, failure, and disabled behavior | Verification evidence |
| --- | --- | --- | --- |
| Deferred category tiles | Character Voices, The Operator, Music Collection, Sound Effects, and Atmospheres are static status cards. | Not styled or exposed as buttons; marked Not implemented. | DOM role/cursor checked; no action handlers are attached. |
| Audio Management links | Open the existing authenticated local audio library. | Ingress-root CSS, JavaScript, and API routes are used; route failure is visible. | Nested-page asset path bug fixed; browser loaded the page and APIs with zero new console errors; HTTP regression test added. |
| Recording search/list filters | Search, State, Theme, Category, and Character update the local list. Selectors open custom themed list dialogs; multi-selects require Apply Selection. | Empty results are explicit; request failures remain in the status area. Native selects are hidden, removed from tab order, and replaced by styled custom controls. | Theme and State dialogs were opened, selected, cancelled, and reopened; 17 custom triggers were present and zero native selects were visible. |
| Recording list item | Opens local recording details and metadata. | Empty library shows “No recordings match these filters.” | Empty-state page inspected; no owner data was accessed. |
| Original / telephone preview | Custom Play/Pause and seek controls use local recordings. | Position is disabled until duration is known; play errors are reported in the archive status. | Control implementation inspected; no accepted recording was changed. |
| Save descriptions / Upload and validate / Validate and replace | Save metadata or add a new local recording revision; each request displays server outcome. | Validation/API errors stay visible; replacement uses revision preconditions. | Existing API paths retained; no owner library mutation was performed. |
| Disable without deleting | Custom destructive confirmation; disables future use while preserving files/history. | Cancel is safe; server conflict/error is displayed. | Handler and confirmation path inspected; not run against owner content. |
| Import audio-library bundle | OS file picker followed by custom confirmation and validated import; reports imported/already-present/revision counts. | Existing IDs are not replaced; errors remain in the status panel. | Ingress routes remain authenticated; no bundle was imported. |
| Collection selector / Preview collection / attribution CSV | Custom collection selector; preview is read-only and reports installed/eligible/missing counts; CSV is downloaded locally. | Expired pricing is called out; preview makes no paid request. | Preview API and status loaded; no paid preparation was started. |
| Prepare selected assets / Start Operator phrase batch / Prepare and store Kore recording | Existing owner-initiated advance-production actions; provider attempts require explicit request caps and consent. | Backend reports job state, errors, uncertain results, and remaining authorization; retries require separate approval. | Not activated or manually tested: Assignment 25 verification made zero paid/provider or external-acquisition requests. |
| Preparation-job retry/resume/cancel | Existing job actions preserve accepted results and require explicit additional authorization where needed. | Per-item failures/uncertain results remain visible; cancellation is bounded to the current item. | Not activated during this assignment to avoid provider or external-acquisition work. |

The local Sound Archive review generated one browser console resource-error
line for the intentionally rejected direct-dial HTTP 400 described above; the
client displayed the failure and recovered on the next request. The remaining
captured page/API requests were loopback-only. That expected negative response
is not an uncaught JavaScript exception.

## Production Office, Christmas Eve, and Control Room

| Control | Action and processing | Success, failure, and disabled behavior | Verification evidence |
| --- | --- | --- | --- |
| Download Deterministic Test Fixture | Downloads a synthetic prepared ZIP through the local ingress. | Download outcome is shown; fixture is explicitly test material. | Browser download completed and file was used for package import testing. |
| Choose prepared adventure ZIP packages | Opens the operating-system file picker; selected filenames and sizes are listed. | Each selection can be removed; import remains disabled with no selection. | Two fixture files selected and listed in browser. |
| Remove selected package | Removes only that file from the pending browser selection. | Remaining selection and import availability update immediately. | Control present and selection list rendered; multi-file selection exercised. |
| Import Prepared Adventures | Uploads up to eight ZIPs/64 MiB total; busy state prevents duplicates; each result is independent. | Actual imported/already-available/rejected/incomplete counts, validation, next action, and persistent warning/error are shown. Existing content is preserved on rejection. | Browser submitted one valid and one intentionally invalid package; result dialog and warning notification verified. |
| Download Import Report | Downloads the server-created spoiler-safe report from result details or the Production Office. | Download failure is reported; successful downloads do not hide an unacknowledged package warning; retrying the download does not repeat the import. | Browser download completed from the import-result dialog and Production Office while the warning remained visible. |
| Christmas Eve | Read-only readiness information. | No enabled start, schedule, rehearsal, or delivery action while unavailable. | Actual status and screenshot reviewed. |
| Control Room status rows | Read-only actual registry/gameplay/audio/telephone status. | Missing values remain unavailable rather than showing fabricated readiness. Deferred tiles are static. | Actual page/screenshot reviewed; no deployment or telephone call. |
| Export Support Report | Downloads a concise spoiler-safe owner report. | Failure remains visible; report excludes answers, hidden story, credentials, private profile data, and protected Christmas content. | Browser download completed and report content inspected. |
