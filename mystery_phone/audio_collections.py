"""Curated, license-gated audio collection plans and Operator phrase manifest."""

import re

if __package__:
    from . import creative_resources
else:
    import creative_resources


LYRIA_3_CLIP_MODEL = "lyria-3-clip-preview"
LYRIA_3_PRO_MODEL = "lyria-3-pro-preview"
LYRIA_MODEL_PRICES_USD = {
    LYRIA_3_CLIP_MODEL: 0.04,
    LYRIA_3_PRO_MODEL: 0.08,
}

def _offline_foley_variant(
    asset_id,
    display_name,
    category,
    description,
    duration_seconds,
    resonances_hz,
    impact_hz,
    event_interval_seconds,
    event_count,
    decay_seconds,
    texture_gain,
    impact_gain,
):
    return {
        "id": asset_id,
        "display_name": display_name,
        "category": category,
        "description": description,
        "duration_seconds": duration_seconds,
        "resonances_hz": resonances_hz,
        "impact_hz": impact_hz,
        "event_interval_seconds": event_interval_seconds,
        "event_count": event_count,
        "decay_seconds": decay_seconds,
        "texture_gain": texture_gain,
        "impact_gain": impact_gain,
    }


OFFLINE_FOLEY_VARIANTS = tuple(
    _offline_foley_variant(*variant)
    for variant in (
        (
            "core_foley.sfx.gravel_path_crunch",
            "Gravel Path Crunch",
            "footsteps",
            "Several measured shoe steps crunching over loose dry gravel.",
            4.0, (180, 720, 2100), 110, 0.54, 6, 0.12, 0.16, 0.56,
        ),
        (
            "core_foley.sfx.wooden_floorboards",
            "Creaking Wooden Floorboards",
            "footsteps",
            "Slow steps flexing and creaking old indoor floorboards.",
            4.0, (115, 290, 650), 82, 0.64, 5, 0.30, 0.12, 0.52,
        ),
        (
            "core_foley.sfx.stone_corridor_footsteps",
            "Echoing Stone Corridor",
            "footsteps",
            "Hard-soled steps with short stone-corridor reflections.",
            5.0, (150, 600, 1700), 145, 0.72, 5, 0.20, 0.10, 0.48,
        ),
        (
            "core_foley.sfx.wet_cobblestone_steps",
            "Wet Cobblestone Street",
            "footsteps",
            "Leather-soled steps on wet cobbles with small splashy textures.",
            4.0, (220, 950, 2400), 135, 0.46, 6, 0.10, 0.19, 0.50,
        ),
        (
            "christmas.sfx.deep_snow_footsteps",
            "Winter Boots in Deep Snow",
            "footsteps",
            "Muffled winter boots compressing and releasing deep snow.",
            5.0, (120, 380, 1050), 92, 0.68, 5, 0.22, 0.17, 0.55,
        ),
        (
            "core_foley.sfx.heavy_oak_door",
            "Heavy Oak Door Creak",
            "doors",
            "A weighty timber hinge groan followed by a low wooden stop.",
            5.0, (95, 310, 760), 68, 1.35, 3, 0.42, 0.14, 0.58,
        ),
        (
            "core_foley.sfx.rusty_iron_gate_latch",
            "Rusty Iron Gate Latch",
            "doors",
            "A gritty scrape, loose metal rattle, and iron latch clank.",
            4.0, (520, 1150, 2450), 740, 0.30, 5, 0.14, 0.16, 0.56,
        ),
        (
            "core_foley.sfx.three_rap_door_knock",
            "Sharp Three-Rap Door Knock",
            "doors",
            "Three sharp wooden raps with a short, hollow room response.",
            3.0, (170, 580, 1500), 155, 0.30, 3, 0.11, 0.10, 0.70,
        ),
        (
            "core_foley.sfx.brass_key_lock",
            "Heavy Brass Key Turning in a Lock",
            "doors",
            "A brass key scrapes, turns mechanical tumblers, and clicks home.",
            4.0, (470, 1150, 2600), 640, 0.19, 7, 0.13, 0.15, 0.55,
        ),
        (
            "core_foley.sfx.sliding_iron_bolt",
            "Sliding Iron Bolt Latch",
            "doors",
            "A heavy iron bolt scrapes along its guide and stops with a clank.",
            4.0, (220, 650, 1750), 190, 0.42, 4, 0.20, 0.14, 0.58,
        ),
        (
            "core_foley.sfx.grandfather_clock_chime",
            "Grandfather Clock Chime",
            "bells_clocks",
            "A measured low clock chime with layered metal modes and room decay.",
            5.0, (440, 880, 1760), 490, 0.82, 1, 0.52, 0.08, 0.46,
        ),
        (
            "core_foley.sfx.village_church_bell",
            "Distant Village Church Bell",
            "bells_clocks",
            "A distant bell toll with a soft, long outdoor resonance.",
            6.0, (280, 560, 1120), 305, 1.40, 2, 0.72, 0.09, 0.44,
        ),
        (
            "core_foley.sfx.brass_counter_bell",
            "Brass Shop Counter Bell",
            "bells_clocks",
            "One bright brass counter-bell strike with a short indoor shimmer.",
            3.0, (780, 1560, 2850), 920, 0.80, 1, 0.32, 0.07, 0.48,
        ),
        (
            "core_foley.sfx.brass_ships_bell",
            "Brass Ship's Bell",
            "bells_clocks",
            "A clear ship's bell strike with a lightly hollow timber response.",
            4.0, (620, 1240, 2480), 690, 0.76, 2, 0.44, 0.08, 0.47,
        ),
        (
            "core_foley.sfx.pocket_watch_ticking",
            "Mechanical Pocket-Watch Ticking",
            "bells_clocks",
            "Close alternating escapement ticks with a faint case resonance.",
            5.0, (420, 920, 1880), 760, 0.24, 17, 0.07, 0.09, 0.44,
        ),
        (
            "christmas.sfx.sleigh_bells",
            "Leather-Strap Sleigh Bells",
            "bells_clocks",
            "A handful of loose brass bells jingle against a leather strap.",
            4.0, (900, 1780, 2940), 1080, 0.22, 14, 0.16, 0.13, 0.43,
        ),
        (
            "core_foley.sfx.rain_windowpane",
            "Steady Rain on a Windowpane",
            "weather_outdoors",
            "Steady fine rain with scattered heavier drops striking glass.",
            5.0, (500, 1320, 2650), 1760, 0.31, 15, 0.05, 0.23, 0.27,
        ),
        (
            "core_foley.sfx.coastal_moorland_gale",
            "Coastal Moorland Gale",
            "weather_outdoors",
            "A gusting coastal wind with a low, uneven moorland rumble.",
            6.0, (165, 520, 1120), 78, 1.35, 5, 0.44, 0.27, 0.25,
        ),
        (
            "core_foley.sfx.distant_thunderclap",
            "Distant Rolling Thunderclap",
            "weather_outdoors",
            "A low distant thunder roll that swells and gradually recedes.",
            5.0, (58, 145, 390), 74, 1.55, 3, 0.66, 0.13, 0.32,
        ),
        (
            "core_foley.sfx.harbour_waves_gulls",
            "Harbour Waves",
            "weather_outdoors",
            "Slow harbour water washing against stone and timber pilings.",
            6.0, (105, 360, 860), 165, 0.92, 6, 0.32, 0.21, 0.31,
        ),
        (
            "christmas.sfx.north_pole_blizzard",
            "North Pole Winter Blizzard",
            "weather_outdoors",
            "Layered icy wind gusts with granular snow hiss and low buffeting.",
            6.0, (310, 880, 2250), 105, 0.72, 8, 0.27, 0.26, 0.30,
        ),
        (
            "core_foley.sfx.outdoor_campfire",
            "Outdoor Crackling Campfire",
            "weather_outdoors",
            "A quiet outdoor fire with dry crackle and occasional twig pops.",
            5.0, (260, 760, 2150), 930, 0.28, 16, 0.07, 0.19, 0.31,
        ),
        (
            "core_foley.sfx.study_fireplace",
            "Study and Yuletide Fireplace",
            "atmosphere_props",
            "An intimate hearth with steady wood crackle and soft log pops.",
            5.0, (190, 650, 1920), 820, 0.36, 12, 0.10, 0.16, 0.34,
        ),
        (
            "core_foley.sfx.telegraph_morse_key",
            "Brass Telegraph Morse-Key Clicks",
            "atmosphere_props",
            "A short irregular sequence of crisp mechanical key clicks.",
            4.0, (650, 1420, 2750), 1280, 0.22, 10, 0.06, 0.09, 0.46,
        ),
        (
            "core_foley.sfx.valve_wireless_tuning",
            "Vintage Valve Wireless Tuning Static",
            "atmosphere_props",
            "Soft valve-radio static, filtered tuning noise, and brief crackle.",
            5.0, (320, 1120, 2580), 2040, 0.38, 9, 0.08, 0.21, 0.28,
        ),
        (
            "core_foley.sfx.steam_locomotive",
            "Steam Locomotive Chug",
            "atmosphere_props",
            "A low, rhythmic steam-engine chug with valve hiss and carriage rumble.",
            6.0, (92, 260, 620), 105, 0.66, 8, 0.18, 0.21, 0.40,
        ),
        (
            "core_foley.sfx.parchment_letter_rustle",
            "Parchment and Letter Paper Rustle",
            "atmosphere_props",
            "Dry folded paper and parchment rustles in several gentle movements.",
            4.0, (560, 1480, 2760), 1350, 0.48, 7, 0.10, 0.20, 0.32,
        ),
        (
            "core_foley.sfx.heavy_safe_dial",
            "Heavy Safe-Dial Clicks",
            "atmosphere_props",
            "A heavy combination dial turns through spaced metallic clicks.",
            5.0, (440, 1080, 2300), 790, 0.36, 11, 0.10, 0.11, 0.48,
        ),
        (
            "core_foley.sfx.decanter_teacup_clink",
            "Glass Decanter and Teacup Clink",
            "atmosphere_props",
            "Delicate glass and ceramic clinks with brief drawing-room resonance.",
            4.0, (720, 1480, 2820), 1190, 0.57, 5, 0.22, 0.08, 0.43,
        ),
        (
            "core_foley.sfx.rotary_dial_spin",
            "Vintage Rotary-Dial Spin",
            "atmosphere_props",
            "A rotary dial winds back through ratchet clicks and a final stop.",
            5.0, (440, 980, 2160), 880, 0.13, 25, 0.06, 0.08, 0.44,
        ),
        (
            "christmas.sfx.workshop_clockwork",
            "Workshop Clockwork Gears",
            "atmosphere_props",
            "Small gears turn with alternating ticks and a faint metal rattle.",
            5.0, (570, 1190, 2350), 1010, 0.30, 16, 0.08, 0.10, 0.42,
        ),
        (
            "christmas.sfx.sleigh_runners_snow",
            "Wooden Sleigh Runners on Snow",
            "atmosphere_props",
            "Wooden runners glide over packed snow with soft granular friction.",
            5.0, (110, 340, 1120), 138, 0.78, 7, 0.19, 0.20, 0.38,
        ),
    )
)


_RETIRED_LYRIA_FOLEY_PRESETS = (
    {
        "id": "shared.ringtone.rotary_twin_bell",
        "pack": "ringtone",
        "category": "ringtone",
        "display_name": "Vintage British Bakelite Twin-Bell Telephone",
        "duration_seconds": 3,
        "prompt": (
            "Authentic 1930s/1940s British Bakelite GPO twin-bell rotary "
            "telephone mechanical ring cadence: crisp brass bell hammer "
            "clatter, a clear double-ring cadence, dry room acoustics, "
            "strictly realistic mechanical sound, zero music, no voice."
        ),
    },
    {
        "id": "christmas.sfx.sleigh_bells",
        "pack": "christmas",
        "category": "bells",
        "display_name": "Leather-Strap Sleigh Bells",
        "duration_seconds": 4,
        "prompt": (
            "Crisp leather-strap brass sleigh bells jingling in cold winter "
            "air, close and natural, short realistic Foley recording, no music."
        ),
    },
    {
        "id": "christmas.sfx.sleigh_runners_snow",
        "pack": "christmas",
        "category": "weather",
        "display_name": "Sleigh Runners on Packed Snow",
        "duration_seconds": 5,
        "prompt": (
            "Wooden sleigh runners gliding smoothly over packed snow with "
            "soft granular friction, close outdoor Foley, no bells, no music."
        ),
    },
    {
        "id": "christmas.sfx.deep_snow_footsteps",
        "pack": "christmas",
        "category": "footsteps",
        "display_name": "Winter Boots in Deep Snow",
        "duration_seconds": 5,
        "prompt": (
            "Heavy winter boots crunching steadily through deep crisp snow, "
            "several distinct footsteps, quiet winter air, no music."
        ),
    },
    {
        "id": "christmas.sfx.yuletide_hearth",
        "pack": "christmas",
        "category": "atmosphere",
        "display_name": "Yuletide Hearth",
        "duration_seconds": 5,
        "prompt": (
            "Warm crackling log fireplace with gentle wood pops, intimate "
            "indoor hearth Foley, no voices, no music."
        ),
    },
    {
        "id": "christmas.sfx.midnight_clock_chime",
        "pack": "christmas",
        "category": "clock",
        "display_name": "Antique Midnight Clock",
        "duration_seconds": 5,
        "prompt": (
            "Deep antique grandfather clock chiming midnight indoors, "
            "resonant but brief bell strikes with natural room decay, no music."
        ),
    },
    {
        "id": "christmas.sfx.north_pole_blizzard",
        "pack": "christmas",
        "category": "weather",
        "display_name": "Cabin-Side Winter Blizzard",
        "duration_seconds": 6,
        "prompt": (
            "Cold winter wind and swirling snowstorm gusts outside a wooden "
            "cabin, natural changing gusts, muffled timber resonance, no music."
        ),
    },
    {
        "id": "christmas.sfx.workshop_clockwork",
        "pack": "christmas",
        "category": "atmosphere",
        "display_name": "Workshop Clockwork",
        "duration_seconds": 5,
        "prompt": (
            "Delicate wooden workshop clockwork gears turning with tiny brass "
            "bells ticking, close mechanical Foley, no music."
        ),
    },
    {
        "id": "christmas.sfx.festive_chime_swell",
        "pack": "christmas",
        "category": "bells",
        "display_name": "Festive Chime Swell",
        "duration_seconds": 3,
        "prompt": (
            "A brief warm celesta and sleigh-bell transition shimmer, gentle "
            "three-second festive chime swell, no voice."
        ),
    },
    {
        "id": "core_foley.sfx.gravel_path_crunch",
        "pack": "core_foley",
        "category": "footsteps",
        "display_name": "Footsteps on a Gravel Path",
        "duration_seconds": 4,
        "prompt": (
            "Measured shoes crunching across a dry gravel path, several "
            "distinct realistic footsteps, close Foley, no voices or music."
        ),
    },
    {
        "id": "core_foley.sfx.wooden_floorboards",
        "pack": "core_foley",
        "category": "footsteps",
        "display_name": "Creaking Wooden Floorboards",
        "duration_seconds": 4,
        "prompt": (
            "Slow careful footsteps crossing old creaking wooden floorboards, "
            "distinct timber creaks and weight shifts, indoor Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.stone_corridor_footsteps",
        "pack": "core_foley",
        "category": "footsteps",
        "display_name": "Echoing Stone Corridor",
        "duration_seconds": 5,
        "prompt": (
            "Steady hard-soled footsteps echoing down a stone corridor, "
            "natural short reverberation, realistic Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.wet_cobblestone_steps",
        "pack": "core_foley",
        "category": "footsteps",
        "display_name": "Wet Cobblestone Street",
        "duration_seconds": 4,
        "prompt": (
            "Brisk footsteps on wet cobblestones with subtle splashes and "
            "leather shoe taps, outdoor street Foley, no traffic or music."
        ),
    },
    {
        "id": "core_foley.sfx.brisk_wooden_stairs",
        "pack": "core_foley",
        "category": "footsteps",
        "display_name": "Brisk Wooden Stairs",
        "duration_seconds": 4,
        "prompt": (
            "Brisk footsteps ascending a short wooden staircase, varied "
            "hollow steps and one or two creaks, realistic Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.heavy_oak_door",
        "pack": "core_foley",
        "category": "doors",
        "display_name": "Heavy Oak Door Creak",
        "duration_seconds": 5,
        "prompt": (
            "A heavy old oak door slowly opening with a deep wooden creak and "
            "soft latch movement, close interior Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.rusty_iron_gate_latch",
        "pack": "core_foley",
        "category": "doors",
        "display_name": "Rusty Iron Gate Latch",
        "duration_seconds": 4,
        "prompt": (
            "Rusty iron gate latch lifted and released with a brief gritty "
            "metal scrape and clank, isolated mechanical Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.three_rap_door_knock",
        "pack": "core_foley",
        "category": "doors",
        "display_name": "Three-Rap Door Knock",
        "duration_seconds": 3,
        "prompt": (
            "A sharp, deliberate three-rap knock on a solid wooden door with "
            "natural indoor resonance, no speech or music."
        ),
    },
    {
        "id": "core_foley.sfx.brass_key_lock",
        "pack": "core_foley",
        "category": "doors",
        "display_name": "Brass Key Turning in a Lock",
        "duration_seconds": 4,
        "prompt": (
            "A heavy brass key inserted and turned in an old mechanical lock, "
            "crisp metal scrape, tumblers and a solid click, no music."
        ),
    },
    {
        "id": "core_foley.sfx.sliding_iron_bolt",
        "pack": "core_foley",
        "category": "doors",
        "display_name": "Sliding Iron Bolt Latch",
        "duration_seconds": 4,
        "prompt": (
            "A sliding iron door bolt drawn back and pushed shut, short heavy "
            "metal scrape and stop, realistic close Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.grandfather_clock_chime",
        "pack": "core_foley",
        "category": "clock",
        "display_name": "Grandfather Clock Chime",
        "duration_seconds": 5,
        "prompt": (
            "A deep antique grandfather clock sounding a brief measured chime "
            "in a quiet room, natural decay, no music."
        ),
    },
    {
        "id": "core_foley.sfx.village_church_bell",
        "pack": "core_foley",
        "category": "bells",
        "display_name": "Distant Village Church Bell",
        "duration_seconds": 6,
        "prompt": (
            "One distant village church bell sounding over quiet countryside, "
            "soft outdoor air and natural decay, no music."
        ),
    },
    {
        "id": "core_foley.sfx.brass_counter_bell",
        "pack": "core_foley",
        "category": "bells",
        "display_name": "Brass Shop Counter Bell",
        "duration_seconds": 3,
        "prompt": (
            "A small polished brass shop counter bell struck once with a "
            "bright short ring and room decay, close Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.brass_ships_bell",
        "pack": "core_foley",
        "category": "bells",
        "display_name": "Brass Ship's Bell",
        "duration_seconds": 4,
        "prompt": (
            "A brass ship's bell rung once aboard a quiet vessel, clear metal "
            "strike with subtle timber resonance, no music."
        ),
    },
    {
        "id": "core_foley.sfx.pocket_watch_ticking",
        "pack": "core_foley",
        "category": "clock",
        "display_name": "Mechanical Pocket Watch Ticking",
        "duration_seconds": 5,
        "prompt": (
            "Close mechanical pocket-watch ticking with precise alternating "
            "escapement clicks, intimate dry Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.rain_windowpane",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Steady Rain on a Windowpane",
        "duration_seconds": 5,
        "prompt": (
            "Steady rain pattering against a glass windowpane with a few "
            "heavier drops, sheltered indoor perspective, no music."
        ),
    },
    {
        "id": "core_foley.sfx.coastal_moorland_gale",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Coastal Moorland Gale",
        "duration_seconds": 6,
        "prompt": (
            "A howling coastal moorland gale sweeping across rough open ground, "
            "changing wind gusts with no voices or music."
        ),
    },
    {
        "id": "core_foley.sfx.distant_thunderclap",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Distant Rolling Thunder",
        "duration_seconds": 5,
        "prompt": (
            "A distant rolling thunderclap rumbling briefly across open sky, "
            "natural low-frequency decay, no rain or music."
        ),
    },
    {
        "id": "core_foley.sfx.harbour_waves_gulls",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Harbour Waves and Distant Gulls",
        "duration_seconds": 6,
        "prompt": (
            "Gentle harbour waves lapping against a quay with a couple of "
            "distant gull calls, realistic outdoor ambience, no music."
        ),
    },
    {
        "id": "core_foley.sfx.night_owl_woods",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Night Owl in Quiet Woods",
        "duration_seconds": 5,
        "prompt": (
            "A single night owl hooting softly in quiet woods with faint "
            "natural night air, isolated realistic ambience, no music."
        ),
    },
    {
        "id": "core_foley.sfx.outdoor_campfire",
        "pack": "core_foley",
        "category": "weather",
        "display_name": "Outdoor Campfire and Torch",
        "duration_seconds": 5,
        "prompt": (
            "Small outdoor campfire or torch crackling with occasional twig "
            "pops in still night air, realistic Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.study_fireplace",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Study Fireplace",
        "duration_seconds": 5,
        "prompt": (
            "Quiet study fireplace crackling steadily with soft log pops and "
            "subtle room tone, realistic indoor ambience, no music."
        ),
    },
    {
        "id": "core_foley.sfx.telegraph_morse_key",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Brass Telegraph Morse Key",
        "duration_seconds": 4,
        "prompt": (
            "A brass telegraph Morse key tapped in a short irregular sequence, "
            "crisp mechanical clicks and release, no tones or music."
        ),
    },
    {
        "id": "core_foley.sfx.valve_wireless_tuning",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Vintage Valve Wireless Tuning",
        "duration_seconds": 5,
        "prompt": (
            "A vintage valve wireless radio dial being tuned through soft "
            "electrical static and brief crackle, no intelligible speech or music."
        ),
    },
    {
        "id": "core_foley.sfx.steam_locomotive",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Steam Locomotive Whistle and Chug",
        "duration_seconds": 6,
        "prompt": (
            "A short distant steam locomotive whistle over a few low rhythmic "
            "steam-engine chugs, natural outdoor perspective, no music."
        ),
    },
    {
        "id": "core_foley.sfx.parchment_letter_rustle",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Parchment Letter Rustle",
        "duration_seconds": 4,
        "prompt": (
            "A sheet of parchment or old letter unfolded and handled gently, "
            "dry papery rustles and light creases, close Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.heavy_safe_dial",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Heavy Safe Dial Clicks",
        "duration_seconds": 5,
        "prompt": (
            "A heavy mechanical safe combination dial turned slowly with "
            "precise metallic clicks and a final stop, close Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.decanter_teacup_clink",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Glass Decanter and Teacup Clink",
        "duration_seconds": 4,
        "prompt": (
            "A glass decanter set beside a fine teacup with a delicate glass "
            "and ceramic clink, quiet drawing room Foley, no music."
        ),
    },
    {
        "id": "core_foley.sfx.rotary_dial_spin",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Vintage Rotary Dial Spin",
        "duration_seconds": 5,
        "prompt": (
            "An old telephone rotary dial spun and released, spring return "
            "ratchet clicks and a final mechanical stop, dry Foley, no ring or music."
        ),
    },
    {
        "id": "core_foley.sfx.harbour_foghorn",
        "pack": "core_foley",
        "category": "atmosphere",
        "display_name": "Harbour Foghorn in the Distance",
        "duration_seconds": 6,
        "prompt": (
            "A low harbour foghorn sounding once in the distance across still "
            "water, natural open-air decay, no music."
        ),
    },
)


LYRIA_FOLEY_PRESETS = ()


def select_lyria_model(intended_duration_seconds, model_override=None):
    """Choose the recording model from usable duration, with a validated override."""
    if (
        isinstance(intended_duration_seconds, bool)
        or not isinstance(intended_duration_seconds, (int, float))
        or not 1 <= intended_duration_seconds <= 180
    ):
        raise ValueError("The intended music duration must be from 1 to 180 seconds.")
    recommended = (
        LYRIA_3_PRO_MODEL
        if intended_duration_seconds >= 20
        else LYRIA_3_CLIP_MODEL
    )
    if model_override is not None:
        if model_override not in LYRIA_MODEL_PRICES_USD:
            raise ValueError("The selected Lyria model override is unsupported.")
        return model_override
    return recommended


OPERATOR_SPEECH_MESSAGES = {
    "switchboard_greeting": (
        "Good evening. Boo Myers Manor exchange. The Operator speaking. I'll connect you now.",
        "Boo Myers Manor exchange. Good evening. The Operator speaking. Please hold while I connect you.",
        "Good evening. You have the Manor exchange; The Operator speaking. One moment, please.",
        "Boo Myers Manor. You're through to the exchange. I'll put you through now.",
        "Good evening; The Operator speaking. Give me just a moment to connect your call.",
    ),
    "connection_failure": (
        "I'm sorry, the connection has failed. Please try calling again when convenient.",
        "I'm afraid the line has dropped; this call cannot continue.",
        "The call has been interrupted. Please ring the exchange again if you wish to continue.",
        "The line has gone dead. I cannot restore it from here.",
    ),
    "no_active_adventure": (
        "There is no adventure in progress on this line at present.",
        "I'm afraid no active case is attached to this number just now.",
        "This line has no open adventure. Please call again when one has been started.",
    ),
    "incorrect_answer_4": (
        "That answer is not correct. You have four lives remaining.",
        "I'm afraid that's the wrong answer. Four lives remain.",
        "No, that isn't it. You still have four lives, so listen carefully.",
    ),
    "incorrect_answer_3": (
        "That answer is not correct. You have three lives remaining.",
        "I'm afraid that's the wrong answer. Three lives remain.",
        "No, that isn't it. You have three lives left; take your time.",
    ),
    "incorrect_answer_2": (
        "That answer is not correct. You have two lives remaining.",
        "I'm afraid that's the wrong answer. Two lives remain.",
        "No, that isn't it. You have two lives left; listen carefully.",
    ),
    "final_life_warning": (
        "That answer is not correct. You have one life remaining; take great care.",
        "I'm afraid that's wrong. This is your last life, so listen very carefully.",
        "No, not that one. You have one life left. Let's make the next answer count.",
    ),
    "hint_introduction": (
        "Very well. I'll give you a hint, but do listen closely.",
        "A little assistance, then. Here is your next hint.",
        "Certainly. Let me offer you a useful clue.",
        "I'll help you along. Listen carefully to this hint.",
    ),
    "replay_introduction": (
        "Certainly. I'll play that message again.",
        "Of course. Listen once more to the last recording.",
        "Very good. Here it is again; listen carefully.",
    ),
    "recovery_message": (
        "Let us take the clue once more, from the beginning.",
        "I'll repeat the important evidence. Listen carefully.",
        "Please listen again; every part of the clue matters.",
        "We'll go over that evidence once more, slowly.",
    ),
    "invalid_number": (
        "I'm afraid that number is not in the directory. Please try again.",
        "That number is not recognised. Enter a valid adventure number, please.",
        "I can't find that number in the directory. Would you try once more?",
    ),
    "maintenance_message": (
        "That service is temporarily out of order. Please try again later.",
        "I'm sorry; the exchange is being attended to. Please call again shortly.",
        "The line is temporarily unavailable. Thank you for your patience.",
    ),
    "directory_instructions": (
        "To begin, choose an adventure from the directory and enter its number when prompted.",
        "The directory lists the available adventures. Enter the number of your choice to begin.",
        "For a new case, consult the directory and select one of the listed adventures.",
        "Choose a listed adventure from the directory when you are ready to begin.",
    ),
    "progress_saved": (
        "Your call is ending now. The case may be available if you ring again.",
        "We can try this case another time; please keep its number to hand.",
        "Thank you for calling. Consult the directory next time if you wish to continue.",
    ),
    "technical_failure": (
        "I'm afraid the line is experiencing technical trouble. Please try your call again shortly.",
        "The exchange has encountered a difficulty; this call cannot continue.",
        "I'm sorry, the connection cannot be completed just now. Please try again in a little while.",
        "The line is not responding properly. I cannot confirm that this call was completed.",
    ),
}

COLLECTION_MANIFEST_VERSION = 1


def operator_phrase_manifest():
    """Return stable, exact-wording phrases suitable for owner-approved Kore batches."""
    entries = []
    for speech_key, phrases in OPERATOR_SPEECH_MESSAGES.items():
        for index, phrase in enumerate(phrases, start=1):
            entries.append(
                {
                    "id": f"operator.{speech_key}.{index:02d}",
                    "speech_key": speech_key,
                    "display_name": (
                        f"The Operator — {speech_key.replace('_', ' ').title()} "
                        f"{index:02d}"
                    ),
                    "text": phrase,
                    "voice": "Kore",
                    "source": "Owner-approved original phrase; synthesized only after explicit batch approval.",
                }
            )
    return tuple(entries)


def _asset(
    asset_id,
    display_name,
    category,
    query,
    description,
    intended_use,
    themes=(),
    *,
    characters=(),
    interpretations=(),
    prohibited_uses=(),
    loop_suitable=False,
    overlap="between_dialogue_only",
    gain=-18.0,
    max_duration=30.0,
    alternative_group="",
    source_query_alternatives=(),
    fade_in=0.05,
    fade_out=0.1,
    required_concepts=None,
    preferred_concepts=(),
    incompatible_concepts=(),
):
    if required_concepts is None:
        words = re.findall(r"[a-z0-9]+", display_name.casefold())
        stop_words = {
            "a", "an", "and", "at", "by", "for", "from", "in", "on",
            "or", "the", "to", "with",
        }
        concepts = [
            [word, f"{word}s"] for word in words
            if word not in stop_words and len(word) > 2
        ]
    else:
        concepts = [list(group) for group in required_concepts]
    return {
        "id": asset_id,
        "display_name": display_name,
        "category": category,
        "source_kind": "wikimedia_commons",
        "provider": "Wikimedia Commons public API",
        "source_query": query,
        "source_query_alternatives": list(source_query_alternatives),
        "source_relevance": {
            "required_concepts": concepts,
            "preferred_concepts": [
                list(group) for group in preferred_concepts
            ],
            "incompatible_concepts": list(incompatible_concepts),
            "minimum_score": 0.65,
        },
        "source_priority": ["CC0", "Public domain", "CC BY"],
        "licence_requirement": (
            "The individual Commons file must declare CC0, public domain, or CC BY "
            "with attribution metadata. Exclude NC, ND, and ShareAlike-only terms."
        ),
        "source_status": "awaiting_live_source_verification",
        "description": description,
        "intended_use": intended_use,
        "themes": list(themes),
        "characters": list(characters),
        "interpretations": list(interpretations),
        "prohibited_uses": list(prohibited_uses),
        "loop_suitable": loop_suitable,
        "speech_overlap_behavior": overlap,
        "default_gain_db": gain,
        "fade_preferences": {"in_seconds": fade_in, "out_seconds": fade_out},
        "alternative_group": alternative_group,
        "selection_weight": 1.0,
        "suggested_duration_limits": {
            "minimum_seconds": 0.05,
            "maximum_seconds": max_duration,
        },
        "puzzle_safety": "not_verified",
    }


def _lyria_music_asset(
    asset_id,
    display_name,
    prompt,
    description,
    intended_use,
    *,
    intended_duration_seconds=8,
    model_override=None,
    short_signature=False,
    style_guidance=None,
):
    if style_guidance:
        prompt = f"{prompt} {style_guidance}"
    model = select_lyria_model(
        intended_duration_seconds, model_override=model_override
    )
    opening_direction = (
        "Establish the described Christmas mood and characteristic instruments "
        "in the opening seconds."
    )
    if short_signature:
        closing_direction = (
            "Make the first eight seconds a self-contained musical phrase, then "
            "end the full clip with a short, resolved signature rather than an "
            "abrupt cutoff."
        )
    else:
        closing_direction = (
            "After that early theme, allow gradual development and finish "
            "naturally rather than cutting off abruptly."
        )
    if model == LYRIA_3_CLIP_MODEL:
        playback_prompt = (
            f"{opening_direction} {prompt} {closing_direction} Continue the "
            "original composition naturally through the full 30-second clip."
        )
        maximum_duration = 30.0
        price = LYRIA_MODEL_PRICES_USD[model]
        provider_name = "Google Gemini API — Lyria 3 Clip Preview"
    else:
        playback_prompt = (
            f"{opening_direction} {prompt} {closing_direction} Create a coherent, "
            "original full composition suitable for an intended usable passage "
            f"of about {intended_duration_seconds} seconds. Include a natural "
            "musical arc and ending; do not imitate protected music."
        )
        maximum_duration = 180.0
        price = LYRIA_MODEL_PRICES_USD[model]
        provider_name = "Google Gemini API — Lyria 3 Pro Preview"
    return {
        "id": asset_id,
        "display_name": display_name,
        "category": "music",
        "source_kind": "google_lyria",
        "provider": provider_name,
        "model": model,
        "prompt": playback_prompt,
        "estimated_cost_usd_per_request": price,
        "intended_duration_seconds": intended_duration_seconds,
        "model_selection_policy": (
            "Clip below 20 seconds; Pro at 20 seconds or longer. This manifest "
            "choice may be explicitly overridden before an approved request."
        ),
        "model_override": model_override,
        "source_status": "optional_paid_preparation_not_generated",
        "licence_requirement": (
            "Use only after an owner-approved Gemini API request and review of "
            "current Gemini API terms and generated-content disclosure requirements."
        ),
        "description": description,
        "intended_use": intended_use,
        "themes": ["save_santa", "christmas_murder_mystery", "christmas_ghost_story"],
        "characters": [],
        "interpretations": [],
        "prohibited_uses": [
            "Do not imitate or reproduce a protected commercial soundtrack or melody.",
            "Do not use as continuous background music.",
        ],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "default_gain_db": -24.0,
        "fade_preferences": {"in_seconds": 0.15, "out_seconds": 0.6},
        "alternative_group": "",
        "selection_weight": 1.0,
        "suggested_duration_limits": {
            "minimum_seconds": 1.0,
            "maximum_seconds": maximum_duration,
        },
        "default_playback_duration_seconds": intended_duration_seconds,
        "puzzle_safety": "not_verified",
    }


CHRISTMAS_LYRIA_STYLE_DIRECTION = (
    "Favor warm piano and orchestral strings, traditional Christmas and sleigh "
    "bells, and celesta or glockenspiel where appropriate. Make a recognizable "
    "festive instrument audible early in short cues, use natural musical "
    "phrasing and endings, and avoid prominent panpipe-like leads or generic "
    "fantasy-game styling unless specifically right for the scene."
)


CHRISTMAS_LYRIA_MUSIC = (
    _lyria_music_asset(
        "save_santa.music.lyria.magical_opening",
        "Optional original Lyria magical opening",
        "Create an original 30-second instrumental Christmas radio-drama opening. "
        "Use delicate celesta, soft high strings, a few warm orchestral bells, "
        "and a gentle rising sense of wonder. No vocals, no lyrics, no quotation "
        "or imitation of any known Christmas song or film/game soundtrack. "
        "Resolve cleanly within the final seconds; suitable for a short 8 kHz "
        "telephone signature.",
        "Optional owner-generated instrumental with a bright celesta and strings.",
        "A short, selective opening signature for a magical Christmas story.",
        short_signature=True,
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.north_pole_wonder",
        "Optional original North Pole wonder",
        "Create an original extended instrumental orchestral composition suggesting "
        "a vast, welcoming winter workshop: curious celesta, light woodwinds, "
        "soft strings, and restrained bell accents. Keep it warm and wondrous, "
        "not childish or busy. No voice, lyrics, or recognizable borrowed melody.",
        "Optional original orchestral miniature with curious, sparkling textures.",
        "An extended North Pole orchestral passage with multiple reusable moments; "
        "review edits musically before use.",
        intended_duration_seconds=30,
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.warm_festive",
        "Optional original warm festive atmosphere",
        "Compose an original 30-second instrumental festive passage with gentle "
        "pizzicato strings, warm woodwinds, soft piano, and a few light bells. "
        "Evocative of a calm candlelit Christmas interior, with a clear natural "
        "ending. No vocals, lyrics, carol quotation, or soundtrack imitation.",
        "Optional warm instrumental palette for a cosy indoor scene.",
        "A short transition or quiet scene punctuation, not dialogue underscoring.",
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.mystery",
        "Optional original Christmas mystery suspense",
        "Create an original 30-second instrumental mystery transition for a "
        "Christmas radio drama: muted low strings, a delicate celesta motif, "
        "subtle harmonic uncertainty, and a restrained unresolved ending. "
        "No horror impact, vocals, lyrics, or recognizable existing melody.",
        "Optional restrained low-string and celesta suspense cue.",
        "A brief clue discovery or suspense transition; keep dialogue clear.",
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.revelation",
        "Optional original magical revelation",
        "Compose an original 30-second instrumental reveal: a quiet held string "
        "harmony opens into a rising harp and celesta figure, then resolves with "
        "soft warm orchestral color. Make the change unmistakable but not loud. "
        "No vocals, lyrics, or borrowed Christmas or film themes.",
        "Optional rising harp and celesta reveal with a gentle resolution.",
        "A short magical revelation or discovery, only when supported by the scene.",
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.gentle_danger",
        "Optional original gentle danger",
        "Create an original 30-second instrumental cue for mild, storybook "
        "Christmas danger: low cello pulse, soft tremolo strings, and a few "
        "distant bell tones. Keep it restrained and humane, without loud hits, "
        "percussion bursts, vocals, lyrics, or recognizable borrowed music.",
        "Optional quiet cello-and-string tension cue.",
        "A brief gentle-danger transition; never under essential speech.",
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.triumphant",
        "Optional original triumphant resolution",
        "Compose an original 30-second instrumental festive resolution with "
        "warm strings, modest French horns, light woodwinds, and restrained "
        "sparkling bells. Build to a satisfying but not bombastic cadence. "
        "No lyrics, vocals, carol quotation, or protected soundtrack imitation.",
        "Optional warm orchestral ending with a clear triumphant cadence.",
        "A short successful ending when earned by the story.",
        short_signature=True,
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
    _lyria_music_asset(
        "save_santa.music.lyria.emotional_closing",
        "Optional original emotional closing",
        "Create an original 30-second instrumental emotional Christmas closing "
        "for a radio drama: intimate piano, warm legato strings, a gentle lift, "
        "and a tender final cadence. Avoid sentimentality, vocals, lyrics, "
        "recognizable Christmas melodies, or soundtrack imitation.",
        "Optional intimate piano-and-strings ending.",
        "A warm, short closing after a meaningful resolution.",
        short_signature=True,
        style_guidance=CHRISTMAS_LYRIA_STYLE_DIRECTION,
    ),
)


def _procedural_asset(
    asset_id,
    display_name,
    category,
    generator,
    description,
    intended_use,
    themes=(),
    *,
    puzzle_safety="not_verified",
    overlap="between_dialogue_only",
    gain=-18.0,
    fade_in=0.05,
    fade_out=0.1,
):
    return {
        "id": asset_id,
        "display_name": display_name,
        "category": category,
        "source_kind": "local_procedural",
        "generator": generator,
        "source_status": "original_procedural",
        "description": description,
        "intended_use": intended_use,
        "themes": list(themes),
        "characters": [],
        "interpretations": [],
        "prohibited_uses": [],
        "loop_suitable": False,
        "speech_overlap_behavior": overlap,
        "default_gain_db": gain,
        "fade_preferences": {"in_seconds": fade_in, "out_seconds": fade_out},
        "alternative_group": "",
        "selection_weight": 1.0,
        "suggested_duration_limits": {
            "minimum_seconds": 0.05,
            "maximum_seconds": 12.0,
        },
        "puzzle_safety": puzzle_safety,
    }


CHRISTMAS_PROCEDURAL_ASSETS = (
    _procedural_asset(
        "save_santa.music.magical_opening",
        "Original magical opening signature",
        "music",
        "festive_opening",
        "A short, original synthetic bell-and-chord signature.",
        "A selective opening only; not commercial Christmas theme music.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.music.gentle_suspense",
        "Original gentle suspense transition",
        "musical_transition",
        "gentle_suspense",
        "A brief original low, restrained harmonic transition.",
        "A suspense beat between scenes; do not loop beneath an entire adventure.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.music.revelation",
        "Original revelation sting",
        "musical_transition",
        "revelation",
        "A short original rising chord with a soft decay.",
        "A selective discovery or revelation; not a puzzle signal.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.music.triumphant",
        "Original triumphant resolution",
        "music",
        "triumphant",
        "A brief original bright resolving chord.",
        "A successful ending where the story earns a musical resolution.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.music.warm_ending",
        "Original warm Christmas ending",
        "music",
        "warm_ending",
        "A quiet original synthetic major-key closing phrase.",
        "A warm ending signature; not a borrowed melody or full-length score.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.music.soft_transition",
        "Original soft festive transition",
        "musical_transition",
        "soft_transition",
        "A short original gentle chord transition.",
        "A restrained scene change when music helps the pacing.",
        ("save_santa",),
        gain=-24.0,
    ),
    _procedural_asset(
        "save_santa.magic.sparkle",
        "Original magical sparkle",
        "character_motif",
        "magic_sparkle",
        "A brief synthetic shimmer of rising bell-like partials.",
        "An occasional small magical effect; not a substitute for realistic environmental sound.",
        ("save_santa", "christmas_ghost_story"),
        gain=-20.0,
    ),
    _procedural_asset(
        "save_santa.magic.disturbance",
        "Original magical disturbance",
        "character_motif",
        "magic_disturbance",
        "A short synthetic low shimmer and high chime.",
        "A restrained supernatural cue only when the story supports it.",
        ("save_santa", "christmas_ghost_story"),
        gain=-22.0,
    ),
)


SHARED_PROCEDURAL_ASSETS = (
    _procedural_asset(
        "shared.puzzle.knock.single",
        "Procedural single wooden knock",
        "puzzle_sound",
        "single_knock",
        "One isolated synthetic wooden knock with a short decay.",
        "Countable sound evidence. The asset contains exactly one generated event; repeat it with fixed silent gaps.",
        puzzle_safety="procedural_single_event",
        gain=-6.0,
    ),
    _procedural_asset(
        "shared.puzzle.bell.single",
        "Procedural single clear bell",
        "puzzle_sound",
        "single_bell",
        "One isolated synthetic bell strike with a short decay.",
        "Countable sound evidence. The asset contains exactly one generated event; repeat it with fixed silent gaps.",
        puzzle_safety="procedural_single_event",
        gain=-6.0,
    ),
    _procedural_asset(
        "shared.puzzle.clock.single",
        "Procedural single clock chime",
        "puzzle_sound",
        "single_clock_chime",
        "One isolated synthetic clock chime; it is a single event, not a time signal.",
        "Countable sound evidence only when the spoken puzzle explains its meaning.",
        puzzle_safety="procedural_single_event",
        gain=-6.0,
    ),
    _procedural_asset(
        "shared.music.soft_transition",
        "Original soft dramatic transition",
        "musical_transition",
        "soft_transition",
        "A short original synthetic transition chord.",
        "A selective scene transition; not a continuous background score.",
        gain=-24.0,
    ),
    _procedural_asset(
        "shared.music.revelation",
        "Original revelation sting",
        "musical_transition",
        "revelation",
        "A short original rising harmonic sting.",
        "A revelation or discovery when supported by the story.",
        gain=-24.0,
    ),
)


CHRISTMAS_ASSETS = (
    _asset(
        "save_santa.sleigh.approach",
        "Sleigh approaching on snow",
        "vehicles",
        "sleigh runners bells snow approach field recording",
        "A sleigh or sled moving across snow with approaching motion.",
        "A distant approach or arrival in a general Christmas adventure; not an authentic Santa recording.",
        ("save_santa",),
        source_query_alternatives=(
            "sled runners moving across snow",
            "sleigh arriving bells winter",
        ),
        loop_suitable=False,
        max_duration=20,
        required_concepts=(("sleigh", "sled"), ("approach", "arrival", "runner", "runners", "moving", "departing")),
        preferred_concepts=(("snow", "winter", "ice"), ("bell", "bells")),
        incompatible_concepts=("automobile", "car", "aircraft", "train"),
    ),
    _asset(
        "save_santa.sleigh.departure",
        "Sleigh departing",
        "vehicles",
        "sleigh runners departing snow bells field recording",
        "A sleigh or sled receding over snow.",
        "A departure transition after a scene; do not use as a continuous bed.",
        ("save_santa",),
        source_query_alternatives=(
            "sled runners departing snow",
            "sleigh receding across snow",
        ),
        max_duration=20,
        required_concepts=(("sleigh", "sled"), ("depart", "receding", "runner", "runners", "moving")),
        preferred_concepts=(("snow", "winter", "ice"),),
        incompatible_concepts=("automobile", "car", "aircraft", "train"),
    ),
    _asset(
        "save_santa.reindeer.calls",
        "Reindeer calls",
        "creature_sounds",
        "reindeer vocalization animal sound recording",
        "Clearly described reindeer vocalizations, if the file source identifies the animal.",
        "A restrained animal detail in a general Christmas setting; never imply a named character is present.",
        ("save_santa",),
        source_query_alternatives=(
            "caribou call reindeer vocalization",
            "rangifer reindeer call",
        ),
        max_duration=12,
        required_concepts=(
            ("reindeer", "rangifer", "caribou"),
            ("vocalization", "vocalisation", "call", "calls", "grunt", "snort", "bellow"),
        ),
        incompatible_concepts=("horse", "goat", "sheep", "elk"),
    ),
    _asset(
        "save_santa.reindeer.hooves",
        "Hooves on packed snow",
        "footsteps",
        "horse hooves snow walking sound recording",
        "Hoofbeats walking or trotting over a snow-like surface.",
        "Reindeer movement only when the story establishes it; source may be a horse and must be described honestly.",
        ("save_santa",),
        source_query_alternatives=(
            "horse hoofbeats packed snow",
            "horse hooves walking winter",
        ),
        max_duration=20,
        required_concepts=(
            ("hoof", "hooves", "hoofbeat", "hoofbeats"),
            ("snow", "winter", "ice", "packed"),
        ),
        preferred_concepts=(("walking", "walk", "trot", "trotting"),),
        incompatible_concepts=(
            "human",
            "person",
            "civilian",
            "footstep",
            "footsteps",
            "sleigh",
            "ski",
        ),
    ),
    _asset(
        "save_santa.snow.footsteps",
        "Footsteps in snow",
        "footsteps",
        "footsteps walking crunchy snow sound recording",
        "Human footsteps crunching across snow.",
        "Outdoor winter movement; not animal hooves or sleigh movement.",
        ("save_santa", "christmas_murder_mystery", "christmas_ghost_story"),
        source_query_alternatives=(
            "boots crunching snow footsteps",
            "walking in snow boots",
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=30,
        required_concepts=(
            ("footstep", "footsteps", "walking", "walk", "boots", "shoes"),
            ("snow", "snowfall", "winter", "ice"),
        ),
        incompatible_concepts=("hoof", "hooves", "horse", "sleigh", "ski", "snowmobile"),
    ),
    _asset(
        "save_santa.winter.wind",
        "Winter wind outdoors",
        "weather",
        "winter wind gust outdoor ambience sound recording",
        "A described outdoor winter wind without intelligible speech.",
        "A brief outdoor transition or quiet bed beneath dialogue.",
        ("save_santa", "christmas_murder_mystery", "christmas_ghost_story"),
        source_query_alternatives=(
            "winter breeze outdoor wind gust",
            "cold winter wind outdoors",
        ),
        required_concepts=(
            ("winter", "snow", "cold weather", "winter weather", "blizzard"),
            ("wind", "breeze", "gust", "howling"),
            ("outdoor", "outside", "exterior", "open air"),
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=60,
    ),
    _asset(
        "save_santa.snowstorm",
        "Snowstorm",
        "weather",
        "blizzard snowstorm wind ambience sound recording",
        "Wind and snowstorm ambience as described by its source.",
        "A bounded storm scene; duck beneath all speech.",
        ("save_santa", "christmas_ghost_story"),
        source_query_alternatives=(
            "blizzard wind snow ambience",
            "snow storm wind outdoors",
        ),
        required_concepts=(
            ("snowstorm", "snow storm", "blizzard"),
            ("snow", "wind", "snowfall", "gust"),
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=60,
    ),
    _asset(
        "save_santa.workshop.ambience",
        "Workshop room tone",
        "ambience",
        "workshop room tone tools ambience sound recording no speech",
        "A workshop interior with the audible activity described by the source.",
        "A brief North Pole workshop bed; do not claim elf voices unless clearly present and licensed.",
        ("save_santa",),
        source_query_alternatives=(
            "workshop room tone interior",
            "quiet workshop room ambience",
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=60,
    ),
    _asset(
        "save_santa.workshop.machinery",
        "Small workshop machinery",
        "machinery",
        "small workshop machine tools mechanism sound recording",
        "A mechanical tool or small machine operating, not a synthesized machinery tone.",
        "A short toy-workshop action; avoid looping if there are distinct starts or stops.",
        ("save_santa",),
        source_query_alternatives=(
            "small workshop machine mechanism",
            "toy workshop machinery working",
        ),
        max_duration=30,
    ),
    _asset(
        "save_santa.workshop.hand_tools",
        "Hand tools at work",
        "machinery",
        "hand tools wood workshop working sound recording",
        "Hand tools working with wood or small objects.",
        "An occasional workshop action between dialogue turns.",
        ("save_santa",),
        source_query_alternatives=(
            "hand tools woodworking workshop",
            "woodworking tools sawing hammering",
        ),
        max_duration=20,
    ),
    _asset(
        "save_santa.fireplace",
        "Fireplace crackling",
        "ambience",
        "fireplace fire crackling sound recording",
        "A natural fire crackle suitable for a warm indoor scene.",
        "A quiet indoor bed, ducked under dialogue and used sparingly.",
        ("save_santa", "christmas_murder_mystery", "christmas_ghost_story"),
        source_query_alternatives=(
            "fireplace crackling hearth fire",
            "wood fire crackling fireplace",
        ),
        required_concepts=(
            ("fireplace", "hearth"),
            ("crackle", "crackling", "popping"),
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=60,
    ),
    _asset(
        "save_santa.cosy_room",
        "Quiet warm interior",
        "ambience",
        "quiet cosy indoor room tone ambience sound recording",
        "A quiet indoor room tone without intelligible speech.",
        "A warm indoor scene where silence would feel unnatural.",
        ("save_santa", "christmas_murder_mystery"),
        source_query_alternatives=(
            "cozy warm indoor room ambience",
            "quiet interior room tone",
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=60,
    ),
    _asset(
        "save_santa.wrapping.paper",
        "Wrapping paper rustle",
        "foley",
        "wrapping paper rustle handling sound recording",
        "Paper being handled or folded, as identified by its source.",
        "A brief gift-wrapping action; do not use as generic footsteps.",
        ("save_santa",),
        source_query_alternatives=(
            "gift wrap paper rustling crinkle",
            "paper crinkling handling",
        ),
        max_duration=12,
    ),
    _asset(
        "save_santa.workshop.door",
        "Workshop door opening",
        "doors",
        "wooden door opening closing latch sound recording",
        "A wooden door moving with its latch or hinge audible.",
        "A workshop entrance or exit; use between spoken lines.",
        ("save_santa",),
        source_query_alternatives=(
            "wooden door workshop open close",
            "door hinge latch opening",
        ),
        max_duration=12,
    ),
    _asset(
        "save_santa.magic.chimes",
        "Gentle magical chimes",
        "musical_transition",
        "small bell chimes sparkle sound recording",
        "A short, clearly described bell-like chime sequence.",
        "A restrained magical transition; not a substitute for dialogue or puzzle evidence.",
        ("save_santa", "christmas_ghost_story"),
        source_query_alternatives=(
            "bells chimes jingling small",
            "small bell chime sound",
        ),
        max_duration=8,
        required_concepts=(("bell", "bells", "chime", "chimes"),),
    ),
    _asset(
        "save_santa.magical.disturbance",
        "Unsettling magical disturbance",
        "character_motif",
        "subtle eerie shimmer bell sound effect recording",
        "A short, nonverbal and non-musical supernatural sound as described by the source.",
        "A brief disturbance only when supported by the story.",
        ("save_santa", "christmas_ghost_story"),
        source_query_alternatives=(
            "eerie magical sound effect subtle",
            "mystical shimmer sound effect",
        ),
        required_concepts=(
            ("eerie", "unsettling", "magical", "supernatural"),
            ("disturbance", "shimmer", "sound effect"),
        ),
        max_duration=8,
    ),
    _asset(
        "save_santa.christmas.bells.field",
        "Recorded sleigh bells",
        "bells",
        "sleigh bells jingling close sound recording",
        "A real recording of bells, if the individual source page identifies them as sleigh bells.",
        "An occasional Christmas detail; not the recognisable recording or music of a commercial work.",
        ("save_santa",),
        source_query_alternatives=(
            "jingle bells jingling close",
            "sleigh bells ringing",
        ),
        max_duration=12,
        required_concepts=(("sleigh bell", "sleigh bells", "jingle bell", "jingle bells"),),
        incompatible_concepts=("carol", "song", "soundtrack", "official theme"),
    ),
    _asset(
        "save_santa.footsteps.workshop",
        "Footsteps on wooden boards",
        "footsteps",
        "footsteps wooden floor walking sound recording",
        "Footsteps on wooden boards.",
        "Movement inside a workshop or manor, distinct from snow, hooves, or pursuit.",
        ("save_santa", "christmas_murder_mystery", "christmas_ghost_story"),
        source_query_alternatives=(
            "footsteps wooden floor walking",
            "boots on wooden boards footsteps",
        ),
        loop_suitable=True,
        overlap="duck_under_dialogue",
        max_duration=30,
        required_concepts=(
            ("footstep", "footsteps", "walking", "walk", "boots", "shoes"),
            ("wood", "wooden", "floor", "board", "boards"),
        ),
        incompatible_concepts=("hoof", "hooves", "horse", "sleigh", "snow"),
    ),
    _asset(
        "save_santa.wind.chimney",
        "Wind at a chimney",
        "weather",
        "wind howling chimney winter sound recording",
        "Wind audible around a chimney or building.",
        "A brief exterior-to-interior transition.",
        ("save_santa", "christmas_ghost_story"),
        source_query_alternatives=(
            "wind around chimney winter building",
            "wind howling at chimney",
        ),
        max_duration=20,
    ),
)

CHRISTMAS_MUSIC_REVIEW = {
    "id": "save_santa.music.original",
    "display_name": "Unverified music source — do not prepare",
    "category": "music",
    "source_kind": "manual_rights_review",
    "source_status": "awaiting_composition_and_recording_rights_review",
    "description": "Potential instrumental source; the composition and specific recording both require separate rights verification.",
    "intended_use": "Do not install until both composition rights and recording licence are verified.",
    "themes": ["save_santa"],
    "characters": [],
    "interpretations": [],
    "prohibited_uses": ["Do not prepare from a recording-only licence without composition clearance."],
    "loop_suitable": False,
    "speech_overlap_behavior": "between_dialogue_only",
    "default_gain_db": -24.0,
    "suggested_duration_limits": {"minimum_seconds": 1.0, "maximum_seconds": 120.0},
    "puzzle_safety": "not_verified",
}


SHARED_ASSETS = (
    _asset("shared.footsteps.wood", "Footsteps on wood", "footsteps", "footsteps wooden floor walking sound recording", "Footsteps on a wooden surface.", "Indoor movement; not pursuit unless the scene supports it.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=30),
    _asset("shared.footsteps.gravel", "Footsteps on gravel", "footsteps", "footsteps walking gravel sound recording", "Footsteps across gravel.", "Outdoor movement with a distinct rough surface.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=30),
    _asset("shared.footsteps.concrete", "Footsteps on concrete", "footsteps", "footsteps walking concrete corridor sound recording", "Footsteps on a hard concrete surface.", "Industrial or institutional movement; not a character-specific motif.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=30),
    _asset("shared.footsteps.running", "Running footsteps", "footsteps", "person running footsteps sound recording", "A person running, with no identifiable dialogue.", "A short urgent action cue; do not loop under speech.", (), max_duration=15),
    _asset("shared.door.wood_open", "Wooden door opening", "doors", "wooden door creaking opening sound recording", "A wooden door opening with hinge and latch detail.", "A single entrance or exit.", (), max_duration=15),
    _asset("shared.door.metal", "Metal door movement", "doors", "heavy metal door opening closing sound recording", "A heavy metal door opening or closing.", "A security or industrial door, not a named franchise sound.", (), max_duration=15),
    _asset("shared.lock.keys", "Keys and lock", "foley", "keys lock unlocking door sound recording", "Keys or a lock being operated.", "A brief action; do not imply a particular key or solution.", (), max_duration=10),
    _asset("shared.clock.ticking", "Clock ticking", "ambience", "mechanical clock ticking sound recording", "Steady mechanical clock ticks.", "Use as restrained atmosphere; do not encode a precise time without a clear puzzle contract.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.rain.window", "Rain against a window", "weather", "rain hitting window glass sound recording", "Rain striking a window or nearby surface.", "An indoor weather bed, ducked under dialogue.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.wind.trees", "Wind through trees", "weather", "wind trees leaves outdoor ambience sound recording", "Wind moving through trees or leaves.", "A quiet outdoor bed.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.thunder.distant", "Distant thunder", "weather", "distant thunder rumble sound recording", "A distant thunder rumble.", "A brief weather transition, not continuous music.", (), max_duration=20),
    _asset("shared.fireplace.natural", "Natural fireplace", "ambience", "fireplace wood crackling sound recording", "A natural wood fire crackle.", "Quiet interior ambience.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.train.interior", "Train interior", "vehicles", "train carriage interior rail ambience sound recording", "Interior rail movement and carriage ambience.", "A period or modern train scene according to its actual sound.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.train.passing", "Train passing", "vehicles", "train passing by sound recording", "A train passing at a distance.", "A brief exterior transition.", (), max_duration=30),
    _asset("shared.ship.rigging", "Ship and rigging", "vehicles", "ship rigging creaking water ambience sound recording", "A ship's rigging or hull movement over water.", "Maritime ambience; not a commercial soundtrack.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.water.drops", "Water dripping", "ambience", "water dripping cave room sound recording", "Distinct water drops in an indoor or cavernous space.", "A restrained environmental texture.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=45),
    _asset("shared.radio.tuning", "Radio tuning", "radio_telephone", "radio tuning static dial sound recording", "A radio being tuned, with static or station noise.", "A short transition; do not imply a decodable transmission.", (), max_duration=12),
    _asset(
        "shared.telephone.rotary",
        "Rotary telephone",
        "radio_telephone",
        "rotary telephone dial ring sound recording",
        "A rotary-style telephone dial or ring as described by its source; "
        "recording date and historical authenticity are not verified.",
        "A generic rotary telephone action; do not claim historical authenticity "
        "or a date unless independently verified.",
        (),
        max_duration=15,
        required_concepts=(
            ("rotary", "crank"),
            ("telephone", "phone"),
            ("dial", "ring", "ringing"),
        ),
        incompatible_concepts=(
            "mobile",
            "cellphone",
            "smartphone",
            "touch tone",
            "touch-tone",
            "dtmf",
            "digital ringtone",
        ),
    ),
    _asset("shared.machine.motor", "Small electric motor", "machinery", "small electric motor machine operating sound recording", "A small motor running or starting.", "A machinery action between spoken lines.", (), max_duration=20),
    _asset("shared.laboratory.equipment", "Laboratory equipment", "machinery", "laboratory equipment machine operating sound recording", "A real mechanical or electrical laboratory device.", "Scientific setting; do not imply a specific device not described by source.", (), max_duration=30),
    _asset("shared.cat.movement", "Cat movement", "creature_sounds", "cat walking purring meowing sound recording", "Cat movement or vocalization, according to source details.", "Only use for a cat that is present in the scene.", (), max_duration=15),
    _asset("shared.horse.hooves", "Horse hooves", "creature_sounds", "horse walking trotting hooves sound recording", "Horse hoofbeats on a stated surface.", "Horse-drawn transport or a horse present in the scene.", (), max_duration=20),
    _asset("shared.birds.dawn", "Birds outdoors", "ambience", "birds dawn countryside ambience sound recording", "Outdoor birds as identified by source.", "A light rural or garden bed.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.crowd.distant", "Distant crowd", "ambience", "distant crowd room ambience sound recording no intelligible speech", "Distant crowd murmur with no intelligible words.", "A public place bed only; not a specific location or historical event.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.city.street", "City street ambience", "ambience", "city street traffic ambience sound recording no speech", "Street traffic and city room tone.", "An urban exterior bed.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
    _asset("shared.rural.night", "Rural night ambience", "ambience", "rural night insects ambience sound recording", "A rural night environment, as described by source.", "A quiet countryside bed.", (), loop_suitable=True, overlap="duck_under_dialogue", max_duration=60),
)


def _slug(value):
    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug[:48] or "sound"


def _category_for_tag(tag):
    text = tag.casefold()
    if any(word in text for word in ("footstep", "walking", "boots", "paws")):
        return "footsteps"
    if any(word in text for word in ("door", "hinge", "lock")):
        return "doors"
    if any(word in text for word in ("bell", "chime")):
        return "bells"
    if any(word in text for word in ("music", "organ", "jazz", "musical")):
        return "music"
    if any(word in text for word in ("radio", "telephone", "telegraph", "morse", "wireless")):
        return "radio_telephone"
    if any(word in text for word in ("wind", "rain", "storm", "weather", "snow", "sea", "water")):
        return "weather"
    if any(word in text for word in ("machine", "machinery", "equipment", "elevator", "industrial", "engine")):
        return "machinery"
    if any(word in text for word in ("horse", "ship", "train", "vehicle", "transport", "sleigh")):
        return "vehicles"
    return "ambience"


def theme_collection_assets(theme_id, profile):
    """Generate bounded, curated search entries from an approved theme sound Bible."""
    sound_design = profile.get("sound_design", {})
    tags = sound_design.get("reference_tags", [])
    entries = []
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or tag.casefold() == "deliberate silence":
            continue
        query = f"{tag.strip()} field recording sound effect"
        category = _category_for_tag(tag)
        entries.append(
            _asset(
                f"{theme_id}.audio.{_slug(tag)}",
                f"{profile.get('display_name', theme_id)} — {tag.title()}",
                category,
                query,
                f"A source-described recording related to {tag.strip()}.",
                f"Use only when the scene calls for {tag.strip()}; the recording is generic and is not an authentic franchise asset.",
                (theme_id,),
                max_duration=60 if category == "ambience" else 30,
                loop_suitable=category in {"ambience", "weather"},
                overlap="duck_under_dialogue" if category in {"ambience", "weather"} else "between_dialogue_only",
                required_concepts=tuple(
                    (word, f"{word}s")
                    for word in re.findall(r"[a-z0-9]+", tag.casefold())
                    if len(word) > 2
                ),
            )
        )
    if theme_id == "resident_evil":
        interpretations = (
            "resident_evil_1",
            "resident_evil_2",
            "resident_evil_3",
            "resident_evil_4",
            "resident_evil_other_game",
        )
        entries.extend(
            (
                _asset(
                    "resident_evil.human.footsteps",
                    "Ordinary human footsteps",
                    "footsteps",
                    "ordinary human walking footsteps indoor hard floor field recording",
                    "Measured human footsteps on a hard indoor floor, without combat or heavy equipment.",
                    "Ordinary human movement only; not military boots, zombies, Mr. X, or Nemesis.",
                    ("resident_evil",),
                    interpretations=interpretations,
                    prohibited_uses=(
                        "Do not use for military boots, zombie shuffles, Mr. X, or Nemesis.",
                    ),
                    max_duration=30,
                    required_concepts=(
                        ("human", "person", "civilian", "footstep", "footsteps", "walking", "boots", "shoes"),
                        ("walking", "walk", "steps", "footstep", "footsteps"),
                    ),
                    incompatible_concepts=(
                        "military",
                        "combat",
                        "dragging",
                        "shuffling",
                        "pursuit",
                        "running",
                        "hoof",
                        "hooves",
                        "hoofbeat",
                        "hoofbeats",
                        "animal",
                        "horse",
                        "deer",
                        "reindeer",
                    ),
                ),
                _asset(
                    "resident_evil.military.boots",
                    "Military boots on a hard surface",
                    "footsteps",
                    "military boots walking hard floor field recording",
                    "Heavy bootsteps with a regular military cadence on a hard surface.",
                    "Military personnel only when established by the scene; not ordinary human movement or a monster pursuit.",
                    ("resident_evil",),
                    interpretations=interpretations,
                    prohibited_uses=(
                        "Do not use for ordinary civilians, zombie shuffling, Mr. X, or Nemesis.",
                    ),
                    max_duration=30,
                    required_concepts=(
                        ("military", "army", "soldier", "tactical"),
                        ("boot", "boots", "footstep", "footsteps", "march", "marching"),
                    ),
                    incompatible_concepts=("civilian", "zombie", "shuffling", "dragging", "approaching", "pursuit"),
                ),
                _asset(
                    "resident_evil.zombie.shuffle",
                    "Irregular dragging shuffle",
                    "footsteps",
                    "irregular shuffling dragging footsteps sound effect recording",
                    "Irregular dragging and shuffling footsteps; the source is a generic recording, not an authentic creature sound.",
                    "Nearby zombies only when established in the scene; never use for ordinary human movement.",
                    ("resident_evil",),
                    interpretations=interpretations,
                    prohibited_uses=(
                        "Do not use for ordinary people, military boots, Mr. X, or Nemesis.",
                    ),
                    max_duration=30,
                    required_concepts=(
                        ("shuffle", "shuffling", "shamble", "shambling", "dragging"),
                        ("footstep", "footsteps", "feet", "walking"),
                    ),
                    incompatible_concepts=("military", "running", "pursuit", "approaching"),
                ),
                _asset(
                    "resident_evil.mrx.footsteps",
                    "Mr. X approaching footsteps",
                    "footsteps",
                    "slow heavy deliberate boots approaching along corridor footsteps recording",
                    "Slow, heavy, deliberate boots approaching along a corridor.",
                    "Mr. X approaching or pursuing in Resident Evil 2 only; not ordinary movement or Nemesis.",
                    ("resident_evil",),
                    characters=("mr_x_game",),
                    interpretations=("resident_evil_2",),
                    prohibited_uses=(
                        "Do not use for ordinary humans, military movement, zombies, or Nemesis.",
                    ),
                    max_duration=15,
                    required_concepts=(
                        ("heavy", "slow", "deliberate", "measured"),
                        ("approach", "approaching", "advance", "advancing"),
                        ("boot", "boots", "footstep", "footsteps", "corridor"),
                    ),
                    incompatible_concepts=("zombie", "military", "running", "sprint", "aggressive", "pursuit"),
                ),
                _asset(
                    "resident_evil.nemesis.footsteps",
                    "Nemesis pursuit footsteps",
                    "footsteps",
                    "fast aggressive heavy boots running pursuit footsteps recording",
                    "Heavy, aggressive, faster movement with an uneven running cadence.",
                    "Nemesis pursuit in Resident Evil 3 only; not ordinary movement or Mr. X.",
                    ("resident_evil",),
                    characters=("nemesis_game",),
                    interpretations=("resident_evil_3",),
                    prohibited_uses=(
                        "Do not use for ordinary humans, military movement, zombies, or Mr. X.",
                    ),
                    max_duration=15,
                    required_concepts=(
                        ("aggressive", "pursuit", "chase", "running", "sprinting"),
                        ("heavy", "boot", "boots", "footstep", "footsteps"),
                    ),
                    incompatible_concepts=("slow", "deliberate", "shuffle", "military", "march"),
                ),
                _asset(
                    "resident_evil.lab.alarm",
                    "Electronic laboratory emergency alarm",
                    "machinery",
                    "electronic laboratory emergency alarm sound recording",
                    "An electronic emergency alarm in a laboratory environment.",
                    "Security breaches or containment failures only when established by the scene.",
                    ("resident_evil",),
                    interpretations=interpretations,
                    prohibited_uses=(
                        "Do not use as a generic telephone, vehicle, or household alarm.",
                    ),
                    max_duration=20,
                ),
            )
        )
    return tuple(entries)


THEME_GROUPS = {
    "haunted_mansion_hotel": ("gothic_haunted_mansion", "haunted_hotel_1930s"),
    "silent_hill_resident_evil": ("silent_hill", "resident_evil"),
    "detectives_period_adventures": (
        "murdoch_mysteries",
        "victorian_sherlock_holmes",
        "agatha_christie_whodunnit",
    ),
    "fog_and_wartime_wireless": (
        "ghost_ship_pirates_the_fog",
        "wartime_coastal_wireless_1940s",
    ),
}


def collection_manifest():
    """Build collections for shared priorities and every approved theme."""
    collections = {
        "christmas_essentials": {
            "id": "christmas_essentials",
            "manifest_version": COLLECTION_MANIFEST_VERSION,
            "name": "Christmas Essentials",
            "description": "General Christmas and winter effects; does not prepare or reveal any adventure.",
            "assets": (
                *CHRISTMAS_ASSETS,
                *CHRISTMAS_PROCEDURAL_ASSETS,
                *CHRISTMAS_LYRIA_MUSIC,
                CHRISTMAS_MUSIC_REVIEW,
            ),
            "existing_asset_ids": (
                "save_santa.sleigh_bells",
                "save_santa.opening_signature",
                "christmas_ghost_story.winter_wind",
                "shared.knocks",
                "shared.bell.clear",
                "shared.clock.chime",
                "shared.rain.soft",
                "shared.wind.thunder",
                "shared.door.creak",
                "shared.music.suspense_sting",
                "shared.music.closing_resolution",
            ),
            "theme_ids": (
                "save_santa",
                "christmas_murder_mystery",
                "christmas_ghost_story",
            ),
            "priority": 1,
        },
        "shared_audio_essentials": {
            "id": "shared_audio_essentials",
            "manifest_version": COLLECTION_MANIFEST_VERSION,
            "name": "Shared Audio Essentials",
            "description": "Reusable environmental recordings that can support every theme.",
            "assets": (*SHARED_ASSETS, *SHARED_PROCEDURAL_ASSETS),
            "existing_asset_ids": (
                "shared.knocks",
                "shared.bell.clear",
                "shared.clock.chime",
                "shared.footsteps.heavy",
                "shared.door.creak",
                "shared.rain.soft",
                "shared.wind.thunder",
                "shared.radio.static",
                "shared.telephone.interference",
                "shared.music.suspense_sting",
                "shared.music.closing_resolution",
            ),
            "theme_ids": (),
            "priority": 3,
        },
    }
    theme_assets = {}
    for theme_id, profile in creative_resources.THEME_PROFILES.items():
        theme_assets[theme_id] = theme_collection_assets(theme_id, profile)
        collections[f"theme.{theme_id}"] = {
            "id": f"theme.{theme_id}",
            "manifest_version": COLLECTION_MANIFEST_VERSION,
            "name": f"{profile.get('display_name', theme_id)} collection",
            "description": (
                "A curated source manifest derived from this approved theme's "
                "sound direction; source licences are verified before download."
            ),
            "assets": theme_assets[theme_id],
            "existing_asset_ids": (),
            "theme_ids": (theme_id,),
            "priority": 9,
        }
    for group_id, members in THEME_GROUPS.items():
        group_assets = tuple(
            asset
            for theme_id in members
            for asset in theme_assets.get(theme_id, ())
        )
        collections[group_id] = {
            "id": group_id,
            "manifest_version": COLLECTION_MANIFEST_VERSION,
            "name": {
                "haunted_mansion_hotel": "Haunted Mansion and Haunted Hotel",
                "silent_hill_resident_evil": "Silent Hill and Resident Evil",
                "detectives_period_adventures": "Detectives and Period Adventures",
                "fog_and_wartime_wireless": "The Fog and Wartime Coastal Wireless",
            }[group_id],
            "description": "A grouped, independently installable theme collection.",
            "assets": group_assets,
            "existing_asset_ids": (),
            "theme_ids": members,
            "priority": 4,
        }
    prioritized = {
        "save_santa",
        "christmas_murder_mystery",
        "christmas_ghost_story",
        *sum(THEME_GROUPS.values(), ()),
    }
    remaining = tuple(
        asset
        for theme_id, assets in theme_assets.items()
        if theme_id not in prioritized
        for asset in assets
    )
    collections["remaining_themes"] = {
        "id": "remaining_themes",
        "manifest_version": COLLECTION_MANIFEST_VERSION,
        "name": "Remaining Theme Collections",
        "description": "All approved themes not represented by a priority group above.",
        "assets": remaining,
        "existing_asset_ids": (),
        "theme_ids": tuple(
            theme_id for theme_id in theme_assets if theme_id not in prioritized
        ),
        "priority": 10,
    }
    return collections


__all__ = [
    "CHRISTMAS_ASSETS",
    "CHRISTMAS_LYRIA_MUSIC",
    "CHRISTMAS_MUSIC_REVIEW",
    "CHRISTMAS_PROCEDURAL_ASSETS",
    "COLLECTION_MANIFEST_VERSION",
    "OPERATOR_SPEECH_MESSAGES",
    "SHARED_ASSETS",
    "SHARED_PROCEDURAL_ASSETS",
    "THEME_GROUPS",
    "collection_manifest",
    "operator_phrase_manifest",
    "theme_collection_assets",
]
