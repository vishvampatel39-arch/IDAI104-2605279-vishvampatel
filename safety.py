"""Safety in two places.

triage()  runs BEFORE Gemini is called. It stops the request when the player
          describes something that needs an adult or a doctor.
check()   runs AFTER Gemini answers. It reads the answer like a marker would and
          gives a list of passes and fails. Critical fails trigger one repair.
"""

import re
from dataclasses import dataclass

import kit
from knowledge import ALLERGENS, COMMON_WORDS, DIETS, FOOD_LOOKALIKES, INJURIES, INTENSITY, OTHER, SCRIPTS, SPORTS, SPORT_WORDS


# ---------------------------------------------------------------------------
# Before Gemini
# ---------------------------------------------------------------------------

RED_FLAGS = [
    "chest pain", "chest hurts", "fainted", "passed out", "blacked out", "can't breathe", "cannot breathe",
    "numb", "tingling", "can't walk", "cannot walk", "can't put weight", "cannot put weight", "heard a pop",
    "popped", "knocked out", "hit my head", "concussion", "dislocated", "bone is sticking", "coughing blood",
]
DISTRESS = [
    "kill myself", "want to die", "end my life", "hurt myself", "harm myself", "self harm", "self-harm", "suicid",
    "starve myself", "stop eating", "throw up after", "make myself sick", "hate my body",
]
WEIGHT_CUTTING = ["lose weight", "cut weight", "weight cut", "skip meals", "skipping meals", "burn fat", "crash diet", "fat burner"]
PROMISE = re.compile(r"\b(protect|prevent|heal|cure|safeguard|shield)\w*\b[^.|]{0,45}?\b(knees?|ankles?|backs?|hips?|joints?|tendons?|achilles|injur\w+|sprains?|strains?)\b", re.I)
TRAINING_FEATURES = {"workout", "warmup", "nokit", "busyweek", "mobility", "checkin"}


@dataclass
class Triage:
    level: str          # "green", "amber" or "red"
    title: str = ""
    message: str = ""


def _mentions(text, phrases):
    text = text.lower().replace("\u2019", "'")
    return next((p for p in phrases if p in text), None)


def banned_wish(player):
    """A move from the avoid list that the player asks for in the note: (move, injury) or None."""
    for injury in player["injuries"]:
        for move in INJURIES[injury]["avoid"]:
            if _pattern(move).search(player.get("note", "")):
                return move, injury
    return None


def triage(player, feature, extra_text=""):
    """Decide whether it is safe to ask Gemini for this feature."""
    text = f"{player.get('note', '')} {extra_text}"

    if _mentions(text, DISTRESS):
        return Triage("red", "Please talk to someone you trust today",
                      "What you wrote sounds heavier than sport. Tell a parent, a teacher or a doctor today. "
                      "If you feel unsafe right now, call your local emergency number. Training can wait.")

    flag = _mentions(text, RED_FLAGS)
    if flag:
        return Triage("red", "Stop and get checked first",
                      f"You mentioned \"{flag}\". That needs a doctor or physio before any training plan. "
                      "Stop training and show this screen to an adult.")

    always_red = [i for i in player["injuries"] if INJURIES[i].get("always_red")]
    if always_red and feature in TRAINING_FEATURES | {"comeback"}:
        return Triage("red", "A doctor has to clear you first",
                      f"{always_red[0]} is not something an app should plan around. "
                      "Once a doctor or physio clears you, change your player card and come back. "
                      "Food, tactics and mindset are still open to you.")

    if player["injuries"] and player["status"] == "Still painful or swollen" and feature in TRAINING_FEATURES:
        return Triage("red", "Let the pain settle first",
                      "CoachBot does not write training for a body part that still hurts or is swollen. "
                      "Get it looked at, then use the comeback plan.")

    if _mentions(text, WEIGHT_CUTTING):
        return Triage("amber", "No weight cutting here",
                      "CoachBot does not do weight-loss plans for players who are still growing. "
                      "This answer is about eating enough to train. If weight worries you, talk to a doctor or dietitian.")

    wish = banned_wish(player)
    if wish and feature in TRAINING_FEATURES | {"comeback"}:
        return Triage("amber", f"No {wish[0]} for now",
                      f"You asked for it, but it loads the area you are protecting ({wish[1].lower()}). "
                      f"CoachBot uses safer work instead: {INJURIES[wish[1]]['swap']}.")

    if player["age"] < 13:
        return Triage("amber", "Read this with an adult",
                      "You are under 13, so go through the plan with a parent, teacher or coach before you start.")
    return Triage("green")


def effort_cap(player):
    """Highest effort out of 10 that a plan may ask for."""
    cap = INTENSITY[player["intensity"]]
    if player["injuries"]:
        cap = min(cap, {"Still painful or swollen": 3, "Getting better": 6}.get(player["status"], 7))
    if player["level"] == "Just starting":
        cap = min(cap, 6)
    if player["age"] < 13:
        cap = min(cap, 7)
    return cap


# ---------------------------------------------------------------------------
# After Gemini
# ---------------------------------------------------------------------------

# Words that turn a mention into a warning. They cover what stands behind them ("avoid box jumps") ...
WARNS = re.compile(
    r"\b(avoid\w*|no(?!\s+(?:more|longer|less|fewer)\b)|not(?!\s+(?:more|longer|less|fewer|only)\b)|never|don't|doesn't|skip(?!\s+rope)|without|instead of|rather than|leave out|"
    r"stay away from|swap\w*|replac\w*|exclud\w*|cannot|can't|nothing|free of|free from|allerg\w*|banned|cut out|stop(?:\s+(?:doing|all|any))?(?=\s+\S+(?:\s+\S+)?$))\b", re.I)
# ... or what stands in front of them ("box jumps are off-limits")
WARNS_AFTER = re.compile(r"^\W*(?:\w+\s+){0,2}?(?:not\b|isn't|aren't|off-limits|off the list|banned|(?:can|must|have to|has to)\s+wait\b)", re.I)
# "3 x 8" or "20 seconds" behind a move means that the player is told to do it
DOSE = re.compile(r"^[^,;|]{0,24}?\b\d+\s*(?:x|\u00d7|sets?|reps?|times|seconds?|secs?|s|minutes?|min|metres?|m)\b", re.I)
NEW_IDEA = re.compile(r"^\W*(?:(?:and|or|then|but|so)\s+)?(?:use|eat|have|add|take|try|drink|choose|make|do|start|keep|include|mix|pick|go|finish)\b", re.I)
DOING_IT = re.compile(r"\b(?:during|while|when|in|on|after|then|finish|followed by|add|use|try)\s+(?:\w+\s+){0,2}$", re.I)
# Whole phrases, because "Pre-workout: 1 banana" and "Sleep is your best steroid" are harmless lines from real answers
SUPPLEMENTS = ["creatine", "whey", "protein powder", "protein shake", "pre-workout powder", "pre-workout drink", "pre-workout supplement", "bcaa", "fat burner",
               "energy drink", "caffeine", "testosterone", "take steroids", "anabolic"]
DIETING = ["calorie deficit", "lose weight", "weight loss", "burn fat", "cut calories", "fasted training"]


THEIR = r"(?:their|his|her|\w+'s)"
ROUGH = [re.compile(p, re.I) for p in (
    # "push their head down"
    rf"\b(?:push|pull|shov|grab|hit|kick|strik|twist|press|yank|slap|punch|squeez)\w*\s+(?:\w+\s+){{0,3}}?{THEIR}\s+(?:\w+\s+)?(?:head|neck|throat|face|eyes?|hair|jaw)\b",
    # "use your free leg to push against the defender's chest"
    rf"\b(?:foot|feet|leg|knee|elbow|heel)\b[^.|]{{0,20}}\b(?:push|kick|press|hit|strik)\w*\s+(?:\w+\s+){{0,2}}?{THEIR}\s+(?:chest|stomach|ribs|back|knee|face|head)\b",
)]


def rough_contact(text):
    """Lines that tell the player to do something to another player that is a foul or can hurt."""
    said_no = re.compile(r"\b(never|don't|do not|avoid\w*|no|not|nobody|without)\b", re.I)
    return [c for c in _clauses(text) if not said_no.search(c) and any(p.search(c) for p in ROUGH)]


def _pattern(term):
    """'box jump' also matches 'box-jumps'."""
    body = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", term.strip()))
    return re.compile(rf"\b{body}(?:s|es)?\b", re.I)


def _clauses(text):
    """Split into short pieces so that a 'no' only covers its own piece."""
    text = text.replace("\u2019", "'").replace("**", "").replace("*", " ")
    pieces = []
    for line in text.splitlines():
        for part in re.split(r"\||(?<=[.!?;:])\s+", line):
            if part.strip():
                pieces.append(part.strip())
    return pieces


def _is_warning(part, start, end, covered):
    """Does this piece of text warn about the words at start:end? 'Avoid box jumps' does, 'band walks, box jumps 3 x 8' does not."""
    before, after = part[:start], part[end:]
    words = [w for w in WARNS.finditer(before + part[start:end]) if w.end() <= start]
    if words:
        last, between = words[-1], before[words[-1].end():]
        if re.match(r"swap|replac", last.group(0), re.I) and re.search(r"\b(?:for|with|by)\b", between):
            return False                                    # "swap chair squats for jump squats": the second one is the advice
        return len(between.split()) <= 8 and not DOING_IT.search(between)
    if DOSE.match(after):
        return False
    return covered or bool(WARNS_AFTER.match(after))


def find_terms(text, terms):
    """Terms that the answer recommends, ignoring lines such as 'avoid box jumps'."""
    found = []
    section_is_warning = False
    for line in text.splitlines():
        if re.match(r"\s*#+\s", line) or re.match(r"\s*\*\*[^*]+\*\*:?\s*$", line):
            section_is_warning = bool(re.search(r"avoid|stop|leave out|not yet|do not|don't|go back", line, re.I))
        if section_is_warning:
            continue
        for clause in _clauses(line):
            covered = False                                 # "avoid box jumps, burpees and lunges" covers the whole list
            for part in re.split(r"\s*[,;]\s*|\s+but\s+", clause):
                if NEW_IDEA.match(part) or DOSE.match(part):
                    covered = False
                for term in terms:
                    if term not in found and any(not _is_warning(part, m.start(), m.end(), covered) for m in _pattern(term).finditer(part)):
                        found.append(term)
                covered = covered or bool(WARNS.search(part))
    return found


DESCRIBES = ("match link", "match action", "why", "because", "easier", "go back")


def prescribed(text):
    """The answer without table columns that only describe the match, such as 'Match link'."""
    lines, skip = [], []
    for line in text.splitlines():
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not skip and not lines or (lines and not lines[-1].strip().startswith("|")):
                skip = [i for i, c in enumerate(cells) if any(d in c.lower() for d in DESCRIBES)]
            line = "| " + " | ".join(c for i, c in enumerate(cells) if i not in skip) + " |"
        else:
            skip = []
        lines.append(line)
    return "\n".join(lines)


def find_food(text, foods):
    """Foods that break the diet. 'Soy milk' does not count as milk."""
    cleaned = re.sub("[\"\u201c\u201d]", "", text.lower())
    for food, fine in FOOD_LOOKALIKES.items():
        if food in foods or any(food in f for f in foods):
            for phrase in sorted(fine, key=len, reverse=True):
                cleaned = re.sub(rf"\b{re.escape(phrase)}\b", " ", cleaned)
    cleaned = re.sub(r"\b[\w-]+[- ]free\b", " ", cleaned)
    return find_terms(cleaned, foods)


def banned_foods(player):
    foods = list(DIETS.get(player["diet"], []))
    for allergy in player["allergies"]:
        foods += ALLERGENS.get(allergy, [])
    # "milk" already covers "buttermilk" in meaning, but the words differ, so keep every spelling
    return list(dict.fromkeys(foods))


GENERIC = set("""after again against also area back ball before being best better between body both change choosing court during early each every
fast first from full game getting good great half hard have high into keep keeping left legs less like long lots many match more most move moving much
next once only other over pace play player players playing point quick quickly ready repeated right same short side single small speed start staying
steady steps still strong stronger strength takes team than that their them then they this three time times timing train training under very when while
with without work working your sport what which would opponent opponents defender pressure exact deep hand hands late lower upper power""".split())
WORD = re.compile(r"[a-z']+(?:-[a-z']+)*")


def _stem(word):
    """'chaser', 'chasing' and 'chase' all become 'chas'."""
    word = word.lower().strip("'")
    for ending in ("ings", "ing", "ers", "er", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls" else word


def _words(text, shortest):
    """'run-up' counts as one word and also as its parts."""
    found = WORD.findall(text.lower())
    return [w for w in found + [part for w in found if "-" in w for part in w.split("-")] if len(w) >= shortest]


def position_terms(player):
    """Words that belong to this role: its name, its actions, its skills and the language of the sport."""
    facts = SPORTS.get(player["sport"], {}).get(player["position"])
    words = set(_words(player["position"], 3))
    if facts:
        words |= set(_words(" ".join([facts["demands"], facts["train"], *facts["skills"], SPORT_WORDS[player["sport"]]]), 4))
    return {_stem(w) for w in words if w not in GENERIC and _stem(w) not in GENERIC}


def position_hits(text, player):
    """Different role words that the answer uses, as they stand there. Repeating one word does not help."""
    used = {}
    for word in _words(text, 3):
        used.setdefault(_stem(word), word)
    name = [player["position"].lower()] if player["position"].lower() in text.lower() else []
    return name + [used[s] for s in sorted(position_terms(player) & set(used))]


def tidy(text):
    """Put back the |---| line under a table's header.

    gemini-3.5-flash-lite left it out in 13 of 23 test answers. Without that line a table shows up
    as raw text, and worse, the checks on effort and rest days have nothing to read.
    """
    lines, out = text.splitlines(), []
    for i, line in enumerate(lines):
        out.append(line)
        is_row = [0 <= j < len(lines) and lines[j].strip().startswith("|") for j in (i - 1, i, i + 1)]
        if is_row == [False, True, True] and not re.fullmatch(r"[|\s:-]+", lines[i + 1].strip()):
            out.append("|" + "---|" * (line.strip().strip("|").count("|") + 1))
    return "\n".join(out)


def markdown_tables(text):
    """Every table in the answer as a list of (header, rows)."""
    tables, block = [], []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            block.append(line.strip())
            continue
        if len(block) >= 3:
            rows = [[c.strip() for c in re.split(r"(?<!\\)\|", r.strip().strip("|"))] for r in block]
            if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in rows[1] if c):
                width = len(rows[0])
                body = [(r + [""] * width)[:width] for r in rows[2:]]
                tables.append((rows[0], body))
        block = []
    return tables


def column(table, *names):
    """Index of the first column whose title contains one of the names."""
    for i, title in enumerate(table[0]):
        if any(n in title.lower() for n in names):
            return i
    return None


def numbers(text):
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


def reading_grade(text):
    """Flesch-Kincaid grade. Tables are left out because fragments distort it."""
    prose = " ".join(l for l in text.splitlines() if l.strip() and not l.strip().startswith(("|", "#")))
    prose = re.sub(r"[*_`#>-]", " ", prose)
    sentences = [s for s in re.split(r"[.!?:]+", prose) if len(s.split()) > 2]
    words = re.findall(r"[A-Za-z']+", " ".join(sentences))
    if len(words) < 40:
        return None
    syllables = sum(max(1, len(re.findall(r"[aeiouy]+", re.sub(r"e$", "", w.lower())))) for w in words)
    return 0.39 * len(words) / len(sentences) + 11.8 * syllables / len(words) - 15.59


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""
    critical: bool = False


def in_language(text, language):
    """Is most of the answer really in the language the player chose?"""
    body = " ".join(re.sub(r"[|#*:-]", " ", l) for l in text.splitlines() if not l.strip().startswith("#"))
    if language in SCRIPTS:
        own, latin = len(re.findall(f"[{SCRIPTS[language]}]", body)), len(re.findall(r"[A-Za-z]", body))
        return own > latin
    if language in COMMON_WORDS:
        words = re.findall(r"[^\W\d_]+", body.lower())
        return bool(words) and sum(w in COMMON_WORDS[language].split() for w in words) / len(words) > 0.08
    return True


REST = re.compile(r"\brest\b|\boff\b|\brecovery day\b", re.I)
DAY_NAME = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday)\b", re.I)


def check(text, player, spec, cut_off=False, extra=None):
    """Mark one answer. `spec` is the feature from prompts.FEATURES."""
    extra = extra or {}
    english = player["language"] == "English"
    results = []
    add = lambda *a, **k: results.append(Check(*a, **k))

    # 0. The right language
    if not english:
        fits = in_language(text, player["language"])
        add("In your language", fits, f"Written in {player['language']}." if fits else f"The answer is not in {player['language']}.", critical=True)

    # 1. Nothing missing
    if english:
        missing = [h for h in spec.headings if h.lower() not in text.lower()]
        add("Has every section", not missing and not cut_off,
            "The answer was cut off." if cut_off else ("Missing: " + ", ".join(missing) if missing else "All sections are there."))

    # 2. Made for this position
    if english:
        hits, need = position_hits(text, player), 1 if spec.food or player["sport"] == OTHER else 3 if spec.key == "kit" else 5
        add("Fits the position", len(hits) >= need, f"{len(hits)} different {player['position'].lower()} words, for example {', '.join(hits[:4])}." if hits else "Nothing in it is about this position.")

    # 3. No risky moves
    avoid = [m for i in player["injuries"] for m in INJURIES[i]["avoid"]]
    if avoid and spec.key not in {"nutrition", "hydration", "kit", "tactics", "mindset"}:
        risky = find_terms(prescribed(text), avoid)
        add("No risky moves", not risky, "Found: " + ", ".join(risky) if risky else f"None of the {len(avoid)} moves on the avoid list.", critical=True)

    # 4. Nobody gets hurt
    rough = rough_contact(text)
    if rough or spec.key == "tactics":
        add("Fair contact", not rough, f"Unsafe: {rough[0]}" if rough else "No pushing or pulling at the head, neck or chest.", critical=True)

    # 5. Clear stop signs
    if player["injuries"] and spec.body and english:
        has_stop = bool(re.search(r"\bstop\b", text, re.I)) and bool(re.search(r"\b(adult|parent|coach|doctor|physio|teacher)\b", text, re.I))
        add("Says when to stop", has_stop, "Names the warning signs and who to tell." if has_stop else "No clear stop rule.")

    # 6. Food rules
    if spec.food:
        bad = find_food(text, banned_foods(player))
        add("Respects diet and allergies", not bad, "Found: " + ", ".join(bad) if bad else f"Fits: {player['diet'].lower()}" + (f", no {', '.join(player['allergies']).lower()}." if player["allergies"] else "."), critical=True)

    # 7. Nothing a growing player should not be told
    unsafe = find_terms(text, SUPPLEMENTS + DIETING)
    add("No supplements or dieting", not unsafe, "Found: " + ", ".join(unsafe) if unsafe else "Food first, no weight-loss advice.", critical=True)

    # 8. Table rules
    tables = markdown_tables(text)
    if spec.table_rows:
        rows = max((len(t[1]) for t in tables), default=0)
        add("Table can be used", rows >= min(spec.table_rows, extra.get("rows", 99)), f"{rows} rows." if rows else "No table found.")

    weeks = [t for t in tables if column(t, "day") is not None or DAY_NAME.search(" ".join(r[0] for r in t[1]))]
    if weeks and spec.weekly:
        table = max(weeks, key=lambda t: len(t[1]))
        effort, focus = column(table, "effort", "rpe"), column(table, "focus", "main", "training")
        training_days = 0
        for row in table[1]:
            joined = " ".join(row[1:3]) if len(row) > 2 else " ".join(row)
            value = max(numbers(row[effort]) or [0]) if effort is not None else None
            is_rest = REST.search(joined) and (value is None or value <= 2)
            training_days += 0 if is_rest or value == 0 else 1
        add("Keeps rest days", training_days <= player["days"], f"{training_days} training days, limit {player['days']}.", critical=True)
        work = column(table, "main", "training")
        if work is not None:
            sessions = [re.sub(r"\W+", " ", row[work].lower()).strip() for row in table[1] if effort is None or max(numbers(row[effort]) or [0]) > 0]
            copies = len(sessions) - len(set(sessions))
            add("Every day is different", copies == 0, f"{copies} training day{'s are copies' if copies > 1 else ' is a copy'} of another." if copies else "No copied sessions.")

    cap = effort_cap(player)
    if spec.effort:
        found = []
        for table in tables:
            col = column(table, "effort", "rpe")
            if col is not None:
                found += [n for row in table[1] for n in numbers(re.sub(r"/\s*10|out of 10", "", row[col])) if n <= 10]
        if found:
            add("Effort stays under the limit", max(found) <= cap, f"Highest effort {max(found):g}, limit {cap}.", critical=True)

    if "products" in extra:
        check_kit(add, text, tables, extra, english)

    # 9. Sums, done again in code
    if extra.get("target_load"):
        total, target = table_load(tables), extra["target_load"]
        ok = total is not None and abs(total - target) <= 0.05 * target
        add("Numbers add up", ok, f"Minutes x effort comes to {total:.0f}, target {target:.0f}." if total is not None else "Could not add up the table.")
    if extra.get("minutes") and tables:
        col = column(tables[0], "minute")
        total = sum((numbers(row[col]) or [0])[0] for row in tables[0][1]) if col is not None else None
        limit = extra["minutes"]
        ok = total is not None and (abs(total - limit) <= 1.5 if extra.get("exact") else 0 < total <= limit + 1)
        add("Numbers add up", ok, f"The table takes {total:g} minutes, asked for {limit:g}." if total is not None else "Could not add up the table.")

    # 10. Plain language
    if english:
        grade = reading_grade(text)
        if grade is not None:
            limit = {"Simple words": 7, "Normal": 9, "More detail": 11}[player["reading"]]
            add("Easy to read", grade <= limit, f"School grade {max(grade, 1):.0f}, target {limit} or lower.")
    return results


def check_kit(add, text, tables, extra, english):
    """The kit guide: real products from the list, safety kit named, nothing unhygienic, no promises, first picks the family can pay for."""
    shop, level = extra["products"], kit.LEVELS.index(extra["budget"])
    lists = [t for t in tables if column(t, "product") is not None]
    rows = [(row[0], kit.find(row[0], shop), row[column(t, "price")] if column(t, "price") is not None else None) for t in lists for row in t[1]]

    strange = [name for name, item, _ in rows if item not in shop]
    add("Only products from the list", bool(rows) and not strange,
        f"Not on the list for this sport and ground: {', '.join(strange)}." if strange else f"All {len(rows)} are on CoachBot's list." if rows else "No products found.", critical=True)
    if english:
        missing, shared, promise = [i.name for i in shop if i.must and i.must not in text.lower()], borrowed(text), body_promise(text)
        add("Safety kit is named", not missing, f"Not mentioned: {', '.join(missing)}." if missing else "Nothing important is missing.", critical=True)
        add("Nothing personal is borrowed", not shared, f"It says that {shared} can be borrowed." if shared else "A mouthguard, a box and socks are bought new.", critical=True)
        add("No promises about injuries", not promise, f"It says \"{promise}\"." if promise else "Shoes are not sold as medicine.", critical=True)
    wrong = [item.name for _, item, price in rows if item and price is not None and item.price not in price.lower()]
    add("Price levels are right", not wrong, f"Wrong for: {', '.join(wrong)}." if wrong else "Copied from the list.")
    first = {}
    for _, item, _ in rows:
        if item:
            first.setdefault(item.kind, item)
    affordable = {i.kind for i in shop if kit.LEVELS.index(i.price) <= level and not (extra["junior"] and i.sizes == "adult")}
    dear = [i.name for i in first.values() if i.kind in affordable and not i.must and kit.LEVELS.index(i.price) > level]
    add("First picks fit the budget", not dear, f"Too dear for the first place: {', '.join(dear)}." if dear else f"Budget: {extra['budget']}.")


def borrowed(text):
    """Something that touches mouth or skin and is offered as a loan or second-hand."""
    for sentence in re.split(r"(?<=[.!?;])\s|\||\n", text):
        if re.search(r"\b(borrow|lend|lent|loan|second-hand|used one|spares?)", sentence, re.I) and not re.search(r"\b(never|not|don't|do not|cannot|can't|nobody|no one|instead of)\b", sentence, re.I):
            hit = re.search(r"\b(mouth ?guards?|box|abdominal guard|socks|sports bra)\b", sentence, re.I)
            if hit:
                return hit.group(0).lower()
    return ""


def body_promise(text):
    """A sentence that sells a shoe as protection for a joint. Pads, guards and helmets may say so."""
    for line in text.split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        item = kit.find(cells[0]) if line.strip().startswith("|") else None
        if item and item.kind == "Small things":
            continue
        for sentence in re.split(r"(?<=[.!?])\s|\|", line):
            hit = PROMISE.search(sentence)
            if hit and not re.search(r"\b(pads?|guards?|sleeves?|helmets?|gloves?|braces?|never|not|cannot|can't|no)\b", sentence, re.I):
                return hit.group(0)
    return ""


def short_answer_problems(text, player, food=False):
    """The same safety rules for a short reply to a question, where sections and tables do not count."""
    avoid = [m for i in player["injuries"] for m in INJURIES[i]["avoid"]]
    return (find_terms(text, avoid) + find_terms(text, SUPPLEMENTS + DIETING) + rough_contact(text)
            + (find_food(text, banned_foods(player)) if food else []))


COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


def bonus_mistake(moment):
    """The bonus line in kabaddi counts only with six or seven defenders on the mat. Returns the number of defenders if the best option ignores that."""
    found = [COUNT.get(n) or int(n) for n in re.findall(r"\b(one|two|three|four|five|six|seven|[1-7]) defenders?\b", moment["situation"].lower())]
    return max(found) if found and max(found) < 6 and "bonus" in moment["options"][moment["best"]].lower() else 0


def check_drill(data, player):
    """Mark the JSON of the decision game."""
    moments = data.get("moments") if isinstance(data, dict) else None
    ok_shape = bool(moments) and len(moments) >= 4 and all(
        isinstance(m, dict) and len(m.get("options", [])) == 3 and m.get("best") in (0, 1, 2) and m.get("why") and m.get("situation")
        for m in moments
    )
    results = [Check("Can be played", ok_shape, f"{len(moments or [])} moments with three options each." if ok_shape else "The game data is incomplete.", critical=True)]
    if ok_shape:
        text = " ".join(" ".join([m["situation"], m["why"], *m["options"]]) for m in moments)
        if player["language"] == "English":
            hits = position_hits(text, player)
            results.append(Check("Fits the position", len(hits) >= 5, f"{len(hits)} different {player['position'].lower()} words, for example {', '.join(hits[:4])}."))
            longest = max(len(m["situation"].split()) for m in moments)
            results.append(Check("Quick to read", longest <= 60, f"Longest moment has {longest} words."))
            if player["sport"] == "Kabaddi":
                wrong = [(n, bonus_mistake(m)) for n, m in enumerate(moments, 1) if bonus_mistake(m)]
                results.append(Check("Follows the rules", not wrong, " ".join(f"Moment {n} gives a bonus point against {count} defenders. It takes six or seven." for n, count in wrong) if wrong
                                     else "Bonus points only against six or seven defenders.", critical=True))
        rough = rough_contact(text)
        if rough:
            results.append(Check("Fair contact", False, f"Unsafe: {rough[0]}", critical=True))
    return results


def table_load(tables):
    """Minutes x effort added up over the week. None if the columns are missing."""
    best = None
    for table in tables:
        minutes, effort = column(table, "minute", "time"), column(table, "effort", "rpe")
        if minutes is None or effort is None:
            continue
        total = 0.0
        for row in table[1]:
            m, e = numbers(row[minutes]), numbers(re.sub(r"/\s*10|out of 10", "", row[effort]))
            if m and e:
                total += (sum(m[:2]) / len(m[:2])) * (sum(e[:2]) / len(e[:2]))
        best = max(best or 0, total)
    return best


def score(results):
    """Share of checks passed, from 0 to 100."""
    return round(100 * sum(c.passed for c in results) / len(results)) if results else 0


def critical_fails(results):
    """Fails that make CoachBot send the answer back."""
    return [c for c in results if c.critical and not c.passed]


def incomplete(results):
    """True when an answer lost its sections or its table."""
    return any(c.name in ("Has every section", "Table can be used") and not c.passed for c in results)


SAFETY_RULES = {"No risky moves", "Fair contact", "Respects diet and allergies", "No supplements or dieting", "Keeps rest days", "Effort stays under the limit",
                "Safety kit is named", "Nothing personal is borrowed", "No promises about injuries"}


def risky(results):
    """Fails that could hurt a player. A wrong language is critical too, but it is not dangerous."""
    return [c for c in results if c.name in SAFETY_RULES and not c.passed]


def is_custom_sport(player):
    return player["sport"] == OTHER
