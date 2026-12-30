"""Fixed socket centres for the five pages of the Augment stash tab at 1440p."""

# These pairs have indistinguishable artwork. Only the dedicated slot
# on the Kalguuran page identifies which member of a pair is present.
SHARED_ART = {
    "ancient-rune-of-extraction": "ancient-rune-of-splinters",
    "ancient-rune-of-blades": "ancient-rune-of-dueling",
    "ancient-rune-of-mechanism": "ancient-rune-of-the-titan",
}
SHARED_IDS = frozenset(SHARED_ART) | frozenset(SHARED_ART.values())


def _row(x, *keys):
    return tuple((x + 90 * col, key) for col, key in enumerate(keys))


def _tiers(x, *families):
    return tuple((x + 279 * group + 81 * col, tier + family + "-rune")
                 for group, family in enumerate(families)
                 for col, tier in enumerate(("lesser-", "", "greater-")))


_ANIMAL_IDOLS = ("stag-idol", "rabbit-idol", "fox-idol", "panther-idol", "stoat-idol", "hawk-idol")
# Adding Bat Idol re-centred all six existing sockets by half a slot.
LEGACY_IDOL_ROW = (490, _row(219, *_ANIMAL_IDOLS))
IDOL_ROW = (490, _row(174, *_ANIMAL_IDOLS, "bat-idol"))


AUGMENT_ROWS = {
    "runes": (
        (351, _tiers(84, "desert", "glacial", "storm")),
        (441, _tiers(84, "iron", "body", "mind")),
        (531, _tiers(84, "rebirth", "inspiration", "stone")),
        (621, _tiers(84, "robust", "adept", "resolve")),
        (711, _tiers(223, "ward", "charging")),
        (819, _row(84, "greater-rune-of-leadership", "greater-rune-of-tithing",
                       "greater-rune-of-alacrity", "greater-rune-of-nobility") +
              _row(624, "farruls-rune-of-the-hunt", "thane-myrks-rune-of-summer",
                        "lady-hestras-rune-of-winter")),
        (909, _row(84, "thane-lelds-rune-of-spring", "fenumus-rune-of-agony",
                       "thane-girts-rune-of-wildness", "hedgewitch-assandras-rune-of-wisdom",
                       "saqawals-rune-of-the-sky", "the-greatwolfs-rune-of-willpower",
                       "craiceanns-rune-of-recovery", "craiceanns-rune-of-warding",
                       "countess-seskes-rune-of-archery")),
        (999, _row(84, "saqawals-rune-of-erosion", "saqawals-rune-of-memory",
                       "the-greatwolfs-rune-of-claws", "courtesan-mannans-rune-of-cruelty",
                       "thane-grannells-rune-of-mastery", "fenumus-rune-of-spinning",
                       "fenumus-rune-of-draining", "farruls-rune-of-grace",
                       "farruls-rune-of-the-chase")),
    ),
    "kalguuran": (
        (351, _row(84, "warding-rune-of-reinforcement", "warding-rune-of-protection",
                       "warding-rune-of-disintegration", "warding-rune-of-symbiosis",
                       "warding-rune-of-stability", "warding-rune-of-glancing",
                       "warding-rune-of-armature", "warding-rune-of-obsession",
                       "warding-rune-of-equinox")),
        (441, _row(84, "warding-rune-of-desperation", "warding-rune-of-courage",
                       "warding-rune-of-nourishment", "warding-rune-of-heart",
                       "warding-rune-of-annihilation", "warding-rune-of-salvaging") +
              _row(669, "warding-rune-of-bodyguards", "warding-rune-of-hollowing")),
        (540, _row(84, "ancient-rune-of-splinters", "ancient-rune-of-dueling",
                       "ancient-rune-of-the-titan", "ancient-rune-of-shattering",
                       "ancient-rune-of-prowess", "ancient-rune-of-control",
                       "ancient-rune-of-discovery", "ancient-rune-of-decay",
                       "ancient-rune-of-witchcraft")),
        (630, _row(84, "ancient-rune-of-the-horde", "ancient-rune-of-animosity",
                       "ancient-rune-of-detonation", "ancient-rune-of-retaliation",
                       "ancient-rune-of-extraction", "ancient-rune-of-blades",
                       "ancient-rune-of-mechanism")),
        (720, _row(84, "rune-of-vitality", "rune-of-the-hunt", "rune-of-acrobatics",
                       "rune-of-culmination", "rune-of-renown", "rune-of-accumulation",
                       "rune-of-foundations", "rune-of-the-prism", "rune-of-the-blossom")),
        (810, _row(84, "rune-of-consistency", "rune-of-reach", "rune-of-vital-flame",
                       "rune-of-confrontation")),
        (909, _row(174, "passion-of-aldur", "breath-of-aldur", "ire-of-aldur",
                        "betrayal-of-aldur", "serles-triumph", "cadigans-epiphany",
                        "astrids-creativity")),
        (999, _row(84, "uhtreds-sidereus", "kolrs-hunt", "voranas-carnage", "thruds-might",
                       "medveds-tending", "katlas-gloom", "masterwork-rune") +
              _row(804, "aldurs-legacy")),
    ),
    "soulcores": (
        (364, _row(129, "soul-core-of-topotante", "soul-core-of-tacati", "soul-core-of-opiloti",
                        "soul-core-of-jiquani", "soul-core-of-zalatl", "soul-core-of-citaqualotl",
                        "soul-core-of-puhuarte", "soul-core-of-tzamoto")),
        (454, _row(129, "soul-core-of-xopec", "soul-core-of-quipolatl", "soul-core-of-ticaba",
                        "soul-core-of-atmohua", "soul-core-of-cholotl", "soul-core-of-zantipi",
                        "soul-core-of-azcapa", "soul-core-of-vizoma")),
        (571, _row(129, "atmohuas-soul-core-of-retreat", "hayoxis-soul-core-of-heatproofing",
                        "zalatls-soul-core-of-insulation", "topotantes-soul-core-of-dampening",
                        "cholotls-soul-core-of-war", "quipolatls-soul-core-of-flow",
                        "tzamotos-soul-core-of-ferocity", "uromotis-soul-core-of-attenuation")),
        (661, _row(174, "opilotis-soul-core-of-assault", "guatelitzis-soul-core-of-endurance",
                        "xopecs-soul-core-of-power", "estazuntis-soul-core-of-convalescence",
                        "tacatis-soul-core-of-affliction", "xipocados-soul-core-of-dominion",
                        "citaqualotls-soul-core-of-foulness")),
        (778, _row(174, "jiquanis-soul-core-of-automation", "jiquanis-soul-core-of-malediction",
                        "jiquanis-soul-core-of-targeting", "jiquanis-soul-core-of-rallying",
                        "jiquanis-soul-core-of-radiance", "jiquanis-soul-core-of-severing",
                        "jiquanis-soul-core-of-rippling")),
        (868, _row(219, "jiquanis-soul-core-of-quaking", "jiquanis-soul-core-of-munitions",
                        "jiquanis-soul-core-of-snares", "jiquanis-soul-core-of-abundance",
                        "jiquanis-soul-core-of-squalls", "jiquanis-soul-core-of-thundering")),
        (985, _row(309, "atziris-soul-core-of-devotion", "atziris-soul-core-of-vitality",
                        "atziris-soul-core-of-alacrity", "atziris-soul-core-of-inoculation")),
    ),
    "idols": (
        (381, _row(129, "snake-idol", "primate-idol", "owl-idol", "cat-idol", "wolf-idol",
                        "boar-idol", "bear-idol", "ox-idol")),
        IDOL_ROW,
        (643, _row(174, "idol-of-sirrius", "idol-of-thruldana", "idol-of-grold", "idol-of-eeshta",
                        "idol-of-egrin", "idol-of-maxarius", "idol-of-ralakesh")),
        (796, _row(174, "idol-of-greust", "idol-of-yeena", "idol-of-eramir", "idol-of-oak",
                        "idol-of-alira", "idol-of-kraityn", "idol-of-silk")),
        (949, _row(354, "idol-of-the-sycophant", "idol-of-the-martyr", "idol-of-the-pharisee")),
    ),
    "ancient": (
        (369, _row(309, "amanamus-gaze", "tecrods-gaze", "kurgals-gaze", "ulamans-gaze")),
        (522, _row(309, "guatelitzis-thesis", "citaqualotls-thesis", "jiquanis-thesis",
                        "quipolatls-thesis")),
        (675, _row(444, "raven-touched-shard")),
        (828, _row(309, "emergent-vigour", "emergent-possibility", "emergent-protection",
                        "emergent-instinct")),
        (981, _row(309, "carved-cunning", "carved-majesty", "carved-mischief", "carved-tenacity")),
    ),
}
GAZES = frozenset(key for _, key in AUGMENT_ROWS["ancient"][0][1])
