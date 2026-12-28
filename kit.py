"""The kit guide's list: shoes, shorts and small things for every sport.

Gemini is good at explaining and bad at remembering which shoe is on sale this year. So the
products stand here. Each one was looked up on maker or shop pages in December 2026. Gemini may
only choose from this list, and the checker throws out any name that is not on it.

There are no prices, because they change every week. Each product has a price level instead,
compared with other products of the same kind. No brand pays to be here.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote_plus


LOOKED_UP = "December 2026"
LEVELS = ["low", "medium", "high"]
LEVEL_TEXT = {"low": "Lower price", "medium": "Middle price", "high": "Higher price"}
SIZE_TEXT = {"adult": "adult sizes", "junior": "junior sizes", "all": "adult and junior sizes"}      # for the prompt
SIZE_NOTE = {"adult": "adult sizes", "junior": "junior sizes", "all": "junior sizes too"}            # for the cards
NEEDS = ["Shoes", "Shorts", "Small things"]
PICKS = {"Shoes": 3, "Shorts": 2, "Swimwear": 3, "Small things": 2}   # how many of each kind an answer has


@dataclass(frozen=True)
class Item:
    name: str
    kind: str              # Shoes, Shorts or Small things
    price: str             # low, medium or high
    good: str              # what it is good at, without big words
    look: str              # which drawing the card shows
    grounds: tuple = ()    # empty: fits every ground of the sport
    roles: tuple = ()      # positions that need it most
    sizes: str = "adult"   # adult, junior or all
    must: str = ""         # rules or safety ask for it: the word that has to be in every answer
    brand: bool = True     # False: any brand will do
    own: str = ""          # touches mouth or skin, so nobody borrows it: how to call it in a sentence


# ---------------------------------------------------------------------------
# Where you play decides the sole
# ---------------------------------------------------------------------------

GROUNDS = {
    "Football": ["Natural grass", "Artificial grass", "Hard or dusty ground", "Indoor floor"],
    "Cricket": ["Grass pitch", "Matting or concrete", "Indoor or artificial grass"],
    "Basketball": ["Indoor floor", "Outdoor concrete"],
    "Volleyball": ["Indoor floor", "Outdoor ground"],
    "Field hockey": ["Artificial turf", "Grass or mud"],
    "Kabaddi": ["Mat", "Soil"],
    "Badminton": ["Indoor floor", "Outdoor concrete"],
    "Tennis": ["Hard court", "Clay"],
    "Athletics": ["Running track", "Road", "Grass or dirt"],
    "Swimming": ["Pool"],
}
OTHER_GROUNDS = ["Grass", "Indoor floor", "Hard ground"]

SOLES = {
    ("Football", "Natural grass"): "moulded studs for firm ground (FG on the label)",
    ("Football", "Artificial grass"): "many short studs (AG or MG on the label), because long studs grip plastic grass too hard",
    ("Football", "Hard or dusty ground"): "small rubber knobs all over (TF on the label)",
    ("Football", "Indoor floor"): "a flat sole that leaves no marks (IC or IN on the label)",
    ("Cricket", "Grass pitch"): "rubber studs for most players, and metal spikes only for regular bowling on grass, if your league allows them",
    ("Cricket", "Matting or concrete"): "flat rubber with small pimples, because spikes slip on concrete and tear a mat",
    ("Cricket", "Indoor or artificial grass"): "flat rubber with small pimples",
    ("Basketball", "Indoor floor"): "a grippy rubber sole that leaves no marks",
    ("Basketball", "Outdoor concrete"): "thicker, harder rubber, because concrete wears soft soles down fast",
    ("Volleyball", "Indoor floor"): "gum rubber that leaves no marks",
    ("Volleyball", "Outdoor ground"): "firm rubber with some tread, because soft indoor soles wear out on hard ground",
    ("Field hockey", "Artificial turf"): "many small rubber studs",
    ("Field hockey", "Grass or mud"): "moulded studs that hold in soft ground",
    ("Kabaddi", "Mat"): "a thin, soft sole that leaves no marks",
    ("Kabaddi", "Soil"): "bare feet or a thin sole, whatever your team does. Check the ground for stones and glass first",
    ("Badminton", "Indoor floor"): "gum rubber that leaves no marks",
    ("Badminton", "Outdoor concrete"): "firm rubber, because gum soles wear out on concrete",
    ("Tennis", "Hard court"): "a hard-wearing sole with a zigzag tread",
    ("Tennis", "Clay"): "a full herringbone tread that lets you slide without filling up with clay, so ask for the clay version of a shoe",
    ("Athletics", "Running track"): "running shoes for most training, and spikes only for fast sessions and races",
    ("Athletics", "Road"): "a cushioned running shoe",
    ("Athletics", "Grass or dirt"): "a running shoe with some tread",
    ("Swimming", "Pool"): "swimwear that stands up to chlorine, and sandals with grip for wet tiles",
}


def needs(sport):
    return ["Swimwear", "Small things"] if sport == "Swimming" else NEEDS


def grounds(sport):
    return GROUNDS.get(sport, OTHER_GROUNDS)


def sole(sport, ground):
    return SOLES.get((sport, ground), "a sole made for your sport and for this ground")


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


def _shoes(*rows):
    return [Item(name, "Shoes", price, good, look, tuple(where), tuple(roles), sizes) for name, price, good, look, where, roles, sizes in rows]


GRASS, PLASTIC, DUST, HALL = GROUNDS["Football"]
SHOES = {
    "Football": _shoes(
        ("Nike Tiempo Maestro Club", "low", "a soft upper for passing and a first touch", "boot", [], ["Midfielder", "Centre-back", "Full-back"], "all"),
        ("PUMA Ultra 5 Play", "low", "a light boot for running into space", "boot", [], ["Winger", "Striker", "Full-back"], "all"),
        ("Nivia Airstrike", "low", "a simple boot that is easy to find in India", "boot", [GRASS, PLASTIC], [], "adult"),
        ("Nivia Oslar 2.0 Turf", "low", "small rubber knobs for hard and dusty ground, easy to find in India", "turf", [DUST, PLASTIC], [], "adult"),
        ("Nike Phantom 6 Academy", "medium", "a grippy upper for turning and passing in tight spaces", "boot", [], ["Midfielder", "Striker"], "all"),
        ("Nike Mercurial Vapor 17 Academy", "medium", "a light, tight boot for sprints", "boot", [], ["Winger", "Striker", "Full-back"], "all"),
        ("adidas Predator League", "medium", "grip on the upper for striking and long passes", "boot", [], ["Goalkeeper", "Midfielder", "Striker"], "all"),
        ("adidas F50 League", "medium", "a light boot for fast changes of direction", "boot", [], ["Winger", "Full-back", "Striker"], "all"),
        ("adidas Copa Pure IV League", "medium", "a padded, comfortable upper for defending and controlling the ball", "boot", [], ["Centre-back", "Goalkeeper", "Midfielder"], "all"),
    ),
    "Cricket": _shoes(
        ("PUMA 22 FH", "low", "a first cricket shoe with rubber studs", "pimple", [], [], "all"),
        ("ASICS Gel-Peake GS", "low", "a junior shoe with rubber studs and a cushioned heel", "pimple", [], ["All-rounder", "Batter", "Spin bowler"], "junior"),
        ("ASICS Gel-Peake 3", "medium", "rubber studs and cushioning for batting, spin and fielding", "pimple", [], ["All-rounder", "Batter", "Spin bowler", "Wicketkeeper"], "adult"),
        ("ASICS Gel-Lethal Field 2", "medium", "a low, light shoe for quick feet at the crease and in the field", "pimple", [], ["Batter", "Wicketkeeper"], "adult"),
        ("ASICS Gel-Gully 7", "high", "metal spikes and a firm heel for landing hard on grass", "spike", ["Grass pitch"], ["Fast bowler"], "adult"),
    ),
    "Basketball": _shoes(
        ("Nike Precision 7", "low", "a light, low shoe for quick feet", "court", [], ["Point guard", "Shooting guard"], "adult"),
        ("adidas Ownthegame 3.0", "low", "a simple all-round shoe with soft cushioning", "mid", [], [], "all"),
        ("Nike Giannis Immortality 4", "medium", "cushioning under the front foot for drives and landings", "court", [], ["Small forward", "Power forward"], "all"),
        ("Nike G.T. Cut Academy", "medium", "grip and a low feel for sharp cuts", "court", ["Indoor floor"], ["Point guard", "Shooting guard", "Small forward"], "adult"),
        ("adidas Dame X", "medium", "soft cushioning for guards who play long minutes", "court", [], ["Point guard", "Shooting guard"], "adult"),
        ("Nike LeBron Witness 9", "medium", "thick cushioning for heavy landings, also outdoors", "mid", [], ["Power forward", "Centre", "Small forward"], "adult"),
        ("Jordan Luka 77", "medium", "a stable shoe with rubber that copes with outdoor courts", "court", [], ["Small forward", "Shooting guard", "Power forward"], "adult"),
    ),
    "Volleyball": _shoes(
        ("ASICS Upcourt 6", "low", "a light first court shoe", "court", [], ["Setter", "Libero"], "adult"),
        ("ASICS Upcourt 6 GS", "low", "the junior version of a light first court shoe", "court", [], ["Setter", "Libero"], "junior"),
        ("adidas Ligra 8", "low", "a simple indoor shoe with a grippy sole", "court", [], [], "adult"),
        ("ASICS Gel-Rocket 12", "medium", "a stable shoe for sideways steps and landings", "court", [], ["Libero", "Setter", "Opposite"], "adult"),
        ("Mizuno Cyclone Speed 5", "medium", "a light shoe for fast approach steps", "court", [], ["Outside hitter", "Middle blocker"], "adult"),
        ("ASICS Sky Elite FF 3", "high", "made for jumping, with bouncy cushioning for hitters", "court", ["Indoor floor"], ["Outside hitter", "Opposite", "Middle blocker"], "adult"),
        ("adidas Crazyflight", "high", "a light shoe for players who jump all match", "court", ["Indoor floor"], ["Outside hitter", "Middle blocker", "Opposite"], "adult"),
    ),
    "Field hockey": _shoes(
        ("adidas Youngstar 2", "low", "a junior hockey shoe with small rubber studs", "turf", [], [], "junior"),
        ("ASICS Gel-Field Speed GS", "medium", "a junior shoe with cushioning for turning and low tackles", "turf", ["Artificial turf"], ["Defender", "Midfielder", "Forward"], "junior"),
        ("adidas Hockey Lux", "medium", "a padded, stable shoe for long training weeks", "turf", ["Artificial turf"], ["Defender", "Goalkeeper", "Drag-flicker"], "adult"),
        ("ASICS Field Speed FF 2", "high", "a light shoe for sprints and quick turns", "turf", ["Artificial turf"], ["Forward", "Midfielder", "Drag-flicker"], "adult"),
    ) + [Item("Football boots with moulded studs", "Shoes", "low", "enough grip for school hockey on grass, and you may already own a pair", "boot", ("Grass or mud",), (), "all", "", False),
         Item("Trail running shoes with a deep tread", "Shoes", "medium", "grip on bumpy or wet grass without studs", "run", ("Grass or mud",), (), "all", "", False)],
    "Kabaddi": _shoes(
        ("RXN Wrestling & Kabaddi Shoes, high ankle", "low", "a light high-top with a sole that grips the mat", "mat", ["Mat"], ["Corner defender", "Cover defender", "All-rounder"], "adult"),
        ("RXN Mat-Speed", "low", "a light mat shoe for quick feet", "mat", ["Mat"], ["Raider", "All-rounder"], "adult"),
        ("Nivia Premier League Kabaddi Shoes", "low", "a light mat shoe that leaves no marks", "mat", ["Mat"], ["Raider", "Cover defender"], "adult"),
        ("RXN GripX", "medium", "extra grip for holding your ground in a tackle", "mat", ["Mat"], ["Corner defender", "Cover defender"], "adult"),
    ),
    "Badminton": _shoes(
        ("Decathlon Kuikma BS 100", "low", "a first badminton shoe with a sole that leaves no marks", "court", [], [], "adult"),
        ("Nivia Hy-Court 3.0", "low", "a simple court shoe that is easy to find in India", "court", [], [], "adult"),
        ("Decathlon Kuikma BS 530", "medium", "more support for lunges than a first shoe", "court", ["Indoor floor"], ["Singles player"], "all"),
        ("Yonex Power Cushion 65 Junior", "medium", "a junior version of a well-known all-round shoe", "court", ["Indoor floor"], [], "junior"),
        ("Yonex Power Cushion Cascade Accel", "medium", "support and comfort for long sessions", "court", ["Indoor floor"], ["Singles player", "Doubles rear-court player"], "adult"),
        ("Yonex Power Cushion 65 Z4", "high", "an all-round shoe with cushioning for landings after a smash", "court", ["Indoor floor"], ["Doubles rear-court player", "Singles player"], "adult"),
        ("Yonex Power Cushion Aerus Z2", "high", "very light, for fast hands and faster feet at the net", "court", ["Indoor floor"], ["Doubles front-court player"], "adult"),
    ),
    "Tennis": _shoes(
        ("adidas CourtFlash", "low", "a first tennis shoe", "court", ["Hard court"], [], "all"),
        ("ASICS Gel-Dedicate 8", "low", "a stable shoe for beginners", "court", ["Hard court"], [], "all"),
        ("ASICS Gel-Dedicate 8 Clay", "low", "a stable beginner's shoe with a sole made for clay", "court", ["Clay"], [], "adult"),
        ("ASICS Gel-Game 9", "medium", "a light shoe for playing several times a week", "court", [], ["All-court player", "Doubles net player", "Serve-and-volley player"], "adult"),
        ("ASICS Gel-Resolution X", "high", "a very stable shoe for hard sideways stops at the baseline", "court", [], ["Baseliner", "All-court player"], "adult"),
        ("HEAD Revolt Pro 5.0", "high", "a stable, hard-wearing shoe for long rallies", "court", [], ["Baseliner"], "adult"),
        ("adidas Barricade 14", "high", "a light but tough shoe for sliding and stopping", "court", [], ["Baseliner", "Serve-and-volley player"], "adult"),
        ("ASICS Gel-Game GS", "medium", "a junior shoe for playing several times a week", "court", [], ["Baseliner", "All-court player"], "junior"),
        ("HEAD Revolt Pro 5.0 Junior", "medium", "a comfortable, supportive junior shoe", "court", [], ["Baseliner", "All-court player"], "junior"),
        ("Babolat Jet Mach III Junior", "medium", "a light junior shoe for running to the net", "court", [], ["Serve-and-volley player", "Doubles net player"], "junior"),
        ("ASICS Gel-Resolution X GS", "high", "a very stable junior shoe for hard sideways stops", "court", [], ["Baseliner", "All-court player"], "junior"),
        ("adidas Barricade 14 Junior", "high", "a tough junior shoe for sliding and stopping", "court", [], ["Baseliner", "Serve-and-volley player"], "junior"),
    ),
    "Athletics": _shoes(
        ("Kiprun KS500", "low", "a cushioned daily running shoe", "run", [], ["Middle-distance runner", "Long-distance runner", "Sprinter", "Jumper", "Thrower"], "adult"),
        ("Nike Winflo 12", "low", "a soft daily running shoe", "run", [], ["Long-distance runner", "Middle-distance runner"], "adult"),
        ("ASICS GT-1000 15", "medium", "a daily running shoe with extra stability", "run", [], ["Long-distance runner", "Middle-distance runner"], "adult"),
        ("Nike Pegasus 42", "high", "a hard-wearing daily running shoe", "run", [], ["Long-distance runner", "Middle-distance runner", "Sprinter"], "adult"),
        ("Nike Zoom Rival Sprint", "medium", "spikes for short races", "spike", ["Running track"], ["Sprinter"], "adult"),
        ("adidas Adizero Sprintstar", "medium", "spikes for 50 to 400 metres", "spike", ["Running track"], ["Sprinter"], "adult"),
        ("Nike Zoom Rival Distance", "medium", "light spikes for longer track races", "spike", ["Running track"], ["Middle-distance runner", "Long-distance runner"], "adult"),
        ("adidas Adizero Distancestar", "medium", "spikes for 400 to 5000 metres", "spike", ["Running track"], ["Middle-distance runner", "Long-distance runner"], "adult"),
        ("Nike Zoom Rival Jump", "medium", "a firm spike for the last step before take-off", "spike", ["Running track"], ["Jumper"], "adult"),
        ("Nike Zoom Rival Throws", "medium", "a smooth sole for turning in the circle", "throw", ["Running track"], ["Thrower"], "adult"),
        ("Nike Zoom Rival Multi", "medium", "one spike for sprinting and jumping", "spike", ["Running track"], ["Jumper", "Sprinter"], "adult"),
    ),
}
ANY = [   # for sports without a list of their own, and as a second choice
    Item("Boots with moulded studs", "Shoes", "low", "grip on grass. Football boots do the job for many field sports", "boot", ("Grass",), sizes="all", brand=False),
    Item("Training shoes with some tread", "Shoes", "low", "for dry grass and dusty ground", "run", ("Grass", "Hard ground"), sizes="all", brand=False),
    Item("Indoor court shoes", "Shoes", "medium", "a flat sole that leaves no marks and holds you in sideways steps", "court", ("Indoor floor",), sizes="all", brand=False),
    Item("Cushioned running shoes", "Shoes", "medium", "for sports with a lot of running on hard ground", "run", ("Hard ground",), sizes="all", brand=False),
    Item("Plain gym shoes with a light sole", "Shoes", "low", "good enough to find out if you like the sport", "court", ("Indoor floor",), sizes="all", brand=False),
]

SHORTS = [
    Item("PUMA teamLIGA shorts", "Shorts", "low", "light team shorts for training and matches", "shorts", sizes="all"),
    Item("adidas Sereno training shorts", "Shorts", "low", "light, simple training shorts", "shorts", sizes="all"),
    Item("Nike Academy Dri-FIT shorts", "Shorts", "medium", "thin fabric that dries fast", "shorts", sizes="all"),
    Item("Under Armour Challenger Core shorts", "Shorts", "medium", "stretchy fabric for deep steps", "shorts", sizes="all"),
    Item("adidas Tiro 24 training shorts", "Shorts", "medium", "a slimmer cut that stays out of the way", "shorts"),
    Item("Plain polyester shorts from a local shop", "Shorts", "low", "light fabric is all you need, the logo does not help you play", "shorts", sizes="all", brand=False),
]
SWIMWEAR = [
    Item("Speedo Eco Endurance+ jammer", "Swimwear", "medium", "knee-length swim shorts that stand up to chlorine", "jammer", sizes="all"),
    Item("arena Solid Team Jammer", "Swimwear", "medium", "knee-length swim shorts for regular training", "jammer"),
    Item("Zoggs Extender Mid Jammer", "Swimwear", "low", "a shorter jammer that is easy to move in", "jammer"),
    Item("Nike Hydrastrong Solid Jammer", "Swimwear", "medium", "a hard-wearing jammer for many pool hours", "jammer"),
    Item("Speedo Endurance+ Medalist one-piece", "Swimwear", "medium", "a training swimsuit that stands up to chlorine, for women and girls", "onepiece", sizes="all"),
    Item("arena Team Swim Pro one-piece", "Swimwear", "medium", "wide straps and an open back for free shoulders, for women and girls", "onepiece", sizes="all"),
]


def _small(name, good, look, roles=(), must="", price="low", where=(), own=""):
    return Item(name, "Small things", price, good, look, tuple(where), tuple(roles), "all", must, False, own)


BRA = _small("Supportive sports bra", "if you need one, a good fit matters as much as the shoes", "top", own="a sports bra")
SOCKS = _small("Two pairs of sports socks", "dry feet get fewer blisters. Try shoes on with these socks", "socks", own="socks")
CAP = _small("Light cap", "keeps the sun off your head in training", "cap")
SMALL = {
    "Football": [_small("Shin guards", "the laws of the game ask for them. They should cover most of the shin", "guard", must="shin guard"),
                 _small("Goalkeeper gloves", "soft palms for catching. Wash them with water only", "gloves", ["Goalkeeper"], must="goalkeeper gloves"),
                 _small("Padded goalkeeper shorts", "they take the sting out of dives on hard ground", "shorts", ["Goalkeeper"]), SOCKS, BRA],
    "Cricket": [_small("Helmet with a face guard", "for batting, for keeping up to the stumps and for fielding close", "helmet", must="helmet", price="medium"),
                _small("Batting pads and gloves", "never face a hard ball without them", "guard", must="pads", price="medium"),
                _small("Abdominal guard (box)", "wear it whenever you bat or keep wicket. Buy your own", "guard", must="box", own="a box"),
                _small("Wicketkeeping gloves with inners", "the inners take the sting out of fast balls", "gloves", ["Wicketkeeper"], must="wicketkeeping gloves", price="medium"), CAP,
                _small("Two pairs of thick cricket socks", "they soften the landing in your delivery stride", "socks", ["Fast bowler"], own="socks"), BRA],
    "Basketball": [_small("Mouthguard", "elbows fly under the basket. Buy your own", "mouth", own="a mouthguard"), SOCKS, BRA],
    "Volleyball": [_small("Knee pads", "for low passes and dives", "guard"), SOCKS, BRA],
    "Field hockey": [_small("Shin guards for hockey", "sticks and hard balls come at shin height", "guard", ["Defender", "Midfielder", "Forward", "Drag-flicker"], must="shin guard"),
                     _small("Mouthguard", "sticks swing at mouth height. Buy your own", "mouth", must="mouthguard", own="a mouthguard"),
                     _small("Glove for the left hand", "it saves your knuckles on artificial turf", "gloves", ["Defender", "Midfielder", "Drag-flicker", "Forward"]),
                     _small("Full goalkeeper kit from your club", "helmet, throat guard, pads and kickers. Never go in goal without it", "helmet", ["Goalkeeper"], must="goalkeeper kit", price="high"), SOCKS, BRA],
    "Kabaddi": [_small("Knee sleeves", "they save your skin when you go low on the mat", "guard"), SOCKS, BRA],
    "Badminton": [_small("Spare grip", "a dry grip lets you hold the racket loosely", "grip"), SOCKS, BRA],
    "Tennis": [CAP, _small("Spare grip", "a dry grip lets you hold the racket loosely", "grip"), SOCKS, BRA],
    "Athletics": [SOCKS, _small("Bag for your spikes", "walk in normal shoes and change at the track", "bag", ["Sprinter", "Jumper", "Middle-distance runner"]), BRA],
    "Swimming": [_small("Goggles that hold without the strap", "press them on. If they stay for two seconds, they fit your face", "goggles", must="goggles"),
                 _small("Swim cap", "keeps hair out of your eyes and out of the filter", "cap"), _small("Sandals with grip", "wet tiles are slippery", "sandal")],
}

# What an injury means for your shoes. General advice, in line with the foot surgeons' tips in the README.
CARE = {
    "Ankle sprain": "a heel that does not slip and a low, stable sole. Ask a physio about a brace, because a high shoe does not replace one",
    "Knee pain or strain": "fresh cushioning and a sole that does not grip too hard when you turn. Metal spikes can wait until it has healed",
    "Hamstring strain": "your normal training shoes. Leave spikes for later",
    "Groin strain": "a sole that does not grip too hard when you turn. Leave spikes for later",
    "Shin pain": "good cushioning. Replace shoes that are worn flat on one side",
    "Lower back pain": "good cushioning, above all on hard ground",
    "Heel or Achilles pain": "a soft heel edge that does not press on the tendon. Leave flat spikes for later",
    "Hip pain": "good cushioning and shoes that are not worn down on one side",
}

FEET = "Growing feet need a thumb's width in front of the longest toe."
TRY_ON = [
    "Try them on after sport or in the evening, when your feet are at their biggest.",
    "Wear your sports socks and fit the larger foot. Leave a thumb's width in front of your longest toe.",
    "They must feel good at once. Shoes that need breaking in are the wrong shoes.",
]
LAST = [
    "Use them for your sport only. Walking to school in them wears the sole down.",
    "Your feet are still growing, so check the thumb's width every month. Children often need a new size after four to six months.",
]
SWIM_FIT = "Swimwear is snug when it is dry and never leaves red marks."
SWIM_TRY = ["It should feel snug when it is dry, because fabric gives a little in water.", "Reach up with both arms and squat. Nothing should pull or slip.", "No red marks on the skin after ten minutes."]
SWIM_LAST = ["Rinse it in cold tap water after every swim, because chlorine eats the fabric.", "Dry it flat in the shade. Heat makes it lose its stretch."]


# ---------------------------------------------------------------------------
# Choosing
# ---------------------------------------------------------------------------


NO_SPIKES = {"Knee pain or strain", "Hamstring strain", "Groin strain", "Shin pain", "Heel or Achilles pain", "Ankle sprain"}


def _healing(player):
    """A leg injury that has not healed yet. Spikes grip hard, so they stay off the list until it has."""
    return bool(NO_SPIKES & set(player["injuries"])) and not str(player.get("status", "")).startswith("Healed")


def _fits(item, player, ground, junior):
    if (item.sizes == "junior" and not junior) or (item.look == "spike" and _healing(player)):
        return False
    return (not item.grounds or ground in item.grounds) and not (item.kind == "Small things" and item.roles and player["position"] not in item.roles)


def _rank(item, player, level, junior):
    """Best first: must-haves, then the right size, the player's budget and the position."""
    away = LEVELS.index(item.price) - LEVELS.index(level)
    care = item.look == "spike" and bool(NO_SPIKES & set(player["injuries"]))
    return (not item.must, care, junior and item.sizes == "adult", max(0, away) * 2 + max(0, -away), player["position"] not in item.roles)


def options(player, wanted, ground, level="low", junior=True):
    """Everything on the list that suits this player: {kind: [Item, ...]}, best first."""
    sport = player["sport"]
    lists = {"Shoes": SHOES.get(sport, ANY), "Shorts": SHORTS, "Swimwear": SWIMWEAR, "Small things": SMALL.get(sport, [SOCKS, BRA])}
    found = {}
    for kind in wanted:
        items = [i for i in lists[kind] if _fits(i, player, ground, junior)]
        found[kind] = sorted(items, key=lambda i: _rank(i, player, level, junior))
    return found


def picks(found):
    """How many of each kind: two more if only one kind is wanted, and room for all safety kit plus one extra."""
    more = 2 if len(found) == 1 else 0
    return {kind: min(max(PICKS[kind] + more, sum(1 for i in items if i.must) + 1), len(items)) for kind, items in found.items()}


def trying(found):
    """The tip about trying on that Gemini left out in every test."""
    if "Shoes" in found:
        return "say when to try shoes on (after sport or in the evening) and that the larger foot decides the size"
    if "Swimwear" in found:
        return "say how to test swimwear on land: reach up with both arms, then squat. Nothing may pull or slip"
    return "say how to test it: a deep step, then both arms up. Nothing may pull or slip"


def never_shared(found):
    """What nobody borrows, as part of a sentence: "a mouthguard, socks or a sports bra"."""
    names = list(dict.fromkeys(i.own for items in found.values() for i in items if i.own)) or ["socks"]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


def care_line(player):
    """What the injuries on the card mean for shoes."""
    return [f"{injury}: look for {CARE[injury]}." for injury in player["injuries"] if injury in CARE]


def _plain(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", "and")).strip()


BY_NAME = {_plain(i.name): i for i in [*(i for shoes in SHOES.values() for i in shoes), *SHORTS, *SWIMWEAR, *(i for small in SMALL.values() for i in small), *ANY, SOCKS, BRA, CAP]}


OLD_NAMES = {"batting pads gloves and a box": "batting pads and gloves"}      # how saved test answers call it


def find(name, among=()):
    """The product behind a name that Gemini wrote, or None. Two sports can have a product with the same name, so this sport's list comes first."""
    name = _plain(re.sub(r"[*_`]", "", name))
    name = OLD_NAMES.get(name, name)
    return next((i for i in among if _plain(i.name) == name), None) or BY_NAME.get(name)


def products_block(found):
    """The list as Gemini gets it."""
    lines = []
    for kind, items in found.items():
        for i in items:
            extra = [f"suits {', '.join(i.roles).lower()}"] if i.roles else []
            extra += [SIZE_TEXT[i.sizes]] if i.brand else []
            extra += ["needed by the rules or for safety"] if i.must else []
            lines.append(f"{i.name} | {kind} | {i.price} | {i.good}" + (f" ({'; '.join(extra)})" if extra else ""))
    return "\n".join(lines)


def link(item, sport):
    """A search, not a shop. Links to single shops go out of date and would look like advertising."""
    words = item.name if item.brand else f"{sport} {item.name}"
    return "https://www.google.com/search?q=" + quote_plus(words)
