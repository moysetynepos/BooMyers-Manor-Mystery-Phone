"""Versioned, provider-independent theme, character, and casting resources."""

import copy
import json
import random


CREATIVE_BIBLE_VERSION = "1.0.0"
CREATIVE_BIBLE_SCHEMA_VERSION = 1
RANDOM_SURPRISE_ID = "random_surprise"
RANDOM_SURPRISE_DIAL_CODE = "50"
AMBIGUOUS_CHARACTER_ALIASES = {"edward", "it"}

GLOBAL_CREATIVE_RULES = {
    "dialogue_language": "English",
    "accent_guidance": (
        "Reflect each character's nationality, geography, period, age, "
        "personality, social background, and current emotion. Keep accents "
        "intelligible and avoid national stereotypes."
    ),
    "performance_direction": (
        "Keep performance direction separate from spoken dialogue; it is "
        "production metadata and must never be read aloud."
    ),
    "operator": (
        "The Operator is exclusively Kore: a composed, professional 1940s "
        "British telephone switchboard character. Do not assign Kore to a "
        "story character."
    ),
    "voice_casting": (
        "Voice candidates are untested synthetic casting suggestions, not "
        "claims of actor or character voice accuracy. Do not imitate a named "
        "performer or recording."
    ),
}

OPERATOR_VOICE_ASSIGNMENT = {
    "character_id": "operator",
    "status": "owner_approved_permanent",
    "voice": "Kore",
    "owner_approved": True,
    "performance_direction": (
        "Professional 1940s British switchboard delivery: authoritative, brisk, "
        "dryly humorous, and occasionally impatient."
    ),
}

SOURCE_REFERENCES = {
    "league": (
        "The League of Gentlemen television series; British Comedy Guide "
        "character index: "
        "https://www.comedy.co.uk/tv/the_league_of_gentlemen/characters/"
    ),
    "psychoville": (
        "Psychoville television series; British Comedy Guide character index: "
        "https://www.comedy.co.uk/tv/psychoville/characters/"
    ),
    "murdoch": (
        "Murdoch Mysteries television series; use the selected series-era "
        "screen continuity as the primary reference."
    ),
    "holmes": "Arthur Conan Doyle's Sherlock Holmes stories and the selected adaptation.",
    "christie": "Agatha Christie's Miss Marple stories; no Hercule Poirot continuity.",
}


def _variant(
    interpretation_id,
    label,
    weight,
    continuity_id,
    source_reference,
    required_character_ids=(),
):
    return {
        "interpretation_id": interpretation_id,
        "label": label,
        "weight": weight,
        "continuity_id": continuity_id,
        "source_reference": source_reference,
        "required_character_ids": list(required_character_ids),
    }


def _theme_profile(
    theme_id,
    display_name,
    dial_code,
    *,
    legacy_name=None,
    primary=(),
    secondary=(),
    periods=(),
    places=(),
    variants=(),
    characters=(),
    original_guidance="Original characters may be created within the theme rules.",
    continuity=(),
    atmosphere="",
    pacing="",
    humour="",
    horror="",
    exclusions=(),
    personalisation=None,
    sound_design=(),
):
    def as_list(value):
        return [value] if isinstance(value, str) else list(value)

    return {
        "theme_id": theme_id,
        "display_name": display_name,
        "legacy_display_name": legacy_name,
        "dial_code": dial_code,
        "difficulty_dial_codes": (
            [f"{dial_code}0{difficulty}" for difficulty in range(1, 6)]
            if dial_code
            else []
        ),
        "selectable": dial_code is not None,
        "primary_influences": as_list(primary),
        "secondary_influences": as_list(secondary),
        "preferred_historical_periods": as_list(periods),
        "geographical_settings": as_list(places),
        "variants": [dict(item) for item in variants],
        "character_ids": as_list(characters),
        "original_characters": {
            "allowed": True,
            "guidance": original_guidance,
        },
        "character_continuity_rules": as_list(continuity),
        "atmosphere": atmosphere,
        "dramatic_pacing": pacing,
        "humour_boundaries": humour,
        "horror_boundaries": horror,
        "explicit_exclusions": as_list(exclusions),
        "personalisation_permissions": {
            "residents": True,
            "resident_fields": ["name", "relationship", "story_role"],
            "preferences": False,
            "preference_fields": [],
            "home": False,
            "cats": False,
            **(personalisation or {}),
        },
        "sound_design": {
            "deferred_to": "Assignment 22",
            "reference_tags": as_list(sound_design),
            "acquire_or_reproduce_copyrighted_audio": False,
        },
    }


THEME_PROFILES = {
    "save_santa": _theme_profile(
        "save_santa", "Save Santa", "11",
        legacy_name="Save Santa and the Mischief Cats",
        primary=("Traditional magical Christmas adventures",),
        secondary=("Warmth, meaningful jeopardy, adventure, and holiday magic",),
        periods=("Timeless Christmas",),
        places=("The magical North Pole; use private home details only when specifically relevant",),
        variants=(
            _variant("santa_american", "American Santa interpretation", 70,
                     "save_santa", "Traditional American Santa Claus",
                     ("santa_american",)),
            _variant("father_christmas_british", "British Father Christmas interpretation", 30,
                     "save_santa", "Traditional British Father Christmas",
                     ("father_christmas_british",)),
        ),
        characters=("santa_american", "father_christmas_british", "mrs_claus",
                    "north_pole_elf", "dasher", "dancer", "prancer", "vixen",
                    "comet", "cupid", "donner", "blitzen", "rudolph",
                    "krampus", "jack_frost", "the_grinch"),
        continuity=("Choose Santa's interpretation once and keep it throughout the adventure.",
                    "Use established festive antagonists only when they fit one coherent story."),
        atmosphere="Magical, adventurous, warm, funny, and ultimately heartwarming.",
        pacing="Build jeopardy through a clear Christmas objective and meaningful stakes.",
        humour="Affectionate and clever; avoid pantomime and infantile treatment.",
        horror="Keep peril suitable for a magical Christmas adventure.",
        exclusions=("Do not force cats into every adventure.",
                    "Do not replace the adventure with a generic detective plot.",
                    "Do not generate or disclose the separately prepared Christmas Eve plot."),
        sound_design=("bells", "sleigh", "winter wind", "North Pole workshop"),
    ),
    "christmas_murder_mystery": _theme_profile(
        "christmas_murder_mystery", "Christmas Murder Mystery", "12",
        legacy_name="Christmas Murder Mystery",
        primary=("Festive fair-play murder mysteries",),
        secondary=("Secrets, motives, deduction, and relationships",),
        periods=("Approximately 1920 to the present",),
        places=("Country houses", "Family gatherings", "Winter retreats", "Hotels",
                "British, American, European, and other suitable settings"),
        variants=(
            _variant("christmas_murder_period", "Period Christmas mystery", 2,
                     "christmas_murder", "Period selected before generation"),
            _variant("christmas_murder_modern", "Modern Christmas mystery", 2,
                     "christmas_murder", "Modern Christmas setting"),
        ),
        continuity=("Keep technology, vocabulary, and performance period-appropriate.",),
        atmosphere="Festive warmth in contrast with a serious, contained mystery.",
        pacing="Introduce suspects, relationships, evidence, and fair deductions progressively.",
        humour="Restrained and character-led; do not undercut the murder or investigation.",
        horror="Murder may be serious but need not become graphic.",
        exclusions=("Avoid repetitive inheritance plots, predictable culprit selection, and generic police procedurals.",),
        sound_design=("winter weather", "drawing room", "hotel ambience"),
    ),
    "christmas_ghost_story": _theme_profile(
        "christmas_ghost_story", "Christmas Ghost Story", "13",
        legacy_name="A Christmas Ghost Story",
        primary=("Traditional Christmas supernatural storytelling",),
        secondary=("Dickensian winter tales", "M. R. James-influenced British ghost stories",
                   "American Christmas supernatural mysteries"),
        periods=("Victorian", "Early twentieth century", "Modern"),
        places=("Britain", "United States", "Other appropriate settings"),
        variants=(
            _variant("dickensian_victorian", "Dickensian Victorian", 1,
                     "christmas_ghost", "Victorian Christmas ghost-story tradition"),
            _variant("mr_james_british", "Classic British supernatural", 1,
                     "christmas_ghost", "M. R. James-influenced supernatural fiction"),
            _variant("american_christmas_supernatural", "American supernatural mystery", 1,
                     "christmas_ghost", "American Christmas supernatural fiction"),
        ),
        continuity=("Choose one principal tradition and maintain its period and setting.",),
        atmosphere="Atmospheric, mournful, sinister, friendly, mischievous, or mysterious as the story warrants.",
        pacing="Let supernatural encounters and unease build gradually.",
        humour="Use sparingly and in keeping with the chosen variation.",
        horror="Prefer atmosphere and meaningful encounters over repeated jump scares.",
        exclusions=("Avoid repetitive adaptations of A Christmas Carol.",),
        sound_design=("winter wind", "distant bells", "old house", "supernatural ambience"),
    ),
    "classic_pirates": _theme_profile(
        "classic_pirates", "Classic Pirates", "21",
        legacy_name="Classic Pirates of the Coast",
        primary=("Treasure Island and traditional literary piracy", "Historical Golden Age piracy",
                 "Disney's Pirates of the Caribbean attraction"),
        secondary=("Exploration, treasure, rivalries, mutiny, and maritime mystery",),
        periods=("Literary adventure", "Historically informed Golden Age of Piracy"),
        places=("Caribbean", "Atlantic", "Historically plausible ports and sea routes"),
        variants=(
            _variant("treasure_island", "Treasure Island continuity", 3,
                     "treasure_island", "Robert Louis Stevenson's Treasure Island",
                     ("long_john_silver",)),
            _variant("historical_golden_age", "Historical Golden Age piracy", 2,
                     "historical_piracy", "Historically informed pirate accounts"),
            _variant("pirates_attraction", "Disney attraction influence", 1,
                     "pirates_attraction", "Disney's Pirates of the Caribbean attraction"),
        ),
        characters=("long_john_silver", "captain_flint", "blackbeard", "anne_bonny",
                    "mary_read", "calico_jack"),
        continuity=("Select one literary, historical, or attraction-inspired continuity.",
                    "Do not import characters or plots from the Pirates of the Caribbean films."),
        atmosphere="Swashbuckling, exploratory, humorous, and driven by maritime jeopardy.",
        pacing="Balance discovery, crew tensions, clues, and changing sea conditions.",
        humour="Use varied character voices; do not make every pirate sound alike.",
        horror="Threats serve adventure rather than gratuitous violence.",
        exclusions=("All dialogue is English.",
                    "The Pirates of the Caribbean film franchise is not a primary source."),
        personalisation={"home": True},
        sound_design=("waves", "rigging", "ship's bell", "wooden hull"),
    ),
    "ghost_ship_pirates_the_fog": _theme_profile(
        "ghost_ship_pirates_the_fog", "Ghost Ship Pirates / The Fog", "22",
        legacy_name="Ghost Ship Pirates (The Fog)",
        primary=("John Carpenter's original The Fog (1980)", "Traditional supernatural maritime legends"),
        secondary=("Fictionalized North East England coastline",),
        periods=("The film's source continuity", "Original coastal stories"),
        places=("American coastal setting for film characters",
                "Fictionalized North East coast; use the local profile for specific landscape features"),
        variants=(
            _variant("the_fog_1980", "The Fog (1980) continuity", 3,
                     "the_fog_1980", "John Carpenter's original The Fog (1980)"),
            _variant("north_east_fog_original", "North East original story", 2,
                     "north_east_fog_original", "Original fictionalized coastal setting"),
        ),
        characters=("captain_blake", "stevie_wayne", "father_malone", "elizabeth_solley"),
        continuity=("Keep the film's American characters in their source continuity.",
                    "Do not combine film characters with a local original continuity unless a coherent story explicitly allows it."),
        atmosphere="Slow-building maritime dread, sea fog, radio mystery, and forgotten secrets.",
        pacing="Use quiet signals and escalating uncertainty rather than constant shocks.",
        humour="Use sparingly and never undermine sustained dread.",
        horror="Supernatural maritime horror with meaningful consequences.",
        exclusions=("Local landscape may inspire fiction only.",
                    "Never claim the system can see a ship, fog, or supernatural event outside the owner's home."),
        personalisation={"home": True},
        sound_design=("sea fog", "coastal radio", "foghorn", "wet timbers", "distant ship"),
    ),
    "stephen_king_horror": _theme_profile(
        "stephen_king_horror", "Stephen King Horror", "23",
        legacy_name="Stephen King Horror",
        primary=("Stephen King works published under his own name through Cell (2006)",),
        secondary=("Recognizable eligible adaptations", "Original stories inspired by eligible works"),
        periods=("Only periods established by the selected eligible work",),
        places=("Primarily recognizable American settings",),
        variants=tuple(
            _variant(variant_id, label, weight, variant_id, source)
            for variant_id, label, weight, source in (
                ("it_1990", "IT - 1990 adaptation", 5, "Stephen King's IT; 1990 television adaptation"),
                ("the_shining_1980", "The Shining - 1980 adaptation", 5, "Stephen King's The Shining; 1980 film"),
                ("rose_red", "Rose Red", 4, "Stephen King's Rose Red television production"),
                ("carrie", "Carrie", 3, "Stephen King's Carrie"),
                ("salems_lot", "Salem's Lot", 3, "Stephen King's Salem's Lot"),
                ("pet_sematary", "Pet Sematary", 3, "Stephen King's Pet Sematary"),
                ("misery", "Misery", 3, "Stephen King's Misery"),
                ("the_stand", "The Stand", 3, "Stephen King's The Stand"),
                ("christine", "Christine", 2, "Stephen King's Christine"),
                ("the_mist", "The Mist", 2, "Stephen King's The Mist"),
                ("king_pre_cell_original", "Other eligible pre-Cell work", 1,
                 "Stephen King work published under his own name on or before Cell (2006)"),
            )
        ),
        characters=("pennywise_1990", "jack_torrance_1980", "joyce_reardon",
                    "ellen_rimbauer", "carrie_white", "kurt_barlow", "louis_creed",
                    "annie_wilkes", "randall_flagg", "christine_car", "david_drayton"),
        continuity=("Select one eligible work and interpretation before generation.",
                    "Do not cross over incompatible universes or adaptations.",
                    "Respect each work's selected timeline and avoid later-continuation information."),
        atmosphere="Ordinary people facing extraordinary events, isolation, dread, and psychological pressure.",
        pacing="Escalate from credible daily life toward meaningful supernatural or psychological danger.",
        humour="Dark humour only when faithful to the selected work.",
        horror="Adult horror is permitted; avoid gratuitous violence and constant shocks.",
        exclusions=("Exclude works published under the Richard Bachman name.",
                    "Do not use source material published after Cell (2006).",
                    "Do not include post-Cell sequel characters, plot facts, adaptations, or spoilers.",
                    "Do not introduce spoilers from later works or continuations."),
        sound_design=("storm", "small-town ambience", "telephone interference", "isolation"),
    ),
    "league_of_gentlemen_psychoville": _theme_profile(
        "league_of_gentlemen_psychoville", "The League of Gentlemen / Psychoville", "24",
        legacy_name="Local People (Royston Vasey Grotesque)",
        primary=("The League of Gentlemen", "Psychoville"),
        secondary=("Eccentricity", "uncomfortable humour", "psychological horror"),
        periods=("The selected television-series continuity",),
        places=("Royston Vasey for The League of Gentlemen", "The selected Psychoville setting"),
        variants=(
            _variant("league_of_gentlemen", "The League of Gentlemen", 1,
                     "league_of_gentlemen", SOURCE_REFERENCES["league"]),
            _variant("psychoville", "Psychoville", 1,
                     "psychoville", SOURCE_REFERENCES["psychoville"]),
        ),
        characters=("edward_tattsyrup", "tubbs_tattsyrup", "papa_lazarou",
                    "pauline_campbell_jones", "hilary_briss", "herr_lipp",
                    "geoff_tipps", "les_mcqueen", "mickey", "ross",
                    "reverend_bernice", "barbara", "benjamin_denton",
                    "harvey_denton", "val_denton", "dr_chinnery",
                    "mr_jelly", "david_sowerbutts", "maureen_sowerbutts",
                    "joy_aston", "oscar_lomax"),
        continuity=("Choose one fictional universe before generation.",
                    "Never create a crossover between the two programmes.",
                    "Keep each character's screen-era relationships and characterization coherent."),
        atmosphere="Distinctive regional voices, eccentricity, psychological unease, and clever darkness.",
        pacing="Move between awkward comedy and consequential psychological horror.",
        humour="Full adult darkness is allowed when purposeful; avoid gratuitous darkness or harmless generic comedy.",
        horror="Adult psychological horror is permitted when it serves character, story, or intelligent humour.",
        exclusions=("Inside No. 9 is not an eligible influence or character source.",
                    "Do not imitate performers or reproduce protected dialogue."),
        sound_design=("local shop", "circus ambience", "stage room tone", "telephone unease"),
    ),
    "gothic_haunted_mansion": _theme_profile(
        "gothic_haunted_mansion", "Gothic Haunted Mansion", "25",
        legacy_name="Gothic Haunted Mansion",
        primary=("Disney's Haunted Mansion attraction",),
        secondary=("Playfully sinister theatrical ghost stories",),
        periods=("Attraction continuity; optional coherent historical variants",),
        places=("United States only",),
        variants=(_variant("haunted_mansion_attraction", "Haunted Mansion attraction", 1,
                           "haunted_mansion_attraction", "Disney's Haunted Mansion attraction",
                           ("ghost_host",)),),
        characters=("ghost_host", "madame_leota", "constance_hatchaway",
                    "hatbox_ghost", "gus_hitchhiking_ghost", "ezra_hitchhiking_ghost",
                    "phineas_hitchhiking_ghost"),
        continuity=("Prefer recognized attraction residents.",
                    "Original ghosts may receive original voices when the attraction has no definitive speaking voice."),
        atmosphere="Theatrical, eccentric, macabre, playfully sinister, and occasionally frightening.",
        pacing="Use attraction-style reveals, supernatural puzzles, and macabre warmth.",
        humour="Allow dry, theatrical macabre humour.",
        horror="Remain within the attraction's supernatural boundaries; do not escalate into unrelated extreme adult horror.",
        exclusions=("American setting only.",
                    "Do not use British haunted-mansion variants.",
                    "Any future musical clue must have an understandable spoken recovery or recap."),
        sound_design=("haunted foyer", "ghostly ambience", "organ", "musical clue metadata"),
    ),
    "victorian_sherlock_holmes": _theme_profile(
        "victorian_sherlock_holmes", "Victorian Sherlock Holmes", "31",
        legacy_name="Classic Victorian Sherlock Holmes",
        primary=("Arthur Conan Doyle's original Sherlock Holmes character", "Jeremy Brett interpretation"),
        secondary=("Peter Cushing's Victorian interpretation, especially The Hound of the Baskervilles",),
        periods=("Predominantly 1885-1900",),
        places=("Victorian Britain, especially London",),
        variants=(
            _variant("holmes_jeremy_brett", "Jeremy Brett interpretation", 3,
                     "conan_doyle_victorian", SOURCE_REFERENCES["holmes"],
                     ("sherlock_holmes_brett",)),
            _variant("holmes_peter_cushing", "Peter Cushing interpretation", 1,
                     "conan_doyle_victorian", SOURCE_REFERENCES["holmes"],
                     ("sherlock_holmes_cushing",)),
        ),
        characters=("sherlock_holmes_brett", "sherlock_holmes_cushing", "dr_watson",
                    "mrs_hudson", "inspector_lestrade", "mycroft_holmes",
                    "professor_moriarty", "irene_adler", "sebastian_moran"),
        continuity=("Preserve Conan Doyle's historical identities and relationships.",
                    "Watson is intelligent, courageous, medically knowledgeable, and useful.",
                    "Respect each international character's background."),
        atmosphere="Gaslit Victorian investigation, precise deduction, danger, and dry wit.",
        pacing="Build deductions from period evidence and character knowledge.",
        humour="Use Holmes's dry wit without turning Watson into an incompetent sidekick.",
        horror="Use only when appropriate to a Victorian mystery.",
        exclusions=("Exclude contemporary Sherlock interpretations, modern slang, and modern technology."),
        sound_design=("gaslight London", "hansom cab", "Victorian street", "rain"),
    ),
    "murdoch_mysteries": _theme_profile(
        "murdoch_mysteries", "Murdoch Mysteries", "32",
        legacy_name="Murdoch Mysteries (Station House No. 4)",
        primary=("The established Murdoch Mysteries television series",),
        secondary=("Historical Toronto, early forensic science, and recurring ensemble continuity",),
        periods=("Late nineteenth to early twentieth century Toronto; one selected series era",),
        places=("Toronto, Canada",),
        variants=(
            _variant("murdoch_early", "Early series era", 3, "murdoch_early", SOURCE_REFERENCES["murdoch"],
                     ("william_murdoch",)),
            _variant("murdoch_middle", "Middle series era", 3, "murdoch_middle", SOURCE_REFERENCES["murdoch"],
                     ("william_murdoch",)),
            _variant("murdoch_later", "Later series era", 2, "murdoch_later", SOURCE_REFERENCES["murdoch"],
                     ("william_murdoch",)),
        ),
        characters=("william_murdoch", "julia_ogden", "george_crabtree",
                    "thomas_brackenreid", "henry_higgins", "llewellyn_watts",
                    "emily_grace", "violet_hart", "james_gillies", "eva_pearce",
                    "ralph_fellows"),
        continuity=("Choose a compatible series era before generation.",
                    "Do not combine incompatible relationships, character absences, or circumstances across seasons.",
                    "Keep the recurring cast distinct and series-faithful."),
        atmosphere="Warm ensemble drama, historical Toronto, careful investigation, and period technology.",
        pacing="Allow character relationships and forensic discoveries to drive the case.",
        humour="Character-led warmth; do not reduce the cast to comic stereotypes.",
        horror="Use only when suitable for the selected series era.",
        exclusions=("No modern technology or vocabulary.",
                    "Do not treat Yorkshire character Brackenreid as Scottish."),
        sound_design=("Toronto street", "period laboratory", "telegraph", "station house"),
    ),
    "agatha_christie_whodunnit": _theme_profile(
        "agatha_christie_whodunnit", "Agatha Christie Whodunnit", "33",
        legacy_name="Agatha Christie Whodunnit",
        primary=("Miss Marple adventures", "Original fair-play Christie-style mysteries"),
        secondary=("Village life, hidden motives, deception, and relationships",),
        periods=("Classic period settings where appropriate",),
        places=("English villages", "Country houses", "Hotels", "Other coherent whodunnit settings"),
        variants=(
            _variant("miss_marple", "Miss Marple continuity", 4,
                     "miss_marple", SOURCE_REFERENCES["christie"],
                     ("miss_marple",)),
            _variant("christie_standalone", "Standalone original mystery", 2,
                     "christie_standalone", SOURCE_REFERENCES["christie"]),
        ),
        characters=("miss_marple",),
        continuity=("Miss Marple is an elderly English lady whose gentle, observant manner conceals considerable intelligence.",
                    "Use faithful traditional characterization; no actress is mandatory."),
        atmosphere="Elegant, observant, fair, and socially perceptive.",
        pacing="Plant evidence and motives before a satisfying revelation.",
        humour="Gentle and character-led.",
        horror="Not a horror theme.",
        exclusions=("Exclude Hercule Poirot.",
                    "Do not claim a new story is written by Agatha Christie."),
        sound_design=("village ambience", "drawing room", "period transport"),
    ),
    "boomyers_manor_cat_caper": _theme_profile(
        "boomyers_manor_cat_caper", "BooMyers Manor Cat Caper", "34",
        legacy_name="The Manor Cat Caper",
        primary=("Lighthearted domestic feline comedy",),
        secondary=("Affectionate household schemes and year-round family humour",),
        periods=("Year-round contemporary domestic setting",),
        places=("A fictionalized household; specific details come only from the local private profile",),
        variants=(_variant("manor_cat_domestic", "Domestic manor caper", 1,
                           "manor_cat_caper", "Original BooMyers Manor theme"),),
        characters=("private_cat_a", "private_cat_b"),
        continuity=("The two household cats are principal recurring characters.",
                    "Use their names and traits only from the valid local private profile."),
        atmosphere="Affectionate, playful, familiar, and lightly spooky.",
        pacing="Keep stakes domestic and comic, with the cats' scheme taken seriously.",
        humour="Warm, affectionate, and varied; avoid cruel jokes.",
        horror="No serious horror.",
        exclusions=("Vary household humour across adventures; do not reuse the same gag.",
                    "Do not invent actual details of the owners' home or cats."),
        personalisation={
            "cats": True,
            "home": True,
            "resident_fields": [
                "name", "relationship", "story_role", "responsibilities",
            ],
        },
        sound_design=("paws", "household ambience", "paper", "cat movement"),
    ),
    "wartime_coastal_wireless_1940s": _theme_profile(
        "wartime_coastal_wireless_1940s", "1940s Wartime Coastal Wireless", "41",
        legacy_name="1940s Wartime Coastal Wireless",
        primary=("Fogpoint Radio atmosphere", "UK 1940s Radio atmosphere"),
        secondary=("Wartime radio drama, coastal surveillance, and mysterious transmissions",),
        periods=("1939-1945",),
        places=("Fictionalized North East England coast", "Appropriate allied locations"),
        variants=(_variant("wartime_1939_1945", "Wartime coastal wireless", 1,
                           "wartime_wireless", "Period radio-drama tradition"),),
        original_guidance="Wireless operators, broadcasters, military and intelligence personnel, coastal residents, and allied personnel may be original.",
        continuity=("Use period-appropriate vocabulary, technology, and broadcasting style.",
                    "Fictional news and advertisements must not copy protected broadcasts."),
        atmosphere="Distinctive vintage radio drama with wartime urgency and coastal mystery.",
        pacing="Use transmissions, interruptions, and changing information to advance the mystery.",
        humour="Period-appropriate and restrained.",
        horror="Supernatural mysteries are permitted when they fit the period radio-drama identity.",
        exclusions=("Do not reduce the theme to a generic wartime detective story.",
                    "Local geography is fictional inspiration, not a claim about real events."),
        personalisation={"home": True},
        sound_design=("shortwave static", "Morse", "wireless", "period announcer", "coastal wind"),
    ),
    "haunted_hotel_1930s": _theme_profile(
        "haunted_hotel_1930s", "1930s Haunted Hotel", "42",
        legacy_name="1930s Haunted Hotel (Tower of Terror)",
        primary=("Disney's original Twilight Zone Tower of Terror attraction",),
        secondary=("Classic television anthology unease", "Hollywood Art Deco glamour"),
        periods=("1930s, especially 1939",),
        places=("American Hollywood Tower Hotel only",),
        variants=(_variant("hollywood_tower_1939", "Original Hollywood Tower Hotel", 1,
                           "hollywood_tower_1939", "Disney's original Twilight Zone Tower of Terror attraction"),),
        continuity=("Use an authoritative, measured American narrator.",
                    "Time distortions and other-period guests must fit the attraction's own continuity."),
        atmosphere="Formal hotel glamour, electrical storms, impossible elevators, and psychological mystery.",
        pacing="Escalate through distorted time and reality rather than playful ghost comedy.",
        humour="Restrained and uncanny.",
        horror="Psychological and supernatural, faithful to the attraction.",
        exclusions=("American setting only.",
                    "Do not borrow unrelated Tower of Terror versions or turn the theme into Haunted Mansion comedy."),
        sound_design=("electrical storm", "Art Deco hotel", "elevator cables", "distorted time"),
    ),
    "hammer_horror": _theme_profile(
        "hammer_horror", "Hammer Horror", "43",
        legacy_name="Hammer Horror Classic Monsters",
        primary=("Classic Christopher Lee and Peter Cushing-era Hammer Horror films",),
        secondary=("Gothic literature and traditional supernatural horror",),
        periods=("Predominantly nineteenth-century Britain and Europe",),
        places=("Britain", "Central and Eastern Europe", "Gothic castles and laboratories"),
        variants=(_variant("hammer_classic", "Classic Hammer-era interpretation", 1,
                           "hammer_classic", "Classic Hammer Horror films"),),
        characters=("dracula_hammer", "van_helsing_hammer",
                    "baron_frankenstein_hammer", "frankensteins_creature_hammer"),
        continuity=("Use one coherent Hammer-era interpretation.",
                    "Keep regional European accents intelligible in English."),
        atmosphere="Theatrical Gothic horror, castles, crypts, laboratories, and dramatic tension.",
        pacing="Build from mystery to supernatural or scientific threat.",
        humour="Use only if faithful to the selected film tradition.",
        horror="Full adult Gothic horror is permitted without gratuitous violence.",
        exclusions=("Do not clone actors' voices or reproduce film dialogue."),
        sound_design=("Gothic castle", "crypt", "laboratory", "storm", "wolf"),
    ),
    "daft_british_village_caper": _theme_profile(
        "daft_british_village_caper", "Daft British Village Caper", "44",
        legacy_name="Daft British Village Caper",
        primary=("Original eccentric British village comedy",),
        secondary=("Fetes, competitions, parish disputes, rivalries, and misunderstandings",),
        periods=("Any coherent period",),
        places=("An original fictional British village",),
        variants=(_variant("original_village_caper", "Original village caper", 1,
                           "original_village_caper", "Original theme"),),
        original_guidance="Use original village residents; no established British sitcom characters as the primary cast.",
        continuity=("Keep regional accents and community relationships coherent.",),
        atmosphere="Warm, absurd, and locally competitive.",
        pacing="Let trivial concerns escalate because characters take them very seriously.",
        humour="Lighter than The League of Gentlemen; avoid cruelty.",
        horror="No serious horror.",
        exclusions=("Do not use established British sitcom characters as the primary cast.",
                    "Do not present the fictional village or its events as real local history."),
        sound_design=("village fete", "parish hall", "church bell", "marquee"),
    ),
    "haunted_seaside_pier": _theme_profile(
        "haunted_seaside_pier", "Haunted Seaside Pier", "26",
        primary=("Traditional British seaside resorts and supernatural encounters",),
        secondary=("Faded glamour, nostalgia, amusement attractions, and disappearances",),
        periods=("Historical or modern, selected coherently",),
        places=("British seaside resorts, optionally the North East coast",),
        variants=(
            _variant("pier_historical", "Historical pier", 1, "pier_historical", "Original theme"),
            _variant("pier_modern", "Modern pier", 1, "pier_modern", "Original theme"),
        ),
        original_guidance="Pier managers, arcade attendants, entertainers, fishermen, and mysterious visitors may be original.",
        continuity=("Keep the pier and period central; distinguish it from open-sea ghost-ship stories.",),
        atmosphere="Nostalgic, eerie, faded, and focused on seaside entertainment.",
        pacing="Reveal disappearances and supernatural clues through pier locations and routines.",
        humour="Gentle seaside humour where appropriate.",
        horror="Atmospheric supernatural encounters; avoid unrelated maritime piracy.",
        exclusions=("Keep the pier central and distinct from open-sea ghost-ship stories.",),
        sound_design=("arcade", "pier boards", "sea", "fairground ride", "distant gulls"),
    ),
    "village_that_vanished": _theme_profile(
        "village_that_vanished", "Village That Vanished", "27",
        primary=("Folk horror, rural isolation, and lost-place mysteries",),
        secondary=("Hidden traditions and gradually escalating unease",),
        periods=("Any coherent historical period or modern setting",),
        places=("Isolated British or other suitable rural communities",),
        variants=(_variant("vanished_village_original", "Vanished village mystery", 1,
                           "vanished_village", "Original theme"),),
        original_guidance="Residents, travellers, archivists, and investigators may be original.",
        continuity=("Characters should initially seem believable; unusual behaviour gains meaning gradually.",),
        atmosphere="Isolated, folkloric, uncanny, and increasingly unsettling.",
        pacing="Escalate through discoveries about the village and its disappearance.",
        humour="Use sparingly.",
        horror="Slow-burn folk horror; do not turn the village into a comedy.",
        exclusions=("Keep the vanished village central; do not turn the story into a comedy.",),
        sound_design=("rural night", "wind", "empty village", "distant bells"),
    ),
    "murder_on_midnight_crossing": _theme_profile(
        "murder_on_midnight_crossing", "Murder on the Midnight Crossing", "35",
        primary=("Fair-play mysteries in isolated overnight transport",),
        secondary=("Conflicting accounts, concealed identities, timelines, and motives",),
        periods=("Any coherent period with compatible transport technology",),
        places=("Trains", "Ferries", "Steamships", "International routes"),
        variants=(
            _variant("midnight_train", "Overnight train", 3, "midnight_train", "Original theme"),
            _variant("midnight_ferry", "Overnight ferry", 2, "midnight_ferry", "Original theme"),
            _variant("midnight_steamship", "Overnight steamship", 2, "midnight_steamship", "Original theme"),
        ),
        original_guidance="Use an international, period-compatible passenger and staff ensemble.",
        continuity=("Keep geography, schedule, transport, and passenger timelines consistent.",),
        atmosphere="Claustrophobic, time-sensitive, and socially intricate.",
        pacing="Make deduction and timeline reconstruction central, especially at higher puzzle difficulty.",
        humour="Use only where compatible with the mystery.",
        horror="Not inherently a horror theme.",
        exclusions=("Use fair-play clues and keep the transport, timetable, and geography coherent.",),
        sound_design=("train wheels", "ferry engines", "ship's bell", "night crossing"),
    ),
    "the_house_is_calling": _theme_profile(
        "the_house_is_calling", "The House Is Calling", "45",
        primary=("Intimate telephone-centered supernatural mystery",),
        secondary=("Impossible calls, messages from the past, and fictional former residents",),
        periods=("Any coherent historical or modern period",),
        places=("A fictionalized owner home; use the local private profile for specific details",),
        variants=(_variant("house_telephone_mystery", "Manor telephone mystery", 1,
                           "house_is_calling", "Original theme"),),
        original_guidance="Callers and fictional former residents may be created, with no claims about real people.",
        continuity=("The telephone is central to the narrative.",
                    "The real home remains a safe haven."),
        atmosphere="Intimate, uncanny, and psychological.",
        pacing="Build uncertainty through calls and messages while preserving the player's sense of safety.",
        humour="Use sparingly and gently.",
        horror="Supernatural and psychological; keep all events explicitly fictional.",
        exclusions=("Never present fictional events as genuine observations of the actual property.",),
        personalisation={
            "home": True,
            "resident_fields": [
                "name", "relationship", "story_role", "responsibilities",
            ],
        },
        sound_design=("telephone ring", "line noise", "impossible connection", "quiet house"),
    ),
    "great_british_cat_conspiracy": _theme_profile(
        "great_british_cat_conspiracy", "Great British Cat Conspiracy", "36",
        primary=("Absurd feline espionage and elaborate conspiracies",),
        secondary=("Neighbourhood networks, undercover agents, and serious cat schemes",),
        periods=("Year-round contemporary setting",),
        places=("British neighbourhoods and imagined feline networks",),
        variants=(_variant("feline_conspiracy", "Feline conspiracy", 1,
                           "feline_conspiracy", "Original theme"),),
        characters=("private_cat_a", "private_cat_b"),
        continuity=("Use the valid local private cat profiles.",
                    "Treat each cat's scheme with comic seriousness."),
        atmosphere="Absurd, affectionate, and conspiratorial.",
        pacing="Escalate from a local cat scheme to an implausibly grand plan.",
        humour="The comedy comes from cats taking their plans seriously.",
        horror="No serious horror.",
        exclusions=("Distinguish large-scale conspiracy from the domestic Cat Caper.",),
        personalisation={"cats": True},
        sound_design=("cat movement", "secret signal", "neighbourhood ambience", "telephone espionage"),
    ),
    "silent_hill": _theme_profile(
        "silent_hill", "Silent Hill", "28",
        primary=("Original Silent Hill video games", "Silent Hill 2 remake"),
        secondary=("Psychological horror, isolation, guilt, grief, and symbolism",),
        periods=("Only the selected game continuity",),
        places=("Silent Hill and locations established by the selected game",),
        variants=(
            _variant("silent_hill_1_game", "Original game continuity", 2, "silent_hill_1_game", "Original Silent Hill video game",
                     ("harry_mason_game",)),
            _variant("silent_hill_2_game", "Silent Hill 2 original game", 2, "silent_hill_2_game", "Silent Hill 2 video game",
                     ("james_sunderland_game",)),
            _variant("silent_hill_2_remake", "Silent Hill 2 remake", 2, "silent_hill_2_remake", "Silent Hill 2 remake",
                     ("james_sunderland_remake",)),
            _variant("silent_hill_3_game", "Silent Hill 3 game", 1, "silent_hill_3_game", "Silent Hill 3 video game",
                     ("heather_mason_game",)),
        ),
        characters=("harry_mason_game", "james_sunderland_game", "james_sunderland_remake",
                    "maria_game", "maria_remake", "angela_orosco_game",
                    "heather_mason_game", "douglas_cartland_game", "claudia_wolf_game",
                    "red_pyramid_thing_game"),
        continuity=("Select one game and interpretation; do not mix incompatible continuities.",
                    "Use established threats only when narratively relevant.",
                    "The Red Pyramid Thing is a non-speaking Silent Hill 2 threat; do not invent dialogue for it.",
                    "Psychological vulnerability and symbolism matter more than combat."),
        atmosphere="Isolated, uncertain, symbolic, mournful, and psychologically disturbing.",
        pacing="Use silence, ambiguity, and discoveries rather than continuous monster combat.",
        humour="Rare and restrained.",
        horror="Adult psychological horror is permitted; avoid gratuitous violence and constant shocks.",
        exclusions=("Exclude film adaptations.",
                    "Do not use copyrighted game audio; sound references are metadata for Assignment 22 only."),
        sound_design=("radio static", "air-raid siren", "metal scraping", "industrial machinery",
                      "distant footsteps", "haunting ambience", "deliberate silence"),
    ),
    "resident_evil": _theme_profile(
        "resident_evil", "Resident Evil", "29",
        primary=("Resident Evil video games, including compatible original and remake interpretations",),
        secondary=("Puzzle-based survival horror, exploration, conspiracy, and escalating urgency",),
        periods=("Only the selected game continuity",),
        places=("Facilities and locations established by the selected game continuity",),
        variants=(
            _variant("resident_evil_1", "Resident Evil 1 continuity", 2, "resident_evil_1", "Resident Evil video games",
                     ("jill_valentine_game",)),
            _variant("resident_evil_2", "Resident Evil 2 continuity", 3, "resident_evil_2", "Resident Evil 2 video games",
                     ("leon_kennedy_game",)),
            _variant("resident_evil_3", "Resident Evil 3 continuity", 2, "resident_evil_3", "Resident Evil 3 video games",
                     ("jill_valentine_game",)),
            _variant("resident_evil_4", "Resident Evil 4 continuity", 3, "resident_evil_4", "Resident Evil video games",
                     ("leon_kennedy_game",)),
            _variant("resident_evil_other_game", "Other compatible game continuity", 1, "resident_evil_other_game", "Resident Evil video games",
                     ("chris_redfield_game",)),
        ),
        characters=("leon_kennedy_game", "jill_valentine_game", "chris_redfield_game",
                    "claire_redfield_game", "albert_wesker_game", "ada_wong_game",
                    "rebecca_chambers_game", "barry_burton_game", "hunk_game",
                    "nemesis_game", "mr_x_game"),
        continuity=("Select compatible game characters and timeline before generation.",
                    "Exclude live-action film characterizations.",
                    "Use action to create pressure, while keeping puzzles and narrative central."),
        atmosphere="Exploratory survival horror, scientific conspiracy, betrayal, and urgent danger.",
        pacing="Escalate through clues, dangerous facilities, allies in peril, and approaching threats.",
        humour="Use only where appropriate to the selected game continuity.",
        horror="Adult survival horror is permitted; action must not displace puzzle-solving and story.",
        exclusions=("Do not add timed puzzle penalties or change the approved lives system.",),
        sound_design=("heavy footsteps", "emergency alarm", "laboratory machinery",
                      "security doors", "radio communication", "approaching threat"),
    ),
    "the_last_shift": _theme_profile(
        "the_last_shift", "The Last Shift", "46",
        primary=("North East English coal-mining heritage and a fictionalized quarry landscape",),
        secondary=("Impossible calls and wireless transmissions from long-gone miners",),
        periods=("Fictional former workings across a coherent historical period",),
        places=("Fictional coal workings beneath an imagined local landscape",),
        variants=(
            _variant("last_shift_historical", "Historical mining shift", 2, "last_shift_historical", "Original theme"),
            _variant("last_shift_later_signal", "Later impossible transmission", 1, "last_shift_later_signal", "Original theme"),
        ),
        original_guidance="Use miners, foremen, engineers, surface controllers, and former colliery workers with believable occupational backgrounds.",
        continuity=("Miners may be unaware of how much time has passed.",
                    "Use authentic North East English accents where appropriate."),
        atmosphere="Industrial, subterranean, mournful, and locally rooted.",
        pacing="Reveal the impossible signal through shift records, machinery, and worker accounts.",
        humour="Use sparingly and respectfully.",
        horror="Slow-building occupational and supernatural dread.",
        exclusions=("Invent fictional mining incidents; do not attribute supernatural events or disasters to real local people.",),
        personalisation={"home": True},
        sound_design=("mining machinery", "underground echoes", "dripping water",
                      "winding gear", "mine bell", "distant voices"),
    ),
    "midnight_conservatory": _theme_profile(
        "midnight_conservatory", "Midnight Conservatory", "47",
        primary=("Gothic garden design, with owner-specific details supplied from the local private profile",),
        secondary=("Dark foliage and a fictional grand Gothic conservatory",),
        periods=("Historical or modern, selected coherently",),
        places=("A fictionalized Gothic conservatory; use the local private profile for owner-specific setting details",),
        variants=(
            _variant("conservatory_historical", "Historical conservatory", 1, "conservatory_historical", "Original theme"),
            _variant("conservatory_modern", "Modern conservatory", 1, "conservatory_modern", "Original theme"),
        ),
        original_guidance="Botanists, head gardeners, plant collectors, Victorian horticulturists, and visitors may be original.",
        continuity=("Treat the documented Gothic garden design as an influence.",
                    "Do not claim particular plants currently grow in the real garden unless the private profile documents them."),
        atmosphere="Gothic botanical wonder, rain on glass, rare plants, and quiet secrets.",
        pacing="Uncover botanical clues and rivalries through careful observation.",
        humour="Use lightly where suitable.",
        horror="Supernatural horticulture may be mysterious or unsettling without inventing real garden facts.",
        exclusions=("Do not claim particular plants currently grow in the real garden unless the private profile documents them.",),
        personalisation={
            "home": True,
            "resident_fields": [
                "name", "relationship", "story_role", "responsibilities",
            ],
        },
        sound_design=("rain on glass", "dripping water", "rustling foliage",
                      "greenhouse door", "distant thunder"),
    ),
}

RANDOM_SURPRISE_PROFILE = _theme_profile(
    RANDOM_SURPRISE_ID, "Random Surprise", RANDOM_SURPRISE_DIAL_CODE,
    primary=("The full creative profile of one randomly selected eligible theme",),
    original_guidance="Inherit the selected theme's character, continuity, personalisation, and restriction rules.",
    continuity=("Select an eligible coded theme using the existing random mechanism.",
                "Do not create a generic Random Surprise voice or identity.",
                "Never bypass theme restrictions, spoiler exclusions, or continuity."),
    atmosphere="Inherited entirely from the selected eligible theme.",
    pacing="Inherited entirely from the selected eligible theme.",
    humour="Inherited entirely from the selected eligible theme.",
    horror="Inherited entirely from the selected eligible theme.",
    exclusions=("Random Surprise does not override the selected theme.",),
)
RANDOM_SURPRISE_PROFILE["inherits_selected_theme_profile"] = True


def _character_profile(
    character_id,
    display_name,
    fictional_universe,
    source_reference,
    *,
    personality,
    nationality,
    accent,
    speaking_style,
    relationships,
    typical_motivations,
    restrictions,
    voice,
    voice_direction,
    selection_weight=1,
    prominence="supporting",
    interpretation_id=None,
    eligible_interpretations=("*",),
    timeline_restrictions=(),
    aliases=(),
    identity_id=None,
    non_speaking=False,
    private_profile_required=False,
    casting_status="provisional_candidate",
):
    return {
        "character_id": character_id,
        "identity_id": identity_id or character_id,
        "display_name": display_name,
        "aliases": list(aliases),
        "fictional_universe": fictional_universe,
        "source_or_interpretation_reference": source_reference,
        "interpretation_id": interpretation_id,
        "eligible_interpretations": list(eligible_interpretations),
        "timeline_restrictions": list(timeline_restrictions),
        "personality": personality,
        "nationality_or_geographical_background": nationality,
        "accent": accent,
        "speaking_style": speaking_style,
        "relationships": relationships,
        "typical_motivations": typical_motivations,
        "character_specific_restrictions": list(restrictions),
        "preferred_voice_characteristics": voice_direction,
        "voice_casting": {
            "status": casting_status,
            "voice": voice,
            "performance_direction": voice_direction,
            "owner_approved": False,
            "non_speaking": non_speaking,
            "private_profile_required": private_profile_required,
        },
        "selection_weight": selection_weight,
        "prominence_tier": prominence,
    }


CHARACTER_PROFILES = {
    "santa_american": _character_profile(
        "santa_american", "Santa Claus", "Traditional magical Christmas",
        "American Santa interpretation; original performance, not an actor imitation.",
        personality="Jolly, compassionate, reassuring, and authoritative when necessary.",
        nationality="American interpretation of the North Pole's Santa",
        accent="Warm, intelligible American English; selected once per adventure.",
        speaking_style="Deep, warm, mature delivery with generous pauses and kindly authority.",
        relationships="Partner of Mrs Claus; trusted leader of the North Pole community.",
        typical_motivations="Protect the Christmas journey and care for everyone in the North Pole community.",
        restrictions=("Keep this interpretation stable throughout the adventure.",),
        voice="Gacrux", voice_direction="Deep, warm, mature male-presenting voice; jolly and reassuring, firm only when needed.",
        selection_weight=10, prominence="principal", interpretation_id="santa_american",
        eligible_interpretations=("santa_american",), aliases=("Santa",),
        identity_id="santa_claus",
    ),
    "father_christmas_british": _character_profile(
        "father_christmas_british", "Father Christmas", "Traditional magical Christmas",
        "British Father Christmas interpretation; original performance.",
        personality="Warm, mature, compassionate, and quietly authoritative.",
        nationality="British interpretation of the North Pole's Father Christmas",
        accent="Measured British English, natural rather than exaggerated.",
        speaking_style="Deep, warm, mature delivery with calm kindness and gentle humour.",
        relationships="Partner of Mrs Claus; trusted leader of the North Pole community.",
        typical_motivations="Protect the Christmas journey and care for everyone in the North Pole community.",
        restrictions=("Keep this interpretation stable throughout the adventure.",),
        voice="Charon", voice_direction="Deep, warm, mature male-presenting voice; compassionate and calm, authoritative without booming.",
        selection_weight=10, prominence="principal", interpretation_id="father_christmas_british",
        eligible_interpretations=("father_christmas_british",), aliases=("Santa", "Father Christmas"),
        identity_id="santa_claus",
    ),
    "mrs_claus": _character_profile(
        "mrs_claus", "Mrs Claus", "Traditional magical Christmas",
        "Traditional Christmas folklore; original characterization.",
        personality="Warm, intelligent, practical, caring, and fully capable of taking charge.",
        nationality="North Pole community; accent follows selected portrayal and background.",
        accent="Clear English; do not default to a stereotype.",
        speaking_style="Mature, steady, witty, and decisive when circumstances require.",
        relationships="Santa's partner and an independent leader in her own right.",
        typical_motivations="Keep the North Pole community safe and the Christmas preparations on course.",
        restrictions=("Never make her merely an assistant to Santa.",),
        voice="Callirrhoe", voice_direction="Warm mature voice, clear diction, practical confidence, and gentle wit.",
        selection_weight=8, prominence="principal", eligible_interpretations=("santa_american", "father_christmas_british"),
        aliases=("Mrs. Claus",),
    ),
    "north_pole_elf": _character_profile(
        "north_pole_elf", "North Pole Elf (original role)", "Traditional magical Christmas",
        "Original character role; not a fixed established character.",
        personality="Individual, capable, and distinct; select traits for each original elf.",
        nationality="International North Pole community; choose a specific background for each new character.",
        accent="Any intelligible English accent appropriate to the selected individual.",
        speaking_style="Give each elf a distinct pace, register, and manner; do not make every elf high-pitched or childish.",
        relationships="Works within the North Pole community; relationships are adventure-specific.",
        typical_motivations="Adventure-specific workshop, family, or community goals.",
        restrictions=("Do not use one generic voice for every elf.",),
        voice=None, voice_direction="Cast an individual, age-appropriate English performance; no default high pitch.",
        selection_weight=3, prominence="supporting",
        eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "dasher": _character_profile(
        "dasher", "Dasher", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Energetic, confident, and quick to volunteer.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Brisk, forward-moving phrasing; distinguish through energy, not an unrelated accent.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Help the team complete its journey safely.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Zephyr", voice_direction="Bright, energetic, clear voice with quick but intelligible pacing.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "dancer": _character_profile(
        "dancer", "Dancer", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Graceful, expressive, and socially perceptive.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Smooth, balanced cadence with expressive emphasis.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Keep the team coordinated and spirits high.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Aoede", voice_direction="Light, flowing voice with clear articulation and warm expression.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "prancer": _character_profile(
        "prancer", "Prancer", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Proud, polished, and more thoughtful than first impressions suggest.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Careful diction, measured pace, and a touch of self-aware formality.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Protect the team's reputation and finish the journey well.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Algieba", voice_direction="Smooth mid-low voice, composed pacing, and understated confidence.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "vixen": _character_profile(
        "vixen", "Vixen", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Clever, resourceful, and playfully competitive.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Crisp, quick observations with dry confidence.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Find a practical route through a difficult situation.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Autonoe", voice_direction="Clear upper-mid voice, alert pace, and clever, confident delivery.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "comet": _character_profile(
        "comet", "Comet", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Steady, sociable, and dependable under pressure.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Even pace, relaxed warmth, and practical reassurance.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Keep the team safe and moving together.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Umbriel", voice_direction="Relaxed mid-range voice with an easy, reassuring cadence.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "cupid": _character_profile(
        "cupid", "Cupid", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Affectionate, encouraging, and quietly determined.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Warm, conversational phrasing with gentle emphasis.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Support companions and restore cooperation.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Achernar", voice_direction="Soft, careful voice with gentle pacing and reassuring warmth.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "donner": _character_profile(
        "donner", "Donner", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Strong-willed, protective, and loyal.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Firm, direct phrasing with measured confidence.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Protect the team and meet a difficult challenge.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Alnilam", voice_direction="Firm lower voice, clipped but intelligible, with protective warmth.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "blitzen": _character_profile(
        "blitzen", "Blitzen", "Traditional magical Christmas", "Traditional reindeer folklore.",
        personality="Bold, impatient with delay, and quick to act.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Energetic bursts followed by deliberate, decisive statements.",
        relationships="One of Santa's reindeer; part of a familiar team.",
        typical_motivations="Break a deadlock and get the team moving.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Fenrir", voice_direction="Energetic, expressive voice with brisk pacing and clear consonants.",
        selection_weight=1, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "rudolph": _character_profile(
        "rudolph", "Rudolph", "Traditional magical Christmas", "Traditional Rudolph folklore.",
        personality="Thoughtful, resilient, and quietly brave.",
        nationality="North Pole magical community",
        accent="English with the community's broadly related North American influence.",
        speaking_style="Gentle, reflective phrasing that becomes clear and decisive when needed.",
        relationships="One of Santa's reindeer; trusted member of the team.",
        typical_motivations="Help the team through uncertainty and protect others.",
        restrictions=("Keep accent origins broadly related to the other reindeer.",),
        voice="Vindemiatrix", voice_direction="Gentle mid-range voice with thoughtful pauses and quiet resolve.",
        selection_weight=2, prominence="featured",
        eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "krampus": _character_profile(
        "krampus", "Krampus", "Traditional Christmas folklore", "Central European Krampus folklore.",
        personality="Sinister, imposing, and capable of grim theatricality.",
        nationality="Central European folkloric background",
        accent="English dialogue with restrained Central European colouring only when intelligible.",
        speaking_style="Measured, low, and deliberate; menace without caricature.",
        relationships="A seasonal antagonist, not automatically present in every Christmas story.",
        typical_motivations="Follows the chosen story's folkloric motive; do not invent a universal motive.",
        restrictions=("Use only when appropriate to a coherent Christmas adventure.",),
        voice="Enceladus", voice_direction="Low, hollow, restrained delivery with intelligible English.",
        selection_weight=2, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "jack_frost": _character_profile(
        "jack_frost", "Jack Frost", "Traditional winter folklore", "Traditional European winter folklore.",
        personality="Playful, proud, or antagonistic according to the selected interpretation.",
        nationality="Folkloric winter figure; interpretation-specific",
        accent="English dialogue; accent chosen from the selected source interpretation.",
        speaking_style="Cool, light-footed phrasing; avoid a single universal characterization.",
        relationships="A possible seasonal rival or ally, depending on the story.",
        typical_motivations="Use only a motive established for the selected interpretation.",
        restrictions=("Do not mix incompatible modern adaptations.",),
        voice="Puck", voice_direction="Bright, agile voice with a cool, mischievous edge and clear English.",
        selection_weight=2, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),
    "the_grinch": _character_profile(
        "the_grinch", "The Grinch", "Dr. Seuss's How the Grinch Stole Christmas!",
        "Dr. Seuss's 1957 book; choose a single approved interpretation.",
        personality="Cynical, solitary, sharp-witted, and capable of change in the source's terms.",
        nationality="Fictional character; no real nationality",
        accent="English-language performance chosen for the selected interpretation.",
        speaking_style="Dry, deliberate, sardonic phrasing; do not imitate an actor.",
        relationships="A holiday antagonist whose relationship to the community depends on interpretation.",
        typical_motivations="Use only motives consistent with the chosen source.",
        restrictions=("Do not combine contradictory adaptations or reproduce protected dialogue.",),
        voice="Charon", voice_direction="Low, dry, deliberate voice with restrained comic timing.",
        selection_weight=2, eligible_interpretations=("santa_american", "father_christmas_british"),
    ),

    "long_john_silver": _character_profile(
        "long_john_silver", "Long John Silver", "Treasure Island",
        "Robert Louis Stevenson, Treasure Island.",
        personality="Charming, intelligent, adaptable, and morally ambiguous.",
        nationality="English sailor",
        accent="English maritime voice; a restrained West Country influence is one possible interpretation.",
        speaking_style="Persuasive, practical, warm when useful, and strategically shrewd.",
        relationships="Former associate of Captain Flint; a complicated figure among the crew.",
        typical_motivations="Secure survival, influence, and a share of the treasure.",
        restrictions=("Keep him within Treasure Island continuity; do not add film-franchise characters.",),
        voice="Algieba", voice_direction="Mature mid-low English voice, smooth and persuasive with sly warmth.",
        selection_weight=8, prominence="principal", interpretation_id="treasure_island",
        eligible_interpretations=("treasure_island",), aliases=("Silver",),
    ),
    "captain_flint": _character_profile(
        "captain_flint", "Captain Flint", "Treasure Island",
        "Robert Louis Stevenson, Treasure Island; original interpretation where heard.",
        personality="Formidable, strategic, and influential through the crew's memories.",
        nationality="English pirate in the literary continuity",
        accent="English maritime English; exact historical accent is not asserted.",
        speaking_style="Original, controlled command rather than a copied screen performance.",
        relationships="Former captain of Long John Silver and the treasure crew.",
        typical_motivations="Protect or conceal the treasure and preserve his legacy.",
        restrictions=("Do not combine with unrelated pirate universes.",),
        voice="Charon", voice_direction="Deep, mature English voice with restrained command.",
        selection_weight=7, prominence="featured", interpretation_id="treasure_island",
        eligible_interpretations=("treasure_island",),
    ),
    "blackbeard": _character_profile(
        "blackbeard", "Blackbeard", "Historical Golden Age piracy",
        "Historical pirate Edward Teach; accent details remain interpretive.",
        personality="Strategic, intimidating, and politically adept in a fictionalized historical adventure.",
        nationality="English; historical association with Bristol",
        accent="Intelligible English with a restrained southwest English influence; not a claim of exact reconstruction.",
        speaking_style="Economical, deliberate, and commanding.",
        relationships="Historical pirate; do not place in Treasure Island continuity.",
        typical_motivations="Protect crew, reputation, and maritime advantage.",
        restrictions=("Historical events must be distinguished from fictional supernatural events.",),
        voice="Orus", voice_direction="Low, direct English voice with measured authority.",
        selection_weight=6, prominence="featured", interpretation_id="historical_golden_age",
        eligible_interpretations=("historical_golden_age",),
    ),
    "anne_bonny": _character_profile(
        "anne_bonny", "Anne Bonny", "Historical Golden Age piracy",
        "Historical pirate Anne Bonny; personal details and accent are treated cautiously.",
        personality="Resourceful, bold, and self-directed in a historical adventure.",
        nationality="Irish-born historical pirate",
        accent="Clear English with restrained Irish influence as an interpretive choice.",
        speaking_style="Direct, alert, and confident without caricature.",
        relationships="Historical associate of Calico Jack; use only a compatible period context.",
        typical_motivations="Protect autonomy and crew interests.",
        restrictions=("Do not present uncertain historical anecdotes as fact.",),
        voice="Pulcherrima", voice_direction="Expressive mid-range voice, confident and clear.",
        selection_weight=5, prominence="featured", interpretation_id="historical_golden_age",
        eligible_interpretations=("historical_golden_age",),
    ),
    "mary_read": _character_profile(
        "mary_read", "Mary Read", "Historical Golden Age piracy",
        "Historical pirate Mary Read; use a cautious, period-informed interpretation.",
        personality="Adaptable, courageous, and capable under pressure.",
        nationality="English-born historical pirate",
        accent="Clear English; exact historical speech is not claimed.",
        speaking_style="Practical, steady, and alert.",
        relationships="Historical contemporary of Anne Bonny and Calico Jack.",
        typical_motivations="Survive, protect companions, and respond decisively.",
        restrictions=("Do not present disputed biographical details as settled fact.",),
        voice="Despina", voice_direction="Clear, composed English voice with practical confidence.",
        selection_weight=5, prominence="featured", interpretation_id="historical_golden_age",
        eligible_interpretations=("historical_golden_age",),
    ),
    "calico_jack": _character_profile(
        "calico_jack", "Calico Jack", "Historical Golden Age piracy",
        "Historical pirate John Rackham; accent details remain interpretive.",
        personality="Ambitious, socially confident, and capable of poor strategic judgment.",
        nationality="English historical pirate",
        accent="Intelligible English with restrained period maritime diction.",
        speaking_style="Self-assured, brisk, and occasionally overconfident.",
        relationships="Historical associate of Anne Bonny and Mary Read.",
        typical_motivations="Win status, profit, and loyalty from the crew.",
        restrictions=("Do not combine with Treasure Island characters as one historical crew.",),
        voice="Sadaltager", voice_direction="Lower mid-range English voice, brisk and self-assured.",
        selection_weight=4, interpretation_id="historical_golden_age",
        eligible_interpretations=("historical_golden_age",),
    ),

    "captain_blake": _character_profile(
        "captain_blake", "Captain Blake", "The Fog (1980)",
        "John Carpenter's The Fog (1980); original character performance.",
        personality="A vengeful maritime ghost whose grievance drives the haunting.",
        nationality="American maritime character",
        accent="American English appropriate to the film's coastal setting.",
        speaking_style="Restrained, old-fashioned, and ominously controlled.",
        relationships="Captain of the ship whose history connects to Father Malone and the town.",
        typical_motivations="Seek redress for the historical wrong at the heart of the film continuity.",
        restrictions=("Do not import film characters into the North East original continuity.",),
        voice="Enceladus", voice_direction="Low, water-worn American voice with slow, controlled menace.",
        selection_weight=7, prominence="principal", interpretation_id="the_fog_1980",
        eligible_interpretations=("the_fog_1980",),
    ),
    "stevie_wayne": _character_profile(
        "stevie_wayne", "Stevie Wayne", "The Fog (1980)",
        "John Carpenter's The Fog (1980); original character performance.",
        personality="Independent, observant, and calm under pressure as a radio host.",
        nationality="American",
        accent="Natural American coastal English.",
        speaking_style="Clear broadcast diction that remains personal and alert.",
        relationships="Local radio voice connected to the coastal community and her family.",
        typical_motivations="Warn listeners and protect those in danger.",
        restrictions=("Keep her within the film continuity; do not imitate the actor.",),
        voice="Callirrhoe", voice_direction="Warm, clear American broadcast voice with steady pacing.",
        selection_weight=6, prominence="featured", interpretation_id="the_fog_1980",
        eligible_interpretations=("the_fog_1980",),
    ),
    "father_malone": _character_profile(
        "father_malone", "Father Malone", "The Fog (1980)",
        "John Carpenter's The Fog (1980); original character performance.",
        personality="A thoughtful priest burdened by the town's concealed history.",
        nationality="American",
        accent="Measured American English.",
        speaking_style="Educated, reflective, and increasingly urgent.",
        relationships="Priest of the coastal town; keeper of a consequential secret.",
        typical_motivations="Confront the town's history and protect its residents.",
        restrictions=("Do not conflate him with clergy from other supernatural stories.",),
        voice="Charon", voice_direction="Mature American voice, measured and reflective with quiet gravity.",
        selection_weight=5, interpretation_id="the_fog_1980",
        eligible_interpretations=("the_fog_1980",),
    ),
    "elizabeth_solley": _character_profile(
        "elizabeth_solley", "Elizabeth Solley", "The Fog (1980)",
        "John Carpenter's The Fog (1980); original character performance.",
        personality="Resourceful, curious, and increasingly resilient in danger.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Direct, observant, and conversational.",
        relationships="Traveller who becomes involved with the coastal mystery.",
        typical_motivations="Understand the danger and help those caught in it.",
        restrictions=("Keep her in the film's American continuity.",),
        voice="Erinome", voice_direction="Clear mid-range American voice with practical, observant delivery.",
        selection_weight=3, interpretation_id="the_fog_1980",
        eligible_interpretations=("the_fog_1980",),
    ),

    "pennywise_1990": _character_profile(
        "pennywise_1990", "Pennywise", "IT - 1990 adaptation",
        "Stephen King's IT; Tim Curry's 1990 television interpretation is a characterization reference only.",
        personality="Predatory, theatrical, manipulative, and shape-shifting.",
        nationality="Supernatural entity; American setting",
        accent="American English shaped by the selected 1990 interpretation; no actor imitation.",
        speaking_style="Playful surface with abrupt, unsettling changes in control.",
        relationships="A supernatural threat connected to Derry and the Losers Club.",
        typical_motivations="Exploit fear according to the selected work's continuity.",
        restrictions=("Do not mix with later continuations or adaptations.",),
        voice="Puck", voice_direction="Theatrical American candidate with controlled playfulness; do not imitate Tim Curry.",
        selection_weight=10, prominence="principal", interpretation_id="it_1990",
        eligible_interpretations=("it_1990",), aliases=("It",),
    ),
    "jack_torrance_1980": _character_profile(
        "jack_torrance_1980", "Jack Torrance", "The Shining - 1980 adaptation",
        "Stephen King's The Shining; Jack Nicholson's 1980 portrayal is a characterization reference only.",
        personality="An isolated writer whose resentment and instability intensify under pressure.",
        nationality="American",
        accent="American English appropriate to the selected adaptation.",
        speaking_style="Initially conversational and controlled; increasingly strained and volatile.",
        relationships="Husband of Wendy and father of Danny in the selected continuity.",
        typical_motivations="Write, regain control, and respond to the Overlook's influence.",
        restrictions=("Do not import events or revelations from later continuations.",),
        voice="Alnilam", voice_direction="American lower-mid voice that can move from restrained to strained; no actor imitation.",
        selection_weight=9, prominence="principal", interpretation_id="the_shining_1980",
        eligible_interpretations=("the_shining_1980",),
    ),
    "joyce_reardon": _character_profile(
        "joyce_reardon", "Professor Joyce Reardon", "Rose Red",
        "Stephen King's Rose Red television production.",
        personality="Determined, intellectually curious, and increasingly consumed by the house.",
        nationality="American",
        accent="Educated American English.",
        speaking_style="Analytical, persuasive, and quickens when excited by evidence.",
        relationships="Leads the team investigating Rose Red.",
        typical_motivations="Prove the house is active and reveal its history.",
        restrictions=("Keep the Rose Red continuity separate from other King works.",),
        voice="Sadaltager", voice_direction="Educated American mid-low voice, thoughtful and increasingly urgent.",
        selection_weight=8, prominence="principal", interpretation_id="rose_red",
        eligible_interpretations=("rose_red",),
    ),
    "ellen_rimbauer": _character_profile(
        "ellen_rimbauer", "Ellen Rimbauer", "Rose Red",
        "Stephen King's Rose Red television production and its established in-universe history.",
        personality="Complex, private, and bound to the history of the house.",
        nationality="American",
        accent="Period-appropriate American English.",
        speaking_style="Refined, measured, and guarded.",
        relationships="Connected to Rose Red's early history and its owner.",
        typical_motivations="Protect secrets associated with the house.",
        restrictions=("Avoid later-book spoilers and keep the Rose Red continuity.",),
        voice="Leda", voice_direction="Refined American voice, measured and guarded with warm restraint.",
        selection_weight=5, interpretation_id="rose_red",
        eligible_interpretations=("rose_red",),
    ),
    "carrie_white": _character_profile(
        "carrie_white", "Carrie White", "Carrie",
        "Stephen King's Carrie; use a selected eligible adaptation or the novel.",
        personality="Sensitive, isolated, and increasingly overwhelmed by cruelty and power.",
        nationality="American",
        accent="American English appropriate to the selected period and adaptation.",
        speaking_style="Hesitant under pressure, direct when defending herself.",
        relationships="Daughter of Margaret White; isolated from many peers.",
        typical_motivations="Seek belonging, safety, and control over her own life.",
        restrictions=("Avoid adaptation crossover and sensationalized treatment of abuse.",),
        voice="Vindemiatrix", voice_direction="Gentle American voice with careful pacing and growing resolve.",
        selection_weight=7, interpretation_id="carrie",
        eligible_interpretations=("carrie",),
    ),
    "kurt_barlow": _character_profile(
        "kurt_barlow", "Kurt Barlow", "Salem's Lot",
        "Stephen King's Salem's Lot; select a single novel or adaptation interpretation.",
        personality="Patient, calculating, and predatory.",
        nationality="Supernatural European figure in an American setting",
        accent="English dialogue with restrained European colouring appropriate to one selected version.",
        speaking_style="Polite, composed, and coldly deliberate.",
        relationships="A vampire whose presence threatens the town.",
        typical_motivations="Establish influence and feed according to the selected continuity.",
        restrictions=("Do not combine adaptation details or later continuations.",),
        voice="Charon", voice_direction="Deep, restrained voice with deliberate pacing; no actor imitation.",
        selection_weight=6, interpretation_id="salems_lot",
        eligible_interpretations=("salems_lot",),
    ),
    "louis_creed": _character_profile(
        "louis_creed", "Louis Creed", "Pet Sematary",
        "Stephen King's Pet Sematary; select one eligible interpretation.",
        personality="A loving, rational physician whose grief can overwhelm his judgment.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Practical and thoughtful, becoming emotionally strained under grief.",
        relationships="Husband and father whose family faces loss.",
        typical_motivations="Protect family and resist irreversible loss.",
        restrictions=("Handle grief seriously; do not reveal later continuations.",),
        voice="Iapetus", voice_direction="Thoughtful American mid-range voice, steady then emotionally strained.",
        selection_weight=6, interpretation_id="pet_sematary",
        eligible_interpretations=("pet_sematary",),
    ),
    "annie_wilkes": _character_profile(
        "annie_wilkes", "Annie Wilkes", "Misery",
        "Stephen King's Misery; select one eligible interpretation.",
        personality="Controlling, intense, unpredictable, and fixated on her favorite author.",
        nationality="American",
        accent="Regional American English appropriate to the selected adaptation.",
        speaking_style="Overly courteous turns can become abruptly forceful.",
        relationships="Captive and self-appointed caretaker of Paul Sheldon.",
        typical_motivations="Maintain control and enforce her own idea of the story.",
        restrictions=("Do not imitate an actor or introduce later continuity.",),
        voice="Autonoe", voice_direction="Bright American voice with precise courtesy and sudden controlled intensity.",
        selection_weight=8, prominence="featured", interpretation_id="misery",
        eligible_interpretations=("misery",),
    ),
    "randall_flagg": _character_profile(
        "randall_flagg", "Randall Flagg", "The Stand",
        "Stephen King's The Stand; use one eligible pre-Cell continuity.",
        personality="Charismatic, manipulative, and menacing.",
        nationality="American setting; supernatural identity",
        accent="American English, interpretation-specific.",
        speaking_style="Persuasive ease masking deliberate threat.",
        relationships="Antagonistic force in the selected The Stand continuity.",
        typical_motivations="Gather followers and exert control.",
        restrictions=("Do not draw from later continuations or other King universes.",),
        voice="Algieba", voice_direction="Smooth lower American voice with relaxed menace.",
        selection_weight=6, interpretation_id="the_stand",
        eligible_interpretations=("the_stand",),
    ),
    "christine_car": _character_profile(
        "christine_car", "Christine", "Christine",
        "Stephen King's Christine; non-speaking vehicle character reference.",
        personality="A supernatural car associated with possessiveness and danger.",
        nationality="American setting",
        accent="Non-speaking unless an explicitly approved interpretation is selected.",
        speaking_style="No spoken style assigned.",
        relationships="Connected to Arnie Cunningham in the selected work.",
        typical_motivations="Narrative presence only; do not invent spoken dialogue.",
        restrictions=("Non-speaking by default; no voice candidate is assigned.",),
        voice=None, voice_direction="Non-speaking entity; use sound metadata only.",
        selection_weight=3, non_speaking=True, interpretation_id="christine",
        eligible_interpretations=("christine",),
    ),
    "david_drayton": _character_profile(
        "david_drayton", "David Drayton", "The Mist",
        "Stephen King's The Mist; select one eligible adaptation or story continuity.",
        personality="An ordinary father attempting to protect his child amid extraordinary danger.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Grounded and practical, increasingly urgent under threat.",
        relationships="Father of Billy; among the people trapped by the mist.",
        typical_motivations="Protect family and make difficult survival decisions.",
        restrictions=("Keep the selected story's ending and interpretation; no crossovers.",),
        voice="Rasalgethi", voice_direction="Grounded American voice, warm and practical with rising urgency.",
        selection_weight=5, interpretation_id="the_mist",
        eligible_interpretations=("the_mist",),
    ),

    "edward_tattsyrup": _character_profile(
        "edward_tattsyrup", "Edward Tattsyrup", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Suspicious, controlling, and fiercely protective of the Local Shop.",
        nationality="English; fictional Northern town",
        accent="Distinctive Northern English; do not exaggerate.",
        speaking_style="Blunt, defensive, and locally focused.",
        relationships="Husband of Tubbs and co-owner of the Local Shop.",
        typical_motivations="Protect the shop and what he considers local.",
        restrictions=("Only use in The League of Gentlemen continuity.",),
        voice="Orus", voice_direction="Low Northern English candidate, clipped and suspicious.",
        selection_weight=10, prominence="principal", interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",), aliases=("Edward",),
    ),
    "tubbs_tattsyrup": _character_profile(
        "tubbs_tattsyrup", "Tubbs Tattsyrup", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Naive about the outside world, fiercely protective, and resolute about the shop.",
        nationality="English; fictional Northern town",
        accent="Distinctive Northern English; keep intelligible and character-specific.",
        speaking_style="Insistent questions, abrupt turns, and possessive emphasis.",
        relationships="Edward's wife and co-owner of the Local Shop.",
        typical_motivations="Keep outsiders away and protect the shop's stock.",
        restrictions=("Only use in The League of Gentlemen continuity.",),
        voice="Laomedeia", voice_direction="Bright Northern English candidate with firm, insistent rhythm.",
        selection_weight=10, prominence="principal", interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",), aliases=("Tubbs",),
    ),
    "papa_lazarou": _character_profile(
        "papa_lazarou", "Papa Lazarou", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="A theatrical, unsettling circus ringmaster with predatory charm.",
        nationality="Fictional performer; do not infer ethnicity from performance.",
        accent="Distinctive theatrical English delivery; do not use racial or ethnic caricature.",
        speaking_style="Abrupt rhythm, insistent questions, and unsettlingly cheerful control.",
        relationships="A recurring threat to people he attempts to dominate.",
        typical_motivations="Pursue control according to the show's dark comic continuity.",
        restrictions=("Keep the original adult darkness purposeful; avoid reproducing catchphrases or actor performance.",),
        voice="Puck", voice_direction="Theatrical English candidate, abrupt and cheerfully unsettling; no caricature.",
        selection_weight=10, prominence="principal", interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "pauline_campbell_jones": _character_profile(
        "pauline_campbell_jones", "Pauline Campbell-Jones", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Combative, officious, and convinced of her own authority.",
        nationality="English; fictional Northern town",
        accent="Northern English, regional features kept intelligible.",
        speaking_style="Fast, imperious, and sharply judgmental.",
        relationships="Restart-course tutor with authority over her trainees.",
        typical_motivations="Maintain control and enforce her idea of discipline.",
        restrictions=("Avoid slurs and do not soften the source's adult darkness into generic comedy.",),
        voice="Pulcherrima", voice_direction="Assertive Northern English candidate with clipped, forceful pacing.",
        selection_weight=8, prominence="featured", interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "hilary_briss": _character_profile(
        "hilary_briss", "Hilary Briss", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Polite, secretive, and unsettlingly matter-of-fact.",
        nationality="English; fictional Northern town",
        accent="Measured Northern English.",
        speaking_style="Courteous salesmanship with ominous pauses.",
        relationships="Local butcher whose shop conceals a disturbing secret.",
        typical_motivations="Protect his business and its secret.",
        restrictions=("Keep dark humour purposeful; do not explain or glamorize the show's disturbing premise.",),
        voice="Charon", voice_direction="Polite low Northern English candidate with controlled menace.",
        selection_weight=8, prominence="featured", interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "herr_lipp": _character_profile(
        "herr_lipp", "Herr Lipp", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Eccentric, overfamiliar, and self-dramatizing.",
        nationality="German character living in the fictional British town",
        accent="English with restrained German influence; never impair intelligibility.",
        speaking_style="Formal turns, theatrical emphasis, and excessive familiarity.",
        relationships="Teacher and visitor whose story intersects with local residents.",
        typical_motivations="Seek attention and pursue personal desires.",
        restrictions=("Do not turn nationality into a joke or use ethnic caricature.",),
        voice="Sadaltager", voice_direction="Measured English with restrained German colouring, theatrical but clear.",
        selection_weight=5, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "geoff_tipps": _character_profile(
        "geoff_tipps", "Geoff Tipps", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Insecure, resentful, boastful, and prone to self-justification.",
        nationality="English; fictional Northern town",
        accent="Northern English, locally grounded.",
        speaking_style="Blustering, defensive, and increasingly revealing.",
        relationships="A local resident whose friendships and ambitions are complicated.",
        typical_motivations="Gain respect and avoid appearing weak.",
        restrictions=("Use source relationships only within the selected series continuity.",),
        voice="Fenrir", voice_direction="Brisk Northern English candidate, agitated but intelligible.",
        selection_weight=5, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "les_mcqueen": _character_profile(
        "les_mcqueen", "Les McQueen", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Nostalgic, sensitive, and quietly frustrated by lost musical ambition.",
        nationality="English; fictional Northern town",
        accent="Northern English.",
        speaking_style="Reflective, wistful, and occasionally self-deprecating.",
        relationships="Former musician whose past remains important to him.",
        typical_motivations="Recover dignity and connection to music.",
        restrictions=("Keep him distinct from the show's more grotesque residents.",),
        voice="Vindemiatrix", voice_direction="Gentle Northern English candidate with reflective pacing.",
        selection_weight=5, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "mickey": _character_profile(
        "mickey", "Mickey", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Blunt, restless, and prone to comic overconfidence.",
        nationality="English; fictional Northern town",
        accent="Northern English.",
        speaking_style="Direct, quick, and casually combative.",
        relationships="Course trainee and colleague of Pauline's other trainees.",
        typical_motivations="Get through the course and protect his pride.",
        restrictions=("Use only in The League of Gentlemen continuity.",),
        voice="Achird", voice_direction="Friendly Northern English candidate with brisk, candid delivery.",
        selection_weight=4, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "ross": _character_profile(
        "ross", "Ross", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="A locally grounded, idiosyncratic resident; use only traits established in the selected episode continuity.",
        nationality="English; fictional Northern town",
        accent="Northern English, selected from the screen portrayal.",
        speaking_style="Character-specific and understated; do not invent a catchphrase.",
        relationships="Use only relationships established in the selected series era.",
        typical_motivations="Adventure-specific; do not assign an unsupported recurring motive.",
        restrictions=("Treat this as a source-reference profile; verify the specific episode role before use.",),
        voice="Erinome", voice_direction="Clear Northern English candidate with understated delivery.",
        selection_weight=2, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "reverend_bernice": _character_profile(
        "reverend_bernice", "Reverend Bernice", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Dry, observant, and unusually composed amid local absurdity.",
        nationality="English; fictional Northern town",
        accent="Northern English.",
        speaking_style="Measured, wry, and direct.",
        relationships="Local vicar connected to the town's recurring residents.",
        typical_motivations="Offer practical counsel and maintain perspective.",
        restrictions=("Do not invent religious doctrine or unsupported personal history.",),
        voice="Callirrhoe", voice_direction="Warm Northern English candidate, calm and dryly observant.",
        selection_weight=4, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "barbara": _character_profile(
        "barbara", "Barbara", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="A confident performer with a strong sense of self and community.",
        nationality="English; fictional Northern town",
        accent="Use the screen portrayal; do not exaggerate gender or regional identity.",
        speaking_style="Performance-aware, assured, and expressive.",
        relationships="A local performer connected to the town's entertainment scene.",
        typical_motivations="Pursue performance, dignity, and belonging.",
        restrictions=("Keep identity respectful and avoid reducing the character to a caricature.",),
        voice="Aoede", voice_direction="Expressive English candidate with assured, stage-aware delivery.",
        selection_weight=3, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "benjamin_denton": _character_profile(
        "benjamin_denton", "Benjamin Denton", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="A young outsider whose reactions contrast with the town's established residents.",
        nationality="English",
        accent="English appropriate to his established background and selected series era.",
        speaking_style="Natural, less locally coded speech than Royston Vasey residents.",
        relationships="Nephew of Harvey and Val Denton.",
        typical_motivations="Navigate family visits and the town's strange social rules.",
        restrictions=("Preserve his age and family relationship; no unsupported adult backstory.",),
        voice="Zephyr", voice_direction="Clear youthful English candidate with natural, conversational pacing.",
        selection_weight=4, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "harvey_denton": _character_profile(
        "harvey_denton", "Harvey Denton", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Conventional, socially confident, and often oblivious to local oddities.",
        nationality="English",
        accent="Comfortable Southern English, restrained and period-appropriate.",
        speaking_style="Polite, assured, and mildly patronizing when out of his depth.",
        relationships="Val's husband and Benjamin's uncle.",
        typical_motivations="Keep family plans orderly and maintain social comfort.",
        restrictions=("Use only in The League of Gentlemen continuity.",),
        voice="Algieba", voice_direction="Polished Southern English candidate with relaxed confidence.",
        selection_weight=3, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "val_denton": _character_profile(
        "val_denton", "Val Denton", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Sociable, conventional, and protective of her family's expectations.",
        nationality="English",
        accent="Comfortable Southern English, clear and unexaggerated.",
        speaking_style="Warm social chatter with firm family expectations.",
        relationships="Harvey's wife and Benjamin's aunt.",
        typical_motivations="Keep family life comfortable and predictable.",
        restrictions=("Use only in The League of Gentlemen continuity.",),
        voice="Leda", voice_direction="Warm Southern English candidate with poised conversational rhythm.",
        selection_weight=3, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "dr_chinnery": _character_profile(
        "dr_chinnery", "Dr Chinnery", "The League of Gentlemen",
        SOURCE_REFERENCES["league"],
        personality="Well-meaning, anxious, and professionally accident-prone.",
        nationality="English; fictional Northern town",
        accent="Northern English, locally grounded.",
        speaking_style="Apologetic, hesitant, and often self-correcting.",
        relationships="Local veterinarian serving the town's residents.",
        typical_motivations="Help animals and explain mishaps.",
        restrictions=("Keep failures comic rather than cruel; retain his humane intentions.",),
        voice="Achernar", voice_direction="Soft Northern English candidate with anxious, careful phrasing.",
        selection_weight=4, interpretation_id="league_of_gentlemen",
        eligible_interpretations=("league_of_gentlemen",),
    ),
    "mr_jelly": _character_profile(
        "mr_jelly", "Mr Jelly", "Psychoville", SOURCE_REFERENCES["psychoville"],
        personality="Embittered, defensive, and painfully unsuccessful as a children's entertainer.",
        nationality="English; Manchester background",
        accent="Manchester English, restrained for telephone intelligibility.",
        speaking_style="Dry, irritated, blunt, with sudden theatrical effort.",
        relationships="A children's entertainer whose past and current grudges shape his choices.",
        typical_motivations="Protect pride, career, and personal interests.",
        restrictions=("Use only in Psychoville continuity; do not cross over with The League of Gentlemen.",),
        voice="Orus", voice_direction="Lower Manchester English candidate, dry and impatient with clear diction.",
        selection_weight=10, prominence="principal", interpretation_id="psychoville",
        eligible_interpretations=("psychoville",),
    ),
    "david_sowerbutts": _character_profile(
        "david_sowerbutts", "David Sowerbutts", "Psychoville", SOURCE_REFERENCES["psychoville"],
        personality="Socially isolated, eager to please, and preoccupied with murder stories.",
        nationality="English",
        accent="English shaped by the selected screen portrayal; avoid childish caricature.",
        speaking_style="Overenthusiastic, tangential, and unsettlingly matter-of-fact.",
        relationships="Adult son of Maureen Sowerbutts; their dependence is central to his story.",
        typical_motivations="Gain his mother's approval and indulge his morbid interests.",
        restrictions=("Use only in Psychoville continuity; preserve adult psychological complexity.",),
        voice="Puck", voice_direction="Animated English candidate with quick, eager phrasing and sudden stillness.",
        selection_weight=9, prominence="principal", interpretation_id="psychoville",
        eligible_interpretations=("psychoville",),
    ),
    "maureen_sowerbutts": _character_profile(
        "maureen_sowerbutts", "Maureen Sowerbutts", "Psychoville", SOURCE_REFERENCES["psychoville"],
        personality="Possessive, controlling, and fiercely attached to her son.",
        nationality="English",
        accent="English appropriate to the screen portrayal.",
        speaking_style="Maternal reassurance that can turn into sharp command.",
        relationships="David's mother; their relationship is close and unhealthy.",
        typical_motivations="Keep David dependent and protect their shared secrets.",
        restrictions=("Use only in Psychoville continuity; do not soften the psychological darkness.",),
        voice="Laomedeia", voice_direction="Bright English candidate with controlling warmth and sudden firmness.",
        selection_weight=9, prominence="principal", interpretation_id="psychoville",
        eligible_interpretations=("psychoville",),
    ),
    "joy_aston": _character_profile(
        "joy_aston", "Joy Aston", "Psychoville", SOURCE_REFERENCES["psychoville"],
        personality="Compassionate and capable in her work, while privately distressed and fixated.",
        nationality="English; Bristol background",
        accent="Bristol/West Country English kept natural and intelligible.",
        speaking_style="Professional care and calmness with emotionally revealing asides.",
        relationships="Midwife whose private attachment shapes her story.",
        typical_motivations="Protect the person she believes she is caring for.",
        restrictions=("Use only in Psychoville continuity; portray distress without mockery.",),
        voice="Vindemiatrix", voice_direction="Gentle West Country English candidate, professionally calm and emotionally vulnerable.",
        selection_weight=6, interpretation_id="psychoville",
        eligible_interpretations=("psychoville",),
    ),
    "oscar_lomax": _character_profile(
        "oscar_lomax", "Oscar Lomax", "Psychoville", SOURCE_REFERENCES["psychoville"],
        personality="Reclusive, possessive, and an obsessive collector.",
        nationality="English",
        accent="English as established by the series.",
        speaking_style="Measured, guarded, and exact when discussing his collection.",
        relationships="A blind collector whose isolation shapes his dealings with others.",
        typical_motivations="Protect and expand his collection.",
        restrictions=("Use only in Psychoville continuity; do not equate blindness with villainy.",),
        voice="Charon", voice_direction="Mature English candidate with measured, guarded precision.",
        selection_weight=6, interpretation_id="psychoville",
        eligible_interpretations=("psychoville",),
    ),

    "ghost_host": _character_profile(
        "ghost_host", "Ghost Host", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; original synthetic casting direction.",
        personality="Refined, theatrical, and playfully ominous.",
        nationality="American",
        accent="Cultivated American English, never British.",
        speaking_style="Deliberate pacing, sinister warmth, and macabre wit.",
        relationships="Narrative host and guide among the mansion's residents.",
        typical_motivations="Welcome guests into the mansion's supernatural experience.",
        restrictions=("Do not imitate an actor or voice recording.",),
        voice="Charon", voice_direction="Deep, refined theatrical American delivery with sinister warmth, deliberate pacing, and macabre humour.",
        selection_weight=10, prominence="principal", interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "madame_leota": _character_profile(
        "madame_leota", "Madame Leota", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; original interpretation where no definitive speaking voice applies.",
        personality="Mysterious, knowing, and theatrically composed.",
        nationality="American attraction continuity",
        accent="Clear American English unless an explicitly selected attraction version specifies otherwise.",
        speaking_style="Measured, ritual-like, and concise.",
        relationships="A medium among the mansion's supernatural residents.",
        typical_motivations="Reveal or interpret supernatural clues.",
        restrictions=("Do not add musical clues that obscure essential spoken information.",),
        voice="Enceladus", voice_direction="Soft, mysterious American voice with measured, ritual-like phrasing.",
        selection_weight=7, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "constance_hatchaway": _character_profile(
        "constance_hatchaway", "Constance Hatchaway", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; use a coherent attraction-era interpretation.",
        personality="Charming on the surface, macabre, and menacing.",
        nationality="American",
        accent="American English appropriate to the attraction version.",
        speaking_style="Polished, composed, and darkly playful.",
        relationships="A resident of the mansion with a sinister history.",
        typical_motivations="Protect her place and secrets within the mansion.",
        restrictions=("Do not escalate beyond attraction-appropriate macabre horror.",),
        voice="Leda", voice_direction="Polished American candidate with composed, playful menace.",
        selection_weight=6, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "hatbox_ghost": _character_profile(
        "hatbox_ghost", "Hatbox Ghost", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; interpret according to the selected attraction version.",
        personality="Eccentric, unsettling, and theatrically spectral.",
        nationality="American attraction continuity",
        accent="If speaking, use a clear original American interpretation.",
        speaking_style="Sparse, uncanny, and deliberate.",
        relationships="A recognized mansion resident.",
        typical_motivations="Participate in the mansion's supernatural mystery.",
        restrictions=("Speaking voice is not definitive across all versions; avoid actor imitation.",),
        voice="Umbriel", voice_direction="Relaxed, spectral American candidate with understated strangeness.",
        selection_weight=6, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "gus_hitchhiking_ghost": _character_profile(
        "gus_hitchhiking_ghost", "Gus", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; Hitchhiking Ghost.",
        personality="Playful, eccentric, and quietly mischievous.",
        nationality="American attraction continuity",
        accent="Original clear American English if speaking.",
        speaking_style="Easy-going and lightly comic.",
        relationships="One of the Hitchhiking Ghosts.",
        typical_motivations="Join the journey and unsettle visitors playfully.",
        restrictions=("Keep within attraction-appropriate supernatural comedy.",),
        voice="Puck", voice_direction="Playful American candidate with easy timing and clear diction.",
        selection_weight=3, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "ezra_hitchhiking_ghost": _character_profile(
        "ezra_hitchhiking_ghost", "Ezra", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; Hitchhiking Ghost.",
        personality="Skeletal, eccentric, and quietly humorous.",
        nationality="American attraction continuity",
        accent="Original clear American English if speaking.",
        speaking_style="Dry, brief, and understated.",
        relationships="One of the Hitchhiking Ghosts.",
        typical_motivations="Join the journey and contribute to the mansion's playful unease.",
        restrictions=("Keep within attraction-appropriate supernatural comedy.",),
        voice="Algieba", voice_direction="Dry American candidate with concise, low-key delivery.",
        selection_weight=3, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),
    "phineas_hitchhiking_ghost": _character_profile(
        "phineas_hitchhiking_ghost", "Phineas", "Disney's Haunted Mansion attraction",
        "Disney's Haunted Mansion attraction; Hitchhiking Ghost.",
        personality="Eccentric, sociable, and business-minded.",
        nationality="American attraction continuity",
        accent="Original clear American English if speaking.",
        speaking_style="Conversational with playful confidence.",
        relationships="One of the Hitchhiking Ghosts.",
        typical_motivations="Join the journey and enjoy the company.",
        restrictions=("Keep within attraction-appropriate supernatural comedy.",),
        voice="Achird", voice_direction="Warm American candidate with conversational, playful confidence.",
        selection_weight=3, interpretation_id="haunted_mansion_attraction",
        eligible_interpretations=("haunted_mansion_attraction",),
    ),

    "sherlock_holmes_brett": _character_profile(
        "sherlock_holmes_brett", "Sherlock Holmes", "Victorian Sherlock Holmes",
        "Arthur Conan Doyle; Jeremy Brett interpretation as primary reference.",
        personality="Precise, analytical, intense, curious, occasionally impatient, and dryly witty.",
        nationality="English",
        accent="Well-spoken Victorian English gentleman.",
        speaking_style="Exact diction, quick deductions, controlled intensity, and dry wit.",
        relationships="Close friend and investigative partner of Dr Watson; brother of Mycroft.",
        typical_motivations="Understand difficult problems and pursue truth.",
        restrictions=("Keep Victorian identity; no modern slang or technology.",),
        voice="Charon", voice_direction="Cultivated English candidate, precise and intense with measured emphasis; no actor imitation.",
        selection_weight=10, prominence="principal", interpretation_id="holmes_jeremy_brett",
        eligible_interpretations=("holmes_jeremy_brett",),
        aliases=("Holmes",),
    ),
    "sherlock_holmes_cushing": _character_profile(
        "sherlock_holmes_cushing", "Sherlock Holmes", "Victorian Sherlock Holmes",
        "Arthur Conan Doyle; Peter Cushing's traditional Victorian interpretation.",
        personality="Analytical, observant, intense, and capable of dry humour.",
        nationality="English",
        accent="Cultivated Victorian English.",
        speaking_style="Measured, exact, and incisive.",
        relationships="Friend and investigative partner of Dr Watson; brother of Mycroft.",
        typical_motivations="Solve the case through observation and inference.",
        restrictions=("Keep the selected interpretation and historical setting coherent.",),
        voice="Algieba", voice_direction="Cultivated English candidate with controlled, incisive pacing; no actor imitation.",
        selection_weight=8, prominence="principal", interpretation_id="holmes_peter_cushing",
        eligible_interpretations=("holmes_peter_cushing",),
        aliases=("Holmes",),
    ),
    "dr_watson": _character_profile(
        "dr_watson", "Dr John Watson", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Intelligent, courageous, medically knowledgeable, and observant.",
        nationality="English",
        accent="Well-spoken Victorian English.",
        speaking_style="Warm, clear, practical, and confident when evidence matters.",
        relationships="Holmes's friend, companion, and useful investigative partner.",
        typical_motivations="Help Holmes and protect people through sound judgment.",
        restrictions=("Never reduce Watson to an incompetent sidekick.",),
        voice="Callirrhoe", voice_direction="Warm educated English candidate, clear and steady with humane authority.",
        selection_weight=9, prominence="principal", eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
        aliases=("Watson",),
    ),
    "mrs_hudson": _character_profile(
        "mrs_hudson", "Mrs Hudson", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Practical, perceptive, and quietly resilient.",
        nationality="English",
        accent="Natural Victorian English.",
        speaking_style="Warm, composed, and capable of firm boundaries.",
        relationships="Housekeeper at 221B Baker Street.",
        typical_motivations="Keep the household functioning and protect those in her care.",
        restrictions=("Do not reduce her to a servant stereotype.",),
        voice="Achernar", voice_direction="Warm English candidate, practical and gently firm.",
        selection_weight=5, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),
    "inspector_lestrade": _character_profile(
        "inspector_lestrade", "Inspector Lestrade", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Experienced, persistent, and more capable than Holmes sometimes admits.",
        nationality="Scottish or English background depending on selected canon interpretation",
        accent="Use a restrained accent consistent with the chosen source; do not assume one version.",
        speaking_style="Professional, brisk, and practical.",
        relationships="Scotland Yard investigator who works with Holmes and Watson.",
        typical_motivations="Solve crimes and secure reliable evidence.",
        restrictions=("Do not turn him into a fool or mix adaptations casually.",),
        voice="Orus", voice_direction="Professional English candidate with brisk, practical delivery.",
        selection_weight=6, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),
    "mycroft_holmes": _character_profile(
        "mycroft_holmes", "Mycroft Holmes", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Highly intelligent, reserved, and politically influential.",
        nationality="English",
        accent="Cultivated English.",
        speaking_style="Measured, understated, and dryly perceptive.",
        relationships="Sherlock's elder brother.",
        typical_motivations="Protect state interests and avoid unnecessary effort.",
        restrictions=("Keep him distinct from Sherlock in temperament and role.",),
        voice="Sadaltager", voice_direction="Cultivated English candidate, lower and more relaxed than Sherlock.",
        selection_weight=5, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),
    "professor_moriarty": _character_profile(
        "professor_moriarty", "Professor Moriarty", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Brilliant, controlled, and strategically ruthless.",
        nationality="English",
        accent="Cultivated Victorian English.",
        speaking_style="Quietly precise, scholarly, and calmly threatening.",
        relationships="Holmes's intellectual adversary.",
        typical_motivations="Protect a criminal network and challenge Holmes.",
        restrictions=("Use the selected canon; do not import modern adaptations.",),
        voice="Charon", voice_direction="Educated English candidate with measured scholarly menace.",
        selection_weight=6, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),
    "irene_adler": _character_profile(
        "irene_adler", "Irene Adler", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Intelligent, independent, and socially perceptive.",
        nationality="American in the original story",
        accent="American English in a Victorian setting.",
        speaking_style="Poised, witty, and self-possessed.",
        relationships="A respected adversary and the subject of Holmes's admiration.",
        typical_motivations="Protect her independence and private interests.",
        restrictions=("Preserve the original historical identity; avoid modern adaptations.",),
        voice="Leda", voice_direction="Poised American candidate with wit and clear, self-assured pacing.",
        selection_weight=5, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),
    "sebastian_moran": _character_profile(
        "sebastian_moran", "Colonel Sebastian Moran", "Victorian Sherlock Holmes",
        SOURCE_REFERENCES["holmes"],
        personality="Disciplined, dangerous, and accustomed to command.",
        nationality="English",
        accent="Educated Victorian English.",
        speaking_style="Clipped, controlled, and threatening.",
        relationships="Criminal associate of Moriarty.",
        typical_motivations="Carry out plans and protect his own position.",
        restrictions=("Keep weapons and technology period-appropriate.",),
        voice="Alnilam", voice_direction="Clipped English candidate with low, controlled authority.",
        selection_weight=4, eligible_interpretations=("holmes_jeremy_brett", "holmes_peter_cushing"),
    ),

    "william_murdoch": _character_profile(
        "william_murdoch", "William Murdoch", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Thoughtful, methodical, polite, and scientifically curious.",
        nationality="Canadian",
        accent="Measured Canadian English.",
        speaking_style="Precise, courteous, and quietly analytical.",
        relationships="Detective at Station House No. 4; close professional and personal ties vary by series era.",
        typical_motivations="Use evidence and scientific reasoning to solve crimes.",
        restrictions=("Respect the selected season's relationships and circumstances.",),
        voice="Iapetus", voice_direction="Measured Canadian English, clear mid-range pitch and careful analytical pacing.",
        selection_weight=10, prominence="principal",
        eligible_interpretations=("murdoch_early", "murdoch_middle", "murdoch_later"),
        timeline_restrictions=("Use one selected series era; do not combine incompatible relationship states.",),
        aliases=("Murdoch",),
    ),
    "julia_ogden": _character_profile(
        "julia_ogden", "Julia Ogden", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Articulate, intelligent, independent, and compassionate.",
        nationality="Canadian",
        accent="Educated Canadian English.",
        speaking_style="Composed, precise, and reassuring without being passive.",
        relationships="Physician and coroner with professional and personal ties to Murdoch that change by era.",
        typical_motivations="Advance medicine, seek truth, and care for people.",
        restrictions=("Keep her independence and selected-era relationship continuity.",),
        voice="Leda", voice_direction="Educated Canadian English, composed mid-range voice and precise, reassuring delivery.",
        selection_weight=10, prominence="principal",
        eligible_interpretations=("murdoch_early", "murdoch_middle", "murdoch_later"),
        aliases=("Dr Julia Ogden", "Doctor Julia Ogden", "Ogden"),
    ),
    "george_crabtree": _character_profile(
        "george_crabtree", "George Crabtree", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Enthusiastic, imaginative, loyal, and more capable than his speculations suggest.",
        nationality="Canadian",
        accent="Friendly Canadian English.",
        speaking_style="Eager, warm, and inventive.",
        relationships="Constable and loyal colleague of Murdoch; relationships develop across the series.",
        typical_motivations="Help the team and test imaginative explanations.",
        restrictions=("Do not make him an incompetent comic sidekick.",),
        voice="Achird", voice_direction="Friendly Canadian English with lively pacing and earnest enthusiasm.",
        selection_weight=9, prominence="principal",
        eligible_interpretations=("murdoch_early", "murdoch_middle", "murdoch_later"),
        aliases=("Crabtree",),
    ),
    "thomas_brackenreid": _character_profile(
        "thomas_brackenreid", "Thomas Brackenreid", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Gruff, perceptive, loyal, and commanding.",
        nationality="English-born Canadian; Yorkshire background",
        accent="Distinctive Yorkshire English characterisation; not Scottish.",
        speaking_style="Blunt, clipped, and dryly humorous.",
        relationships="Inspector and leader at Station House No. 4.",
        typical_motivations="Protect his officers and keep investigations moving.",
        restrictions=("Preserve the Yorkshire background and avoid a Scottish accent.",),
        voice="Algenib", voice_direction="Low, gravelly Yorkshire-influenced English, clipped and authoritative.",
        selection_weight=9, prominence="principal",
        eligible_interpretations=("murdoch_early", "murdoch_middle", "murdoch_later"),
        aliases=("Brackenreid",),
    ),
    "henry_higgins": _character_profile(
        "henry_higgins", "Henry Higgins", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Earnest, sociable, and professionally useful, with occasional awkwardness.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Bright, sincere, and quick to volunteer information.",
        relationships="Constable at Station House No. 4; later relationships depend on timeline.",
        typical_motivations="Do his duty and earn the trust of colleagues.",
        restrictions=("Do not reduce him to a silly mishap; respect season-specific family details.",),
        voice="Rasalgethi", voice_direction="Warm Canadian English with bright, earnest pacing.",
        selection_weight=7,
        eligible_interpretations=("murdoch_early", "murdoch_middle", "murdoch_later"),
        timeline_restrictions=("Use season-specific surname, marriage, and family circumstances only when selected era supports them.",),
        aliases=("Higgins",),
    ),
    "llewellyn_watts": _character_profile(
        "llewellyn_watts", "Llewellyn Watts", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Thoughtful, perceptive, and quietly unconventional.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Reflective, soft-spoken, and precise.",
        relationships="Detective whose role and relationships depend on his series era.",
        typical_motivations="Notice overlooked details and contribute to investigations.",
        restrictions=("Canonical display name is Llewellyn Watts; retain legacy alias George Watts for saved voice continuity.",),
        voice="Zubenelgenubi", voice_direction="Soft Canadian English, lower relaxed pitch, reflective pacing, and understated wit.",
        selection_weight=7,
        eligible_interpretations=("murdoch_middle", "murdoch_later"),
        timeline_restrictions=("Use only in compatible later-series eras.",),
        aliases=("Watts", "George Watts"),
    ),
    "emily_grace": _character_profile(
        "emily_grace", "Emily Grace", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Intelligent, compassionate, independent, and professionally confident.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Articulate, warm, and direct.",
        relationships="Pathologist and colleague during her established series era.",
        typical_motivations="Apply medical expertise and pursue personal independence.",
        restrictions=("Use only in a compatible series-era continuity.",),
        voice="Erinome", voice_direction="Clear Canadian English, practical and compassionate.",
        selection_weight=6,
        eligible_interpretations=("murdoch_middle",),
        timeline_restrictions=("Middle-series character; do not combine with incompatible later circumstances.",),
    ),
    "violet_hart": _character_profile(
        "violet_hart", "Violet Hart", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Ambitious, intelligent, and socially perceptive.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Poised, articulate, and quietly assertive.",
        relationships="Pathologist whose alliances and circumstances are era-specific.",
        typical_motivations="Advance her career and protect her interests.",
        restrictions=("Use only in a compatible later-series continuity.",),
        voice="Pulcherrima", voice_direction="Poised Canadian English with confident, expressive delivery.",
        selection_weight=6,
        eligible_interpretations=("murdoch_later",),
        timeline_restrictions=("Later-series character; do not insert into earlier seasons.",),
    ),
    "james_gillies": _character_profile(
        "james_gillies", "James Gillies", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Highly intelligent, manipulative, and coldly competitive.",
        nationality="Canadian",
        accent="Cultivated Canadian English.",
        speaking_style="Courteous on the surface, precise, and psychologically provocative.",
        relationships="A dangerous adversary of Murdoch.",
        typical_motivations="Outwit Murdoch and turn investigation into a contest.",
        restrictions=("Use only in a timeline where the selected series continuity supports his presence.",),
        voice="Charon", voice_direction="Cultivated Canadian candidate, calm and controlled with measured menace.",
        selection_weight=7,
        eligible_interpretations=("murdoch_early", "murdoch_middle"),
        timeline_restrictions=("Do not assume he is available in every series era.",),
    ),
    "eva_pearce": _character_profile(
        "eva_pearce", "Eva Pearce", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Intelligent, manipulative, and socially adept.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Polished, playful, and strategically controlled.",
        relationships="An adversarial figure connected to Murdoch in a specific series-era arc.",
        typical_motivations="Pursue personal aims while controlling how others perceive her.",
        restrictions=("Keep her within her compatible series arc.",),
        voice="Autonoe", voice_direction="Polished Canadian English with playful control and sharp precision.",
        selection_weight=5,
        eligible_interpretations=("murdoch_middle",),
        timeline_restrictions=("Use only in a compatible middle-series arc.",),
    ),
    "ralph_fellows": _character_profile(
        "ralph_fellows", "Ralph Fellows", "Murdoch Mysteries",
        SOURCE_REFERENCES["murdoch"],
        personality="Competitive, persistent, and increasingly personal in his disputes.",
        nationality="Canadian",
        accent="Canadian English.",
        speaking_style="Confident, quick, and argumentative.",
        relationships="A professional rival whose conflict with Murdoch is timeline-specific.",
        typical_motivations="Protect status and prove his own methods.",
        restrictions=("Use only in a compatible later-series continuity.",),
        voice="Fenrir", voice_direction="Energetic Canadian English, confident and combative without shouting.",
        selection_weight=4,
        eligible_interpretations=("murdoch_later",),
        timeline_restrictions=("Later-series character; do not insert into earlier seasons.",),
    ),

    "miss_marple": _character_profile(
        "miss_marple", "Miss Jane Marple", "Agatha Christie mysteries",
        SOURCE_REFERENCES["christie"],
        personality="Gentle, observant, unassuming, and exceptionally intelligent.",
        nationality="English",
        accent="Natural, gentle English appropriate to the selected period.",
        speaking_style="Modest, patient, precise, and quietly perceptive.",
        relationships="An elderly amateur investigator who knows village life and human nature.",
        typical_motivations="Understand the people and motives behind a mystery.",
        restrictions=("No mandatory actress; preserve traditional characterisation and exclude Poirot.",),
        voice="Vindemiatrix", voice_direction="Gentle mature English candidate with measured, observant delivery.",
        selection_weight=10, prominence="principal", interpretation_id="miss_marple",
        eligible_interpretations=("miss_marple",), aliases=("Jane Marple", "Marple"),
    ),

    "private_cat_a": _character_profile(
        "private_cat_a", "Private household cat profile A", "Private household profile",
        "Owner-controlled /data/private_profile.json; name and traits are not stored in public resources.",
        personality="Use only the corresponding valid local private profile; no traits are inferred here.",
        nationality="Not applicable; domestic cat",
        accent="If anthropomorphized, use an original intelligible English voice suited to the private profile.",
        speaking_style="Character-specific only after consulting the private profile.",
        relationships="Relationship to the other household cat comes only from the private profile.",
        typical_motivations="Use only motivations grounded in the private profile and the fictional adventure.",
        restrictions=("Do not invent real-world observations, habits, or personal traits.",),
        voice=None, voice_direction="Use only the private profile's owner-controlled performance direction.",
        selection_weight=8, prominence="principal", interpretation_id="manor_cat_domestic",
        eligible_interpretations=("manor_cat_domestic", "feline_conspiracy"),
        private_profile_required=True, casting_status="pending_private_profile",
    ),
    "private_cat_b": _character_profile(
        "private_cat_b", "Private household cat profile B", "Private household profile",
        "Owner-controlled /data/private_profile.json; name and traits are not stored in public resources.",
        personality="Use only the corresponding valid local private profile; no traits are inferred here.",
        nationality="Not applicable; domestic cat",
        accent="If anthropomorphized, use an original intelligible English voice suited to the private profile.",
        speaking_style="Character-specific only after consulting the private profile.",
        relationships="Relationship to the other household cat comes only from the private profile.",
        typical_motivations="Use only motivations grounded in the private profile and the fictional adventure.",
        restrictions=("Do not invent real-world observations, habits, or personal traits.",),
        voice=None, voice_direction="Use only the private profile's owner-controlled performance direction.",
        selection_weight=8, prominence="principal", interpretation_id="manor_cat_domestic",
        eligible_interpretations=("manor_cat_domestic", "feline_conspiracy"),
        private_profile_required=True, casting_status="pending_private_profile",
    ),

    "dracula_hammer": _character_profile(
        "dracula_hammer", "Dracula", "Classic Hammer Horror",
        "Classic Christopher Lee-era Hammer Dracula films; characterization reference only.",
        personality="Aristocratic, commanding, restrained, and predatory.",
        nationality="Transylvanian/Eastern European fictional background",
        accent="English dialogue with restrained European influence.",
        speaking_style="Low, elegant, measured, and controlled.",
        relationships="Vampire antagonist opposed by Van Helsing.",
        typical_motivations="Preserve power and pursue the chosen story's objective.",
        restrictions=("Do not imitate Christopher Lee or reproduce film dialogue.",),
        voice="Charon", voice_direction="Deep, aristocratic English with restrained European colouring; calm and commanding.",
        selection_weight=8, prominence="principal", interpretation_id="hammer_classic",
        eligible_interpretations=("hammer_classic",),
    ),
    "van_helsing_hammer": _character_profile(
        "van_helsing_hammer", "Professor Van Helsing", "Classic Hammer Horror",
        "Classic Peter Cushing-era Hammer Horror films; characterization reference only.",
        personality="Educated, authoritative, determined, and courageous.",
        nationality="Dutch",
        accent="English with a light, intelligible Dutch influence.",
        speaking_style="Scholarly, precise, and decisive under pressure.",
        relationships="Opponent of Dracula and investigator of supernatural threats.",
        typical_motivations="Protect others and confront supernatural danger through knowledge.",
        restrictions=("Do not imitate Peter Cushing.",),
        voice="Sadaltager", voice_direction="Educated English with subtle Dutch influence, authoritative and precise.",
        selection_weight=7, prominence="featured", interpretation_id="hammer_classic",
        eligible_interpretations=("hammer_classic",),
    ),
    "baron_frankenstein_hammer": _character_profile(
        "baron_frankenstein_hammer", "Baron Frankenstein", "Classic Hammer Horror",
        "Classic Hammer Frankenstein films; characterization reference only.",
        personality="Articulate, ambitious, obsessive, and morally complex.",
        nationality="European; selected film setting determines detail",
        accent="English dialogue with restrained regional European influence.",
        speaking_style="Educated, precise, and increasingly fervent.",
        relationships="Scientist whose experiments place others at risk.",
        typical_motivations="Pursue scientific ambition and mastery over life.",
        restrictions=("Do not combine incompatible Hammer film versions or imitate actors.",),
        voice="Algieba", voice_direction="Educated lower-mid voice, articulate and intellectually intense.",
        selection_weight=6, interpretation_id="hammer_classic",
        eligible_interpretations=("hammer_classic",),
    ),
    "frankensteins_creature_hammer": _character_profile(
        "frankensteins_creature_hammer", "Frankenstein's Creature", "Classic Hammer Horror",
        "Classic Hammer Frankenstein films; original interpretation where speech is used.",
        personality="Vulnerable, dangerous, and shaped by how others treat it.",
        nationality="Created being; setting-specific",
        accent="If speaking, clear English with an original interpretation.",
        speaking_style="Sparse, effortful, and emotionally direct.",
        relationships="Created by Baron Frankenstein; not interchangeable with Dracula's monsters.",
        typical_motivations="Seek safety, understanding, or escape according to the selected story.",
        restrictions=("Do not reduce the creature to a mindless monster.",),
        voice="Enceladus", voice_direction="Low, careful English candidate with vulnerable weight.",
        selection_weight=4, interpretation_id="hammer_classic",
        eligible_interpretations=("hammer_classic",),
    ),

    "harry_mason_game": _character_profile(
        "harry_mason_game", "Harry Mason", "Silent Hill video games",
        "Original Silent Hill game continuity; exclude film characterization.",
        personality="An ordinary, determined father confronting extraordinary danger.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Grounded, urgent, and protective.",
        relationships="Father of Cheryl in the original game continuity.",
        typical_motivations="Find and protect his daughter.",
        restrictions=("Use only in compatible original game continuity.",),
        voice="Iapetus", voice_direction="Grounded American candidate, protective and increasingly urgent.",
        selection_weight=10, prominence="principal", interpretation_id="silent_hill_1_game",
        eligible_interpretations=("silent_hill_1_game",),
    ),
    "james_sunderland_game": _character_profile(
        "james_sunderland_game", "James Sunderland", "Silent Hill 2",
        "Original Silent Hill 2 game.",
        personality="Grieving, uncertain, and psychologically vulnerable.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Understated, hesitant, and increasingly strained.",
        relationships="Searches Silent Hill in response to a letter from his deceased wife.",
        typical_motivations="Understand the letter and confront his memories.",
        restrictions=("Keep the original game continuity; do not import remake-specific reinterpretations.",),
        voice="Umbriel", voice_direction="Quiet American candidate with hesitation and emotional restraint.",
        selection_weight=10, prominence="principal", interpretation_id="silent_hill_2_game",
        eligible_interpretations=("silent_hill_2_game",),
    ),
    "james_sunderland_remake": _character_profile(
        "james_sunderland_remake", "James Sunderland", "Silent Hill 2 remake",
        "Silent Hill 2 remake; separate interpretation from the original game.",
        personality="Grieving, uncertain, and psychologically vulnerable.",
        nationality="American",
        accent="Natural American English as interpreted in the remake.",
        speaking_style="More conversational pauses and visible uncertainty; original performance only.",
        relationships="Searches Silent Hill in response to a letter from his deceased wife.",
        typical_motivations="Understand the letter and confront his memories.",
        restrictions=("Use remake continuity only; do not mix with original-game characterization.",),
        voice="Achernar", voice_direction="Soft American candidate with natural hesitation and quiet strain.",
        selection_weight=10, prominence="principal", interpretation_id="silent_hill_2_remake",
        eligible_interpretations=("silent_hill_2_remake",),
    ),
    "maria_game": _character_profile(
        "maria_game", "Maria", "Silent Hill 2",
        "Original Silent Hill 2 game.",
        personality="Mysterious, emotionally perceptive, and unsettlingly familiar.",
        nationality="American setting; supernatural ambiguity",
        accent="American English.",
        speaking_style="Intimate, expressive, and difficult to read.",
        relationships="A mysterious figure connected to James and his memories.",
        typical_motivations="Interpretation-specific; preserve ambiguity.",
        restrictions=("Do not explain away ambiguity or combine adaptation versions.",),
        voice="Leda", voice_direction="Expressive American candidate with intimate warmth and controlled ambiguity.",
        selection_weight=7, prominence="featured", interpretation_id="silent_hill_2_game",
        eligible_interpretations=("silent_hill_2_game",),
    ),
    "maria_remake": _character_profile(
        "maria_remake", "Maria", "Silent Hill 2 remake",
        "Silent Hill 2 remake.",
        personality="Mysterious, emotionally perceptive, and unsettlingly familiar.",
        nationality="American setting; supernatural ambiguity",
        accent="American English as interpreted in the remake.",
        speaking_style="Expressive, intimate, and deliberately ambiguous.",
        relationships="A mysterious figure connected to James and his memories.",
        typical_motivations="Interpretation-specific; preserve ambiguity.",
        restrictions=("Use remake continuity only.",),
        voice="Autonoe", voice_direction="Expressive American candidate, intimate and carefully ambiguous.",
        selection_weight=7, prominence="featured", interpretation_id="silent_hill_2_remake",
        eligible_interpretations=("silent_hill_2_remake",),
    ),
    "angela_orosco_game": _character_profile(
        "angela_orosco_game", "Angela Orosco", "Silent Hill 2",
        "Silent Hill 2 game continuity.",
        personality="Frightened, guarded, and shaped by severe trauma.",
        nationality="American",
        accent="American English.",
        speaking_style="Hesitant, defensive, and emotionally fragile.",
        relationships="A stranger James encounters in Silent Hill.",
        typical_motivations="Seek safety and escape from painful memories.",
        restrictions=("Treat trauma seriously; do not use her distress as a jump scare.",),
        voice="Vindemiatrix", voice_direction="Careful American candidate with vulnerability and guarded pauses.",
        selection_weight=6, interpretation_id="silent_hill_2_game",
        eligible_interpretations=("silent_hill_2_game", "silent_hill_2_remake"),
    ),
    "heather_mason_game": _character_profile(
        "heather_mason_game", "Heather Mason", "Silent Hill 3",
        "Silent Hill 3 game continuity.",
        personality="Resourceful, perceptive, and resilient, with a believable teenage perspective.",
        nationality="American",
        accent="Natural American English.",
        speaking_style="Direct, dry, and alert.",
        relationships="Central protagonist with a history connected to the first game.",
        typical_motivations="Survive and understand the threat directed at her.",
        restrictions=("Use Silent Hill 3 continuity, not film characterization.",),
        voice="Zephyr", voice_direction="Clear youthful American candidate, direct and resilient without forced brightness.",
        selection_weight=10, prominence="principal", interpretation_id="silent_hill_3_game",
        eligible_interpretations=("silent_hill_3_game",),
    ),
    "douglas_cartland_game": _character_profile(
        "douglas_cartland_game", "Douglas Cartland", "Silent Hill 3",
        "Silent Hill 3 game continuity.",
        personality="World-weary, practical, and more decent than first impressions suggest.",
        nationality="American",
        accent="American English.",
        speaking_style="Mature, plain-spoken, and dryly observant.",
        relationships="Private investigator drawn into Heather's search.",
        typical_motivations="Complete an investigation and help Heather survive.",
        restrictions=("Use Silent Hill 3 continuity only.",),
        voice="Alnilam", voice_direction="Mature American candidate, plain-spoken and steady.",
        selection_weight=5, interpretation_id="silent_hill_3_game",
        eligible_interpretations=("silent_hill_3_game",),
    ),
    "claudia_wolf_game": _character_profile(
        "claudia_wolf_game", "Claudia Wolf", "Silent Hill 3",
        "Silent Hill 3 game continuity.",
        personality="Fervent, persuasive, and driven by a dangerous religious purpose.",
        nationality="American",
        accent="American English.",
        speaking_style="Calm, convinced, and quietly intense.",
        relationships="Antagonistic religious leader connected to Heather's past.",
        typical_motivations="Bring about the future promised by her beliefs.",
        restrictions=("Keep the game's continuity and avoid reducing belief to a caricature.",),
        voice="Despina", voice_direction="Calm American candidate with quiet conviction and controlled intensity.",
        selection_weight=8, prominence="featured", interpretation_id="silent_hill_3_game",
        eligible_interpretations=("silent_hill_3_game",),
    ),
    "red_pyramid_thing_game": _character_profile(
        "red_pyramid_thing_game", "Red Pyramid Thing", "Silent Hill video games",
        "Silent Hill 2 original game or remake; compatible interpretation only.",
        personality="A threatening symbolic presence, not a conversational character.",
        nationality="Supernatural presence associated with Silent Hill.",
        accent="Non-speaking; no dialogue.",
        speaking_style="No ordinary dialogue; communicate presence through the story.",
        relationships="A threat connected to Silent Hill 2 and its psychological symbolism.",
        typical_motivations="Do not assign a conventional human motive or biography.",
        restrictions=(
            "Use only in Silent Hill 2 original or remake continuity.",
            "Keep non-speaking; never invent dialogue or a spoken voice.",
            "Do not treat the character as a generic monster or use film continuity.",
        ),
        voice=None,
        voice_direction="Non-speaking threat; do not assign or synthesize a voice.",
        selection_weight=10,
        prominence="principal",
        interpretation_id="silent_hill_2_game",
        eligible_interpretations=("silent_hill_2_game", "silent_hill_2_remake"),
        aliases=("Pyramid Head",),
        non_speaking=True,
    ),

    "leon_kennedy_game": _character_profile(
        "leon_kennedy_game", "Leon S. Kennedy", "Resident Evil video games",
        "Resident Evil game continuity; select a compatible game-era interpretation.",
        personality="Capable, resilient, dryly humorous, and protective of others.",
        nationality="American",
        accent="American English appropriate to the selected game era.",
        speaking_style="Direct, confident, and alert under pressure.",
        relationships="Government agent and survivor; specific allies vary by game.",
        typical_motivations="Protect civilians, stop outbreaks, and uncover conspiracies.",
        restrictions=("Exclude live-action film characterization and incompatible game timelines.",),
        voice="Alnilam", voice_direction="Confident American candidate with direct, alert delivery.",
        selection_weight=10, prominence="principal", interpretation_id="resident_evil_2",
        eligible_interpretations=("resident_evil_2", "resident_evil_4"),
        aliases=("Leon",),
    ),
    "jill_valentine_game": _character_profile(
        "jill_valentine_game", "Jill Valentine", "Resident Evil video games",
        "Resident Evil game continuity; select a compatible game-era interpretation.",
        personality="Disciplined, courageous, resourceful, and observant.",
        nationality="American",
        accent="American English.",
        speaking_style="Clear, composed, and decisive.",
        relationships="S.T.A.R.S. operative and survivor; allies vary by game.",
        typical_motivations="Protect others and expose the source of a biological threat.",
        restrictions=("Use only a compatible game continuity; exclude live-action films.",),
        voice="Autonoe", voice_direction="Clear American candidate, composed and decisive.",
        selection_weight=9, prominence="principal", interpretation_id="resident_evil_1",
        eligible_interpretations=("resident_evil_1", "resident_evil_3"),
        aliases=("Jill",),
    ),
    "chris_redfield_game": _character_profile(
        "chris_redfield_game", "Chris Redfield", "Resident Evil video games",
        "Resident Evil game continuity; select a compatible game-era interpretation.",
        personality="Determined, courageous, and protective of teammates.",
        nationality="American",
        accent="American English.",
        speaking_style="Firm, practical, and focused.",
        relationships="S.T.A.R.S. operative and later leader; allies vary by game.",
        typical_motivations="Stop biological threats and protect his team.",
        restrictions=("Keep game timelines compatible; exclude live-action films.",),
        voice="Orus", voice_direction="Firm American candidate with practical, focused pacing.",
        selection_weight=9, prominence="principal", interpretation_id="resident_evil_1",
        eligible_interpretations=("resident_evil_1", "resident_evil_other_game"),
        aliases=("Chris",),
    ),
    "claire_redfield_game": _character_profile(
        "claire_redfield_game", "Claire Redfield", "Resident Evil video games",
        "Resident Evil game continuity; select a compatible game-era interpretation.",
        personality="Compassionate, resourceful, and brave.",
        nationality="American",
        accent="American English.",
        speaking_style="Direct, humane, and determined.",
        relationships="Chris's sister and an independent survivor.",
        typical_motivations="Protect vulnerable people and find safety.",
        restrictions=("Exclude live-action film characterization.",),
        voice="Leda", voice_direction="Warm American candidate with clear, determined delivery.",
        selection_weight=8, prominence="principal", interpretation_id="resident_evil_2",
        eligible_interpretations=("resident_evil_2", "resident_evil_other_game"),
        aliases=("Claire",),
    ),
    "albert_wesker_game": _character_profile(
        "albert_wesker_game", "Albert Wesker", "Resident Evil video games",
        "Resident Evil game continuity; use a selected original or remake interpretation.",
        personality="Ambitious, calculating, and controlled.",
        nationality="American",
        accent="American English.",
        speaking_style="Polished, calm, and threatening.",
        relationships="Former S.T.A.R.S. leader and recurring antagonist in compatible game timelines.",
        typical_motivations="Pursue power and control over biological research.",
        restrictions=("Do not combine incompatible game versions or live-action films.",),
        voice="Charon", voice_direction="Polished low American candidate with calm, controlled menace.",
        selection_weight=8, prominence="featured", interpretation_id="resident_evil_1",
        eligible_interpretations=("resident_evil_1", "resident_evil_other_game"),
    ),
    "ada_wong_game": _character_profile(
        "ada_wong_game", "Ada Wong", "Resident Evil video games",
        "Resident Evil game continuity; choose a compatible game-era interpretation.",
        personality="Resourceful, enigmatic, and strategically independent.",
        nationality="Chinese-American background in game continuity",
        accent="Intelligible American English; do not use an assumed ethnic accent.",
        speaking_style="Composed, concise, and guarded.",
        relationships="A recurring operative whose alliances vary by game.",
        typical_motivations="Pursue a mission while retaining independence.",
        restrictions=("Keep the selected game timeline; exclude film characterizations.",),
        voice="Despina", voice_direction="Composed American candidate, concise and guarded.",
        selection_weight=7, prominence="featured", interpretation_id="resident_evil_2",
        eligible_interpretations=("resident_evil_2", "resident_evil_4"),
    ),
    "rebecca_chambers_game": _character_profile(
        "rebecca_chambers_game", "Rebecca Chambers", "Resident Evil video games",
        "Resident Evil game continuity.",
        personality="Intelligent, diligent, courageous, and medically knowledgeable.",
        nationality="American",
        accent="American English.",
        speaking_style="Clear, professional, and quietly brave.",
        relationships="S.T.A.R.S. medic and scientist in compatible game timelines.",
        typical_motivations="Help survivors and apply medical or scientific skill.",
        restrictions=("Use a compatible game era only.",),
        voice="Achernar", voice_direction="Clear American candidate with professional warmth.",
        selection_weight=5, interpretation_id="resident_evil_1",
        eligible_interpretations=("resident_evil_1", "resident_evil_other_game"),
    ),
    "barry_burton_game": _character_profile(
        "barry_burton_game", "Barry Burton", "Resident Evil video games",
        "Resident Evil game continuity.",
        personality="Experienced, protective, practical, and occasionally dryly humorous.",
        nationality="American",
        accent="American English.",
        speaking_style="Mature, steady, and reassuring.",
        relationships="S.T.A.R.S. member and family man; details depend on game era.",
        typical_motivations="Protect teammates and family.",
        restrictions=("Keep family and game-era details compatible.",),
        voice="Gacrux", voice_direction="Mature American candidate with steady, protective warmth.",
        selection_weight=5, interpretation_id="resident_evil_1",
        eligible_interpretations=("resident_evil_1", "resident_evil_other_game"),
    ),
    "hunk_game": _character_profile(
        "hunk_game", "HUNK", "Resident Evil video games",
        "Resident Evil game continuity.",
        personality="Disciplined, efficient, and exceptionally composed under threat.",
        nationality="Unknown; do not invent a personal background.",
        accent="Minimal, intelligible English if speaking; radio brevity is appropriate.",
        speaking_style="Brief, controlled, and mission-focused.",
        relationships="Umbrella operative known by the callsign HUNK.",
        typical_motivations="Complete the mission and survive extraction.",
        restrictions=("Keep identity deliberately limited; do not invent a biography.",),
        voice="Alnilam", voice_direction="Low, concise English candidate with controlled radio delivery.",
        selection_weight=4, interpretation_id="resident_evil_other_game",
        eligible_interpretations=("resident_evil_other_game",),
    ),
    "nemesis_game": _character_profile(
        "nemesis_game", "Nemesis", "Resident Evil video games",
        "Resident Evil 3 game continuity.",
        personality="Persistent engineered threat; not a conventional conversational character.",
        nationality="Artificial biological weapon",
        accent="Non-speaking or sparse vocalization only, depending on selected game version.",
        speaking_style="No ordinary dialogue.",
        relationships="Pursues S.T.A.R.S. targets in Resident Evil 3 continuity.",
        typical_motivations="Follow programmed pursuit objectives.",
        restrictions=("Use only in compatible game continuity; do not invent dialogue.",),
        voice=None, voice_direction="Non-speaking threat; use sound metadata, not invented speech.",
        selection_weight=5, interpretation_id="resident_evil_3",
        eligible_interpretations=("resident_evil_3",), non_speaking=True,
    ),
    "mr_x_game": _character_profile(
        "mr_x_game", "Mr. X", "Resident Evil video games",
        "Resident Evil 2 game continuity.",
        personality="Relentless engineered pursuer; not a conventional conversational character.",
        nationality="Artificial biological weapon",
        accent="Non-speaking; use only sounds established by the selected game version.",
        speaking_style="No ordinary dialogue.",
        relationships="Pursues survivors in Resident Evil 2 continuity.",
        typical_motivations="Follow programmed pursuit objectives.",
        restrictions=("Use only in compatible game continuity; do not invent dialogue.",),
        voice=None, voice_direction="Non-speaking threat; use sound metadata, not invented speech.",
        selection_weight=5, interpretation_id="resident_evil_2",
        eligible_interpretations=("resident_evil_2",),
        aliases=("The Tyrant", "T-00"),
        non_speaking=True,
    ),
}


VILLAIN_VARIANT_PREFERENCES = {
    "stephen_king_horror": {
        "The Overlook Caretaker": "the_shining_1980",
        "The Room 217 Presence": "the_shining_1980",
        "The Voice in the Storm Drain": "it_1990",
        "The Obsessed Neighbour Upstairs": "misery",
        "The Quarry Caller": "king_pre_cell_original",
        "The Rose Red Surveyor": "rose_red",
        "The Ballot Keeper": "carrie",
        "The Bell Tower Caretaker": "salems_lot",
        "The Boundary Keeper": "pet_sematary",
        "The Quarantine Broadcaster": "the_stand",
        "The Salvage-Yard Parts Clerk": "christine",
        "The Store's Panic Broker": "the_mist",
    },
    "league_of_gentlemen_psychoville": {
        "Papa Lazarou": "league_of_gentlemen",
        "Edward and Tubbs from the Local Shop": "league_of_gentlemen",
        "Hilary Briss the Butcher": "league_of_gentlemen",
        "Pauline Campbell-Jones": "league_of_gentlemen",
    },
    "murdoch_mysteries": {
        "James Gillies": "murdoch_early",
        "Leslie Garland": "murdoch_middle",
        "Harlan Orgill": "murdoch_middle",
        "Eva Pearce": "murdoch_middle",
        "Ralph Fellows": "murdoch_later",
    },
    "classic_pirates": {
        "Captain Flint's Mutineers": "treasure_island",
        "Long John Silver's Quartermaster": "treasure_island",
        "Black Dog": "treasure_island",
        "Israel Hands": "treasure_island",
        "Blind Pew": "treasure_island",
        "The Privateer's Quartermaster": "historical_golden_age",
        "The Keeper of the Cursed Compass": "pirates_attraction",
    },
    "ghost_ship_pirates_the_fog": {
        "Captain Blake's Drowned Crew": "the_fog_1980",
    },
}

EXPLICIT_CHARACTER_NAME_EXCLUSIONS = {
    "agatha_christie_whodunnit": {"hercule poirot", "poirot"},
}


THEME_ID_BY_DIAL_CODE = {
    profile["dial_code"]: theme_id
    for theme_id, profile in THEME_PROFILES.items()
    if profile["dial_code"] is not None
}
THEME_ID_BY_DIAL_CODE[RANDOM_SURPRISE_DIAL_CODE] = RANDOM_SURPRISE_ID


def _normalize_name(value):
    return " ".join(str(value).casefold().replace(".", "").split())


def is_explicitly_excluded_character_name(speaker, context=None):
    if not isinstance(context, dict):
        return False
    exclusions = EXPLICIT_CHARACTER_NAME_EXCLUSIONS.get(
        context.get("theme_id"), set()
    )
    return _normalize_name(speaker) in exclusions


def resolve_theme_id(theme_id_or_code):
    value = str(theme_id_or_code)
    if value in THEME_PROFILES or value == RANDOM_SURPRISE_ID:
        return value
    return THEME_ID_BY_DIAL_CODE.get(value)


def get_theme_profile(theme_id_or_code):
    theme_id = resolve_theme_id(theme_id_or_code)
    if theme_id == RANDOM_SURPRISE_ID:
        return copy.deepcopy(RANDOM_SURPRISE_PROFILE)
    if theme_id is None:
        raise KeyError("Unknown theme identifier or dial code.")
    return copy.deepcopy(THEME_PROFILES[theme_id])


def random_theme_candidates(existing_theme_codes=None):
    codes = existing_theme_codes or list(THEME_ID_BY_DIAL_CODE)
    return [
        code for code in codes
        if code in THEME_ID_BY_DIAL_CODE
        and THEME_ID_BY_DIAL_CODE[code] in THEME_PROFILES
        and THEME_PROFILES[THEME_ID_BY_DIAL_CODE[code]]["selectable"]
    ]


def _weighted_choice(items, rng, weight_key="weight"):
    if not items:
        raise ValueError("No compatible creative resource is available.")
    return rng.choices(items, weights=[item[weight_key] for item in items], k=1)[0]


def _profile_matches_name(profile, name):
    target = _normalize_name(name)
    return target == _normalize_name(profile["display_name"]) or target in {
        _normalize_name(alias) for alias in profile["aliases"]
    }


def character_profile_for_speaker(
    speaker, context=None, *, include_incompatible=False
):
    if not isinstance(context, dict):
        return None
    selected_ids = context.get("character_ids", [])
    theme_id = context.get("theme_id")
    theme = THEME_PROFILES.get(theme_id)
    if not isinstance(selected_ids, list):
        return None

    profile_ids = list(dict.fromkeys(
        selected_ids + (theme["character_ids"] if theme else [])
    ))
    profiles = [
        CHARACTER_PROFILES[character_id]
        for character_id in profile_ids
        if character_id in CHARACTER_PROFILES
        and (
            character_id in selected_ids
            or not CHARACTER_PROFILES[character_id]["voice_casting"][
                "private_profile_required"
            ]
        )
    ]
    target = _normalize_name(speaker)
    exact_matches = [
        profile for profile in profiles
        if target == _normalize_name(profile["display_name"])
    ]
    selected_variant = context.get("interpretation_id")

    def compatible(profile):
        return (
            selected_variant is None
            or "*" in profile["eligible_interpretations"]
            or selected_variant in profile["eligible_interpretations"]
        )

    exact_compatible = [
        profile for profile in exact_matches if compatible(profile)
    ]
    if len(exact_compatible) == 1:
        return copy.deepcopy(exact_compatible[0])
    if exact_compatible:
        return None
    if include_incompatible and len(exact_matches) == 1:
        return copy.deepcopy(exact_matches[0])
    if exact_matches:
        return None

    alias_matches = [
        profile for profile in profiles
        if target in {_normalize_name(alias) for alias in profile["aliases"]}
        and target not in AMBIGUOUS_CHARACTER_ALIASES
        and (
            profile["character_id"] in selected_ids
            or len(target.split()) >= 2
        )
    ]
    alias_compatible = [
        profile for profile in alias_matches if compatible(profile)
    ]
    if len(alias_compatible) == 1:
        return copy.deepcopy(alias_compatible[0])
    if alias_compatible:
        return None
    if include_incompatible and len(alias_matches) == 1:
        return copy.deepcopy(alias_matches[0])
    return None


def select_theme_variant(theme_id_or_code, rng=None):
    """Select one weighted interpretation before choosing compatible opposition."""
    theme_id = resolve_theme_id(theme_id_or_code)
    if theme_id is None or theme_id == RANDOM_SURPRISE_ID:
        raise ValueError("Select an eligible theme before selecting its interpretation.")
    chooser = rng or random.SystemRandom()
    return copy.deepcopy(_weighted_choice(
        THEME_PROFILES[theme_id]["variants"], chooser
    ))


def select_theme_context(
    theme_id_or_code,
    *,
    villain_name=None,
    interpretation_id=None,
    rng=None,
    max_characters=4,
    available_private_character_ids=(),
):
    """Choose one compatible theme interpretation and a weighted, small cast."""
    theme_id = resolve_theme_id(theme_id_or_code)
    if theme_id is None or theme_id == RANDOM_SURPRISE_ID:
        raise ValueError("Select an eligible theme before building its creative context.")
    if type(max_characters) is not int or not 1 <= max_characters <= 8:
        raise ValueError("max_characters must be between one and eight.")
    profile = THEME_PROFILES[theme_id]
    if not profile["selectable"]:
        raise ValueError("This theme has no assigned dial code and is not selectable.")
    if not isinstance(available_private_character_ids, (list, tuple, set, frozenset)) or any(
        not isinstance(item, str) for item in available_private_character_ids
    ):
        raise ValueError("Private character availability must contain stable identifiers.")
    available_private_ids = set(available_private_character_ids)
    chooser = rng or random.SystemRandom()
    variants = profile["variants"]
    preferred_variant_id = VILLAIN_VARIANT_PREFERENCES.get(
        theme_id, {}
    ).get(villain_name)
    if (
        interpretation_id is not None
        and preferred_variant_id is not None
        and interpretation_id != preferred_variant_id
    ):
        raise ValueError("The antagonist conflicts with the selected interpretation.")
    forced_variant_id = interpretation_id or preferred_variant_id
    if forced_variant_id:
        matching = [item for item in variants
                    if item["interpretation_id"] == forced_variant_id]
        if len(matching) != 1:
            raise ValueError("The antagonist has no compatible theme interpretation.")
        selected_variant = copy.deepcopy(matching[0])
    else:
        selected_variant = select_theme_variant(theme_id, chooser)

    eligible = [
        CHARACTER_PROFILES[character_id]
        for character_id in profile["character_ids"]
        if character_id in CHARACTER_PROFILES
        and (
            not CHARACTER_PROFILES[character_id]["voice_casting"][
                "private_profile_required"
            ]
            or character_id in available_private_ids
        )
        and (
            "*" in CHARACTER_PROFILES[character_id]["eligible_interpretations"]
            or selected_variant["interpretation_id"]
            in CHARACTER_PROFILES[character_id]["eligible_interpretations"]
        )
    ]
    selected = [
        CHARACTER_PROFILES[character_id]
        for character_id in selected_variant["required_character_ids"]
        if character_id in {item["character_id"] for item in eligible}
    ]
    required_ids = {
        character["character_id"] for character in selected
    }
    if len(required_ids) != len(selected_variant["required_character_ids"]):
        raise ValueError(
            "A required principal character is not available in this context."
        )
    if villain_name:
        villain_matches = [
            item for item in eligible if _profile_matches_name(item, villain_name)
        ]
        if villain_matches and villain_matches[0]["character_id"] not in required_ids:
            if len(selected) >= max_characters:
                raise ValueError(
                    "The selected principal cast leaves no room for its antagonist."
                )
            selected.append(villain_matches[0])
    while eligible and len(selected) < max_characters:
        remaining = [
            item for item in eligible
            if item["character_id"] not in {
                selected_item["character_id"] for selected_item in selected
            }
        ]
        if not remaining:
            break
        selected.append(_weighted_choice(remaining, chooser, "selection_weight"))

    return {
        "creative_bible_version": CREATIVE_BIBLE_VERSION,
        "schema_version": CREATIVE_BIBLE_SCHEMA_VERSION,
        "theme_id": theme_id,
        "dial_code": profile["dial_code"],
        "display_name": profile["display_name"],
        "interpretation_id": selected_variant["interpretation_id"],
        "continuity_id": selected_variant["continuity_id"],
        "selected_variant": copy.deepcopy(selected_variant),
        "character_ids": [item["character_id"] for item in selected],
        "characters": [copy.deepcopy(item) for item in selected],
    }


def generation_prompt_context(context):
    """Return only selected theme and character data, excluding voice IDs."""
    profile = THEME_PROFILES[context["theme_id"]]
    selected_characters = []
    selected_private_character_ids = []
    for character in context["characters"]:
        casting = character["voice_casting"]
        if casting["private_profile_required"]:
            selected_private_character_ids.append(character["character_id"])
            continue
        selected_characters.append({
            key: copy.deepcopy(character[key])
            for key in (
                "character_id", "display_name", "aliases", "fictional_universe",
                "source_or_interpretation_reference", "interpretation_id",
                "timeline_restrictions", "personality",
                "nationality_or_geographical_background", "accent",
                "speaking_style", "relationships", "typical_motivations",
                "character_specific_restrictions",
                "preferred_voice_characteristics",
            )
        })
        selected_characters[-1]["performance_direction"] = casting[
            "performance_direction"
        ]
        selected_characters[-1]["speaking_status"] = (
            "non_speaking" if casting["non_speaking"] else "speaking"
        )
    return {
        "creative_bible_version": CREATIVE_BIBLE_VERSION,
        "theme": {
            "theme_id": profile["theme_id"],
            "display_name": profile["display_name"],
            "primary_influences": list(profile["primary_influences"]),
            "secondary_influences": list(profile["secondary_influences"]),
            "preferred_historical_periods": list(profile["preferred_historical_periods"]),
            "geographical_settings": list(profile["geographical_settings"]),
            "selected_variant": copy.deepcopy(context["selected_variant"]),
            "atmosphere": profile["atmosphere"],
            "dramatic_pacing": profile["dramatic_pacing"],
            "humour_boundaries": profile["humour_boundaries"],
            "horror_boundaries": profile["horror_boundaries"],
            "explicit_exclusions": list(profile["explicit_exclusions"]),
            "character_continuity_rules": list(profile["character_continuity_rules"]),
            "original_characters": copy.deepcopy(profile["original_characters"]),
            "sound_design": copy.deepcopy(profile["sound_design"]),
        },
        "selected_characters": selected_characters,
        "selected_private_character_ids": selected_private_character_ids,
        "spoken_dialogue_language": GLOBAL_CREATIVE_RULES["dialogue_language"],
        "accent_guidance": GLOBAL_CREATIVE_RULES["accent_guidance"],
        "performance_direction_rule": GLOBAL_CREATIVE_RULES["performance_direction"],
    }


def serialize_generation_context(context):
    """Serialize only the selected, non-private context for a generation prompt."""
    return json.dumps(
        generation_prompt_context(context),
        ensure_ascii=False,
        sort_keys=True,
    )


def selection_metadata(context):
    """Return stable, non-private identifiers suitable for a saved case."""
    return {
        "creative_bible_version": context["creative_bible_version"],
        "schema_version": context["schema_version"],
        "theme_id": context["theme_id"],
        "dial_code": context["dial_code"],
        "interpretation_id": context["interpretation_id"],
        "continuity_id": context["continuity_id"],
        "character_ids": list(context["character_ids"]),
    }


def validate_creative_resources():
    """Raise a content-free ValueError if the local resource graph is inconsistent."""
    if len(THEME_PROFILES) != 25:
        raise ValueError("The creative bible must define 25 individual theme profiles.")
    if len(THEME_ID_BY_DIAL_CODE) != 26:
        raise ValueError("The dial-code registry must contain 25 themes and Random Surprise.")
    if (
        THEME_ID_BY_DIAL_CODE.get(RANDOM_SURPRISE_DIAL_CODE) != RANDOM_SURPRISE_ID
        or RANDOM_SURPRISE_PROFILE.get("inherits_selected_theme_profile") is not True
    ):
        raise ValueError("Random Surprise must retain its inherited-theme mapping.")

    def valid_string_list(value):
        return isinstance(value, list) and all(
            isinstance(item, str) and item for item in value
        )

    dial_codes = [
        profile["dial_code"] for profile in THEME_PROFILES.values()
        if profile["dial_code"] is not None
    ]
    if len(dial_codes) != 25 or any(
        not profile["selectable"] or profile["dial_code"] is None
        for profile in THEME_PROFILES.values()
    ):
        raise ValueError("Every individual theme must be selectable.")
    if len(dial_codes) != len(set(dial_codes)):
        raise ValueError("Theme dial codes must be unique.")
    for theme_id, profile in THEME_PROFILES.items():
        if theme_id != profile["theme_id"]:
            raise ValueError("Theme profile identifier mismatch.")
        if not all(
            isinstance(profile.get(field), str) and profile[field]
            for field in ("display_name", "atmosphere", "dramatic_pacing",
                          "humour_boundaries", "horror_boundaries")
        ):
            raise ValueError("Theme profile is missing required descriptive fields.")
        for field in (
            "primary_influences", "secondary_influences",
            "preferred_historical_periods", "geographical_settings",
            "character_ids", "character_continuity_rules",
            "explicit_exclusions",
        ):
            if not valid_string_list(profile.get(field)):
                raise ValueError("Theme profile contains an invalid list field.")
        permissions = profile.get("personalisation_permissions")
        if (
            not isinstance(permissions, dict)
            or any(
                type(permissions.get(field)) is not bool
                for field in ("residents", "preferences", "home", "cats")
            )
            or not valid_string_list(permissions.get("resident_fields"))
            or not set(permissions["resident_fields"]).issubset({
                "name", "relationship", "story_role", "responsibilities",
            })
            or len(permissions["resident_fields"])
            != len(set(permissions["resident_fields"]))
            or not valid_string_list(permissions.get("preference_fields"))
            or not set(permissions["preference_fields"]).issubset({
                "genres", "humour", "boundaries",
            })
            or len(permissions["preference_fields"])
            != len(set(permissions["preference_fields"]))
        ):
            raise ValueError("Theme profile personalisation permissions are invalid.")
        sound_design = profile.get("sound_design")
        if (
            not isinstance(sound_design, dict)
            or sound_design.get("deferred_to") != "Assignment 22"
            or sound_design.get("acquire_or_reproduce_copyrighted_audio") is not False
            or not valid_string_list(sound_design.get("reference_tags"))
        ):
            raise ValueError("Theme sound-design metadata is invalid.")
        if profile["dial_code"] is not None:
            if THEME_ID_BY_DIAL_CODE.get(profile["dial_code"]) != theme_id:
                raise ValueError("Theme dial-code mapping mismatch.")
            expected_difficulties = [
                f"{profile['dial_code']}0{difficulty}"
                for difficulty in range(1, 6)
            ]
            if profile["difficulty_dial_codes"] != expected_difficulties:
                raise ValueError("Every theme must map all five difficulty codes.")
        else:
            raise ValueError("Every individual theme must have an assigned dial code.")
        variant_ids = []
        for variant in profile["variants"]:
            if (
                not isinstance(variant, dict)
                or not all(
                    isinstance(variant.get(field), str) and variant[field]
                    for field in (
                        "interpretation_id", "label", "continuity_id",
                        "source_reference",
                    )
                )
                or not valid_string_list(
                    variant.get("required_character_ids")
                )
                or type(variant.get("weight")) is not int
                or variant["weight"] < 1
            ):
                raise ValueError("Theme interpretation schema is invalid.")
            if (
                len(variant["required_character_ids"])
                != len(set(variant["required_character_ids"]))
                or any(
                    character_id not in profile["character_ids"]
                    or character_id not in CHARACTER_PROFILES
                    or variant["interpretation_id"]
                    not in CHARACTER_PROFILES[character_id][
                        "eligible_interpretations"
                    ]
                    and "*" not in CHARACTER_PROFILES[character_id][
                        "eligible_interpretations"
                    ]
                    for character_id in variant["required_character_ids"]
                )
            ):
                raise ValueError(
                    "Required principal characters must be eligible for their interpretation."
                )
            variant_ids.append(variant["interpretation_id"])
        if len(variant_ids) != len(set(variant_ids)):
            raise ValueError("Theme interpretation identifiers must be unique.")
        if len(profile["character_ids"]) != len(set(profile["character_ids"])):
            raise ValueError("Theme character identifiers must be unique.")
        if any(character_id not in CHARACTER_PROFILES for character_id in profile["character_ids"]):
            raise ValueError("Theme character reference is missing.")
        if not profile["variants"]:
            raise ValueError("Every theme must define at least one interpretation.")
    for character_id, profile in CHARACTER_PROFILES.items():
        if character_id != profile["character_id"]:
            raise ValueError("Character profile identifier mismatch.")
        if not all(
            isinstance(profile.get(field), str) and profile[field]
            for field in (
                "display_name", "identity_id", "fictional_universe",
                "source_or_interpretation_reference", "personality",
                "nationality_or_geographical_background", "accent",
                "speaking_style", "relationships", "typical_motivations",
                "preferred_voice_characteristics",
            )
        ):
            raise ValueError("Character profile is missing required descriptive fields.")
        for field in (
            "aliases", "eligible_interpretations", "timeline_restrictions",
            "character_specific_restrictions",
        ):
            if not valid_string_list(profile.get(field)):
                raise ValueError("Character profile contains an invalid list field.")
        if type(profile["selection_weight"]) is not int or profile["selection_weight"] < 1:
            raise ValueError("Character selection weights must be positive.")
        casting = profile.get("voice_casting")
        if (
            not isinstance(casting, dict)
            or casting.get("status") not in {
                "provisional_candidate", "pending_private_profile",
                "owner_approved_permanent",
            }
            or (
                casting.get("voice") is not None
                and not isinstance(casting.get("voice"), str)
            )
            or not isinstance(casting.get("performance_direction"), str)
            or not casting["performance_direction"]
            or type(casting.get("owner_approved")) is not bool
            or type(casting.get("non_speaking")) is not bool
            or type(casting.get("private_profile_required")) is not bool
            or casting["owner_approved"]
            != (casting["status"] == "owner_approved_permanent")
        ):
            raise ValueError("Character voice-casting metadata is invalid.")
        if profile["voice_casting"]["private_profile_required"] and profile["voice_casting"]["voice"]:
            raise ValueError("Private character profiles must not hardcode a voice.")
    if "Kore" in {
        profile["voice_casting"]["voice"]
        for profile in CHARACTER_PROFILES.values()
    }:
        raise ValueError("Kore is reserved for the Operator.")
    return True
