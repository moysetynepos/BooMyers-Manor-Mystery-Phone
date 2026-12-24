# Assignment 21: Theme, Character, Voice and Personalisation Framework

> **Scope:** This is the retained canonical creative-resource catalogue and
> historical generation-context reference. Normal gameplay selects prepared
> adventures from the registry; this document does not authorize live
> generation. Classic Pirates, code 21, remains reserved but is retired from
> active selection and Random Surprise. Assignment 24's current architecture
> is in [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

The local, provider-independent creative catalogue is implemented in
`mystery_phone/creative_resources.py` (`CREATIVE_BIBLE_VERSION` 1.0.0,
schema version 1). Theme and character identifiers are stable machine keys;
display names and legacy display names are descriptive, not identifiers.
The catalogue is versioned source data, not a content-library service.

## Canonical theme identities and legacy codes

The historical Assignment 21 catalogue contains 25 theme profiles plus
Random Surprise. Normal selection now has 19 active theme identities plus
Random Surprise. Classic Pirates, Christmas Murder Mystery, The League of
Gentlemen / Psychoville, Haunted Seaside Pier, Murder on the Midnight Crossing,
and Murdoch Mysteries are retired but retain their canonical identities and
reserved codes.
The table preserves canonical identities and code assignments, not a guarantee
that an adventure package is available. Each active theme keeps its five
established difficulty choices, `TT01` through `TT05`; `TT` below is the
two-digit theme code.

| Theme code | Difficulty codes | Theme status and profile |
| --- | --- | --- |
| `11` | `1101`–`1105` | Save Santa — `save_santa`: American Santa (70) or British Father Christmas (30) |
| `12` | `1201`–`1205` | **Retired: Christmas Murder Mystery** — `christmas_murder_mystery`: period or modern |
| `13` | `1301`–`1305` | Christmas Ghost Story — `christmas_ghost_story`: Dickensian Victorian, classic British supernatural, or American supernatural |
| `21` | `2101`–`2105` | **Retired: Classic Pirates** — `classic_pirates`; code preserved and never reassigned |
| `22` | `2201`–`2205` | Ghost Ship Pirates / The Fog — `ghost_ship_pirates_the_fog`: original 1980 film continuity or fictionalized North East original |
| `23` | `2301`–`2305` | Stephen King Horror — `stephen_king_horror`: one eligible work/continuity, published under King's own name through *Cell* (2006) |
| `24` | `2401`–`2405` | **Retired: The League of Gentlemen / Psychoville** — `league_of_gentlemen_psychoville`: choose one programme; no crossover |
| `25` | `2501`–`2505` | Gothic Haunted Mansion — `gothic_haunted_mansion`: American Haunted Mansion attraction |
| `26` | `2601`–`2605` | **Retired: Haunted Seaside Pier** — `haunted_seaside_pier`: historical or modern pier |
| `27` | `2701`–`2705` | Village That Vanished — `village_that_vanished`: isolated folk-horror disappearance |
| `28` | `2801`–`2805` | Silent Hill — `silent_hill`: compatible game continuities, including separately modelled original/remake interpretations; no films |
| `29` | `2901`–`2905` | Resident Evil — `resident_evil`: compatible video-game continuities only; no live-action characterizations |
| `31` | `3101`–`3105` | Victorian Sherlock Holmes — `victorian_sherlock_holmes`: Jeremy Brett or Peter Cushing Victorian interpretation |
| `32` | Reserved | **Retired: Murdoch Mysteries** — `murdoch_mysteries`: retained for historical Sound Archive cleanup only; not selectable or randomly assigned |
| `33` | `3301`–`3305` | Agatha Christie Whodunnit — `agatha_christie_whodunnit`: Miss Marple or standalone original mystery; no Poirot |
| `34` | `3401`–`3405` | BooMyers Manor Cat Caper — `boomyers_manor_cat_caper`: domestic caper using available private cat profiles |
| `35` | `3501`–`3505` | **Retired: Murder on the Midnight Crossing** — `murder_on_midnight_crossing`: overnight train, ferry, or steamship |
| `36` | `3601`–`3605` | Great British Cat Conspiracy — `great_british_cat_conspiracy`: large-scale feline espionage, distinct from the domestic caper |
| `41` | `4101`–`4105` | 1940s Wartime Coastal Wireless — `wartime_coastal_wireless_1940s`: coherent 1939–1945 radio-drama setting |
| `42` | `4201`–`4205` | 1930s Haunted Hotel — `haunted_hotel_1930s`: original American Hollywood Tower Hotel attraction |
| `43` | `4301`–`4305` | Hammer Horror — `hammer_horror`: classic Hammer-era interpretation |
| `44` | `4401`–`4405` | Daft British Village Caper — `daft_british_village_caper`: original fictional village |
| `45` | `4501`–`4505` | The House Is Calling — `the_house_is_calling`: fictionalized manor telephone mystery |
| `46` | `4601`–`4605` | The Last Shift — `the_last_shift`: historical mining shift or later impossible transmission |
| `47` | `4701`–`4705` | Midnight Conservatory — `midnight_conservatory`: historical or modern conservatory |
| `50` | `5001`–`5005` | Random Surprise — `random_surprise`: selects an eligible unplayed prepared ordinary adventure from active themes |

All canonical theme identities and existing dial-code assignments are
preserved. The nine allocations made by Assignment 21A are `26`, `27`, `28`,
`29`, `35`, `36`, `45`, `46`, and `47`. A code remains reserved even when its
theme is retired or no prepared adventure is available.

All 130 dial allocations remain reserved: 125 historical theme/difficulty
codes across all 25 themes, including retired themes, and five Random Surprise
choices. The allocations were checked against system/replay/Christmas commands
and Easter-egg codes; there are no conflicts. There are 100 active launch
codes: five difficulties for each of 19 themes plus five Random Surprise
choices.
New theme choices are also reserved against puzzle answers. Random Surprise
selects among the 19 active adventure themes, carries the requested difficulty
into the selected case, and cannot select itself.

The spoken `0000` directory has been updated. The printable Switchboard
Directory/card is not maintained in this repository; update that owner-held
artifact separately before physical play. No printable asset was generated
or deployed for this assignment.

### Existing descriptions revised

The stored legacy display names are retained in the resource records where a
label changed. The theme settings and descriptions were reconciled as follows:

- **Save Santa:** removed the requirement to put cats in every Christmas story;
  selected Santa interpretation is consistent throughout; the adventure stays
  magical and heartwarming.
- **Christmas Murder Mystery:** replaced a single snowbound 1930s setting with
  period and modern options and fair-play mystery guidance.
- **Christmas Ghost Story:** replaced a single Dickensian/local setting with
  three coherent supernatural traditions.
- **Classic Pirates:** replaced the single West Country-pirate voice with
  literary, historical, and attraction variants; film characters are not an
  assumed source.
- **Ghost Ship Pirates / The Fog:** separated American film continuity from a
  fictionalized local-original continuity. Real sightings are never asserted.
- **Stephen King Horror:** removed quarry-specific setting assumptions; limits
  sources to eligible pre/post-*Cell* material as specified in the profile,
  excludes Richard Bachman works, and forbids post-*Cell* characters, plot
  facts, sequels, and spoilers.
- **The League of Gentlemen / Psychoville:** replaced a blended Royston
  Vasey/Inside No. 9/Psychoville description with two separate continuities.
  *Inside No. 9* is explicitly excluded.
- **Gothic Haunted Mansion:** replaced a British cliffside manor with the
  American attraction setting and attraction-appropriate horror.
- **Victorian Sherlock Holmes:** made the Victorian period and Jeremy
  Brett/Peter Cushing reference interpretations explicit; contemporary
  interpretations and technology are excluded.
- **Murdoch Mysteries:** replaced the inaccurate “George Watts” label with
  canonical **Llewellyn Watts**, retaining “George Watts” only as a legacy
  alias. Brackenreid is explicitly Yorkshire, not Scottish.
- **Agatha Christie Whodunnit:** established Miss Marple and standalone
  original mysteries as options; Hercule Poirot is excluded.
- **BooMyers Manor Cat Caper:** removed hard-coded household cat habits and
  private observations. The private profile supplies any names, traits, and
  voices; the comic situation must vary.
- **1940s Wartime Coastal Wireless:** broadened a single 1943 numbers-station
  premise to coherent 1939–1945 radio drama, including espionage, rescue,
  transmissions, and supernatural stories.
- **1930s Haunted Hotel:** clarified the original American attraction influence
  rather than a generic Halloween/1939 hotel.
- **Hammer Horror:** supports purposeful adult horror rather than requiring a
  lightly camp tone; actors and film dialogue are not imitated.
- **Daft British Village Caper:** uses original fictional residents and does
  not represent a real village or claim actual local history.

The six novelty prompts were also de-personalized: they no longer encode the
owners' cat habits, home features, or local observations, and they avoid
reproducing source catchphrases.

## Theme rules and sound-design intentions

Every profile stores influences, periods, places, variants, character pools,
continuity rules, atmosphere, pacing, humour/horror boundaries, exclusions,
personalisation permissions, and sound-design tags. The selector chooses one
variant before generation, then chooses a small weighted cast eligible for
that variant. It does not send the full catalogue to a model.

Important boundaries include:

- **Adult horror:** permitted for Stephen King, Silent Hill, Resident Evil,
  Hammer Horror, and The League of Gentlemen/Psychoville when faithful to the
  selected source. Dread should serve atmosphere, story, character, or
  intelligent humour; gratuitous violence and constant shocks are not the
  default.
- **Attractions:** the Haunted Mansion and Hollywood Tower Hotel are American
  settings with attraction-specific tone. The Haunted Mansion remains
  playfully macabre; Tower of Terror is not converted into Haunted Mansion
  comedy. No protected audio is bundled.
- **Comedy and Christmas:** Save Santa stays ultimately heartwarming; the cat
  caper and village caper remain primarily comedic.
- **Source exclusions:** no LoG/Psychoville crossover, no *Inside No. 9*, no
  Poirot, no live-action Resident Evil characterizations, and no Silent Hill
  film interpretation. The game-character pools are explicitly separate from
  those adaptations.
- **Puzzle integrity:** creative context does not replace Assignment 19 puzzle
  calibration, clue clarity, answer-blind review, lives, or progressive hints.
  Sound must not be needed to recover an essential clue or obscure speech.

Sound-design records are descriptive tags only and are marked for Assignment
22. They request no sound files, music, mixing, or singing. Future assets must
be original, appropriately licensed, or otherwise suitable for use.

## Character profiles and references

The registry currently contains 113 stable character-profile records. Each
record models identity, display name/aliases, universe, source/interpretation,
timeline, personality, nationality/geography, accent, speaking style,
relationships, motivations, restrictions, voice characteristics, casting
status, prominence, and selection weight.

Established pools and reference interpretations include:

- **Save Santa:** American Santa Claus, British Father Christmas, Mrs Claus,
  North Pole elf, the eight reindeer, Rudolph, Krampus, Jack Frost, and the
  Grinch. Santa interpretation is selected once; reindeer voices stay broadly
  compatible without caricature.
- **Classic Pirates:** Long John Silver and Captain Flint in *Treasure Island*
  continuity; Blackbeard, Anne Bonny, Mary Read, and Calico Jack as historically
  informed profiles. Historical accent claims are deliberately cautious.
- **The Fog:** Captain Blake, Stevie Wayne, Father Malone, and Elizabeth
  Solley, restricted to the original 1980 film continuity.
- **Stephen King:** Pennywise (1990), Jack Torrance (1980), Professor Joyce
  Reardon, Ellen Rimbauer, Carrie White, Kurt Barlow, Louis Creed, Annie
  Wilkes, Randall Flagg, Christine, and David Drayton. Adaptation/timeline
  details are recorded per character.
- **The League of Gentlemen:** Edward and Tubbs Tattsyrup, Papa Lazarou,
  Pauline Campbell-Jones, Hilary Briss, Herr Lipp, Geoff Tipps, and Les
  McQueen.
- **Psychoville:** Mickey, Ross, Reverend Bernice, Barbara, Benjamin, Harvey,
  and Val Denton, Dr Chinnery, Mr Jelly, David and Maureen Sowerbutts, Joy
  Aston, and Oscar Lomax. These are never mixed with the preceding roster.
- **Haunted Mansion:** Ghost Host, Madame Leota, Constance Hatchaway, Hatbox
  Ghost, and Gus, Ezra, and Phineas. Candidate interpretations are attraction
  references, not actor imitations.
- **Victorian Sherlock Holmes:** Jeremy Brett and Peter Cushing Holmes
  interpretations are separate records, with Dr Watson, Mrs Hudson, Lestrade,
  Mycroft, Moriarty, Irene Adler, and Sebastian Moran in compatible Victorian
  continuity.
- **Murdoch Mysteries:** William Murdoch, Julia Ogden, George Crabtree, Thomas
  Brackenreid, Henry Higgins, Llewellyn Watts, Emily Grace, Violet Hart, James
  Gillies, Eva Pearce, and Ralph Fellows. Character availability is era-aware.
- **Miss Marple:** Jane Marple is the only established Christie profile.
  Standalone mysteries may use original characters.
- **Classic Hammer:** Dracula, Van Helsing, Baron Frankenstein, and
  Frankenstein's Creature are kept within a classic Hammer-era interpretation.
- **Silent Hill / Resident Evil:** game characters have separate game/remake
  interpretation identifiers and continuity restrictions. Claudia Wolf and
  Albert Wesker are available as continuity-matched antagonists. The Red
  Pyramid Thing, Nemesis, and Mr. X are marked non-speaking; no dialogue is
  invented for them. Silent Hill's principal protagonists receive principal
  selection weights.
- **Private household cats:** the reusable catalogue contains only two
  anonymous placeholders (`private_cat_a`, `private_cat_b`). No actual pet
  name, appearance, habit, or health detail is stored in this repository.
  Their character data and eventual voices come exclusively from the owner's
  local private profile.

Original-only themes need not use established characters. Original characters
may be created within the selected theme's geography, period, and exclusions.
Historical, adaptation, and source-canon uncertainties are recorded in the
individual resource entries; source references are characterization aids, not
claims that an adaptation is definitive.

## Voice casting and continuity

The Operator remains the only owner-approved story-system voice: Kore, with
the established composed, professional 1940s British switchboard direction.
Kore is excluded from all story-character voice candidates and assignments.

Of the 113 character records, 106 have a **provisional synthetic voice
candidate**, five provisional records have no preassigned speaking voice
(including non-speaking characters and an original role), and two private-cat
placeholders are **pending private profile**. No story-character voice is
owner-approved yet. Candidate voice identifiers and directions are stored
beside each assigned profile in `creative_resources.py`; the private example
contains an invented candidate only. These suggestions are
untested and do not claim to reproduce an actor or a source character's exact
voice. Where two provisional candidates collide in one cast, the engine uses
the character's ranked alternatives, then descriptor-compatible alternatives,
preserving the character-specific performance direction. The case assignment
is saved, and previously saved cases retain their stored voice assignments and
recordings.

### Assignment 21D performance refinement

The offline review refined 47 prominent established-character profiles and
added ranked alternatives to 50 profiles. Directions for the refined set are
163–208 characters, within the 150–240-character target; other existing
profiles retain shorter directions where appropriate. Six provisional primary
voice candidates were changed: Julia Ogden, Dracula, James Sunderland (original
game), Heather Mason, Albert Wesker, and the Ghost Host. Updated profiles
distinguish character behaviour,
continuity, accent and vocal delivery; selected references and unresolved
accent/adaptation questions are stored locally in `voice_research` metadata
and are not sent as dialogue prompts.

The local Gemini preset catalogue records Google's short voice descriptors
(for example, *Gravelly*, *Mature*, *Youthful*, and *Even*) alongside Google's
published male/female classifications and at most five ranked, compatible
collision alternatives.
Those descriptors do not establish accent, precise age, or reliable phonetic
qualities. Candidate assignments therefore remain provisional; style
directions do not claim to transform an incompatible base voice. Original
characters use explicit presentation cues in their generated directions to
filter compatible voices before ranking their other traits; this cannot verify
an accent or audible gender match without listening. No voice was auditioned
or heard for this refinement. In particular,
Thomas Craig's Sheffield birthplace and his reported Yorkshire screen accent
are distinguished from claims about Thomas Brackenreid's exact birthplace.
Murdoch's profile uses the Toronto series setting without inventing a narrower
regional accent. Selected game and screen interpretations are kept separate;
their sources guide original performances, never actor imitation.

The TTS models, retry policy and synthesis request budget are unchanged.
Character directions travel as `speechMetadata.style` in single- and
two-speaker synthesis and as per-turn metadata for larger casts, separate from
the spoken dialogue text. Existing retries that omit style metadata may lose
delivery nuance if that attempt succeeds; the final established single-voice
fallback also uses the caller/theme style rather than each character's complete
direction. No extra generation or voice-selection requests were added. There
were no auditions, paid API requests, latency measurements, or claims of
audibly verified improvement for Assignment 21D.

### Assignment 21E voice compatibility and fact correction

The local catalogue records gender classifications for all 30 prebuilt voices
from Google's Gemini-TTS and Firebase AI Logic tables. Candidate voices and
ranked alternatives for established characters must match the profile's
intended vocal presentation. Generic, historical, and collision-replacement
candidates are filtered by the same rule; when no unused compatible voice
remains, a compatible voice may be shared rather than replaced with an
incompatible one. Original-character directions and optional private-cat
presentation metadata use the same local filter. Kore remains exclusive to
the Operator.

The catalogue audit corrected 12 incompatible primary assignments and 45
incompatible ranked alternatives. In particular, William Murdoch, George
Crabtree, Thomas Brackenreid, Watson, Peter Cushing's Holmes, and Albert Wesker
no longer have opposite-class alternatives. A presentation exception must be
explicitly documented on an owner-approved permanent assignment; no
established story-character exception is currently approved. Existing
owner-approved private voice assignments remain fixed.

David Sowerbutts is characterized as a socially awkward, eager-to-please adult
obsessed with serial killers and murder, with an unusually close relationship
with Maureen. The ventriloquist/dummy claim has been removed. The cited British
Comedy Guide entry supports his murder fixation and close maternal
relationship; exact regional accent and vocal acoustics remain unspecified.
Research notes distinguish source-supported facts from proposed synthesis
directions.

The same factual audit corrected Barbara Dixon: her profile now follows the
League of Gentlemen portrayal as a trans woman who drives for Bab's Cabs,
instead of unrelated lost-husband, disability, and grief details. NME's
retrospective supports the trans taxi-driver characterization; the British
Comedy Guide links are cited only for the character entry and cast credit. Her
intended vocal presentation remains female irrespective of the male performer;
her provisional base candidate is now Gacrux, with no voice imitation intended.

The character presentation and voice-gender checks do not change voice
directions, TTS models, generation/synthesis call counts, retries, or timeout
limits. Existing saved case assignments and recordings are not rewritten.
There were no auditions, paid API requests, deployments, latency measurements,
or claims of audible improvement for Assignment 21E.

To approve a permanent assignment later:

1. Run a separately owner-approved, controlled audition using the plan below.
2. For a public reusable character, update that character's `voice_casting`
   record to `status: "owner_approved_permanent"`, set the chosen supported
   synthetic voice and descriptive performance direction, and set
   `owner_approved: true`. If its published vocal presentation differs from
   the character's intended presentation, document the reason in
   `vocal_presentation_exception`. Keep the Operator's Kore assignment exclusive.
3. For a private household character, store the same status, voice, and
   direction only in the local private profile. Do not add that assignment to
   tracked resources.
4. Re-run the offline resource/profile tests. The code honors approved
   assignments and does not silently re-audition them.

### Later controlled audition plan

No audition or paid TTS request was made for the Assignment 21D refinement.
When the owner chooses to test voices, use a small, isolated, owner-confirmed
run; do not generate or preview a future adventure. Read the same neutral lines
with each candidate:

> “Good morning. It is a pleasure to meet you.”
>
> “I have heard your message, and I will answer in a moment.”

First compare the stable base delivery, then a calm and a briefly urgent
delivery without changing the character's identity or accent. Listen on the
intended telephone playback path, including the 8 kHz mono output. Score
intelligibility, naturalness, character distinction, accent fit, and emotional
range. Keep test files in private local storage, not the repository. Audition
the Operator separately and never compare a story character against Kore as a
candidate.

## Private profile and migration

The runtime profile is local: `/data/private_profile.json` (or the configured
`BASE_DIR`). The former `boomyers_private_profile.json` filename is read only
when the current filename is absent. Both filenames are ignored by Git. The
tracked `mystery_phone/private_profile.example.json` is entirely fictional and
is a schema example, not a profile to merge with real household data.

Schema version 1 remains accepted. Existing version-1 files do not need to be
rewritten to keep working. To adopt version 2, copy the example to the private
data directory, replace every placeholder, set `"schema_version": 2`, and
retain only accurate, owner-approved facts. Older cat entries without
`profile_id` are assigned `private_cat_a` / `private_cat_b` by list order;
explicit stable IDs are recommended. Optional fields include aliases,
non-numeric age descriptions/relationships, voice direction, vocal
presentation, and a voice assignment. A private `vocal_presentation_exception`
can document an owner-approved permanent casting choice. Avoid a current
numeric age that will become stale.

The profile can contain resident roles/responsibilities, cat profiles, theme
preferences, and optional home/garden/landscape details. Add only information
needed for natural stories. Do not store addresses, neighbour identities,
credentials, sensitive histories, or unverified real-world observations.
Fictional extensions and events must remain clearly fictional.

At request time, resident context is limited to names, equal-protagonist
relationships, and story roles. Responsibilities are included only for
themes that explicitly use the home, garden, or cats; habits and personality
details are not currently sent. No theme currently requests private genre,
humour, or boundary preferences. Cat and home fields are included only for
themes that permit them; home details are further narrowed by theme, and Save
Santa does not receive cat details. The generic built-in profile is not sent
as personalisation. The generation context excludes local TTS voice IDs.
Private cat IDs are not selected unless matching local profiles exist. Profile
contents are not logged or returned by the HTTP API, and case history omits
private prompt details. Easter-egg requests receive no private profile data.
An active case may naturally contain story text based on the private profile
and remains in the owner's private runtime storage.

## Generation, saved cases, and future archives

The production pipeline remains the default and retains its existing
generation-plus-review request budget. The opt-in modular experiment remains
five sequential requests: Story Architect, Puzzle Designer, Radio Drama
Writer, answer-blind Puzzle Reviewer, and Independent Editor. Creative and
permission-filtered personalization context is supplied to the production
story request and modular Story Architect; the modular downstream stages
inherit the established foundation. The reviewer receives puzzle clues and
telephone conventions, not creative selection metadata, answers, proofs, or
hidden narrative material. No new runtime network dependency or generation
request is introduced.

Each new saved case records the creative-bible version, theme ID, dial code,
interpretation ID, continuity ID, and selected character IDs. Voice profiles
are saved with the case for replay. Old saved cases remain playable without
conversion or regeneration. The stable identifiers and self-contained local
profiles are suitable for later use by a Mystery Archives content library;
that library is not implemented here.

Creative validation can enforce profile shape, code mapping, stable IDs,
weights, selected-variant compatibility, and the explicit exclusions supplied
to generation. It cannot deterministically prove subjective character
accuracy, literary quality, accent realism, or puzzle fairness; existing
structural and answer-blind puzzle checks remain fallible and require human
playtesting.
