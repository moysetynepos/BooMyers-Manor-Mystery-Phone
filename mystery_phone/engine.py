#!/usr/bin/env python3
"""
BooMyers Manor Mystery Phone — Game Director Engine
Runs in the Home Assistant add-on worker (Python standard library only).
"""

import base64
import io
import json
import logging
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.request
import wave
import uuid
from datetime import datetime, timezone

# =============================================================================
# CONFIGURATION
# =============================================================================
BASE_DIR = os.environ.get("MYSTERY_BASE_DIR", "/config/mystery_phone")
STATE_FILE = os.path.join(BASE_DIR, "case_state.json")
HISTORY_FILE = os.path.join(BASE_DIR, "case_history.json")
ASTERISK_MEDIA_DIR = os.environ.get("MYSTERY_ASTERISK_MEDIA_DIR", "/media/asterisk")
MEDIA_DIR = os.path.join(ASTERISK_MEDIA_DIR, "mystery_phone")
SFX_DIR = os.path.join(ASTERISK_MEDIA_DIR, "sfx")
OUTPUT_WAV = os.path.join(MEDIA_DIR, "last_call.wav")
FALLBACK_TXT = os.path.join(MEDIA_DIR, "last_fallback.txt")
DEMO_AUDIO = os.environ.get("MYSTERY_DEMO_AUDIO", "/app/assets/demo_message.wav")
UNAVAILABLE_AUDIO = os.environ.get(
    "MYSTERY_UNAVAILABLE_AUDIO", "/app/assets/unavailable_message.wav"
)

STORY_MODEL = "gemini-3.8-flash"
TTS_PRIMARY_MODEL = "gemini-3.8-flash-tts"
TTS_FALLBACK_MODEL = "gemini-3.8-flash-lite-tts"
LOGGER = logging.getLogger(__name__)
MAX_CASE_GENERATION_ATTEMPTS = 2
MAX_HISTORY_ENTRIES = 100

STAGE_COUNT_WEIGHTS = {
    1: {5: 8, 6: 6, 7: 3, 8: 2, 9: 1, 10: 1},
    2: {5: 6, 6: 6, 7: 3, 8: 2, 9: 1, 10: 1},
    3: {5: 1, 6: 3, 7: 4, 8: 4, 9: 3, 10: 1},
    4: {5: 1, 6: 1, 7: 2, 8: 4, 9: 5, 10: 5},
    5: {5: 1, 6: 1, 7: 2, 8: 4, 9: 5, 10: 6},
}

PUZZLE_STYLES = (
    "witness_contradiction",
    "alibi_timeline",
    "telephone_message",
    "coded_telegram",
    "sound_or_earlier_detail",
    "cross_stage_deduction",
    "logical_elimination",
    "number_conversion",
    "investigative_discovery",
)

OPERATOR_VOICE = "Kore"
OPERATOR_STYLE = (
    "Crisp, warm, polite 1940s British BBC-accented female telephone switchboard "
    "operator. Clear articulation, brisk friendly pacing, slight vintage charm."
)

# =============================================================================
# THEME & VILLAIN CATALOGUE
# =============================================================================
THEMES = {
    "11": {
        "name": "Save Santa (featuring Mister Myers and Spooky Boo)",
        "voice": "Sulafat",
        "voice_style": "Warm, animated, slightly flustered festive storyteller with a cheerful British warmth and urgent holiday energy.",
        "villain_voice": "Algenib",
        "villain_style": "Gravelly, dramatic, mischievous or booming festive antagonist voice.",
        "sfx_tag": "christmas",
        "setting": (
            "A chaotic Christmas Eve emergency at the North Pole reaching Vicky and Andy at "
            "BooMyers Manor on Stonelea Court. Santa or his head elf desperately needs their help "
            "saving the sleigh run—while their two cats, Mister Myers (who loves attacking and "
            "shredding gift wrapping) and Spooky Boo (who sniffs out Christmas snacks and cat food, "
            "bites open packets, and sprints off forcing Vicky and Andy to chase her), keep causing "
            "hilarious, playful festive mischief along the way."
        ),
        "villains": [
            {
                "name": "Krampus",
                "escalation": "Rattling iron chains, stamping hooves in the snow outside Stonelea Court, and heavy breathing down the chimney getting louder with each wrong dial.",
                "bad_ending": "Krampus hijacks the telephone line with rattling chains, chuckling darkly as he confiscates the naughty list and cancels dessert at BooMyers Manor until next December."
            },
            {
                "name": "Spooky Boo and Mister Myers' Great Festive Heist",
                "escalation": "Frantic crinkling of torn Christmas food packets, ripping wrapping paper, and rapid paws skidding across the hallway getting wilder with every wrong guess.",
                "bad_ending": "The line fills with victorious purring and shredded tinsel: Spooky Boo has bolted off with Santa's emergency snack pouch and Mister Myers has chewed the final sleigh map to confetti, leaving Santa stranded on the roof."
            },
            {
                "name": "Jack Frost",
                "escalation": "Crackling ice creeping through the telephone wires, howling coastal wind, and the caller's teeth chattering harder with each missed dial.",
                "bad_ending": "Jack Frost freezes the North Pole switchboard solid in a blizzard of static, locking the sleigh runners in ice as the coastal gale howls over BooMyers Manor."
            }
        ]
    },
    "12": {
        "name": "Christmas Murder Mystery",
        "voice": "Gacrux",
        "voice_style": "Refined, theatrical 1930s British country-house host speaking in hushed, suspenseful tones.",
        "villain_voice": "Charon",
        "villain_style": "Cold, smug, aristocratic British culprit whispering down a snowbound telephone line.",
        "sfx_tag": "fireplace",
        "setting": (
            "A snowed-in 1930s Yuletide dinner party at an isolated coastal estate near BooMyers Manor, "
            "where a guest has met a sticky end between the turkey and the plum pudding."
        ),
        "villains": [
            {
                "name": "The Poisoner in the Conservatory",
                "escalation": "Soft footsteps crunching through snow outside the window and the faint clink of crystal decanters drawing closer after each wrong dial.",
                "bad_ending": "The culprit calmly takes over the handset, thanking Vicky and Andy for wasting precious minutes while they burn the incriminating will in the yule log fire and slip into the snowstorm."
            },
            {
                "name": "The Midnight Wire-Cutter",
                "escalation": "Sharp metallic snips on the extension line and flickering silence as the killer works their way toward the main switchboard.",
                "bad_ending": "With a final laugh and a crisp metallic snip, the culprit cuts BooMyers Manor off from the police and frames the butler before vanishing down the coastal road."
            }
        ]
    },
    "13": {
        "name": "A Christmas Ghost Story",
        "voice": "Enceladus",
        "voice_style": "Atmospheric, haunting Victorian British narrator with hushed winter gravitas.",
        "villain_voice": "Umbriel",
        "villain_style": "Deep, hollow, chilling Victorian apparition echoing as if from an icy vault.",
        "sfx_tag": "wind",
        "setting": (
            "A classic Dickensian winter haunting on a frost-bound coastal cliff overlooking the sea "
            "near BooMyers Manor, where a restless Victorian spirit rings on a frozen December night."
        ),
        "villains": [
            {
                "name": "The Spirit of Yuletide Unkept",
                "escalation": "Heavy dragging chains and the tolling of a distant frozen church bell growing louder with every wrong dial.",
                "bad_ending": "The spirit chimes the thirteenth stroke of midnight, sealing the forgotten Christmas ledger forever and plunging the parlour into Victorian frost."
            },
            {
                "name": "The Candle-Snuffer of 1884",
                "escalation": "An icy sigh sweeping through the earpiece and the caller's last candle sputtering lower with each mistake.",
                "bad_ending": "The final flame dies with a hiss of cold air; the ghost claims the unresolved memory and fades back into the quarry mist outside Stonelea Court."
            }
        ]
    },
    "21": {
        "name": "Classic Pirates of the Coast",
        "voice": "Algenib",
        "voice_style": "Rollicking, gravelly West Country pirate voice full of swagger, sly humour, and Treasure Island charm.",
        "villain_voice": "Fenrir",
        "villain_style": "Rowdy, menacing, cackling buccaneer captain shouting over crashing waves.",
        "sfx_tag": "waves",
        "setting": (
            "A swashbuckling coastal treasure hunt inspired by Treasure Island and classic buccaneers, "
            "with smugglers' tunnels running beneath the cliffs near BooMyers Manor and a map split into coded bearings."
        ),
        "villains": [
            {
                "name": "Captain Flint's Mutineers",
                "escalation": "Rowdy pirate sea-shanties, stomping boots, and clanking cutlasses growing noticeably louder in the background with every wrong dial.",
                "bad_ending": "The mutineers burst into the smuggler's cove singing Fifteen Men on a Dead Man's Chest, snatching the chest of pieces-of-eight and leaving Vicky and Andy marooned on the coastal rocks."
            },
            {
                "name": "Long John Silver's Quartermaster",
                "escalation": "The rhythmic thump of a wooden leg on cobblestones and a squawking parrot shrieking warnings closer and closer to the telephone.",
                "bad_ending": "The quartermaster chuckles slyly down the line, thanking Vicky and Andy for leading his crew straight to the quarry stash before weighing anchor on the midnight tide."
            }
        ]
    },
    "22": {
        "name": "Ghost Ship Pirates (The Fog)",
        "voice": "Enceladus",
        "voice_style": "Tense, hushed, eerie maritime voice sounding like a lighthouse keeper trapped in rolling sea mist.",
        "villain_voice": "Umbriel",
        "villain_style": "Waterlogged, hollow, ghostly sea-captain voice dripping with dread.",
        "sfx_tag": "foghorn",
        "setting": (
            "Atmospheric coastal horror inspired by John Carpenter's The Fog. A glowing bank of unnatural "
            "sea mist rolls up from the coast toward Stonelea Court and BooMyers Manor as a century-old "
            "shipwrecked crew calls from the harbour."
        ),
        "villains": [
            {
                "name": "Captain Blake's Drowned Crew",
                "escalation": "A deep mournful foghorn, dripping seawater, and the creak of sodden ship timbers pressing closer to the door of BooMyers Manor after each wrong number.",
                "bad_ending": "A cold brass ship's bell tolls through the static. Captain Blake whispers that the debt of a hundred years is paid in full as the glowing fog swallows Stonelea Court."
            },
            {
                "name": "The Phantom Helmsman of the Black Clipper",
                "escalation": "Rusted anchor chains dragging up the cliff path and wet knocks hammering harder on the windowpane with each failed dial.",
                "bad_ending": "The helmsman claims the final lantern on the cliff edge; the radio tower goes dead and the ghost ship sails silently into the mist with its prize."
            }
        ]
    },
    "23": {
        "name": "Stephen King Horror",
        "voice": "Enceladus",
        "voice_style": "Unnerving, intimate, creeping psychological-horror storytelling with hushed dread and sudden chills.",
        "villain_voice": "Umbriel",
        "villain_style": "Chilling, uncanny, darkly playful horror voice shifting between polite menace and cold terror.",
        "sfx_tag": "thunder",
        "setting": (
            "Creeping small-town and isolated-hotel horror inspired by Stephen King's The Shining and IT. "
            "Snowed-in corridors, flickering room numbers, uncanny voices bleeding through dead telephone wires, "
            "and something ancient stirring beneath the quarry below BooMyers Manor."
        ),
        "villains": [
            {
                "name": "The Overlook Caretaker",
                "escalation": "The frantic clack of an old typewriter, echoing footsteps down an empty ballroom corridor, and a heavy wooden door splintering louder with each wrong guess.",
                "bad_ending": "The caretaker's calm, terrifying voice takes the receiver, welcoming Vicky and Andy to the grand ballroom because they have ALWAYS been the caretakers here."
            },
            {
                "name": "The Voice in the Storm Drain",
                "escalation": "Faint circus calliope chimes, the rubbery squeak of a red balloon, and echoing laughter rising from beneath the floorboards with every missed code.",
                "bad_ending": "Giggling static floods the earpiece as the entity whispers that time is up down on Stonelea Court—and down here, everything floats."
            },
            {
                "name": "The Obsessed Neighbour Upstairs",
                "escalation": "Heavy footsteps pacing overhead, a scraping metal bolt sliding shut, and overly sweet scolding getting sharper with every mistake.",
                "bad_ending": "She tuts warmly into the handset, thanking Vicky and Andy for staying as her permanent guests until they rewrite the ending properly."
            }
        ]
    },
    "24": {
        "name": "Local People (Royston Vasey Grotesque)",
        "voice": "Fenrir",
        "voice_style": "Bizarre, darkly comic Northern British character voice—oddly polite, eccentric, twitchy, and unsettling in the style of League of Gentlemen and Inside No. 9.",
        "villain_voice": "Algenib",
        "villain_style": "Sinister, booming, theatrical, darkly hilarious British grotesque villain.",
        "sfx_tag": "static",
        "setting": (
            "A darkly funny, twisted British mystery in the spirit of The League of Gentlemen, Inside No. 9, "
            "and Psychoville. A strange local exchange connects BooMyers Manor to an unsettling little Northern "
            "town full of eccentric shopkeepers, suspicious locals, and a wicked twist."
        ),
        "villains": [
            {
                "name": "Papa Lazarou",
                "escalation": "Faint circus music, rattling pegs, and Papa Lazarou calling out 'Hello Dave? Is Vicky there?' getting closer to the front porch with every wrong dial.",
                "bad_ending": "Papa Lazarou bursts onto the line with gleeful menace, saying 'Hello Dave... ah, Vicky! Lovely ring you've got there. You're my wife now, Dave!' as the circus caravan pulls up outside BooMyers Manor."
            },
            {
                "name": "Edward and Tubbs from the Local Shop",
                "escalation": "Tubbs gasping 'Are they local?!' and Edward muttering 'We didn't burn him!' while the shop bell jangles angrily closer with every mistake.",
                "bad_ending": "Edward slams the bolt on the Local Shop door and declares Vicky and Andy are NOT local people, sealing them in the precious things cupboard with a tin of cans."
            },
            {
                "name": "Hilary Briss the Butcher",
                "escalation": "A greasy whisper on the line insisting that Vicky and Andy look pale and simply must try a little parcel of the special stuff, growing pushier with each wrong dial.",
                "bad_ending": "Hilary Briss rings the doorbell of Stonelea Court holding a brown-paper parcel of the special stuff, chuckling that once you dial the wrong number, you never leave his customer list."
            },
            {
                "name": "Pauline Campbell-Jones",
                "escalation": "Furious clicking of ballpoint pens and barked insults about Vicky and Andy being a pair of dole-scum mickey-takers echoing down the line.",
                "bad_ending": "Pauline hijacks the telephone exchange, confiscates their notepad, and sentences Vicky and Andy to an eternal Restart course with Mickey forever."
            }
        ]
    },
    "25": {
        "name": "Gothic Haunted Mansion",
        "voice": "Gacrux",
        "voice_style": "Rich, dramatic, candlelit gothic British storytelling with moody elegance.",
        "villain_voice": "Umbriel",
        "villain_style": "Imperious, ghostly Victorian phantom echoing through stone halls.",
        "sfx_tag": "thunder",
        "setting": (
            "A stormy midnight inside a grand gothic cliffside estate modeled on BooMyers Manor—secret "
            "passages behind portraits, flickering candelabras, dark purple velvet curtains, and a Victorian curse."
        ),
        "villains": [
            {
                "name": "The Black Bride of the Quarry",
                "escalation": "Rustling silk gowns on the staircase, tolling grandfather clock chimes, and cold whispers brushing past the telephone table with each wrong code.",
                "bad_ending": "The Black Bride steps from the hallway mirror and blows out the final candle, claiming BooMyers Manor's telephone line for the next hundred years."
            },
            {
                "name": "Lord Ravenscroft of the Portrait",
                "escalation": "Creaking picture frames and heavy cane taps advancing down the upstairs landing after every mistake.",
                "bad_ending": "Lord Ravenscroft laughs triumphantly from the parlour wall as the hidden vault seals shut forever, keeping his gothic fortune locked in the dark."
            }
        ]
    },
    "31": {
        "name": "Classic Victorian Sherlock Holmes",
        "voice": "Charon",
        "voice_style": "Crisp, razor-sharp, cultured 1890s Victorian English detective—analytical, polite, urgent, and strictly period-authentic.",
        "villain_voice": "Orus",
        "villain_style": "Ice-cold, scholarly, menacing Victorian mastermind speaking with silky precision.",
        "sfx_tag": "rain",
        "setting": (
            "Fog-bound 1895 gaslight London. Strictly classic Arthur Conan Doyle Sherlock Holmes and "
            "Dr. John Watson calling from 221B Baker Street via an experimental long-distance wire to enlist "
            "Vicky and Andy's sharp minds on a case of stolen state papers, ciphered telegrams, and hansom cabs."
        ),
        "villains": [
            {
                "name": "Professor James Moriarty",
                "escalation": "Holmes warning with clipped urgency that Moriarty's web is tightening across London and his agents have just been spotted watching Baker Street.",
                "bad_ending": "The crisp, icy voice of Professor Moriarty interrupts the wire, complimenting Vicky and Andy's charming little effort before noting that his mathematical victory over Holmes is now complete."
            },
            {
                "name": "Colonel Sebastian Moran",
                "escalation": "The metallic click of an air-gun across the street and Watson urgently pulling the Baker Street curtains tighter with every wrong guess.",
                "bad_ending": "A muffled crack echoes down the line as Moran escapes into the London pea-souper with the stolen cipher, leaving Holmes muttering grimly that the game was lost on a technicality."
            },
            {
                "name": "Charles Augustus Milverton",
                "escalation": "The smug rustle of blackmail letters and the crackle of a fireplace as Milverton threatens to burn the crucial clue.",
                "bad_ending": "Milverton chuckles oilily down the wire as the priceless Victorian ledger turns to ash, bidding Vicky and Andy a most profitable evening."
            }
        ]
    },
    "32": {
        "name": "Murdoch Mysteries (Station House No. 4)",
        "voice": "Rasalgethi",
        "voice_style": "Gentle, thoughtful, warm-hearted 1890s Canadian detective cadence with genuine Victorian politeness and curiosity.",
        "villain_voice": "Charon",
        "villain_style": "Smug, theatrical, chilling Victorian schemer mocking Station House No. 4.",
        "sfx_tag": "telegraph",
        "setting": (
            "Heartwarming 1890s Toronto at Station House No. 4, strictly capturing the affectionate spirit "
            "of Murdoch Mysteries. Detective William Murdoch politely asks Vicky and Andy for forensic help, "
            "Constable George Crabtree pitches an enthusiastically wild sci-fi theory, Inspector Thomas Brackenreid "
            "barks gruff Yorkshire encouragement ('Bloody hell, Murdoch!'), and Constable Henry Higgins accidentally "
            "causes a lovable silly mishap in the background—even with a murder afoot, they are warm, kind people."
        ),
        "villains": [
            {
                "name": "James Gillies",
                "escalation": "A rhythmic pocket-watch ticking louder on the line as Gillies leaves taunting mathematical riddles mocking Murdoch and Crabtree.",
                "bad_ending": "James Gillies softly hijacks the Toronto wire, applauding Vicky and Andy's valiant attempt as his clockwork trap snaps shut and he slips past Brackenreid's constables once more."
            },
            {
                "name": "Ralph Fellows",
                "escalation": "Constable Higgins reporting in a panic that another false trail has just lured half the constabulary to the wrong end of Toronto.",
                "bad_ending": "Ralph Fellows laughs smugly from a departing steam train, thanking Vicky and Andy for keeping Detective Murdoch busy while he vanishes across the border."
            },
            {
                "name": "Eva Pearce",
                "escalation": "Brackenreid barking in frustration as Eva leaves a mocking perfumed note right on Murdoch's desk after each wrong dial.",
                "bad_ending": "Eva Pearce purrs triumphantly down the telephone, blowing a kiss to Detective Murdoch and Vicky and Andy before disappearing into the Toronto night."
            }
        ]
    },
    "33": {
        "name": "Agatha Christie Whodunnit",
        "voice": "Gacrux",
        "voice_style": "Cultured, witty, observant Golden Age British detective with crisp parlour poise.",
        "villain_voice": "Orus",
        "villain_style": "Composed, sharp-tongued 1930s society murderer revealing their cold scheme.",
        "sfx_tag": "clock",
        "setting": (
            "A classic Golden Age 1930s whodunnit with train timetables, alibis, poisoned sherry, "
            "and sharp drawing-room deduction at a coastal manor house."
        ),
        "villains": [
            {
                "name": "The Heiress on the Midnight Boat Train",
                "escalation": "A distant steam-train whistle blowing closer to departure as the killer's alibi hardens with every wrong guess.",
                "bad_ending": "The midnight boat train pulls out of the station; the murderer raises a glass of champagne down the wire, leaving Scotland Yard empty-handed."
            },
            {
                "name": "The Forger in the Library",
                "escalation": "The ticking grandfather clock striking closer to the hour while vital pages of the estate ledger disappear.",
                "bad_ending": "The culprit calmly replaces the forged signature on the lawyer's desk and hangs up, walking away with the entire coastal fortune."
            }
        ]
    },
    "34": {
        "name": "BooMyers Manor Cat Caper",
        "voice": "Laomedeia",
        "voice_style": "Bright, playful, cheeky, daft British comedy narrator who sounds thoroughly amused by feline chaos.",
        "villain_voice": "Puck",
        "villain_style": "Cheeky, dramatic, mock-villainous announcer narrating a triumphant feline coup.",
        "sfx_tag": "cat",
        "setting": (
            "A lighthearted, year-round daft comedy set right inside BooMyers Manor on Stonelea Court! "
            "Mister Myers (destroyer of boxes, paper, and careful arrangements) and Spooky Boo (notorious "
            "raider of human snacks and cat-food pouches who bites packets open and legs it down the hallway) "
            "are either playful undercover sidekicks or cheeky furry masterminds in a ridiculous domestic caper."
        ),
        "villains": [
            {
                "name": "Spooky Boo's Great Pantry Raid",
                "escalation": "Suspicious crunching of ripped food packets, tiny scampering paws down the stairs, and triumphant muffled meows getting louder with every wrong number.",
                "bad_ending": "Mission failed! Spooky Boo has successfully chewed into the forbidden treat cupboard and bolted under the bed with the entire stash while Mister Myers stands guard, leaving Vicky and Andy officially outsmarted by two long-haired cats."
            },
            {
                "name": "Lord Mister Myers' Takeover of Stonelea Court",
                "escalation": "Knocked-over coasters, shredded delivery envelopes, and imperious staring intensifying with every missed dial.",
                "bad_ending": "Mister Myers calmly bats the final clue under the sofa and sits squarely on the router, declaring himself Supreme Landlord of BooMyers Manor until double dinners are served."
            }
        ]
    },
    "41": {
        "name": "1940s Wartime Coastal Wireless",
        "voice": "Orus",
        "voice_style": "Authentic 1940s British wartime radio broadcaster—steady, urgent, clipped RP diction with stoic warmth.",
        "villain_voice": "Algenib",
        "villain_style": "Crackling, ominous shortwave spy-station voice cutting through wartime static.",
        "sfx_tag": "radio",
        "setting": (
            "A tense 1943 evening on the North East coast. A big-band wireless broadcast is interrupted by "
            "a mysterious coded numbers station, and coastal intelligence reaches Vicky and Andy at "
            "BooMyers Manor to crack the transmission before midnight."
        ),
        "villains": [
            {
                "name": "The Phantom Numbers Station",
                "escalation": "Rising Morse-code interference and rhythmic shortwave static drowning out the dance band with every wrong code.",
                "bad_ending": "The hostile transmitter completes its broadcast in a burst of static, tipping off the enemy trawler off the Seaham coast before the coastal patrol can intercept."
            },
            {
                "name": "The Fifth Columnist Broadcaster",
                "escalation": "A sly voice cutting across the BBC frequency, taunting Vicky and Andy that their coastal signal is being traced.",
                "bad_ending": "The spy signs off with a mocking big-band chord and vanishes into the blackout, leaving the coastal listening post empty-handed."
            }
        ]
    },
    "42": {
        "name": "1930s Haunted Hotel (Tower of Terror)",
        "voice": "Gacrux",
        "voice_style": "Smooth, eerie 1939 Art Deco hotel bellhop and Twilight Zone-style narrator—polite, uncanny, and theatrical.",
        "villain_voice": "Umbriel",
        "villain_style": "Echoing, hollow 1939 phantom concierge speaking through crackling thunder.",
        "sfx_tag": "thunder",
        "setting": (
            "A stormy Halloween-meets-1939 night inside a faded Hollywood Art Deco hotel where a "
            "lightning-struck service elevator connects directly to the telephone at BooMyers Manor, "
            "faint 1930s ballroom jazz echoing down empty corridors."
        ),
        "villains": [
            {
                "name": "The Phantom Bellhop of Floor 13",
                "escalation": "Groaning elevator cables, flickering thunderclaps, and brass floor bells dinging closer to the thirteenth floor with each wrong guess.",
                "bad_ending": "The brass elevator doors slide shut with a thunderclap; the Phantom Bellhop politely informs Vicky and Andy that their permanent reservation in 1939 has been confirmed."
            },
            {
                "name": "The Midnight Ballroom Bandleader",
                "escalation": "Warped, slowing 1930s swing notes drifting down the handset louder after each mistake.",
                "bad_ending": "The band strikes up a final ghostly encore as the lobby clocks stop at 8:05 forever, trapping the line inside the fifth dimension."
            }
        ]
    },
    "43": {
        "name": "Hammer Horror Classic Monsters",
        "voice": "Orus",
        "voice_style": "Rich, theatrical, delightfully gothic 1960s Hammer Horror British actor—velvet drama and grand suspense.",
        "villain_voice": "Umbriel",
        "villain_style": "Grand, booming, fang-baring gothic vampire lord or mad aristocrat.",
        "sfx_tag": "wolf",
        "setting": (
            "Gloriously atmospheric, slightly camp gothic cinema—misty moors, candlelit crypts, silver "
            "bullets, and an urgent plea to Vicky and Andy at BooMyers Manor before the full moon peaks."
        ),
        "villains": [
            {
                "name": "Count Karnstein of the Cliffside Crypt",
                "escalation": "Howling wolves on the moors, fluttering bat wings, and velvet footsteps climbing the stone steps with every wrong dial.",
                "bad_ending": "Count Karnstein sweeps onto the wire with a theatrical laugh, inviting Vicky and Andy to dine at the castle at midnight—as the main course."
            },
            {
                "name": "Baron Frankenstein's Unstable Creation",
                "escalation": "Crackling Tesla coils, rattling laboratory chains, and heavy footsteps shaking the stone floor louder after each mistake.",
                "bad_ending": "A blinding surge of lightning blows the laboratory fuses; the Baron cries that his experiment has broken loose into the coastal village."
            }
        ]
    },
    "44": {
        "name": "Daft British Village Caper",
        "voice": "Achird",
        "voice_style": "Warm, gossip-loving, delightfully absurd British village-fete organizer in high comic panic.",
        "villain_voice": "Laomedeia",
        "villain_style": "Haughty, theatrical, wildly competitive British village rival gloating over floral victory.",
        "sfx_tag": "bell",
        "setting": (
            "Cozy, ridiculous British village comedy near Easington and the coast—a sabotaged annual "
            "flower-arranging competition, a missing prize-winning marrow, furious parish gossip, and "
            "eccentric neighbours calling Vicky and Andy at BooMyers Manor for emergency sleuthing."
        ),
        "villains": [
            {
                "name": "Mrs. Pendlebury of the Flower Committee",
                "escalation": "Aggressive snipping of secateurs and scandalous whispers spreading across the village marquee with every wrong guess.",
                "bad_ending": "Mrs. Pendlebury snatches the Best Floral Arrangement Cup with a smug cackle and bans dark gothic tulips from the village show until 2030."
            },
            {
                "name": "The Parish Council Chairman",
                "escalation": "Furious gavel-banging and bylaws being read aloud faster and louder after every missed code.",
                "bad_ending": "The Chairman bangs his gavel, declares the fete ruined, and sentences Stonelea Court to an entire year of lukewarm tea and soggy scones."
            }
        ]
    }
}

# Additional antagonists retain theme-specific motivations, escalation and
# consequences; established characters are constrained to their source roles.
ADDITIONAL_VILLAINS = {
    "11": [
        {
            "name": "The Mislabelled Parcel Inspector",
            "motivation": "A meticulous depot inspector diverts the final sleigh parcels to conceal a dishonest shipment count.",
            "escalation": "A stamp thumps against the line, followed by rustling manifests and the inspector's clipped demand to identify the parcel bearing a deliberately swapped label.",
            "bad_ending": "The inspector seals the corrected manifest inside the wrong dispatch sack. The sleigh takes the decoy route, leaving the genuine presents stranded at the North Pole depot and Santa to explain an empty Christmas morning.",
        },
        {
            "name": "The North Pole Timekeeper",
            "motivation": "A disgruntled clockmaker wants to stop the sleigh run until Santa publicly credits the workshop that repaired the master clock.",
            "escalation": "A regulator clock ticks faster in the receiver while the timekeeper announces that another minute has been stolen from the sleigh schedule.",
            "bad_ending": "The timekeeper advances the master clock to dawn and locks the sleigh launch until next year. The reindeer stamp impatiently in the snow while the presents remain neatly wrapped and entirely undelivered.",
        },
    ],
    "12": [
        {
            "name": "The Snowbound Magistrate",
            "motivation": "A compromised magistrate wants the snowbound guests to accept a forged succession order before the real papers reach the coast.",
            "escalation": "A court seal presses into wax, then the magistrate reads a hurried order aloud and insists that the storm has made verification impossible.",
            "bad_ending": "The magistrate stamps the forged succession order and has the estate witnesses sent away before dawn. The true heir loses the house, and the dead guest's final evidence disappears into the magistrate's locked case.",
        },
        {
            "name": "The Midnight Porter",
            "motivation": "The porter has hidden a passenger's warning telegram to protect a friend who stole the victim's identity.",
            "escalation": "A luggage trolley rattles closer as the porter whispers platform numbers and claims the missing telegram was never delivered.",
            "bad_ending": "The porter puts the false name on the last train's passenger list and feeds the warning telegram to the station stove. The impersonator slips away in the snow while the household is left with a murder and no witness.",
        },
        {
            "name": "The Missing Heir's Solicitor",
            "motivation": "The solicitor fabricated the heir's disappearance to take control of a disputed coastal estate.",
            "escalation": "A fountain pen scratches over a will as the solicitor quietly corrects each witness's account to match the forged signature.",
            "bad_ending": "The solicitor burns the authentic codicil in the dining-room grate and files the forged will at first light. The estate passes into the wrong hands, and the family never learns that its missing heir was alive.",
        },
    ],
    "13": [
        {
            "name": "The Quarry Caretaker's Ghost",
            "motivation": "The apparition repeats a warning about an unsafe sealed passage, hoping the living will recover the name erased from the quarry memorial.",
            "escalation": "A caretaker's keys scrape stone and a distant warning bell rings nearer whenever the callers mistake a remembered date.",
            "bad_ending": "The last warning is drowned beneath the quarry bell. The sealed passage gives way in the winter rain, burying the memorial and the caretaker's name for another generation.",
        },
        {
            "name": "The Bell-Ringer's Widow",
            "motivation": "She has altered the church peal to expose the person who covered up her husband's fatal accident.",
            "escalation": "A rope creaks above the line and a measured peal sounds one note short as the widow challenges each witness's account of that night.",
            "bad_ending": "The widow rings the false alarm that sends the village searching the wrong cliff path. The evidence is washed from the true site, and her husband's death remains officially an accident.",
        },
        {
            "name": "The Unnamed Passenger",
            "motivation": "A ghostly passenger is trying to recover the name and destination omitted from a long-lost Christmas rail ledger.",
            "escalation": "A train whistle echoes through the static while the passenger recites an incomplete ticket and asks who was left behind.",
            "bad_ending": "The midnight train takes the passenger's empty seat once more. The final page of the railway ledger blows over the cliff, leaving the forgotten traveller without a name or a homecoming.",
        },
    ],
    "21": [
        {
            "name": "Black Dog",
            "motivation": "The evasive pirate seeks the map fragment he once carried for Flint and will betray any crew to get it back.",
            "escalation": "A cutlass scrapes against the receiver as Black Dog leaves hurried clues about the missing map and threatens to vanish before the tide turns.",
            "bad_ending": "Black Dog snatches the map fragment and disappears through the smugglers' passage before the tide exposes the entrance. The treasure remains hidden, and the rival crews begin searching the coast for Vicky and Andy's notes.",
        },
        {
            "name": "Israel Hands",
            "motivation": "Flint's former gunner wants to seize the ship and its buried silver, using the crew's quarrel to stage a mutiny.",
            "escalation": "A pistol cocks beneath the creak of the rigging while Hands barks contradictory orders from the quarterdeck.",
            "bad_ending": "Hands turns the helm toward the reef and takes the chart below while the mutineers fight over the deck. The vessel founders before the cove can be reached, scattering the treasure map across the waves.",
        },
        {
            "name": "Blind Pew",
            "motivation": "The blind pirate is delivering Flint's black spot to force the map-holder to surrender the chart before the crew closes in.",
            "escalation": "Pew's staff taps along the stones, punctuated by the rasp of paper as he announces that the black spot has been issued.",
            "bad_ending": "Pew delivers the black spot to the wrong cabin and the crew descends on the innocent map-holder. The real conspirator escapes with the chart while the pirates tear the cove apart.",
        },
    ],
    "22": [
        {
            "name": "The Lighthouse Warden",
            "motivation": "The warden extinguished the beacon to hide an illegal salvage landing and now wants the witnesses blamed for the wreck.",
            "escalation": "The lamp mechanism grinds between gusts as the warden reports each missed signal and the foghorn answers from closer offshore.",
            "bad_ending": "The warden leaves the lens dark for one more tide. The salvage boat strikes the reef, the stolen cargo vanishes beneath the fog, and the harbour records blame the missing beacon on the rescuers.",
        },
        {
            "name": "The Salvage Captain",
            "motivation": "A ruthless captain is searching for a lost cargo manifest that proves the shipwreck was deliberately caused.",
            "escalation": "Wet boots cross the deck and a winch chain tightens as the captain demands the callers identify which wreck locker holds the manifest.",
            "bad_ending": "The captain cuts the buoy line and dives for the wreck alone. By morning the tide has dragged the manifest into the deep channel, and the captain sails away with the only surviving witness aboard.",
        },
        {
            "name": "The Fog-Signal Keeper",
            "motivation": "The keeper has been sending false bell patterns to guide a smuggling boat through the fog without alerting the coastguard.",
            "escalation": "A hand bell tolls in a deliberate pattern over the telephone, then the keeper changes it whenever the callers repeat the wrong sequence.",
            "bad_ending": "The false signal guides the smuggling boat safely into the hidden inlet and sends the coastguard toward the open sea. The cargo disappears into the fog before anyone can prove the keeper altered the warning.",
        },
    ],
    "23": [
        {
            "name": "The Room 217 Presence",
            "motivation": "A supernatural presence uses the hotel's room number and a guest's buried guilt to lure the night clerk away from the locked wing.",
            "escalation": "A bathroom tap runs behind the line and a wet footprint is heard crossing the corridor after each wrong answer.",
            "bad_ending": "The hotel doors lock on the wrong room. The presence draws the caretaker into the flooded bathroom, and the guests wake to find the corridor empty and the room key hanging from the telephone.",
        },
        {
            "name": "The Quarry Caller",
            "motivation": "A voice from the sealed quarry imitates missing townspeople to persuade rescuers to open a dangerous shaft.",
            "escalation": "A familiar voice calls from beneath the floorboards, repeating private details before the quarry chain begins to clink.",
            "bad_ending": "The imitation leads the search party to the unstable shaft. The warning bell gives way to a collapse, sealing the caller below and leaving the genuine missing person undiscovered.",
        },
    ],
    "24": [
        {
            "name": "The Local Registrar",
            "motivation": "A petty official has rewritten the town's records to erase a family and claim its shop, and wants the callers entered as residents in their place.",
            "escalation": "A stamp hammers the desk while the registrar reads increasingly absurd amendments to the birth and shop registers.",
            "bad_ending": "The registrar files the forged entries before the visiting inspector arrives. The family disappears from the town's official history, and Vicky and Andy receive matching forms ordering them to report as new locals.",
        },
    ],
    "25": [
        {
            "name": "The Portrait Restorer",
            "motivation": "The restorer has concealed a deed behind a portrait and is altering the painting to make the rightful owner appear to be a thief.",
            "escalation": "A palette knife scrapes at canvas as the restorer describes a new face appearing in the portrait whenever the callers get closer to the hidden deed.",
            "bad_ending": "The restorer paints over the last identifying mark and seals the deed inside the frame. The manor's rightful heir is accused of theft, while the false portrait watches from the staircase.",
        },
        {
            "name": "The Chapel Caretaker",
            "motivation": "The caretaker has hidden the chapel key to prevent the family from opening a tomb containing proof of an old betrayal.",
            "escalation": "A ring of keys jingles in the crypt and the caretaker counts the chapel bells down toward the locked door.",
            "bad_ending": "The caretaker bars the chapel before the final bell and returns the key to the sealed crypt. The evidence stays entombed, and the family curse is allowed to pass to another generation.",
        },
        {
            "name": "The Crypt Physician",
            "motivation": "A physician falsified a death certificate to hide that a patient was buried alive and is now searching for the original treatment ledger.",
            "escalation": "A medical case clicks open as the physician recites incompatible times of death and asks which witness signed the certificate.",
            "bad_ending": "The physician destroys the original ledger and certifies the final witness dead as well. The patient remains sealed in the family crypt, while the false certificate becomes the manor's official record.",
        },
    ],
    "31": [
        {
            "name": "John Clay",
            "motivation": "The polished criminal mastermind is using the respectable Red-Headed League scheme's kind of deception to occupy a building while accomplices reach its strongroom.",
            "escalation": "A courteous voice reports the strongroom clock and the faint scrape of a tunnel beneath the floor, treating the investigation as a contest of wits.",
            "bad_ending": "Clay's accomplices finish the tunnel while the false league keeps the street distracted. He leaves by carriage with the stolen papers, offering Holmes a polite note that the game was admirably played.",
        },
        {
            "name": "Baron Gruner",
            "motivation": "The dangerous aristocrat is concealing a record of his past crimes and manipulating a vulnerable witness to keep it buried.",
            "escalation": "A gloved hand turns the pages of a private diary as Gruner calmly reminds the witness that no one will believe a scandalous account.",
            "bad_ending": "Gruner retrieves the diary and leaves the witness discredited before Holmes can intervene. His influence closes the inquiry, and the evidence of his crimes is locked away behind another respectable drawing-room door.",
        },
    ],
    "32": [
        {
            "name": "Leslie Garland",
            "motivation": "Garland seeks revenge against Julia and William Murdoch and uses a false trail to make the station doubt its own investigators.",
            "escalation": "A taunting message arrives in Gillies's name, followed by Garland's own calm voice correcting Murdoch's chronology.",
            "bad_ending": "Garland's forged threats are accepted as genuine evidence, and suspicion turns toward Murdoch and Julia. Garland slips away while Station House No. 4 is ordered to suspend its investigation.",
        },
        {
            "name": "Harlan Orgill",
            "motivation": "The brutal serial killer, travelling under the identity of Scotland Yard Inspector Edward Scanlon, is trying to divert Murdoch from his trail.",
            "escalation": "A formal Scotland Yard report is read over the line, but small forensic details contradict the supposed inspector's account as he grows more urgent.",
            "bad_ending": "Orgill's false identity survives the final check and he leaves Toronto before Murdoch can expose him. Another woman is placed in danger, and the station is left with a forged report instead of a suspect.",
        },
    ],
    "33": [
        {
            "name": "The Poisoned Violinist",
            "motivation": "A celebrated performer poisoned a rival to keep a stolen composition and the concert's prize commission.",
            "escalation": "A violin string snaps between rehearsal notes as the performer insists that the final movement was never played.",
            "bad_ending": "The violinist performs the stolen finale at the midnight concert and burns the original score backstage. The rival's death is ruled an accident, and the audience applauds a lie.",
        },
        {
            "name": "The Snowbound Chauffeur",
            "motivation": "The chauffeur changed the estate car's route and timetable to create a false alibi for the passenger who paid him.",
            "escalation": "An engine idles outside the telephone room while the chauffeur recounts a journey whose mileage and clock times cannot agree.",
            "bad_ending": "The chauffeur drives the suspect across the frozen bridge before the household can compare the logbook. The tracks vanish beneath fresh snow, leaving the false alibi as the only surviving account.",
        },
        {
            "name": "The Family Solicitor",
            "motivation": "The solicitor altered the inheritance papers and arranged the death to keep the fraud from being discovered at the reading of the will.",
            "escalation": "A document case snaps shut after each question, and the solicitor carefully distinguishes the ink on the forged signature from the original.",
            "bad_ending": "The solicitor substitutes the forged will during the confusion and takes the genuine codicil away in a locked case. The wrong heir inherits, and the family learns the truth too late.",
        },
    ],
    "34": [
        {
            "name": "The Parcel-Obsessed Neighbour",
            "motivation": "A neighbour keeps intercepting the Manor's deliveries to build a secret tower of boxes and hide the one parcel containing the missing clue.",
            "escalation": "Cardboard scrapes across the porch and parcel labels are read aloud in the wrong order as another box thumps onto the stack.",
            "bad_ending": "The neighbour seals the clue inside the bottom parcel and posts the entire tower to an unknown address. Mister Myers supervises the packing, while Spooky Boo makes off with the delivery receipt.",
        },
        {
            "name": "The Pantry Phantom",
            "motivation": "A household prankster is using the pantry's hidden hatch to steal treats and frame Spooky Boo for every raid.",
            "escalation": "A cupboard door creaks, a pouch crinkles, and the phantom's footsteps cross the kitchen whenever the cats are heard elsewhere.",
            "bad_ending": "The phantom empties the pantry through the hidden hatch and leaves a trail of torn packets leading to Spooky Boo's bed. The cats are wrongly blamed, and the real snack thief escapes under the floor.",
        },
        {
            "name": "The Mysterious Treat Collector",
            "motivation": "A well-meaning but overzealous collector is secretly gathering every cat treat in the village for a surprise animal-shelter donation.",
            "escalation": "A tin rattles with each call as the collector cheerfully reports another cupboard emptied before anyone can explain the plan.",
            "bad_ending": "The collector sends the whole village's treat supply to the wrong shelter by parcel post. Spooky Boo follows the delivery van, Mister Myers shreds the address labels, and the cats' charitable surprise is lost at the sorting depot.",
        },
    ],
    "41": [
        {
            "name": "The Harbour Spy",
            "motivation": "The spy is transmitting a false convoy position to a waiting enemy vessel before the coastal patrol changes watch.",
            "escalation": "A Morse key taps through the static as the spy announces that the patrol has just altered course.",
            "bad_ending": "The false convoy signal reaches the enemy trawler first. It slips through the darkened harbour while the coastal patrol guards an empty stretch of water and the spy abandons the transmitter.",
        },
        {
            "name": "The Blackout Saboteur",
            "motivation": "The saboteur cuts power to the listening post to conceal a stolen transmitter component and create a wartime panic.",
            "escalation": "A fuse snaps and the wireless fades in and out as the saboteur reports each light going dark along the coast.",
            "bad_ending": "The listening post loses power at the critical warning, and the patrol cannot relay the sighting before the vessel passes. The saboteur disappears into the blackout with the component and the only intact logbook.",
        },
        {
            "name": "The False-Signal Officer",
            "motivation": "A compromised signals officer is issuing contradictory orders to send the rescue launch away from the actual wreck.",
            "escalation": "Two versions of the same official order arrive over the wireless, each signed with a different watch time.",
            "bad_ending": "The launch obeys the false order and reaches the wrong cove after the survivors' flare has burned out. The officer destroys the duplicate log and leaves the coastguard searching an empty sea.",
        },
    ],
    "42": [
        {
            "name": "The Lift Engineer",
            "motivation": "The engineer has trapped a guest between floors to hide that the hotel's celebrated thirteenth floor was removed from the official plans.",
            "escalation": "A lift cable groans and the engineer calls out floor numbers that do not match the indicator's brass bell.",
            "bad_ending": "The engineer cuts the lift's emergency telephone and leaves the car suspended between floors. The hidden landing is sealed again, and the guest's account is dismissed as a storm-induced hallucination.",
        },
        {
            "name": "The Locked-Room Guest",
            "motivation": "A guest staged a locked-room disappearance to steal a rival's room key and access the hotel ledger.",
            "escalation": "A bolt slides from inside a supposedly empty room while the guest's footsteps are heard on the opposite end of the corridor.",
            "bad_ending": "The guest escapes through the service passage with the ledger and leaves the room bolted from within. The hotel blames the storm, and the missing guest's name is removed from the register.",
        },
        {
            "name": "The Last Guest",
            "motivation": "A stranded former guest is trying to keep the hotel open long enough to uncover the name of the person who vanished there in 1939.",
            "escalation": "A room bell rings from an unlisted floor while the guest reads a register entry that disappears whenever the lights flicker.",
            "bad_ending": "The hotel closes its doors before the vanished guest's name is read aloud. The last guest checks out alone, and the ballroom clock stops at the same minute for another year.",
        },
    ],
    "43": [
        {
            "name": "The Moonlit Baroness",
            "motivation": "A vampire aristocrat seeks to reclaim an ancestral portrait that reveals the location of her sealed crypt.",
            "escalation": "A velvet curtain stirs and a carriage clock ticks toward moonrise as the baroness asks which portrait bears the family crest.",
            "bad_ending": "The baroness takes the portrait before the moon reaches its height and returns to the crypt with its secret. The villagers wake to find the chapel empty and the first cellar door standing open.",
        },
        {
            "name": "The Graveyard Physician",
            "motivation": "A physician has been stealing bodies for unlawful experiments and falsifying the burial register to hide the missing graves.",
            "escalation": "A metal instrument tray rattles beside the line as the physician calmly corrects the dates in the sexton's register.",
            "bad_ending": "The physician removes the final marked grave from the register and escapes with the evidence in a black medical case. The villagers keep visiting empty plots, unaware the bodies were taken below the laboratory.",
        },
        {
            "name": "The Black Chapel Abbot",
            "motivation": "The abbot guards a forbidden ritual that would awaken the creature buried beneath the chapel before the full moon.",
            "escalation": "A chain drags across the chapel stones while the abbot chants one verse closer to completing the ritual after each wrong dial.",
            "bad_ending": "The final verse is spoken as the moon clears the tower. The chapel doors open from within, and the villagers hear the creature's first howl crossing the moor.",
        },
    ],
    "44": [
        {
            "name": "The Marrow Thief",
            "motivation": "A rival grower has swapped the prize marrow to stop the chairwoman exposing years of rigged village-fete judging.",
            "escalation": "A wheelbarrow squeaks past the marquee as the thief insists the giant marrow has always belonged to his allotment.",
            "bad_ending": "The swapped marrow wins the cup and the original is dumped in the compost heap. The judging ledger is soaked in tea before the committee can prove the show was fixed.",
        },
        {
            "name": "The Scone-Swapper",
            "motivation": "A baker has switched the fete's recipe cards to embarrass a competitor and claim the village baking prize.",
            "escalation": "A tray clangs in the kitchen and the baker lists ingredients that do not match the handwritten recipe.",
            "bad_ending": "The wrong recipe is read at the final judging and the competitor is disqualified for an inedible batch. The swapper takes the silver spoon while the real recipe burns in the marquee stove.",
        },
        {
            "name": "The Fete Groundskeeper",
            "motivation": "The groundskeeper has hidden the fete's prize ledger to force the committee to restore the old village green as a public space.",
            "escalation": "A spade taps against the ground beneath the phone line as the groundskeeper gives misleading directions to the missing ledger.",
            "bad_ending": "The committee cancels the fete when the ledger cannot be found, and the developer fences off the green before the protest can begin. The groundskeeper's evidence remains buried beneath the new car park.",
        },
    ],
}

for _theme_code, _villains in ADDITIONAL_VILLAINS.items():
    _theme = THEMES[_theme_code]
    _theme["villains"].extend(_villains)


# =============================================================================
# SECRET EASTER EGG NOVELTY NUMBERS (Always 1-call, never spoil active game!)
# =============================================================================
EASTER_EGGS = {
    "1940": {
        "voice": "Orus",
        "style": "Warm, authentic 1940s BBC wireless shipping-forecast announcer with soothing British cadence.",
        "prompt": (
            "Deliver a charming, witty 55-word 1940s British wireless shipping forecast and coastal "
            "bulletin dedicated to Vicky and Andy at BooMyers Manor on Stonelea Court. Mention coastal "
            "breezes off the North Sea, big band dance music tuning in, and advise keeping the kettle warm "
            "and the cats indoors. Plain spoken text only, no markdown."
        )
    },
    "6369": {
        "voice": "Laomedeia",
        "style": "Breathless, hilarious British emergency news bulletin announcer reporting feline chaos.",
        "prompt": (
            "Deliver a hilarious 55-word emergency kitchen alert to Vicky and Andy at BooMyers Manor: "
            "Code MEOW! Spooky Boo has been spotted biting straight through a packet of snacks and "
            "sprinting down the hallway while Mister Myers acts as innocent lookout by the cupboard. "
            "Advise immediate treat-cupboard lockdown. Plain spoken text only, no markdown."
        )
    },
    "0666": {
        "voice": "Enceladus",
        "style": "Eerie, theatrical, playfully spooky haunted-mansion ghost whispering over a crackling line.",
        "prompt": (
            "Deliver a spooky yet fun 50-word gothic haunted-manor transmission from the old quarry "
            "beneath BooMyers Manor to Vicky and Andy. Mention dark purple twilight, creaking floorboards, "
            "and compliment their excellent gothic taste before vanishing into the static. Plain spoken text only."
        )
    },
    "1999": {
        "voice": "Fenrir",
        "style": "Eccentric, twitchy, darkly funny Northern British shopkeeper from a bizarre local town.",
        "prompt": (
            "Deliver a hilarious 55-word wrong-number greeting to Vicky and Andy from a bizarre 'Local Shop' "
            "telephone exchange in the style of The League of Gentlemen. Suspiciously ask if they are local "
            "people, insist you didn't burn him, and warn them not to touch the precious things before "
            "hanging up indignantly. Plain spoken text only."
        )
    },
    "1939": {
        "voice": "Gacrux",
        "style": "Smooth, uncanny 1939 Art Deco hotel concierge speaking through distant storm static.",
        "prompt": (
            "Deliver an atmospheric 55-word greeting to Vicky and Andy from the ghostly 1939 front desk "
            "of the Hollywood Tower Hotel. Mention distant big-band ballroom music, lightning flickering "
            "in the service elevator, and politely invite them to step aboard whenever they next fancy "
            "a stay in the fifth dimension. Plain spoken text only."
        )
    },
    "1895": {
        "voice": "Rasalgethi",
        "style": "Warm, flustered, lovable 1890s Toronto police constable speaking enthusiastically down a new-fangled telephone.",
        "prompt": (
            "Deliver a warm, funny 55-word accidental test call from Constable Henry Higgins at Toronto's "
            "Station House No. 4 (Murdoch Mysteries) to Vicky and Andy. Mention he was trying to test "
            "Detective Murdoch's latest telephone invention, accidentally tangled the wires, and Inspector "
            "Brackenreid is shouting 'Bloody hell, Higgins!' in the background. Plain spoken text only."
        )
    }
}

DIFFICULTY_PROFILES = {
    1: {
        "name": "Level 1 — Warm-Up (Very Easy)",
        "lives": 5,
        "rules": (
            "VERY EASY warm-up puzzles to get Vicky and Andy into the swing of things. "
            "Use clear, unmistakable clues: e.g., a 4-digit year or 24-hour time explicitly tied to the "
            "right suspect, simple addition/subtraction of two stated numbers, or spelling a super-obvious "
            "4-letter keyword using standard phone dial letters (2=ABC, 3=DEF, 4=GHI, 5=JKL, 6=MNO, 7=PQRS, 8=TUV, 9=WXYZ)."
        )
    },
    2: {
        "name": "Level 2 — Cozy Sleuth (Easy)",
        "lives": 5,
        "rules": (
            "EASY cozy puzzles. Use light two-step deduction: e.g., combining two separate clues spoken "
            "in the scene into 4 digits, eliminating one obvious false alibi time, or solving a classic "
            "riddle whose 4-letter answer spells the phone number on the dial."
        )
    },
    3: {
        "name": "Level 3 — Detective (Standard)",
        "lives": 3,
        "rules": (
            "STANDARD detective deduction. Require note-taking: spotting a contradiction in two short "
            "statements to find the true room/time/year, extracting 4 ordered digits from a narrative clue, "
            "or a crisp word-to-dial riddle."
        )
    },
    4: {
        "name": "Level 4 — Inspector (Hard)",
        "lives": 3,
        "rules": (
            "HARD investigative puzzles. Use clever ciphers or layered logic—such as a +1/-1 digit shift "
            "explicitly hinted in the story, reversed 4-digit code words, timetable elimination, or "
            "combining a dial-letter pair with a deduced 2-digit number. Still 100% fair and solvable from notes."
        )
    },
    5: {
        "name": "Level 5 — Mastermind",
        "lives": 3,
        "rules": (
            "MASTERMIND armchair-detective puzzles. Tight logical elimination, acrostic clues hidden in "
            "emphasized spoken phrases, multi-step arithmetic/cipher combinations, or referencing an "
            "earlier clue detail. Challenging and clever, yet 100% strictly solvable from the spoken text alone."
        )
    }
}

RESERVED_CODES = set(
    ["0000", "0101", "0202", "0303", "9999"]
    + ["0001", "0404", "0505"]
    + list(EASTER_EGGS.keys())
    + [f"{t}0{d}" for t in list(THEMES.keys()) + ["50"] for d in range(1, 6)]
)


# =============================================================================
# GEMINI REST HELPERS (Standard Library Only — No pip installs required)
# =============================================================================
def get_api_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    secrets_path = "/config/secrets.yaml"
    if os.path.exists(secrets_path):
        with open(secrets_path, "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^\s*gemini_mystery_api_key\s*:\s*['\"]?([^'\"#\n]+)['\"]?", line)
                if m:
                    return m.group(1).strip()
    raise RuntimeError("Missing gemini_mystery_api_key in /config/secrets.yaml")


def api_post(model, payload, api_key, timeout=55):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def gemini_text_json(prompt, api_key):
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"}
    }
    resp = api_post(STORY_MODEL, payload, api_key, timeout=55)
    raw = resp["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S)
    return json.loads(raw)


def gemini_text_plain(prompt, api_key):
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    resp = api_post(STORY_MODEL, payload, api_key, timeout=30)
    return clean_spoken(resp["candidates"][0]["content"]["parts"][0]["text"])


def gemini_tts_pcm24k(text, voice_name, style_prompt, api_key):
    """Synthesizes speech via Gemini 3.8 Flash TTS, returning raw 24kHz 16-bit mono PCM bytes."""
    text = clean_spoken(text)
    if not text:
        return b""

    def call_tts(model, use_metadata):
        part = {"text": text}
        if use_metadata and style_prompt:
            part["speechMetadata"] = {"style": style_prompt}
        payload = {
            "contents": [{"role": "user", "parts": [part]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name}
                    }
                }
            }
        }
        return api_post(model, payload, api_key, timeout=45)

    resp = None
    attempts = [
        (TTS_PRIMARY_MODEL, True),
        (TTS_PRIMARY_MODEL, False),
        (TTS_FALLBACK_MODEL, True),
        (TTS_FALLBACK_MODEL, False),
    ]
    last_err = None
    for model, use_meta in attempts:
        try:
            resp = call_tts(model, use_meta)
            break
        except Exception as e:
            last_err = e
            continue

    if not resp:
        raise RuntimeError(f"All Gemini TTS attempts failed: {last_err}")

    parts = resp["candidates"][0]["content"]["parts"]
    for p in parts:
        inline = p.get("inlineData") or p.get("inline_data")
        if inline and inline.get("data"):
            audio_bytes = base64.b64decode(inline["data"])
            if audio_bytes[:4] == b"RIFF":
                with wave.open(io.BytesIO(audio_bytes), "rb") as audio_file:
                    if (
                        audio_file.getnchannels() != 1
                        or audio_file.getsampwidth() != 2
                        or audio_file.getframerate() != 24000
                    ):
                        raise RuntimeError("Gemini TTS returned an unsupported WAV format")
                    return audio_file.readframes(audio_file.getnframes())
            return audio_bytes
    raise RuntimeError("No audio data returned by Gemini TTS")


# =============================================================================
# AUDIO ASSEMBLY & VINTAGE TELEPHONE FILTER
# =============================================================================
def clean_spoken(text):
    text = re.sub(r"[*_`#~\[\]]", "", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text


def synth_tone_pcm24k(freq, duration_sec, amp=0.18, rate=24000):
    n = int(rate * duration_sec)
    samples = []
    for i in range(n):
        env = 1.0
        if i < 200:
            env = i / 200.0
        elif i > n - 200:
            env = (n - i) / 200.0
        val = int(32767 * amp * env * math.sin(2 * math.pi * freq * i / rate))
        samples.append(val)
    return struct.pack(f"<{n}h", *samples)


def synth_silence_pcm24k(duration_sec, rate=24000):
    return b"\x00\x00" * int(rate * duration_sec)


def synth_switchboard_patch_pcm24k():
    """Creates an authentic GPO switchboard relay click + dual-tone patch sound."""
    click = struct.pack("<240h", *[random.randint(-3500, 3500) for _ in range(240)])
    tone1 = synth_tone_pcm24k(400, 0.14, 0.14)
    tone2 = synth_tone_pcm24k(450, 0.18, 0.14)
    return synth_silence_pcm24k(0.18) + click + synth_silence_pcm24k(0.12) + tone1 + synth_silence_pcm24k(0.06) + tone2 + synth_silence_pcm24k(0.35)


def write_wav_24k(path, pcm_bytes):
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm_bytes)


def build_final_call_wav(segments, sfx_tag=None, output_wav=OUTPUT_WAV):
    """
    segments: list of (pcm_24k_bytes, is_patch_before_bool)
    Produces 8000 Hz, 16-bit mono PCM WAV at OUTPUT_WAV with vintage phone EQ.
    """
    os.makedirs(os.path.dirname(output_wav), exist_ok=True)
    combined = synth_silence_pcm24k(0.45)

    for idx, (pcm, add_patch) in enumerate(segments):
        if not pcm:
            continue
        if add_patch and idx > 0:
            combined += synth_switchboard_patch_pcm24k()
        elif idx > 0:
            combined += synth_silence_pcm24k(0.35)
        combined += pcm

    combined += synth_silence_pcm24k(0.55)

    tmp_in = os.path.join(MEDIA_DIR, "_tmp_in_24k.wav")
    tmp_out = os.path.join(MEDIA_DIR, "_tmp_out_8k.wav")
    write_wav_24k(tmp_in, combined)

    ffmpeg_bin = shutil.which("ffmpeg")
    custom_sfx = os.path.join(SFX_DIR, f"{sfx_tag}.wav") if sfx_tag else ""

    if ffmpeg_bin:
        try:
            # Vintage rotary earpiece EQ + subtle gentle compression + 8kHz telephony WAV
            vf = (
                "highpass=f=280,lowpass=f=3350,"
                "acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120,"
                "volume=1.15"
            )
            if custom_sfx and os.path.exists(custom_sfx):
                # Mix optional user-provided 3-second ambience clip softly at the opening
                cmd = [
                    ffmpeg_bin, "-y",
                    "-i", tmp_in,
                    "-i", custom_sfx,
                    "-filter_complex",
                    f"[0:a]{vf}[v];[1:a]highpass=f=300,lowpass=f=3200,volume=0.22[s];"
                    f"[v][s]amix=inputs=2:duration=first:dropout_transition=2[out]",
                    "-map", "[out]", "-ar", "8000", "-ac", "1", "-c:a", "pcm_s16le", tmp_out
                ]
            else:
                cmd = [
                    ffmpeg_bin, "-y", "-i", tmp_in,
                    "-af", vf, "-ar", "8000", "-ac", "1", "-c:a", "pcm_s16le", tmp_out
                ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.replace(tmp_out, output_wav)
            os.remove(tmp_in)
            return
        except Exception:
            pass

    # Pure-Python 24kHz -> 8kHz (3:1 average downsample) fallback if ffmpeg is unavailable
    n_samples = len(combined) // 2
    samples = struct.unpack(f"<{n_samples}h", combined)
    down = []
    for i in range(0, n_samples - 2, 3):
        avg = (samples[i] + samples[i + 1] + samples[i + 2]) // 3
        down.append(max(-32768, min(32767, avg)))
    with wave.open(tmp_out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(struct.pack(f"<{len(down)}h", *down))
    os.replace(tmp_out, output_wav)
    if os.path.exists(tmp_in):
        os.remove(tmp_in)


def copy_audio(source, destination):
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    temporary_path = f"{destination}.tmp"
    shutil.copyfile(source, temporary_path)
    os.replace(temporary_path, destination)


def render_call(api_key, op_text=None, caller_text=None, caller_voice="Gacrux",
                caller_style="", sfx_tag=None, output_wav=OUTPUT_WAV):
    """Synthesizes Operator and/or Caller speech and writes an Asterisk WAV file."""
    # Save plain text backup just in case
    fallback_lines = [t for t in [op_text, caller_text] if t]
    os.makedirs(MEDIA_DIR, exist_ok=True)
    with open(FALLBACK_TXT, "w", encoding="utf-8") as f:
        f.write(" ".join(clean_spoken(x) for x in fallback_lines))

    segments = []
    if op_text:
        op_pcm = gemini_tts_pcm24k(op_text, OPERATOR_VOICE, OPERATOR_STYLE, api_key)
        segments.append((op_pcm, False))
    if caller_text:
        c_pcm = gemini_tts_pcm24k(caller_text, caller_voice, caller_style, api_key)
        segments.append((c_pcm, bool(op_text)))

    build_final_call_wav(segments, sfx_tag=sfx_tag, output_wav=output_wav)
    if output_wav != OUTPUT_WAV:
        copy_audio(output_wav, OUTPUT_WAV)


# =============================================================================
# CASE GENERATION & GAME STATE MANAGEMENT
# =============================================================================
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError as err:
                raise RuntimeError(f"Saved mystery case is not valid JSON: {err}") from err
    return None


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_case_history():
    if not os.path.exists(HISTORY_FILE):
        return []
    with open(HISTORY_FILE, "r", encoding="utf-8") as f:
        try:
            history = json.load(f)
        except json.JSONDecodeError as err:
            raise RuntimeError(f"Investigation history is not valid JSON: {err}") from err
    if not isinstance(history, list):
        raise RuntimeError("Investigation history must be a JSON list")
    if not all(
        isinstance(entry, dict) and isinstance(entry.get("case_id"), str)
        for entry in history
    ):
        raise RuntimeError("Investigation history contains an invalid case entry")
    return history


def _atomic_write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary_path = f"{path}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary_path, path)


def _ensure_case_metadata(state):
    case = state.get("case")
    if not isinstance(case, dict) or not isinstance(case.get("stages"), list):
        return False
    state.setdefault("case_id", uuid.uuid4().hex)
    state.setdefault("started_at", _utc_now())
    state["stage_count"] = state.get("stage_count") or len(case["stages"])
    return True


def record_case_history(state, status, completed_at=None):
    if not _ensure_case_metadata(state):
        return
    case = state["case"]
    stage_count = state["stage_count"]

    answers = [s.get("answer") for s in case["stages"] if isinstance(s, dict)]

    antagonist = state.get("villain_name") or ""
    terminal = status in ("success", "failure")

    def redact_archive_text(value):
        for answer in answers:
            if isinstance(answer, str) and answer:
                value = value.replace(answer, "[redacted]")
        if antagonist and not terminal:
            value = re.sub(re.escape(antagonist), "[redacted]", value, flags=re.IGNORECASE)
        return value

    case_title = redact_archive_text(
        case.get("case_title") or state.get("theme_name", "Mystery case")
    )
    summary = case.get("case_summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = f"A {state.get('theme_name', 'mystery')} investigation: {case_title}."
    summary = redact_archive_text(summary)

    supporting_characters = case.get("supporting_characters", [])
    if not isinstance(supporting_characters, list):
        supporting_characters = []
    entry = {
        "case_id": state["case_id"],
        "title": case_title,
        "theme_code": state.get("theme_code"),
        "theme_name": state.get("theme_name"),
        "difficulty": state.get("difficulty"),
        "difficulty_name": state.get("difficulty_name"),
        "stage_count": stage_count,
        "principal_antagonist": antagonist if terminal else None,
        "supporting_characters": [
            redact_archive_text(item.strip()) for item in supporting_characters
            if isinstance(item, str) and item.strip()
        ][:8],
        "started_at": state["started_at"],
        "completed_at": completed_at,
        "outcome": status,
        "summary": summary.strip(),
    }

    history = load_case_history()
    history = [item for item in history if item.get("case_id") != state["case_id"]]
    history.append(entry)
    _atomic_write_json(HISTORY_FILE, history[-MAX_HISTORY_ENTRIES:])


def _record_case_history_best_effort(state, status, completed_at=None):
    try:
        record_case_history(state, status, completed_at)
    except (OSError, RuntimeError, TypeError, ValueError) as err:
        LOGGER.warning(
            "Could not update investigation history; preserving game progress: %s",
            err,
        )


def save_state(state):
    _ensure_case_metadata(state)
    _atomic_write_json(STATE_FILE, state)
    _record_case_history_best_effort(
        state,
        "in_progress" if state.get("active") else "paused",
    )


def clear_state():
    if os.path.exists(STATE_FILE):
        os.remove(STATE_FILE)


def choose_stage_count(difficulty):
    if difficulty not in STAGE_COUNT_WEIGHTS:
        raise ValueError("difficulty must be between 1 and 5")
    counts = tuple(STAGE_COUNT_WEIGHTS[difficulty])
    weights = tuple(STAGE_COUNT_WEIGHTS[difficulty][count] for count in counts)
    return random.choices(counts, weights=weights, k=1)[0]


def _recent_case_history(limit=8):
    try:
        return load_case_history()[-limit:]
    except (OSError, RuntimeError) as err:
        LOGGER.warning(
            "Could not read investigation history; continuing without replay context: %s",
            err,
        )
        return []


def choose_villain(theme, theme_code, recent_history=None):
    recent_history = recent_history if recent_history is not None else _recent_case_history()
    recent_names = [
        item.get("principal_antagonist")
        for item in recent_history
        if item.get("theme_code") == theme_code
    ]
    villains = theme["villains"]
    weights = [
        1 / (1 + recent_names.count(villain["name"]) * 3)
        for villain in villains
    ]
    return random.choices(villains, weights=weights, k=1)[0]


def validate_case_data(case_data, max_lives, expected_stage_count=None):
    if not isinstance(case_data, dict):
        raise ValueError("the response must be a JSON object")
    stages = case_data.get("stages")
    if not isinstance(stages, list) or not 5 <= len(stages) <= 10:
        raise ValueError("the case must contain between five and ten stages")
    if expected_stage_count is not None and len(stages) != expected_stage_count:
        raise ValueError(f"the case must contain exactly {expected_stage_count} stages")

    answers = set()
    reserved_suffixes = ("01", "02", "03", "04", "05")
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict) or stage.get("stage") != index:
            raise ValueError(f"stage {index} is missing or out of order")
        answer = stage.get("answer")
        if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
            raise ValueError(f"stage {index} answer must be a four-digit string")
        if answer in RESERVED_CODES or answer.endswith(reserved_suffixes):
            raise ValueError(f"stage {index} answer uses a reserved telephone code")
        if answer in answers:
            raise ValueError(f"stage {index} repeats an earlier answer")
        answers.add(answer)

        speech = stage.get("caller_speech")
        if not isinstance(speech, str) or not 75 <= len(speech.split()) <= 115:
            raise ValueError(f"stage {index} dialogue must contain 75 to 115 words")
        proof = stage.get("solvability_proof")
        if not isinstance(proof, str) or answer not in proof:
            raise ValueError(f"stage {index} proof must show the exact derived answer")
        puzzle_style = stage.get("puzzle_style")
        if puzzle_style not in PUZZLE_STYLES:
            raise ValueError(f"stage {index} has an unsupported puzzle style")
        hints = stage.get("hints")
        if not isinstance(hints, list) or len(hints) != 3 or not all(
            isinstance(hint, str) and hint.strip() for hint in hints
        ):
            raise ValueError(f"stage {index} must have three non-empty hints")
        reactions = stage.get("wrong_reactions")
        if not isinstance(reactions, list) or len(reactions) < max_lives - 1 or not all(
            isinstance(reaction, str) and reaction.strip() for reaction in reactions
        ):
            raise ValueError(f"stage {index} is missing wrong-guess reactions")
    for field in ("case_title", "operator_intro", "victory_operator", "victory_caller", "bad_ending_villain"):
        if not isinstance(case_data.get(field), str) or not case_data[field].strip():
            raise ValueError(f"the case is missing {field}")
    failure_endings = case_data.get("failure_endings")
    if not isinstance(failure_endings, list) or len(failure_endings) < 3 or not all(
        isinstance(ending, str) and ending.strip() for ending in failure_endings
    ):
        raise ValueError("the case must provide at least three failure endings")
    if len(set(failure_endings)) < 3:
        raise ValueError("the case must provide three distinct failure endings")
    summary = case_data.get("case_summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("the case is missing its non-spoiler summary")
    characters = case_data.get("supporting_characters")
    if not isinstance(characters, list) or not 1 <= len(characters) <= 6 or not all(
        isinstance(character, str) and character.strip() for character in characters
    ):
        raise ValueError("the case must list one to six supporting characters")
    return case_data


def validate_puzzle_review(review, case_data):
    if not isinstance(review, dict) or not isinstance(review.get("stages"), list):
        raise ValueError("the independent puzzle review must return a stages list")
    assessments = review["stages"]
    if len(assessments) != len(case_data["stages"]):
        raise ValueError("the independent puzzle review must assess every stage")

    required_checks = (
        "answer_follows",
        "sufficient_information",
        "unique_solution",
        "explanation_matches",
        "internally_consistent",
        "spoken_only",
        "difficulty_appropriate",
    )
    for index, (assessment, stage) in enumerate(
        zip(assessments, case_data["stages"]), start=1
    ):
        if not isinstance(assessment, dict) or assessment.get("stage") != index:
            raise ValueError(f"the independent puzzle review is missing stage {index}")
        if assessment.get("answer") != stage["answer"]:
            raise ValueError(f"the independent puzzle review disagrees on stage {index}'s answer")
        failed = [check for check in required_checks if assessment.get(check) is not True]
        if failed:
            issues = assessment.get("issues", [])
            if not isinstance(issues, list):
                raise ValueError(
                    f"the independent puzzle review returned invalid issues for stage {index}"
                )
            issue_text = "; ".join(str(issue) for issue in issues if issue)
            detail = f": {issue_text}" if issue_text else ""
            raise ValueError(
                f"the independent puzzle review rejected stage {index} "
                f"({', '.join(failed)}){detail}"
            )


def _case_review_prompt(case_data, difficulty_name):
    puzzle_payload = [
        {
            "stage": stage["stage"],
            "answer": stage["answer"],
            "proof": stage["solvability_proof"],
            "spoken_clues": stage["caller_speech"],
            "puzzle_style": stage["puzzle_style"],
        }
        for stage in case_data["stages"]
    ]
    return f"""
Act as an independent puzzle editor. Check each puzzle using only the spoken_clues and
ordinary knowledge explicitly stated there. Do not trust the supplied answer or proof:
re-solve it, test plausible alternatives, check clue consistency, and verify that the
explanation derives exactly the same four digits. Reject outside trivia and anything
requiring a screen, image, map, or other visual access. Judge difficulty for {difficulty_name}.
This review is a fallible editorial check, not a mathematical proof.

Return ONLY JSON in this shape, with one assessment for every stage:
{{"stages":[{{"stage":1,"answer":"1234","answer_follows":true,
"sufficient_information":true,"unique_solution":true,"explanation_matches":true,
"internally_consistent":true,"spoken_only":true,"difficulty_appropriate":true,
"issues":[]}}]}}

Puzzles:
{json.dumps(puzzle_payload, ensure_ascii=False)}
"""


def _history_context(history=None):
    rows = []
    cases = history if history is not None else _recent_case_history()
    for entry in cases:
        rows.append(
            "- "
            + json.dumps(
                {
                    "theme": entry.get("theme_name"),
                    "title": entry.get("title"),
                    "antagonist": entry.get("principal_antagonist"),
                    "supporting_characters": entry.get("supporting_characters", []),
                    "summary": entry.get("summary"),
                },
                ensure_ascii=False,
            )
        )
    return "\n".join(rows) if rows else "No previous cases are recorded."


def generate_full_case(theme_code, difficulty, api_key, stage_count=None):
    if theme_code == "50":
        theme_code = random.choice(list(THEMES.keys()))
    theme = THEMES[theme_code]
    diff = DIFFICULTY_PROFILES[difficulty]
    if stage_count is None:
        stage_count = choose_stage_count(difficulty)
    if not isinstance(stage_count, int) or not 5 <= stage_count <= 10:
        raise ValueError("stage_count must be between five and ten")

    previous_state = load_state()
    recent_history = _recent_case_history()
    if previous_state and previous_state.get("villain_name"):
        recent_history.append(
            {
                "theme_code": previous_state.get("theme_code"),
                "principal_antagonist": previous_state["villain_name"],
                "theme_name": previous_state.get("theme_name"),
                "title": previous_state.get("case", {}).get("case_title"),
                "supporting_characters": previous_state.get("case", {}).get(
                    "supporting_characters", []
                ),
                "summary": previous_state.get("case", {}).get("case_summary"),
            }
        )
        recent_history = recent_history[-8:]
    villain = choose_villain(theme, theme_code, recent_history)
    max_lives = diff["lives"]
    style_inspiration = ", ".join(random.sample(PUZZLE_STYLES, k=6))

    prompt = f"""
You are designing a complete, atmospheric, {stage_count}-stage interactive audio mystery played over a vintage
rotary telephone by Vicky and Andy (ALWAYS address them as "Vicky and Andy", with Vicky first).

THEME: {theme['name']}
SETTING & CHARACTERS: {theme['setting']}
ACTIVE ANTAGONIST FOR THIS ENTIRE STORY (stay strictly faithful to this villain—never mix in villains from other themes):
- Villain: {villain['name']}
- Motivation and source-character direction: {villain.get('motivation', 'Keep the antagonist consistent with the named theme and the supplied escalation and ending.')}
- Wrong-guess escalation feel: {villain['escalation']}
- Bad-ending direction: {villain['bad_ending']}

DIFFICULTY: {diff['name']}
PUZZLE DESIGN RULES: {diff['rules']}
LIVES PER CLUE: {max_lives}

PERSONAL EASTER EGGS:
Naturally weave in playful touches of Vicky and Andy, BooMyers Manor, Stonelea Court, their coastal
cliffside location, and (where natural to the theme) their cats Mister Myers and Spooky Boo.
Use canon characters and relationships accurately when known; otherwise use original supporting
characters rather than inventing false canon. Give this case a fresh setting, motive, supporting cast,
clue structure, story progression, and dramatic consequences. Earlier discoveries must influence later
events, and the final discovery must resolve the central mystery. Avoid repeating these recent non-spoiler
case configurations where possible; previously used themes and characters are still allowed:
{_history_context(recent_history)}

STRICT SOLVABILITY & ANSWER RULES (CRITICAL):
1. Every stage MUST have a 4-digit numeric string answer ("0000" to "9999").
2. NEVER use any of these reserved codes as an answer: {sorted(RESERVED_CODES)} or any code ending in 01, 02, 03, 04, or 05.
3. Every answer MUST be uniquely deducible from information Vicky and Andy hear. Players must not need
outside trivia, a screen, image, or an unspoken convention other than standard telephone dial letters.
4. Keep every spoken line natural for audio (NO markdown, NO asterisks, NO brackets, NO emojis).
5. Stage dialogue must be vivid, immersive, and 75 to 115 words, with all necessary clues spoken aloud.
6. Provide at least {max_lives - 1} distinct escalating wrong-guess reactions per stage.
7. Provide 3 escalating hints per stage: a gentle nudge, the method, then near-solution guidance.
8. Vary puzzle approaches naturally where it strengthens the story. Styles may include witness
contradictions, alibis and timelines, telephone messages, coded telegrams, sounds or earlier details,
cross-stage clues, logical deductions, number conversions, and investigative discoveries. Do not assign
required types to stages, impose a distribution, or follow a fixed sequence. Coherent cases may revisit
a style. Optional style inspirations for this case: {style_inspiration}.
9. Each solvability_proof must show the exact four-digit result and the derivation. Spoken clues must
support that derivation and rule out reasonable alternatives.

Return ONLY valid JSON matching this schema:
{{
  "case_title": "Short evocative, non-spoiler title; do not identify the antagonist or solution",
  "case_summary": "One or two non-spoiler sentences describing the setting and threat; no answers, culprit identity, or solutions",
  "supporting_characters": ["One to six named witnesses, suspects, or allies"],
  "operator_intro": "Warm greeting for Vicky and Andy, under 45 words",
  "stages": [
    {{
      "stage": 1,
      "puzzle_style": "one value from: {', '.join(PUZZLE_STYLES)}",
      "answer": "4-digit string",
      "solvability_proof": "Internal derivation with exact answer digits and why clues uniquely support them",
      "caller_speech": "In-character spoken story and clue",
      "recap": "Short operator summary of this stage and its clue",
      "hints": ["Hint 1", "Hint 2", "Hint 3"],
      "wrong_reactions": ["Distinct escalating in-character reactions"]
    }}
  ],
  "victory_operator": "Brief warm congratulation",
  "victory_caller": "Story-specific triumphant finale resolving the central mystery",
  "bad_ending_villain": "A story-specific failure finale for {villain['name']}",
  "failure_endings": ["At least three distinct theme- and plot-appropriate failure finales"]
}}
Return exactly {stage_count} stages numbered in order. Include a suitable puzzle_style tag on each
stage, but do not force variety targets or a fixed distribution. Include at least three varied
failure_endings. The victory ending resolves the mystery; each failure ending is dramatic and faithful
to the theme.
"""

    last_error = None
    case_data = None
    for attempt in range(MAX_CASE_GENERATION_ATTEMPTS):
        retry_note = (
            f"\nThe previous response failed validation or independent review: {last_error}. "
            "Correct every identified problem and return the complete case."
            if last_error else ""
        )
        try:
            case_data = validate_case_data(
                gemini_text_json(prompt + retry_note, api_key),
                max_lives,
                expected_stage_count=stage_count,
            )
            review = gemini_text_json(
                _case_review_prompt(case_data, diff["name"]), api_key
            )
            validate_puzzle_review(review, case_data)
            break
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as err:
            last_error = str(err)
            case_data = None
    if case_data is None:
        raise RuntimeError(
            f"Gemini did not produce a case that passed validation after "
            f"{MAX_CASE_GENERATION_ATTEMPTS} attempts: {last_error}"
        )

    state = {
        "active": True,
        "theme_code": theme_code,
        "theme_name": theme["name"],
        "difficulty": difficulty,
        "difficulty_name": diff["name"],
        "stage_count": stage_count,
        "case_id": uuid.uuid4().hex,
        "started_at": _utc_now(),
        "max_lives": max_lives,
        "lives_left": max_lives,
        "current_stage": 0,
        "hint_index": 0,
        "villain_name": villain["name"],
        "case": case_data,
    }
    save_state(state)
    return state


def failure_ending_for_case(state):
    endings = state["case"].get("failure_endings")
    if isinstance(endings, list):
        endings = [ending for ending in endings if isinstance(ending, str) and ending.strip()]
        if endings:
            return random.choice(endings)
    return state["case"].get("bad_ending_villain") or (
        f"{state['villain_name']} laughs darkly down the telephone as the mystery slips away."
    )


# =============================================================================
# MAIN DIAL HANDLER
# =============================================================================
def handle_dial(raw_code, output_wav=OUTPUT_WAV):
    def render_response(*args, **kwargs):
        return render_call(*args, output_wav=output_wav, **kwargs)

    code = str(raw_code).strip().upper()

    # First physical test: play the bundled recording without internet or an API key.
    if code == "0001":
        copy_audio(DEMO_AUDIO, output_wav)
        if output_wav != OUTPUT_WAV:
            copy_audio(output_wav, OUTPUT_WAV)
        return

    # Replays are also local and do not need Gemini access.
    if code == "0202" and os.path.exists(OUTPUT_WAV):
        copy_audio(OUTPUT_WAV, output_wav)
        return

    api_key = get_api_key()

    # 1. INSTANT REPLAY (0202) — Zero API calls!
    if code == "0202":
        render_response(
            api_key,
            op_text="Switchboard here, Vicky and Andy. I am afraid there is no recent recording on the reel yet. Dial zero, zero, zero, zero to open the directory."
        )
        return

    # 2. SECRET EASTER EGG CALLS (Never disturb an active case!)
    if code in EASTER_EGGS:
        egg = EASTER_EGGS[code]
        speech = gemini_text_plain(egg["prompt"], api_key)
        render_response(
            api_key,
            op_text=None,
            caller_text=speech,
            caller_voice=egg["voice"],
            caller_style=egg["style"],
            sfx_tag="radio" if code == "1940" else None
        )
        return

    # 3. ONE-SHOT CHRISTMAS EVE SURPRISE (Save Santa + Cats, Level 1 Very Easy)
    if code == "SURPRISE_CHRISTMAS":
        state = generate_full_case("11", 1, api_key)
        theme = THEMES["11"]
        stage0 = state["case"]["stages"][0]
        op_line = (
            "Good evening, Vicky and Andy, BooMyers Manor Switchboard here! Merry Christmas Eve! "
            "I have a rather frantic priority call coming in from the North Pole, and I believe "
            "Mister Myers and Spooky Boo may already be involved. Grab a pen and notepad quickly, "
            "and I shall put you straight through!"
        )
        render_response(
            api_key,
            op_text=op_line,
            caller_text=stage0["caller_speech"],
            caller_voice=theme["voice"],
            caller_style=theme["voice_style"],
            sfx_tag=theme["sfx_tag"]
        )
        return

    # 4. SWITCHBOARD DIRECTORY / NEW GAME MENU (0000)
    if code == "0000":
        state = load_state()
        if state and state.get("active"):
            state["active"] = False
            save_state(state)
        menu_text = (
            "Good evening, Vicky and Andy, BooMyers Manor Private Exchange at your service. "
            "Have your printed Switchboard Directory and a pen and notepad handy! "
            "For a no-internet telephone test, dial zero, zero, zero, one. "
            "Dial zero, four, zero, four to pause an active case, and zero, five, zero, five to resume it. "
            "Dial eleven-oh-one through thirteen-oh-five for Christmas mysteries; "
            "twenty-one to twenty-five for Pirates, The Fog, Stephen King, Royston Vasey, or Haunted Mansion; "
            "thirty-one to thirty-four for Sherlock Holmes, Murdoch Mysteries, Agatha Christie, or BooMyers Cat Caper; "
            "forty-one to forty-four for Wartime Wireless, Haunted Hotel, Hammer Horror, or Village Caper; "
            "or fifty-oh-one through fifty-oh-five for my surprise choice. "
            "Remember, the final digit sets difficulty from one for Very Easy up to five for Mastermind. "
            "Dial zero, two, zero, two to replay the last recording."
        )
        render_response(api_key, op_text=menu_text)
        return

    if code == "0404":
        state = load_state()
        if state and state.get("active"):
            state["active"] = False
            save_state(state)
            message = "Your case is safely paused, Vicky and Andy. Dial zero, five, zero, five whenever you are ready to resume."
        else:
            message = "There is no active case to pause. Dial zero, zero, zero, zero for the directory."
        render_response(api_key, op_text=message)
        return

    if code == "0505":
        state = load_state()
        if state:
            was_paused = not state.get("active")
            if was_paused:
                state["active"] = True
                save_state(state)
            stage = state["case"]["stages"][state["current_stage"]]
            theme = THEMES[state["theme_code"]]
            message = (
                f"Welcome back, Vicky and Andy. Resuming stage {state['current_stage'] + 1} "
                f"of {len(state['case']['stages'])}."
                if was_paused else
                f"Your case is still active, Vicky and Andy. Repeating stage "
                f"{state['current_stage'] + 1} of {len(state['case']['stages'])}."
            )
            render_response(
                api_key,
                op_text=message,
                caller_text=stage["caller_speech"],
                caller_voice=theme["voice"],
                caller_style=theme["voice_style"],
                sfx_tag=theme["sfx_tag"]
            )
        else:
            render_response(
                api_key,
                op_text="There is no paused case to resume. Dial zero, zero, zero, zero for the directory."
            )
        return

    # 5. START A NEW GAME BY THEME + DIFFICULTY CODE (TT0D)
    m_start = re.match(r"^(\d{2})0([1-5])$", code)
    if m_start and (m_start.group(1) in THEMES or m_start.group(1) == "50"):
        t_code = m_start.group(1)
        diff_lvl = int(m_start.group(2))
        state = generate_full_case(t_code, diff_lvl, api_key)
        actual_theme = THEMES[state["theme_code"]]
        stage0 = state["case"]["stages"][0]
        op_intro = state["case"].get("operator_intro") or (
            f"BooMyers Manor Switchboard here, Vicky and Andy. Connecting your {actual_theme['name']} case "
            f"on {state['difficulty_name']}. Do grab a pen and notepad—you have {state['max_lives']} chances "
            "per clue. Putting you through now!"
        )
        render_response(
            api_key,
            op_text=op_intro,
            caller_text=stage0["caller_speech"],
            caller_voice=actual_theme["voice"],
            caller_style=actual_theme["voice_style"],
            sfx_tag=actual_theme["sfx_tag"]
        )
        return

    # Load active case for all in-game commands
    state = load_state()
    if not state or not state.get("active"):
        render_response(
            api_key,
            op_text=(
                "Switchboard here, Vicky and Andy. You do not have an active case on the line right now. "
                "Dial zero, zero, zero, zero to hear the directory, or dial a four-digit theme code from your printed card."
            )
        )
        return

    theme = THEMES[state["theme_code"]]
    stages = state["case"]["stages"]
    idx = state["current_stage"]
    stage = stages[idx]

    # 6. ESCALATING HINT LINE (0101)
    if code == "0101":
        hints = stage.get("hints", [])
        h_idx = min(state["hint_index"], max(0, len(hints) - 1))
        hint_msg = hints[h_idx] if hints else "Check the exact numbers or four-letter words mentioned in your notes."
        state["hint_index"] = min(state["hint_index"] + 1, max(0, len(hints) - 1))
        save_state(state)
        op_line = f"Switchboard Hint Line for Vicky and Andy, hint number {h_idx + 1}. {hint_msg}"
        render_response(api_key, op_text=op_line)
        return

    # 7. CASE RECAP (0303)
    if code == "0303":
        recap = stage.get("recap") or stage["caller_speech"]
        op_line = (
            f"Switchboard Recap for Vicky and Andy. You are on Stage {idx + 1} of {len(stages)} of "
            f"{state['case'].get('case_title', state['theme_name'])}, with {state['lives_left']} "
            f"chances remaining on this clue. {recap}"
        )
        render_response(api_key, op_text=op_line)
        return

    # 8. GIVE UP (9999) -> Reveal answer + Theme-Specific Villain Bad Ending
    if code == "9999":
        ans_spoken = ", ".join(list(stage["answer"]))
        op_line = (
            f"Oh dear, Vicky and Andy—closing the case file. The number you needed for Stage {idx + 1} "
            f"was {ans_spoken}. Brace yourselves, someone else has just seized the line!"
        )
        bad_speech = failure_ending_for_case(state)
        _record_case_history_best_effort(state, "failure", _utc_now())
        clear_state()
        render_response(
            api_key,
            op_text=op_line,
            caller_text=bad_speech,
            caller_voice=theme["villain_voice"],
            caller_style=theme["villain_style"],
            sfx_tag=theme["sfx_tag"]
        )
        return

    # 9. CHECK 4-DIGIT ANSWER GUESS
    if code == stage["answer"]:
        # CORRECT! Advance stage & reset lives
        next_idx = idx + 1
        if next_idx >= len(stages):
            # GRAND FINALE VICTORY!
            op_win = state["case"].get("victory_operator") or (
                "Splendid work, Vicky and Andy! You cracked the final exchange—connecting your caller now!"
            )
            caller_win = state["case"].get("victory_caller") or (
                "Magnificent deduction, Vicky and Andy! You solved every single clue and saved the day!"
            )
            _record_case_history_best_effort(state, "success", _utc_now())
            clear_state()
            render_response(
                api_key,
                op_text=op_win,
                caller_text=caller_win,
                caller_voice=theme["voice"],
                caller_style=theme["voice_style"],
                sfx_tag=theme["sfx_tag"]
            )
        else:
            state["current_stage"] = next_idx
            state["lives_left"] = state["max_lives"]
            state["hint_index"] = 0
            save_state(state)
            next_stage = stages[next_idx]
            op_ok = (
                f"Spot on, Vicky and Andy! Stage {next_idx + 1} connected, and your "
                f"{state['max_lives']} chances are freshly restored. Putting you through!"
            )
            render_response(
                api_key,
                op_text=op_ok,
                caller_text=next_stage["caller_speech"],
                caller_voice=theme["voice"],
                caller_style=theme["voice_style"],
                sfx_tag=theme["sfx_tag"]
            )
    else:
        # WRONG GUESS! Decrement lives & escalate villain tension
        state["lives_left"] -= 1
        strikes_used = state["max_lives"] - state["lives_left"]

        if state["lives_left"] <= 0:
            # OUT OF LIVES -> Story-matched Bad Ending!
            ans_spoken = ", ".join(list(stage["answer"]))
            op_fail = (
                f"Oh no, Vicky and Andy, that was your final chance on Stage {idx + 1}! "
                f"The right exchange was {ans_spoken}. Hold on—the line has been hijacked!"
            )
            bad_speech = failure_ending_for_case(state)
            _record_case_history_best_effort(state, "failure", _utc_now())
            clear_state()
            render_response(
                api_key,
                op_text=op_fail,
                caller_text=bad_speech,
                caller_voice=theme["villain_voice"],
                caller_style=theme["villain_style"],
                sfx_tag=theme["sfx_tag"]
            )
        else:
            save_state(state)
            reactions = stage.get("wrong_reactions", [])
            r_idx = min(strikes_used - 1, max(0, len(reactions) - 1))
            tension = reactions[r_idx] if reactions else (
                f"Trouble is closing in from {state['villain_name']}! Check your notes carefully!"
            )
            chance_word = "chance" if state["lives_left"] == 1 else "chances"
            op_warn = (
                f"Not quite, Vicky and Andy—that line didn't connect. You have {state['lives_left']} "
                f"{chance_word} left on this clue, or dial zero-one-zero-one for a hint. Wait—listen to the line!"
            )
            render_response(
                api_key,
                op_text=op_warn,
                caller_text=tension,
                caller_voice=theme["villain_voice"],
                caller_style=theme["villain_style"],
                sfx_tag=theme["sfx_tag"]
            )


if __name__ == "__main__":
    dialed = sys.argv[1] if len(sys.argv) > 1 else "0000"
    handle_dial(dialed)
