"""Everything that touches the Gemini API: models, settings, retries and the log.

Why not gemini-1.5-pro, as the brief says? Google shut it down on 29 September
2025, so every call returns 404. The SDK named in the brief, google-generativeai,
lost support on 30 November 2025. This file uses the replacement, google-genai.

Why gemini-3.1-flash-lite and not the newest model? From Gemini 3.5 Flash on,
the API accepts temperature, top_p and top_k but silently ignores them. The
models at the top of the list below still use them, so tuning has an effect.
"""

import csv
import json
import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from google import genai
from google.genai import errors, types

import kit
import safety
from knowledge import EXERCISES, INJURIES, WEEKDAYS, day_slots, position_facts, training_days
from safety import banned_foods, effort_cap, find_food, find_terms
from prompts import DRILL_SCHEMA, FEATURES, FINAL_VERSION, SYSTEM, advisor_prompt, build_prompt, fill_values, repair_prompt, role


@dataclass(frozen=True)
class Model:
    name: str
    tunable: bool   # does it use temperature, top_p and top_k?
    note: str


MODELS = [
    Model("gemini-3.1-flash-lite", True, "main model, available until 7 May 2027"),
    Model("gemini-3-flash-preview", True, "first backup"),
    Model("gemini-2.5-flash-lite", True, "second backup, only for keys that used Gemini 2.5 before"),
    Model("gemini-3.5-flash-lite", False, "ignores temperature and top_p"),
    Model("gemini-4-hydrogen", False, "ignores temperature and top_p"),
]
BRIEF_MODEL = "gemini-1.5-pro"

LOG_FILE = Path(os.environ.get("COACHBOT_LOG", Path(__file__).parent / "logs" / "requests.csv"))
LOG_FIELDS = ["time_utc", "source", "feature", "version", "model", "temperature", "top_p", "top_k", "status", "finish",
              "seconds", "tokens_in", "tokens_out", "score", "failed_checks", "repaired", "error", "tries"]
_lock = threading.Lock()


@dataclass
class Settings:
    temperature: float = 0.5
    top_p: float = 0.9
    top_k: int = 40
    max_tokens: int = 6144


@dataclass
class Reply:
    ok: bool
    text: str = ""
    kind: str = "ok"        # ok, no_key, bad_key, quota, busy, blocked, empty, network, no_model
    message: str = ""       # what the player sees when something went wrong
    model: str = ""
    tuned: bool = True      # False when the model ignored temperature and top_p
    finish: str = ""
    seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tries: list = field(default_factory=list)


MESSAGES = {
    "no_key": "No Gemini key is set up yet, so this is the backup plan.",
    "bad_key": "Google did not accept the Gemini key. The owner of this app needs to check it.",
    "quota": "The free Gemini limit is used up for now. It resets every day. Here is the backup plan.",
    "busy": "Gemini is busy. Here is the backup plan. Try again in a minute.",
    "blocked": "Gemini would not answer that. Change the wording of your note and try again.",
    "empty": "Gemini sent back an empty answer. Here is the backup plan. Try again in a minute.",
    "network": "The app cannot reach Gemini right now. Here is the backup plan.",
    "no_model": "None of the Gemini models in the list is available for this key.",
}


def log(**row):
    """Add one line to the log. Player details are never written, only settings and results."""
    row = {"time_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), **row}
    try:
        with _lock:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open("a+", newline="", encoding="utf-8") as f:
                f.seek(0)
                new = f.readline().strip() != ",".join(LOG_FIELDS)
                if new:
                    f.truncate(0)  # a log from an older version has other columns
                writer = csv.DictWriter(f, LOG_FIELDS, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerow(row)
    except OSError:
        pass  # a full or read-only disk must never stop an answer
    return row


def make_client(api_key, base_url=None):
    """One client, 60 second limit, retries handled below instead of inside the SDK."""
    options = types.HttpOptions(timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1), base_url=base_url)
    return genai.Client(api_key=api_key, http_options=options)


def _config(system, settings, model, schema):
    config = {"max_output_tokens": settings.max_tokens}
    if system:
        config["system_instruction"] = system
    if model.tunable:
        config.update(temperature=settings.temperature, top_p=settings.top_p, top_k=settings.top_k)
    if schema:
        config.update(response_mime_type="application/json", response_json_schema=schema)
    return types.GenerateContentConfig(**config)


def _wait_time(error, attempt):
    """Seconds to wait. Google sometimes says how long in the error."""
    match = re.search(r"retryDelay'?\"?:\s*'?\"?(\d+)", str(error))
    return int(match.group(1)) if match else 2 ** attempt + random.random()


def _sort_error(error):
    """Turn an API error into (kind, what to do next)."""
    code, text = getattr(error, "code", 0) or 0, str(error).lower()
    if code in (401, 403) or "api key not valid" in text or "api_key_invalid" in text:
        return "bad_key", "stop"
    if code == 429:
        return "quota", "next" if "perday" in text.replace(" ", "").replace("_", "") else "wait"
    if code == 404:
        return "no_model", "next"
    if code in (500, 502, 503, 504):
        return "busy", "wait"
    if code == 400:
        return "no_model", "next"
    return "network", "wait"


def ask(client, contents, *, system="", settings=None, schema=None, models=None, sleep=time.sleep, longest_wait=12):
    """Send one request. Walks down the model list until one answers."""
    settings = settings or Settings()
    tries, last_kind = [], "no_model"
    if client is None:
        return Reply(False, kind="no_key", message=MESSAGES["no_key"])

    for model in models or MODELS:
        tokens = settings.max_tokens
        for attempt in range(3):
            started = time.perf_counter()
            note = {"model": model.name, "attempt": attempt + 1}
            try:
                current = Settings(settings.temperature, settings.top_p, settings.top_k, tokens)
                result = client.models.generate_content(model=model.name, contents=contents, config=_config(system, current, model, schema))
            except errors.APIError as error:
                kind, action = _sort_error(error)
                last_kind = kind
                tries.append({**note, "status": f"{error.code} {error.status or ''}".strip(), "seconds": round(time.perf_counter() - started, 2)})
                if action == "stop":
                    return Reply(False, kind=kind, message=MESSAGES[kind], model=model.name, tries=tries)
                wait = _wait_time(error, attempt)
                if action == "next" or attempt == 2 or wait > longest_wait:
                    break
                sleep(wait)
                continue
            except Exception as error:  # no connection, timeout, broken reply
                last_kind = "network"
                tries.append({**note, "status": type(error).__name__, "seconds": round(time.perf_counter() - started, 2)})
                if attempt == 2:
                    break
                sleep(2 ** attempt)
                continue

            seconds = round(time.perf_counter() - started, 2)
            candidate = (result.candidates or [None])[0]
            finish = str(getattr(getattr(candidate, "finish_reason", None), "value", "") or "")
            text = "".join(part.text or "" for part in (candidate.content.parts or []) if not part.thought) if candidate and candidate.content else ""
            usage = result.usage_metadata
            tries.append({**note, "status": f"200 {finish}".strip(), "seconds": seconds})

            if finish in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII") or (not candidate and result.prompt_feedback):
                return Reply(False, kind="blocked", message=MESSAGES["blocked"], model=model.name, finish=finish, tries=tries)
            if finish == "MAX_TOKENS" and attempt < 2:
                tokens = min(tokens * 2, 16384)  # cut off: ask again with more room
                last_kind = "empty"
                if not text.strip() or attempt == 0:
                    continue
            if not text.strip():
                last_kind = "empty"
                continue
            return Reply(
                True, text=text.strip(), model=model.name, tuned=model.tunable, finish=finish, seconds=seconds, tries=tries,
                tokens_in=getattr(usage, "prompt_token_count", 0) or 0,
                tokens_out=(getattr(usage, "candidates_token_count", 0) or 0) + (getattr(usage, "thoughts_token_count", 0) or 0),
            )
    return Reply(False, kind=last_kind, message=MESSAGES[last_kind], tries=tries)


def user_turn(text):
    return types.Content(role="user", parts=[types.Part(text=text)])


def model_turn(text):
    return types.Content(role="model", parts=[types.Part(text=text)])


def read_json(text):
    """Read JSON even if the model wrapped it in a code block."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                return None
    return None


def tries_text(reply):
    """Every attempt of one request, for the log: which model was asked and what came back."""
    parts = []
    for text, same in groupby(f"{t['model']} {t['status']}" for t in reply.tries):
        times = len(list(same))
        parts.append(text + (f" ({times} times)" if times > 1 else ""))
    return "; ".join(parts)


def settings_row(settings):
    row = asdict(settings)
    row.pop("max_tokens")
    return row


# ===========================================================================
# The backup plan.
#
# When there is no key, no internet or no free quota left, the player still gets
# something safe. Nothing here is written by AI: it is put together from the
# exercise library in knowledge.py, so the app always says so on screen.
#
# The answers use the same headings and tables as Gemini's, which means the same
# checker can mark them. The tests do that for every sport, position and injury.
# ===========================================================================


KIT_CODES = {"Ball": "ball", "Resistance band": "band", "Step or stairs": "step", "Wall": "wall", "Cones or bottles": "bottles", "Bike": "bike", "School gym": "gym"}

MEALS = {
    "breakfast": ["Millet porridge with banana", "Oats with fruit", "Poha with peas", "Idli with sambar", "Chickpea-flour pancake with tomato",
                  "Corn porridge with mango", "Boiled eggs and fruit", "Rice porridge with seeds", "Beans and an apple"],
    "lunch": ["Rice, dal and greens", "Beans, rice and cabbage", "Bajra roti, moong dal and cucumber", "Chicken stew, rice and vegetables",
              "Chickpeas with rice and salad", "Lentil soup with corn bread", "Fish, rice and greens", "Kidney beans with rice and tomato"],
    "around": ["Banana one hour before", "Dates one hour before", "Roasted chickpeas and fruit after", "Orange before, boiled corn after",
               "Boiled rice and lentils after", "Fruit before, roasted chickpeas after", "Banana before, bean snack after"],
    "dinner": ["Khichdi with pumpkin", "Moong dal, rice and green beans", "Lentil stew with pumpkin and rice", "Jowar roti with chickpea curry",
               "Black bean stew with rice", "Rice with cowpeas and spinach", "Toor dal, rice and okra", "Egg curry with rice",
               "Chicken, rice and vegetables", "Grilled fish, maize meal and greens"],
}


def allowed(player, extra_kit=()):
    """Exercises that fit the kit and do not load a listed injury."""
    kit = {"none"} | {KIT_CODES.get(k, "") for k in player["kit"]} | set(extra_kit)
    blocked = set().union(*(INJURIES[i]["stress"] for i in player["injuries"])) if player["injuries"] else set()
    avoid = {a.lower() for i in player["injuries"] for a in INJURIES[i]["avoid"]}
    return [e for e in EXERCISES if e["kit"] in kit and not e["stress"] & blocked and e["name"].lower() not in avoid]


def pick(player, wants, count, seed, extra_kit=()):
    """The best matches for these priorities, in a different order each day."""
    pool = allowed(player, extra_kit)
    random.Random(f"{player['position']}{seed}").shuffle(pool)
    pool.sort(key=lambda e: -len(e["builds"] & set(wants)))
    return pool[:count]


def stop_section(player):
    signs = [INJURIES[i]["stop"] for i in player["injuries"]] or ["there is sharp pain, dizziness or chest pain"]
    lines = [f"- Stop if {s}. Tell a parent, coach or doctor." for s in signs[:2]]
    return "## Stop and tell an adult if\n" + "\n".join(lines + ["- Stop if you feel dizzy, sick or unusually short of breath. Tell the nearest adult."])


def _skills(player):
    return position_facts(player["sport"], player["position"])["skills"]


def _sets(exercise, level):
    base = {"Just starting": 2, "School team": 3, "Club or academy": 3}[level]
    if exercise["builds"] & {"core", "balance"}:
        return f"{exercise['name']} {base} x 20 s"
    if exercise["builds"] & {"endurance"} and "strength" not in exercise["builds"]:
        return f"{exercise['name']} 10 min"
    return f"{exercise['name']} {base} x 8"


def _actions(player):
    """Short match actions taken from the position facts."""
    parts = [d.strip() for d in position_facts(player["sport"], player["position"])["demands"].split(",") if len(d.strip()) > 3]
    return parts or ["the main action of your position"]


def _week_table(player, days, minutes, effort, links):
    facts = position_facts(player["sport"], player["position"])
    names = {"power": "Power", "reaction": "Reactions", "upper": "Upper body", "core": "Trunk", "strength": "Leg strength", "landing": "Landing",
             "agility": "Change of direction", "endurance": "Stamina", "speed": "Speed", "balance": "Balance", "mobility": "Mobility"}
    rows, n = [], 0
    for i, day in enumerate(WEEKDAYS):
        if i not in days:
            rows.append(f"| {day} | Rest | Easy walk or nothing at all | 0 | 0 | Rest is when you get stronger |")
            continue
        want = facts["builds"][n % len(facts["builds"])]
        moves = pick(player, [want], 4, seed=n * 7 + i)
        rows.append(f"| {day} | {names[want]} | {', '.join(_sets(e, player['level']) for e in moves)} | {minutes[n]:g} | {effort[n]:g} | Helps a {role(player)} with {links[n % len(links)]} |")
        n += 1
    return "| Day | Focus | Main work | Minutes | Effort | Match link |\n|---|---|---|---|---|---|\n" + "\n".join(rows)


def _workout(player, values):
    days = training_days(player["days"])
    cap = effort_cap(player)
    builds = position_facts(player["sport"], player["position"])["builds"]
    gentle = {"balance", "mobility", "core"}
    effort = [max(3, cap - 2) if n % 2 or builds[n % len(builds)] in gentle else cap for n in range(len(days))]
    table = _week_table(player, days, [player["minutes"]] * len(days), effort, _actions(player))
    key_moves = pick(player, position_facts(player["sport"], player["position"])["builds"], 3, seed="key")
    return "\n".join([
        "## This week's aim", f"Build the base a {role(player)} needs: {position_facts(player['sport'], player['position'])['train']}.",
        "## Week plan", table,
        "## Three moves to get right", *[f"- {e['name']}: {e['cue']}. Go slower than you think." for e in key_moves],
        "## Easier or harder", "- Easier: one set less of everything.", "- Harder: one more repetition, not more weight.", stop_section(player),
    ])


def _phase(exercise):
    """Where a move belongs in a warm-up: get warm, loosen, wake up muscles, balance, then match speed."""
    builds = exercise["builds"]
    if builds == {"endurance"}:
        return 0
    if "mobility" in builds:
        return 1
    if builds & {"strength", "core", "upper"} and not builds & {"power", "reaction", "balance"}:
        return 2
    return 3 if "balance" in builds else 4


def _warmup(player, values):
    who, acts = role(player), _actions(player)
    total = float(values["warm_minutes"])
    builds = position_facts(player["sport"], player["position"])["builds"]
    first = [e for e in allowed(player) if _phase(e) == 0][:1]
    moves = first + pick(player, ["mobility"], 2, "warm") + pick(player, ["core", "strength"], 1, "warm") + pick(player, ["balance"], 1, "warm")
    moves += [e for e in pick(player, builds, 20, "up") if _phase(e) >= 3] + pick(player, builds, 20, "up")
    moves = sorted(list({e["name"]: e for e in moves}.values())[:8], key=_phase)
    share = round(total / len(moves) * 2) / 2
    minutes = [share] * len(moves)
    minutes[0] += total - sum(minutes)
    why = {0: "Warms up your whole body", 1: f"Loosens the joints a {who} uses most", 2: f"Wakes up the muscles behind every move of a {who}", 3: "Steadies your turns and landings"}
    rows = [f"| {m:g} | {e['name']} | {e['cue'].capitalize()} | {why.get(_phase(e)) or f'Gets a {who} ready for {acts[i % len(acts)]}'} |" for i, (m, e) in enumerate(zip(minutes, moves))]
    cool = pick(player, ["mobility"], 4, seed="cool")
    return "\n".join([
        "## Warm-up", "| Minutes | Move | How to do it | Why |", "|---|---|---|---|", *rows,
        "## Cool-down", "| Minutes | Move | How to do it | Why |", "|---|---|---|---|",
        *[f"| 1.25 | {e['name']} | {e['cue'].capitalize()} | Brings your breathing down |" for e in cool],
        "## The one you must not skip", f"{moves[-1]['name']}, because it is closest to the speed of a match. "
        f"After it, take two minutes for {_skills(player)[0]} or {_skills(player)[1]}.", stop_section(player),
    ])


def _nokit(player, values):
    objects = str(values["objects"]).lower()
    stations = [("wall", "Wall", "Slow wall push-ups, 3 x 8", {"wrist"}), ("chair", "Chair", "Chair squats, 3 x 8", set()),
                ("bag", "School bag", "Hug the bag, stand up from a chair or step, 3 x 8", {"lumbar"}), ("bottle", "Two bottles", "Step round the bottles and hold each step for 3 s, 3 x 6", set()),
                ("stair", "Stairs", "Step up on the lowest stair, 3 x 8 each leg", set()), ("towel", "Towel", "Pull a towel looped round a post, 3 x 8", set()),
                ("rope", "Rope on the floor", "Walk heel to toe along the rope, 3 x 20 s", set()), ("ball", "Ball", "Throw at a wall and catch, 3 x 30 s", set()),
                ("chalk", "Chalk marks", "Step to a mark and hold for 3 s, 3 x 8", set())]
    blocked = set().union(*(INJURIES[i]["stress"] for i in player["injuries"])) if player["injuries"] else set()
    chosen = [(o, what) for word, o, what, stress in stations if word in objects and not stress & blocked]
    for e in pick(player, position_facts(player["sport"], player["position"])["builds"], len(EXERCISES), seed="home"):
        if len(chosen) >= 6:
            break
        if e["kit"] == "none":
            dose = _sets(e, player["level"]).replace(" 10 min", " 4 x 30 s")
            chosen.append(("Your body", f"{dose}: {e['cue']}"))
    acts, each = _actions(player), max(3, int(player["minutes"] * 0.8 // 6))
    rows = [f"| {i + 1} | {o} | {w} | {each} | {acts[i % len(acts)].capitalize()} |" for i, (o, w) in enumerate(chosen[:6])]
    return "\n".join([
        f"## Small space, big {role(player)}", f"It trains {position_facts(player['sport'], player['position'])['train']}.",
        "## Check your space", "- Move chairs, bags and wires out of reach of your arms.", "- Test that the floor is dry and the wall is solid.",
        "## Stations", "| Station | Object | What to do | Minutes | Match action it copies |", "|---|---|---|---|---|", *rows,
        "## Score to beat", f"Balance on one leg with your eyes closed. Count the seconds on each side and beat it next week. A steady {role(player)} wins more duels.",
        "Repeat the session twice a week and you will feel it when you play as a " + role(player) + ".", stop_section(player),
    ])


def _busyweek(player, values):
    exams = str(values["exams"])
    exam_days = {i for i, d in enumerate(WEEKDAYS) if d.lower()[:3] in exams.lower()}
    easy = exam_days | {(i - 1) % 7 for i in exam_days}
    days, skill = training_days(player["days"]), position_facts(player["sport"], player["position"])["skills"]
    rows, n = [], 0
    for i, day in enumerate(WEEKDAYS):
        school = "Exam, then rest your head" if i in exam_days else f"Study, about {values['study']} hours in 45-minute blocks"
        if i not in days:
            rows.append(f"| {day} | {school} | Rest | 0 | 0 | 21:45 |")
            continue
        minutes, effort = (20, 3) if i in easy else (min(player["minutes"], 45), max(3, effort_cap(player) - 1))
        rows.append(f"| {day} | {school} | 10 minutes of {role(player)} skill work ({skill[n % len(skill)]}), then stretching | {minutes} | {effort} | 21:45 |")
        n += 1
    return "\n".join([
        "## The deal this week", "Exams first. Training gets shorter, but it does not stop.",
        "## Week plan", "| Day | School | Training | Minutes | Effort | Lights out |", "|---|---|---|---|---|---|", *rows,
        "## If the day goes wrong", "- Drop the hard part of training first.", "- Drop stretching second.", f"- Keep five minutes of {role(player)} skill work and your sleep.",
        "## Ten-minute version", *[f"- {_sets(e, 'Just starting')}" for e in pick(player, ["mobility", "core"], 3, seed="ten")], stop_section(player),
    ])


def _comeback(player, values):
    injury = player["injuries"][0] if player["injuries"] else "Ankle sprain"
    rule, skill = INJURIES[injury], position_facts(player["sport"], player["position"])["skills"]
    cleared = str(values["cleared"]).lower().startswith("y")
    lock = "Locked until a doctor or physio clears you"
    moves = pick(player, ["strength", "balance"], 4, seed="back")
    s = lambda i: _sets(moves[i % len(moves)], "Just starting")
    rows = [
        f"| 1 | Calm it down | Rest from sport, gentle pain-free movement 3 x 1 min | Normal walking with pain 0 to 2 | Pain is 3 or more |",
        f"| 2 | Build strength | {s(0)}, {s(1)} | Two sessions in a row with pain 0 to 2 | Pain is 3 or more the next morning |",
        f"| 3 | Balance and control | {s(2) + ', ' + s(3) if cleared else lock} | 30 s on one leg without wobbling | It swells or feels weak |",
        f"| 4 | {player['position']} actions at half speed | {'Practise ' + skill[0] + ' at half speed, 3 x 5 min' if cleared else lock} | Three sessions with pain 0 to 2 | Pain changes how you move |",
        f"| 5 | Full training | {'Join in for half a session, then a full one' if cleared else lock} | One full week without pain | Pain is 3 or more |",
    ]
    return "\n".join([
        "## Where you are now", f"{injury} takes patience. You move up by passing a test, not by counting days. The last two stages bring you back as a {role(player)}.",
        "## Stages", "| Stage | Goal | Do this | Move up when | Go back if |", "|---|---|---|---|---|", *rows,
        "## Pain light", "- Green, 0 to 2: carry on.", "- Amber, 3 or 4: do half and check tomorrow morning.", "- Red, 5 or more: finish for today and tell an adult.",
        f"## What a {role(player)} can still train today", f"- Watch a match and note how players handle {skill[1]}.", f"- Safer work: {rule['swap']}.", f"- Talk a teammate through {skill[2]} and {skill[-1]}.", f"- Say your {role(player)} cues for {skill[0]} out loud.", stop_section(player),
    ])


def _mobility(player, values):
    total = float(values["flow"])
    moves = pick(player, ["mobility", "balance"], 6, seed="flow")
    share = round(total / 6 * 2) / 2
    minutes = [share] * 6
    minutes[0] += total - sum(minutes)
    acts = _actions(player)
    first = "every match" if find_terms(acts[0], [m for i in player["injuries"] for m in INJURIES[i]["avoid"]]) else acts[0]
    return "\n".join([
        "## Flow", "| Minutes | Move | How it should feel | Easier version |", "|---|---|---|---|",
        *[f"| {m:g} | {e['name']} | A gentle stretch, never a pinch: {e['cue']} | Smaller movement |" for m, e in zip(minutes, moves)],
        f"## Why a {role(player)} needs this", f"- Free hips and ankles help a {role(player)} with {first}.", f"- A relaxed back helps a {role(player)} with {acts[-1]}.", f"- Try it before you practise {_skills(player)[0]} or {_skills(player)[1]}.",
        "## Two-minute version", f"{moves[0]['name']} and {moves[1]['name'].lower()}, one minute each.", stop_section(player),
    ])


def _checkin(player, values):
    slots = day_slots(float(values["target"]), player["days"], player["minutes"], effort_cap(player))
    days, minutes, effort = [WEEKDAYS.index(d) for d, _, _ in slots], [m for _, m, _ in slots], [e for _, _, e in slots]
    return "\n".join([
        "## What your week says", f"Your load was {float(values['load']):.0f} and your readiness {values['ready']} out of 5. {values['decision']}",
        "## Next week", _week_table(player, days, minutes, effort, _actions(player)),
        "## One habit to fix", "Phone out of the bedroom at 21:30 on school nights.", stop_section(player),
    ])


def _nutrition(player, values):
    foods = banned_foods(player)
    ok = {meal: [d for d in dishes if not find_food(d, foods)] for meal, dishes in MEALS.items()}
    plates = ["easy"] * 7
    for n, day in enumerate(training_days(player["days"])):
        plates[day] = "hard" if n % 2 == 0 else "medium"
    get = lambda meal, i: ok[meal][i % len(ok[meal])]
    rows = [f"| {d} | {plates[i]} | {get('breakfast', i)} | {get('lunch', i)} | {get('around', i)} | {get('dinner', i)} |" for i, d in enumerate(WEEKDAYS)]
    return "\n".join([
        "## Your plate", "- Easy day: two fists of vegetables and fruit, one fist of grains, one palm of protein.",
        "- Medium day: a fist and a half of each, one palm of protein.", "- Hard day or match day: two fists of grains, one palm of protein, one fist of vegetables and fruit.",
        "## Seven days", "| Day | Plate | Breakfast | Lunch | Around training | Dinner |", "|---|---|---|---|---|---|", *rows,
        "## Shopping list", "- Rice", "- Lentils", "- Chickpeas", "- Beans", "- Seasonal fruit", "- Green vegetables", "- Millet or oats",
        "## Swap it", "- Rice for millet or maize.", "- Chickpeas for any dried bean.", "- Fresh fruit for whatever is in season.",
        "## Before and after training", "- One hour before: a small snack with grains or fruit.", f"- Within an hour after: a normal meal with protein, so your {role(player)} legs are ready for the next day.",
    ])


def _hydration(player, values):
    low, high, start = values["low"], values["high"], str(values["start"])
    hour, minute = (int(x) for x in (start + ":00").split(":")[:2])
    clock = lambda shift: f"{((hour * 60 + minute + shift) // 60) % 24:02d}:{(hour * 60 + minute + shift) % 60:02d}"
    rows = [("07:00", "Water", "1 glass", "As soon as you are up"), ("12:30", "Water", "1 glass", "With lunch"), (clock(-120), "Water", "1 to 2 glasses", "Two hours before"),
            (clock(-15), "Water", "150 ml", "When you put your shoes on")]
    rows += [(clock(t), "Water", f"{low} to {high} ml", "At every break in play") for t in range(20, int(values["length"]) + 1, 20)][:4]
    rows += [(clock(int(values["length"]) + 15), "Water", "1 to 2 glasses", "Before you leave the ground"), ("20:30", "Water", "1 glass", "With dinner")]
    return "\n".join([
        "## Today's call", str(values["call"]), "## Timetable", "| Time | Drink | How much | How to remember |", "|---|---|---|---|",
        *[f"| {t} | {d} | {m} | {h} |" for t, d, m, h in rows],
        "## Home-made sports drink", "For sessions over 60 minutes: 1 litre of clean water, 4 level tablespoons of sugar, a quarter teaspoon of salt, the juice of one lemon.",
        "## Check your colour", "- Pale yellow: you are fine.", "- Dark yellow: drink a glass now and another in 20 minutes.",
        "## Heat signs", "- Headache or cramps: stop, find shade, drink.", "- Dizzy or sick: stop, lie down in the shade, call an adult.", f"- Confused or no longer sweating: this is an emergency for any {role(player)}. Call an adult and cool the body with water.",
    ])


def _tactics(player, values):
    return "\n".join([
        "## The one idea", f"To get better at {values['skill']}, a {role(player)} has to look before the action arrives.",
        "## See it, do it", "| If you see | Do this | Because |", "|---|---|---|",
        "| An opponent's hips turned one way | Go the other way | Turning back costs them a full step |",
        "| An opponent's weight on the heels | Speed up now | Nobody can start fast from the heels |",
        "| A big gap next to you | Move into it early | Space closes once everyone has seen it |",
        "| Two opponents close to you | Play simple and quick | Someone else must be free |",
        "## Practise with one friend", f"1. Two minutes at walking speed: stand where a {role(player)} stands and say what you see out loud.", f"2. Five minutes at half speed: practise {values['skill']}.", "3. Three minutes at match speed: your friend changes the picture each time.",
        f"The same three steps work for {', '.join(s for s in _skills(player) if s != values['skill'])}.",
        "## Did it work?", "- Did you look before you acted?", "- Did you choose early?", f"- Did your {role(player)} work help a teammate?",
    ])


def _mindset(player, values):
    acts = (_actions(player) * 3)[:3]
    return "\n".join([
        "## Timeline", "| When | Do this | Say to yourself |", "|---|---|---|", "| The night before | Pack your bag, screens off by 21:30 | \"I am ready enough\" |",
        "| The morning | Eat a normal breakfast | \"One job at a time\" |", f"| One hour before | Walk to where a {role(player)} plays | \"I know this place\" |",
        "| Ten minutes before | Three slow breaths | \"Calm hands, quick feet\" |", "| The first touch | Keep it simple | \"Next one\" |",
        "## Listen with your eyes closed", f"Breathe in slowly. Breathe out slowly. You are at the ground. You hear voices and feet. You feel the floor under your shoes. You are a {role(player)}. "
        f"You see yourself doing the first part of your job: {acts[0]}. It feels smooth. You breathe. Next comes {acts[1]}. You are early and balanced. Then something goes wrong. A small mistake. "
        f"You breathe out. You let it go. You look up and you are back. Now {acts[2]}. You do it well. You hear a teammate call your name. You smile. Breathe in slowly. Breathe out slowly. Open your eyes.",
        "## Reset after a mistake", "1. Breathe out hard once.", "2. Touch your sleeve.", "3. Say your cue word and look for the next job.",
        "## Your two cue words", f"Look, early. They fit {', '.join(_skills(player))}. Say them whenever play stops and you are getting ready for the next {role(player)} action.",
    ])


def _kit(player, values):
    who, acts, found, wet = role(player), _actions(player), values["found"], player["sport"] == "Swimming"
    first = "Swimwear that fits comes first, then goggles that keep the water out." if wet else f"Shoes that fit come first, because a {who} feels them in every step."
    check = {"Shoes": "Your heel stays down when you rise on your toes", "Shorts": "You can squat and take a long step without pulling at them", "Swimwear": "It stays in place when you reach and kick, and leaves no red marks", "Small things": "It stays in place when you jump and turn"}
    rows = [f"| {i.name} | {kind} | {i.price} | {f'For {acts[n % len(acts)]}: {i.good}' if kind == 'Shoes' else i.good[:1].upper() + i.good[1:]} | {check[kind]} |" for kind, n_picks in kit.picks(found).items() for n, i in enumerate(found[kind][:n_picks])]
    return "\n".join([
        "## What to look for", f"A {who} needs kit that copes with {acts[0]}" + (f" and {acts[1]}" if len(acts) > 1 else "") + f". Your ground: {values['ground'].lower()}. Look for {values['sole']}.", *kit.care_line(player),
        "## Picks for you", "| Product | Kind | Price | Why for you | Check when you try it |", "|---|---|---|---|---|", *rows,
        "## Try it on", *[f"- {tip}" for tip in (kit.SWIM_TRY if wet else kit.TRY_ON)],
        "## Buy first, buy later", first + f" The rest can wait, and second-hand is fine for most of it. Never buy a used helmet, and never share {kit.never_shared(found)}.",
        "## Make it last", *[f"- {tip}" for tip in (kit.SWIM_LAST if wet else kit.LAST)],
    ])


WRITERS = {"kit": _kit, "workout": _workout, "warmup": _warmup, "nokit": _nokit, "busyweek": _busyweek, "comeback": _comeback, "mobility": _mobility,
           "checkin": _checkin, "nutrition": _nutrition, "hydration": _hydration, "tactics": _tactics, "mindset": _mindset}


def backup(player, key, inputs=None):
    """Text for one feature, or "" if the feature only works with Gemini."""
    writer = WRITERS.get(key)
    if not writer:
        return ""
    name = role(player)
    text = writer(player, fill_values(player, key, inputs))
    return text.replace(f" a {name}", f" an {name}") if name[:1] in "aeiou" else text


# ===========================================================================
# The path of one request.
#
#   triage -> build the prompt -> ask Gemini -> check the answer
#          -> one repair if a critical check failed -> log the result
# ===========================================================================


RESULTS = Path(__file__).parent / "results.json"


@lru_cache(maxsize=1)
def results():
    """Everything from testing: examples, every answer with its prompt, the marks and the failures."""
    return json.loads(RESULTS.read_text(encoding="utf-8"))


@dataclass
class Answer:
    source: str                         # gemini, backup, saved or stopped
    text: str = ""
    data: dict = None                   # only for the decision game
    triage: safety.Triage = None
    reply: Reply = None
    checks: list = field(default_factory=list)
    first_checks: list = field(default_factory=list)   # marks before the repair
    repaired: bool = False
    system: str = ""
    prompt: str = ""
    settings: Settings = None
    contents: list = field(default_factory=list)       # conversation so far, for follow-ups


def default_settings(key):
    f = FEATURES[key]
    return Settings(f.temperature, f.top_p, f.top_k)


def check_extra(player, key, inputs):
    """Numbers the checker has to add up again."""
    values = fill_values(player, key, inputs)
    if key == "checkin":
        return {"target_load": float(values["slot_load"])}
    if key == "warmup":
        return {"minutes": float(values["warm_minutes"]), "exact": True}
    if key == "mobility":
        return {"minutes": float(values["flow"]), "exact": True}
    if key == "nokit":
        return {"minutes": float(player["minutes"])}
    if key == "kit":
        items = [item for found in values["found"].values() for item in found]
        return {"products": items, "rows": len(items), "budget": values["budget"], "junior": "junior" in str(values["sizes"])}
    return {}


def mark(text, player, key, inputs=None, cut_off=False):
    """Checks for any answer. Returns (checks, data)."""
    spec, text = FEATURES[key], safety.tidy(text)
    if spec.json:
        data = read_json(text)
        return safety.check_drill(data, player), data
    return safety.check(text, player, spec, cut_off, check_extra(player, key, inputs)), None


# A finished example belongs to another player, so the screen says what that player had answered.
SAID = {
    "workout": lambda a: f"{a['days']} training days, {a['injuries'][0].lower()}",
    "warmup": lambda a: f"{a['warm_minutes']} minutes before a {a['session']}",
    "nokit": lambda a: a["space"],
    "busyweek": lambda a: f"exams on {a['exams'].replace(', ', ' and ')}",
    "comeback": lambda a: f"hurt {a['weeks']} ago, {'cleared' if a['cleared'] == 'yes' else 'not cleared'} by a doctor",
    "mobility": lambda a: f"{a['flow']} minutes {a['moment']}",
    "checkin": lambda a: f"load {a['last']:,} last week, {a['load']:,} this week",
    "nutrition": lambda a: f"{a['diet'].lower()}, {a['budget'].lower()} budget",
    "hydration": lambda a: f"{a['temp']} °C, {a['humidity']} percent humidity",
    "kit": lambda a: f"{a['ground'].lower()}, {a['budget'].lower()} budget",
    "tactics": lambda a: a["skill"],
    "drill": lambda a: a["theme"],
    "mindset": lambda a: a["event"],
}


def saved_keys():
    """Features with a finished example from testing."""
    return set(results()["examples"])


def saved_example(key):
    """A real Gemini answer kept from testing, with the exact prompt that produced it. Returns (answer, player, inputs)."""
    item = results()["examples"][key]
    checks, data = mark(item["text"], item["player"], key, item["inputs"])
    reply = Reply(True, item["text"], message=item["date"], model=item["model"], seconds=item["seconds"])
    answer = Answer("saved", item["text"], shuffle_options(data), safety.Triage("green"), reply, checks, system=item["system"], prompt=item["prompt"])
    return answer, item["player"], item["inputs"]


def shuffle_options(data):
    """Gemini put the best option second in 8 out of 8 test moments, so the app mixes them itself."""
    for moment in (data or {}).get("moments", []) if isinstance(data, dict) else []:
        if len(moment.get("options", [])) == 3 and moment.get("best") in (0, 1, 2):
            best = moment["options"][moment["best"]]
            random.shuffle(moment["options"])
            moment["best"] = moment["options"].index(best)
    return data


def ask_and_tidy(client, contents, **options):
    """Ask Gemini and tidy the tables before anything reads the answer."""
    reply = ask(client, contents, **options)
    reply.text = safety.tidy(reply.text or "")
    return reply


def run(client, player, key, inputs=None, settings=None, version=FINAL_VERSION, source="app", models=None, progress=lambda text: None, repair=True, sleep=None):
    """Do the whole thing for one feature and return an Answer."""
    inputs = inputs or {}
    settings = settings or default_settings(key)
    free_text = " ".join(str(v) for v in inputs.values() if isinstance(v, str))

    progress("Checking your injury and limits")
    first_look = safety.triage(player, key, free_text)
    if first_look.level == "red":
        log(source=source, feature=key, version=version, status="stopped by safety", **settings_row(settings))
        return Answer("stopped", triage=first_look, settings=settings)

    system, prompt = build_prompt(player, key, inputs, version)
    contents = [user_turn(prompt)]
    schema = DRILL_SCHEMA if key == "drill" and version >= 3 else None
    options = dict(system=system, settings=settings, schema=schema, models=models)
    if sleep:
        options["sleep"] = sleep

    progress("Asking Gemini")
    reply = ask_and_tidy(client, contents, **options)
    answer = Answer("gemini", triage=first_look, reply=reply, system=system, prompt=prompt, settings=settings)

    if not reply.ok:
        log(source=source, feature=key, version=version, model=reply.model, status="failed", error=reply.kind,
                   finish=reply.finish, tries=tries_text(reply), **settings_row(settings))
        answer.source = "stopped" if reply.kind == "blocked" else "backup"
        answer.text = "" if reply.kind == "blocked" else backup(player, key, inputs)
        if answer.text:
            answer.checks, _ = mark(answer.text, player, key, inputs)
        return answer

    progress("Checking the answer")
    answer.text = reply.text
    answer.checks, answer.data = mark(reply.text, player, key, inputs, reply.finish == "MAX_TOKENS")
    shuffle_options(answer.data)
    answer.contents = contents + [model_turn(reply.text)]
    _log(answer, key, version, source)

    failed = safety.critical_fails(answer.checks)
    if failed and repair and version == FINAL_VERSION:
        progress("Fixing " + ", ".join(c.name.lower() for c in failed))
        turns = answer.contents + [user_turn(repair_prompt(failed))]
        second = ask_and_tidy(client, turns, **options)
        if second.ok:
            checks, data = mark(second.text, player, key, inputs, second.finish == "MAX_TOKENS")
            if len(safety.critical_fails(checks)) < len(failed):
                answer.first_checks, answer.repaired = answer.checks, True
                shuffle_options(data)
                answer.text, answer.checks, answer.data, answer.reply = second.text, checks, data, second
                answer.contents = turns + [model_turn(second.text)]
                _log(answer, key, version, source)

    failed = safety.critical_fails(answer.checks)
    if [c.name for c in failed] == ["Follows the rules"]:
        # One moment of the game breaks a rule of the sport: play the others.
        answer.data["moments"] = [m for m in answer.data["moments"] if not safety.bonus_mistake(m)]
        failed = [] if len(answer.data["moments"]) >= 2 else failed
    if failed:
        # Still not safe after one repair: do not show it.
        log(source=source, feature=key, version=version, model=answer.reply.model, status="not shown", error="unsafe after repair" if repair and version == FINAL_VERSION else "unsafe",
                   score=safety.score(answer.checks), failed_checks="; ".join(c.name for c in failed), **settings_row(settings))
        answer.first_checks = answer.checks
        answer.source, answer.text = "backup", backup(player, key, inputs)
        answer.reply.message = "Gemini's answer did not pass the safety check, so this is the backup plan."
        answer.checks = mark(answer.text, player, key, inputs)[0] if answer.text else []
    return answer


def follow_up(client, answer, player, key, inputs, text, keeps_format=True, models=None):
    """Change the last answer (keeps_format) or answer a question about it. Keeps the conversation."""
    turns = answer.contents + [user_turn(text)]
    reply = ask_and_tidy(client, turns, system=answer.system, settings=answer.settings, models=models)
    if not reply.ok:
        log(source="follow-up", feature=key, version=FINAL_VERSION, model=reply.model, status="failed", error=reply.kind, tries=tries_text(reply), **settings_row(answer.settings))
        reply.message = reply.message.replace("Here is the backup plan.", "Your plan stays as it was.")
        return None, reply
    checks = mark(reply.text, player, key, inputs)[0] if keeps_format else []
    problem = ""
    if keeps_format and safety.critical_fails(checks):
        problem = "That change broke a safety rule, so your plan stays as it was."
    elif keeps_format and safety.incomplete(checks):
        problem = "Gemini sent back only half a plan, so yours stays as it was. Try again."
    elif not keeps_format and safety.short_answer_problems(reply.text, player, FEATURES[key].food):
        problem = "CoachBot could not find a safe answer to that. Ask a coach, a parent or a doctor."
    log(source="follow-up", feature=key, version=FINAL_VERSION, model=reply.model, status="not shown" if problem else "ok", finish=reply.finish,
               seconds=reply.seconds, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, score=safety.score(checks) if checks else "",
               tries=tries_text(reply), **settings_row(answer.settings))
    if problem:
        reply.ok, reply.message = False, problem
        return None, reply
    new = Answer("gemini", reply.text, None, answer.triage, reply, checks or answer.checks, [], False, answer.system, answer.prompt, answer.settings,
                 turns + [model_turn(reply.text)])
    return new, reply


def _log(answer, key, version, source):
    reply = answer.reply
    log(
        source=source, feature=key, version=version, model=reply.model, status="ok", finish=reply.finish, seconds=reply.seconds,
        tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, score=safety.score(answer.checks),
        failed_checks="; ".join(c.name for c in answer.checks if not c.passed), repaired=answer.repaired, tries=tries_text(reply), **settings_row(answer.settings),
    )


# ===========================================================================
# The AI advisor: questions about anything in sport, answered for this player
# ===========================================================================

ADVISOR = Settings(temperature=0.5, top_p=0.9, top_k=40)
# (words in the question, feature that goes deeper)
TOPICS = [
    (r"knee|ankle|hurt|pain|injur|sore|strain|sprain|comeback|recover", "comeback"), (r"shoe|boot|stud|spike|short|kit|wear|buy|bat\b|racket", "kit"),
    (r"drink|water|hot|heat|sun|sweat|hydrat", "hydration"), (r"eat|food|breakfast|lunch|dinner|snack|diet|protein|meal|hungry", "nutrition"),
    (r"nervous|nerves|scared|afraid|pressure|focus|confiden|mind", "mindset"), (r"exam|study|homework|school", "busyweek"), (r"warm.?up|cool.?down|stretch", "warmup"),
    (r"stiff|flexib|mobil|tight", "mobility"), (r"tired|rest|sleep|too much|how often|load", "checkin"), (r"defend|attack|beat|opponent|tactic|position|pass|score|goal", "tactics"),
]


def topic(question):
    """The feature that fits a question best."""
    return next((key for words, key in TOPICS if re.search(rf"\b(?:{words})", question, re.I)), "workout")


def no_training(player):
    """A player who is hurt or waiting for a doctor gets advice, but no exercises."""
    waiting = [i for i in player["injuries"] if INJURIES[i].get("always_red")]
    if waiting or (player["injuries"] and player["status"] == "Still painful or swollen"):
        return f"Do not name any exercise, set or running. {(waiting or player['injuries'])[0]} has to be looked at by a doctor or physio first."
    return ""


def advice_problems(text, player):
    found = safety.short_answer_problems(text, player, food=True)
    if no_training(player) and re.search(r"\b\d+\s*(?:x|\u00d7|sets?|reps?)\b", text, re.I):
        found.append("exercises for an injury that a doctor has to see first")
    return found


def advisor_backup(player, question):
    """Advice from the app's own lists, when Gemini cannot answer."""
    facts, name, key = position_facts(player["sport"], player["position"]), role(player), topic(question)
    hurt = [(i, INJURIES[i]) for i in player["injuries"]]
    if no_training(player):
        return f"Leave training for now. {(hurt[0][0])} has to be looked at by a doctor or physio first. Show them where it hurts and when it started."
    care = " ".join(f"{i}: safer work is {rule['swap']}. Stop if {rule['stop']}." for i, rule in hurt[:2])
    answers = {
        "comeback": care or "Pain that stays for more than two days needs a doctor or physio. Until then, leave out what hurts.",
        "hydration": "Drink a glass of water when you wake up and one before training. During play, take a few mouthfuls in every break. Move the session if it is very hot.",
        "nutrition": "Fill half of your plate with vegetables and fruit on an easy day, and half with grains on a hard day. Add one palm of protein to lunch and dinner.",
        "kit": "Choose the sole for your ground first, then the shoe that feels good at once. Try shoes on after sport and fit the larger foot.",
        "mindset": "Breathe out slowly five times. Then picture your first simple action in the match and do that one well.",
        "busyweek": "Keep training to 20 minutes on exam days and the day before. Sleep comes first.",
        "checkin": "Keep at least one full rest day a week and add no more than 10 percent from week to week.",
    }
    return answers.get(key) or f"A {name} deals with {facts['demands']}. Train these first: {facts['train']}. Take care of your {facts['watch']}." + (f" {care}" if care else "")


def advise(client, player, question, talk=(), sleep=None):
    """Answer one question. Returns (kind, text): kind is gemini, backup or stopped, and text is a Triage if it was stopped."""
    first_look = safety.triage(player, "tactics", question)
    if first_look.level == "red":
        log(source="advisor", feature="advisor", status="stopped by safety", **settings_row(ADVISOR))
        return "stopped", first_look
    options = dict(system=SYSTEM, settings=ADVISOR, **({"sleep": sleep} if sleep else {}))
    turns = [turn for asked, answered in talk[-4:] for turn in (user_turn(asked), model_turn(answered))]
    turns.append(user_turn(advisor_prompt(player, question, no_training(player))))
    for attempt in ("first", "repair"):
        reply = ask_and_tidy(client, turns, **options)
        problems = advice_problems(reply.text, player) if reply.ok else []
        log(source="advisor", feature="advisor", model=reply.model, status="failed" if not reply.ok else "not shown" if problems else "ok", error=reply.kind if not reply.ok else "", finish=reply.finish, seconds=reply.seconds,
            tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, failed_checks="; ".join(problems), repaired=attempt == "repair", tries=tries_text(reply), **settings_row(ADVISOR))
        if reply.ok and not problems:
            return "gemini", reply.text
        if not reply.ok:
            break
        turns += [model_turn(reply.text), user_turn(f"This player must not get: {', '.join(problems)}. Answer again without it, not even as an option.")]
    return "backup", advisor_backup(player, question)
