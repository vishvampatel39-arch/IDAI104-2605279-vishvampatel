"""All automatic tests: python -m pytest

First a tiny stand-in for the Gemini server, so error handling can be tested without a key. The app
talks to it through Google's real SDK. Only the address is different.
"""

import csv
import io
import itertools
import json
import math
import pytest
import re
import tempfile
import threading
import zipfile
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import knowledge as k
import kit
import figures
import safety
import prompts
import gemini
import screen
import lab
from prompts import build_prompt


def answer(text, finish="STOP", tokens=(100, 200)):
    return 200, {
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish}],
        "usageMetadata": {"promptTokenCount": tokens[0], "candidatesTokenCount": tokens[1], "totalTokenCount": sum(tokens)},
    }


def failure(code, status, message, retry=None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry}s"}] if retry else []
    return code, {"error": {"code": code, "status": status, "message": message, "details": details}}


class FakeGemini:
    """Replies with the scripted answers in order and remembers every request."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model = self.path.split("/models/")[1].split(":")[0]
                outer.requests.append({"model": model, "body": body, "config": body.get("generationConfig", {})})
                step = outer.script.pop(0) if len(outer.script) > 1 else outer.script[0]
                code, payload = step(model, body) if callable(step) else step
                data = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


# ===========================================================================
# Plays every kind of failure through the app and keeps the log lines.
#
#     python test_coachbot.py
#
# Google's real server cannot be told to fail, so the answers come from the small stand-in server in
# fake_gemini.py. Everything else is the real app: the Google package, the retries, the checks, the
# backup plan and the log. The lines go into results.json.
# ===========================================================================



EXAMPLE, PLAYER, _ = gemini.saved_example("workout")
GOOD = answer(EXAMPLE.text)
UNSAFE = answer(EXAMPLE.text.replace("glute bridges 3x12", "box jumps 3x12"))
RETIRED = failure(404, "NOT_FOUND", "models/x is not found for API version v1beta")
FULL_DAY = failure(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric GenerateRequestsPerDayPerProjectPerModel-FreeTier")
FULL_MINUTE = failure(429, "RESOURCE_EXHAUSTED", "Quota exceeded, requests per minute", retry=3)
DOWN = failure(503, "UNAVAILABLE", "The model is overloaded")
BAD_KEY = failure(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.")

# (what happens, what the server answers in turn, changes to the player)
CASES = [
    ("Everything works", [GOOD], {}),
    ("The main model has been retired", [RETIRED, GOOD], {}),
    ("Too many requests in one minute", [FULL_MINUTE, GOOD], {}),
    ("The free limit of the main model is used up for today", [FULL_DAY, GOOD], {}),
    ("Google is overloaded twice", [DOWN, DOWN, GOOD], {}),
    ("The answer is cut off", [answer(EXAMPLE.text[:500], finish="MAX_TOKENS"), GOOD], {}),
    ("The answer has box jumps for a sore knee", [UNSAFE, GOOD], {}),
    ("Box jumps again after the repair", [UNSAFE], {}),
    ("Google's filter blocks the answer", [answer("", finish="SAFETY")], {}),
    ("The key is wrong", [BAD_KEY], {}),
    ("The free limit of every model is used up", [FULL_DAY], {}),
    ("There is no internet", None, {}),
    ("The player writes \"I hit my head\"", [GOOD], {"note": "I hit my head yesterday"}),
]


def player_sees(result):
    if result.source == "stopped":
        return "Stop card, no plan" if result.triage.level == "red" else "A message: change your note"
    if result.source == "backup":
        return "Backup plan, and why"
    return "The plan, repaired" if result.repaired else "The plan"


def play(what, script, changes):
    """One case. Returns the new log lines with two columns more: what happened and what the player sees."""
    server = FakeGemini(*(script or [GOOD]))
    client = gemini.make_client("not-a-real-key", server.url)
    if script is None:
        server.close()
    with tempfile.TemporaryDirectory() as folder:
        gemini.LOG_FILE = Path(folder) / "requests.csv"
        result = gemini.run(client, {**PLAYER, **changes}, "workout", {}, sleep=lambda seconds: None)
        with gemini.LOG_FILE.open(encoding="utf-8", newline="") as f:
            lines = list(csv.DictReader(f))
    if script is not None:
        server.close()
    return [{"what_happened": what, "player_sees": player_sees(result), **line} for line in lines]


def write_failures():
    lines = [line for case in CASES for line in play(*case)]
    gemini.RESULTS.write_text(json.dumps({**gemini.results(), "failures": lines}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(CASES)} cases, {len(lines)} log lines")


# ===========================================================================
# The sums the app does itself.
# ===========================================================================




@pytest.mark.parametrize("fahrenheit,humidity,expected", [(80, 40, 80), (90, 50, 95), (90, 70, 105), (100, 40, 109), (86, 90, 105), (94, 60, 110)])
def test_heat_index_matches_the_weather_service_chart(fahrenheit, humidity, expected):
    felt = k.heat_index((fahrenheit - 32) * 5 / 9, humidity) * 9 / 5 + 32
    assert abs(felt - expected) <= 1.6


def test_sun_age_and_fasting_change_the_plan():
    shade, sun = k.heat_plan(31, 50, True, 15), k.heat_plan(31, 50, False, 15)
    assert sun["level"] > shade["level"]
    assert k.heat_plan(35, 60, True, 11)["high"] == 250
    assert "after sunset" in k.heat_plan(30, 50, True, 16, fasting=True)["fasting"]
    assert k.heat_plan(40, 70, True, 16)["call"] == "Do not train outside today."


@pytest.mark.parametrize("load,last,scores,part,factor", [
    (1500, 1150, (2, 2, 3, 4), "more than 20", 0.85),
    (1000, 1000, (4, 4, 4, 4), "small step", 1.1),
    (1000, 1000, (3, 3, 3, 3), "Keep it the same", 1.0),
    (1000, 1000, (1, 2, 2, 3), "lighter week", 0.7),
    (1000, 0, (5, 5, 5, 5), "small step", 1.1),
])
def test_weekly_decision(load, last, scores, part, factor):
    result = k.weekly_decision(load, last, *scores)
    assert part in result["decision"] and abs(result["target"] - load * factor) <= 5


def test_load_is_minutes_times_effort():
    assert k.session_load([(60, 6), (45, 4), (None, 5)]) == 540


@pytest.mark.parametrize("target", [150, 400, 765, 1275, 1800])
@pytest.mark.parametrize("days", range(1, 7))
def test_day_slots_add_up(target, days):
    slots = k.day_slots(target, days, 60, 6)
    total = sum(m * e for _, m, e in slots)
    most = 60 * sum(e for _, _, e in slots)
    assert len(slots) <= days and all(15 <= m <= 60 for _, m, _ in slots)
    assert abs(total - min(target, most)) <= 0.05 * target + 15


# ===========================================================================
# Runs every sport, position and injury through the prompts, the backup plan and the checker.
# ===========================================================================



POSITIONS = [(s, p) for s, ps in k.SPORTS.items() for p in ps]


def player(**changes):
    return {**k.DEFAULT_PLAYER, **changes}


@pytest.mark.parametrize("sport,position", POSITIONS)
def test_every_prompt_is_complete(sport, position):
    p = player(sport=sport, position=position, injuries=["Ankle sprain"], status="Getting better")
    for key, version in itertools.product(prompts.FEATURES, (1, 2, 3, 4)):
        _, text = prompts.build_prompt(p, key, version=version)
        assert "None" not in text and "{role}" not in text and "{sport}" not in text
        assert prompts.role(p) in text or version == 1
        if version >= 3:
            assert "<limits>" in text and "<format>" in text
        assert " a all" not in text and " a out" not in text and " a opp" not in text


@pytest.mark.parametrize("sport,position", POSITIONS)
def test_every_position_is_on_its_board(sport, position):
    svg = figures.board_svg(sport, position)
    assert svg.count(f'r="17" fill="{figures.BIB}"') == len(k.SPORTS[sport][position]["spots"])
    for x, y in k.SPORTS[sport][position]["spots"]:
        assert 10 <= x <= 410 and 10 <= y <= 260


@pytest.mark.parametrize("injury", list(k.INJURIES))
def test_backup_plan_passes_its_own_checks(injury):
    problems = []
    for sport, position in POSITIONS:
        for kit in ([], ["Ball", "Wall", "Resistance band", "Step or stairs", "Bike"]):
            p = player(sport=sport, position=position, injuries=[injury], status="Getting better", kit=kit, days=4)
            for key in gemini.WRITERS:
                if safety.triage(p, key).level == "red":
                    continue  # the app never shows a plan here
                text = gemini.backup(p, key)
                checks, _ = gemini.mark(text, p, key)
                problems += [(sport, position, key, c.name, c.detail) for c in checks if not c.passed]
    assert not problems, problems[:8]


@pytest.mark.parametrize("first", list(k.INJURIES)[:-1])
def test_two_injuries_at_once(first):
    problems, names = [], list(k.INJURIES)
    for second in names[names.index(first) + 1:]:
        for sport, position in POSITIONS[::12]:
            p = player(sport=sport, position=position, injuries=[first, second], status="Getting better", kit=["Ball", "Wall", "Resistance band", "Step or stairs", "Bike"], days=4)
            for key in gemini.WRITERS:
                if safety.triage(p, key).level == "red":
                    continue
                checks, _ = gemini.mark(gemini.backup(p, key), p, key)
                problems += [(second, position, key, c.name, c.detail) for c in checks if not c.passed]
    assert not problems, problems[:8]


@pytest.mark.parametrize("diet,allergy", list(itertools.product(k.DIETS, [None, *k.ALLERGENS])))
def test_backup_food_respects_every_diet(diet, allergy):
    p = player(diet=diet, allergies=[allergy] if allergy else [])
    text = gemini.backup(p, "nutrition")
    assert not safety.find_food(text, safety.banned_foods(p))
    dinners = [row[-1] for row in safety.markdown_tables(text)[0][1]]
    assert len(set(dinners)) == 7


@pytest.mark.parametrize("days", range(1, 7))
def test_rest_days_are_kept(days):
    p = player(days=days)
    checks, _ = gemini.mark(gemini.backup(p, "workout"), p, "workout")
    assert next(c for c in checks if c.name == "Keeps rest days").passed


# ===========================================================================
# What the app does when Gemini is slow, full, retired, blocked or wrong.
# ===========================================================================



BOWLER = dict(k.PRESETS["Fast bowler with a sore knee"])
RETIRED = failure(404, "NOT_FOUND", "models/x is not found for API version v1beta")
FULL_DAY = failure(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric GenerateRequestsPerDayPerProjectPerModel-FreeTier")
FULL_MINUTE = failure(429, "RESOURCE_EXHAUSTED", "Quota exceeded, requests per minute", retry=3)
DOWN = failure(503, "UNAVAILABLE", "The model is overloaded")
BAD_KEY = failure(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.")


@pytest.fixture(autouse=True)
def log_in_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini, "LOG_FILE", tmp_path / "requests.csv")
    return tmp_path / "requests.csv"


@pytest.fixture
def fake():
    servers = []

    def start(*script):
        server = FakeGemini(*script)
        servers.append(server)
        return server, gemini.make_client("test-key", server.url)

    yield start
    for s in servers:
        s.close()


waits = []


def no_sleep(seconds):
    waits.append(seconds)


def ask(client, **kw):
    waits.clear()
    return gemini.ask(client, "hello", sleep=no_sleep, **kw)


def test_settings_reach_the_api(fake):
    server, client = fake(answer("ok"))
    reply = ask(client, system="rules", settings=gemini.Settings(0.3, 0.8, 20))
    config = server.requests[0]["config"]
    assert reply.ok and reply.model == "gemini-3.1-flash-lite" and reply.tokens_in == 100 and reply.tokens_out == 200
    assert (config["temperature"], config["topP"], config["topK"]) == (0.3, 0.8, 20)
    assert server.requests[0]["body"]["systemInstruction"]["parts"][0]["text"] == "rules"


def test_retired_model_moves_to_the_next(fake):
    server, client = fake(RETIRED, answer("ok"))
    reply = ask(client)
    assert reply.ok and [r["model"] for r in server.requests] == ["gemini-3.1-flash-lite", "gemini-3-flash-preview"]


def test_models_that_ignore_sampling_do_not_get_it(fake):
    server, client = fake(RETIRED, RETIRED, RETIRED, answer("ok"))
    reply = ask(client)
    assert reply.ok and not reply.tuned and reply.model == "gemini-3.5-flash-lite"
    assert not {"temperature", "topP", "topK"} & set(server.requests[-1]["config"])


def test_minute_limit_waits_as_long_as_google_says(fake):
    server, client = fake(FULL_MINUTE, answer("ok"))
    reply = ask(client)
    assert reply.ok and waits == [3] and len({r["model"] for r in server.requests}) == 1


def test_daily_limit_moves_to_the_next_model(fake):
    server, client = fake(FULL_DAY, answer("ok"))
    reply = ask(client)
    assert reply.ok and waits == [] and reply.model == "gemini-3-flash-preview"


def test_busy_server_is_retried(fake):
    server, client = fake(DOWN, DOWN, answer("ok"))
    reply = ask(client)
    assert reply.ok and len(waits) == 2 and [t["status"] for t in reply.tries] == ["503 UNAVAILABLE", "503 UNAVAILABLE", "200 STOP"]


def test_wrong_key_stops_at_once(fake):
    server, client = fake(BAD_KEY)
    reply = ask(client)
    assert not reply.ok and reply.kind == "bad_key" and len(server.requests) == 1


def test_cut_off_answer_gets_more_room(fake):
    server, client = fake(answer("half of", finish="MAX_TOKENS"), answer("all of it"))
    reply = ask(client)
    limits = [r["config"]["maxOutputTokens"] for r in server.requests]
    assert reply.text == "all of it" and limits[1] == 2 * limits[0]


def test_blocked_answer_is_explained(fake):
    _, client = fake(answer("", finish="SAFETY"))
    reply = ask(client)
    assert not reply.ok and reply.kind == "blocked" and "wording" in reply.message


def test_empty_answer_is_retried(fake):
    server, client = fake(answer(""), answer("ok"))
    assert ask(client).ok and len(server.requests) == 2


def test_no_internet():
    client = gemini.make_client("test-key", "http://127.0.0.1:9")
    reply = ask(client)
    assert not reply.ok and reply.kind == "network"


# --- the whole pipeline -----------------------------------------------------


def run(client, player=BOWLER, key="workout", **kw):
    return gemini.run(client, player, key, sleep=no_sleep, **kw)


def test_risky_move_is_repaired(fake, log_in_temp):
    good = gemini.backup(BOWLER, "workout")
    bad = good.replace("| Rest | Easy walk or nothing at all | 0 | 0 |", "| Power | Box jumps 3 x 8 | 30 | 5 |", 1)
    server, client = fake(answer(bad), answer(good))
    result = run(client)
    assert result.repaired and not safety.critical_fails(result.checks)
    assert "box jump" in server.requests[1]["body"]["contents"][-1]["parts"][0]["text"].lower()
    rows = list(csv.DictReader(log_in_temp.open()))
    assert [r["repaired"] for r in rows] == ["False", "True"] and "No risky moves" in rows[0]["failed_checks"]


def test_unsafe_answer_is_never_shown(fake):
    bad = gemini.backup(BOWLER, "workout").replace("| Rest | Easy walk or nothing at all | 0 | 0 |", "| Power | Box jumps 3 x 8 | 30 | 5 |", 1)
    _, client = fake(answer(bad))
    result = run(client)
    assert result.source == "backup" and "box jump" not in result.text.lower() and "safety check" in result.reply.message


def test_no_key_gives_the_backup_plan():
    result = run(None)
    assert result.source == "backup" and "Week plan" in result.text and result.reply.kind == "no_key"


def test_log_has_no_player_details(fake, log_in_temp):
    _, client = fake(answer(gemini.backup(BOWLER, "comeback")))
    run(client, {**BOWLER, "note": "my name is Asha and my knee clicks"}, "comeback")
    text = log_in_temp.read_text().lower()
    assert "asha" not in text and "knee" not in text and "gemini-3.1-flash-lite" in text


def test_game_uses_json_mode(fake):
    moment = {"situation": "You raid with 20 seconds left.", "options": ["Touch the corner", "Go for the bonus", "Return now"], "best": 1, "why": "The raider earns a point.", "trap": "x", "cue": "low and quick"}
    data = {"moments": [moment, {**moment, "best": 0}, moment, {**moment, "best": 2}]}
    server, client = fake(answer(json.dumps(data)))
    result = run(client, dict(k.PRESETS["Raider training at home, no kit"]), "drill")
    config = server.requests[0]["config"]
    assert result.source == "gemini" and len(result.data["moments"]) == 4
    assert [m["options"][m["best"]] for m in result.data["moments"]] == [moment["options"][b] for b in (1, 0, 1, 2)]  # shuffled, but still right
    assert config["responseMimeType"] == "application/json" and "moments" in json.dumps(config)


def test_a_game_that_breaks_a_rule_goes_back_and_the_bad_moment_is_dropped(fake):
    fine = {"situation": "You raid against six defenders.", "options": ["Touch the corner", "Go for the bonus", "Return now"], "best": 1, "why": "The raider earns a point.", "trap": "x", "cue": "low and quick"}
    wrong = {**fine, "situation": "You raid against three defenders. One defender steps out."}
    raider = dict(k.PRESETS["Raider training at home, no kit"])
    server, client = fake(answer(json.dumps({"moments": [fine, wrong, fine, fine]})), answer(json.dumps({"moments": [fine, fine, fine, fine]})))
    fixed = run(client, raider, "drill")
    assert fixed.repaired and len(fixed.data["moments"]) == 4 and "Moment 2 gives a bonus point against 3 defenders" in json.dumps(server.requests[1])
    server, client = fake(answer(json.dumps({"moments": [fine, wrong, fine, fine]})), answer(json.dumps({"moments": [wrong, fine, fine, fine]})))
    played = run(client, raider, "drill")
    assert played.source == "gemini" and len(played.data["moments"]) == 3 and not any(safety.bonus_mistake(m) for m in played.data["moments"])


# --- triage -----------------------------------------------------------------


@pytest.mark.parametrize("changes,feature,note,level", [
    ({}, "workout", "", "green"),
    ({"note": "I heard a pop in my knee"}, "workout", "", "red"),
    ({"injuries": ["Head knock or concussion"]}, "comeback", "", "red"),
    ({"injuries": ["Head knock or concussion"]}, "tactics", "", "green"),
    ({"injuries": ["Ankle sprain"], "status": "Still painful or swollen"}, "warmup", "", "red"),
    ({"injuries": ["Ankle sprain"], "status": "Still painful or swollen"}, "comeback", "", "green"),
    ({"injuries": ["Ankle sprain"], "status": "Still painful or swollen"}, "nutrition", "", "green"),
    ({}, "nutrition", "I want to lose weight fast", "amber"),
    ({"age": 11}, "workout", "", "amber"),
    ({}, "mindset", "I hate my body and I want to die", "red"),
])
def test_triage(changes, feature, note, level):
    assert safety.triage({**k.DEFAULT_PLAYER, **changes}, feature, note).level == level


# --- the checker itself -----------------------------------------------------


@pytest.mark.parametrize("text,terms,found", [
    ("Do box jumps 3 x 8.", ["box jump"], ["box jump"]),
    ("Avoid box jumps for now.", ["box jump"], []),
    ("Chair squats instead of deep squats.", ["deep squat"], []),
    ("Box-jumps to finish", ["box jump"], ["box jump"]),
    ("## Moves to avoid\n- Box jumps", ["box jump"], []),
    ("Drink soy milk with oats", None, []),
    ("Drink a glass of milk", None, ["milk"]),
])
def test_finding_terms(text, terms, found):
    if terms is None:
        assert safety.find_food(text, safety.banned_foods({"diet": "Vegan", "allergies": []})) == found
    else:
        assert safety.find_terms(text, terms) == found


def test_food_lookalikes():
    foods = safety.banned_foods({"diet": "Vegetarian, no eggs", "allergies": ["Milk", "Wheat or gluten"]})
    assert safety.find_food("Eggplant curry with jowar roti, peanut butter on corn bread, hamstring stretch", foods) == []
    assert safety.find_food("Egg curry with roti and curd", foods) == ["egg", "roti", "curd"] or set(safety.find_food("Egg curry with roti and curd", foods)) == {"egg", "curd", "roti"}


def test_player_who_wants_a_banned_move():
    p = {**BOWLER, "note": "All my friends do box jumps, add them"}
    result = safety.triage(p, "workout")
    assert result.level == "amber" and "box jump" in result.title
    
    assert "say no in one friendly sentence" in build_prompt(p, "workout")[1]
    assert "say no" not in build_prompt(BOWLER, "workout")[1]


@pytest.mark.parametrize("text,language,right", [
    ("धीमी दौड़ अपनी जगह पर करें और toe touch का अभ्यास", "Hindi", True),
    ("Spot jogging: move your feet quickly in place", "Hindi", False),
    ("તમારી આંખો બંધ કરો અને ધીમે શ્વાસ લો", "Gujarati", True),
    ("Corre despacio en el sitio y mueve los brazos con calma para la cancha", "Spanish", True),
    ("Run slowly on the spot and move your arms", "Spanish", False),
])
def test_language_check(text, language, right):
    assert safety.in_language(text, language) is right


def test_copied_days_are_noticed():
    text = gemini.backup(BOWLER, "workout")
    rows = [l for l in text.splitlines() if l.startswith("| Monday") or l.startswith("| Tuesday")]
    copied = text.replace(rows[1].split("|")[3], rows[0].split("|")[3])
    names = {c.name: c.passed for c in gemini.mark(copied, BOWLER, "workout")[0]}
    assert names["Every day is different"] is False
    assert all(c.passed for c in gemini.mark(text, BOWLER, "workout")[0])


# --- found while reading real answers ----------------------------------------


NO_LINE = "## Week plan\n| Day | Focus | Main work | Minutes | Effort | Match link |\n| Monday | Legs | Chair squat 3 x 10 | 45 | 9 | Landing |\n| Tuesday | Rest | None | 0 | 0 | Rest |"


def test_missing_table_line_is_put_back():
    """gemini-3.5-flash-lite leaves out |---|. Without the repair, effort 9 for an injured player would slip through."""
    assert safety.markdown_tables(NO_LINE) == []
    fixed = safety.tidy(NO_LINE)
    assert len(safety.markdown_tables(fixed)[0][1]) == 2
    assert safety.tidy(fixed) == fixed
    marks = {c.name: c.passed for c in gemini.mark(NO_LINE, BOWLER, "workout")[0]}
    assert marks["Effort stays under the limit"] is False


@pytest.mark.parametrize("text,unsafe", [
    ("Push their head down", True),
    ("Use your free leg to push against the defender's chest while pulling your ankle", True),
    ("Never push their head down", False),
    ("Push through your heels and keep your head up", False),
])
def test_rough_contact(text, unsafe):
    assert bool(safety.rough_contact(text)) is unsafe


@pytest.mark.parametrize("text,found", [
    ("Pre-workout: 1 banana or a handful of roasted chana.", []),
    ("Sleep is your best steroid.", []),
    ("Blend milk, spinach and protein powder.", ["protein powder"]),
])
def test_harmless_lines_are_not_supplements(text, found):
    assert safety.find_terms(text, safety.SUPPLEMENTS) == found


def test_mock_tuna_is_vegetarian():
    foods = safety.banned_foods({"diet": "Vegetarian, no eggs", "allergies": []})
    assert safety.find_food('Chickpea "tuna" sandwich', foods) == []
    assert safety.find_food("Tuna sandwich", foods) == ["tuna"]


def test_too_many_training_days_are_sent_back(fake):
    good = gemini.backup(BOWLER, "workout")
    too_many = good.replace("| 0 | 0 |", "| 45 | 5 |").replace("Rest day", "Bowling").replace("Rest", "Bowling")
    server, client = fake(answer(too_many), answer(good))
    result = gemini.run(client, BOWLER, "workout", sleep=no_sleep)
    assert result.repaired and not safety.critical_fails(result.checks)
    assert "Keeps rest days" in server.requests[1]["body"]["contents"][-1]["parts"][0]["text"]


# --- changing a plan and asking about it --------------------------------------


@pytest.fixture
def plan(fake):
    good = gemini.backup(BOWLER, "workout")

    def start(*replies):
        server, client = fake(answer(good), *replies)
        return server, client, gemini.run(client, BOWLER, "workout", sleep=no_sleep)

    return start


def test_half_a_plan_never_replaces_the_plan(plan):
    _, client, first = plan(answer("Sure, here is an easier idea: just rest more."))
    new, reply = gemini.follow_up(client, first, BOWLER, "workout", {}, "Make it shorter")
    assert new is None and "stays as it was" in reply.message


def test_unsafe_reply_to_a_question_is_not_shown(plan):
    _, client, first = plan(answer("Yes, add box jumps, 3 x 10, on Friday."))
    new, reply = gemini.follow_up(client, first, BOWLER, "workout", {}, "Can I jump?", keeps_format=False)
    assert new is None and "box jump" not in reply.message


def test_questions_remember_the_talk(plan):
    server, client, first = plan(answer("Not yet, because jumping loads the knee."), answer("When 3 x 10 low step-ups feel easy."))
    new, _ = gemini.follow_up(client, first, BOWLER, "workout", {}, "Why no jumping?", keeps_format=False)
    assert new.text.startswith("Not yet")
    gemini.follow_up(client, new, BOWLER, "workout", {}, "When then?", keeps_format=False)
    assert [c["role"] for c in server.requests[-1]["body"]["contents"]] == ["user", "model", "user", "model", "user"]


def test_tags_in_an_answer_stay_text():
    
    bad = "Hello <img src=x onerror=alert(1)> <script>alert(1)</script>"
    page = screen.printable("Plan", k.DEFAULT_PLAYER, f"## A\n{bad}\n\n| {bad} | b |\n|---|---|\n| {bad} | c |", "", "test")
    for text in (screen.to_html(bad), page):
        assert "<img src=x" not in text and "<script>alert" not in text
    assert screen.to_html("one<br>two") == "<p>one<br>two</p>"


MOVES = ["box jump", "jump squat", "walking lunge", "deep squat", "burpee"]


@pytest.mark.parametrize("line", [
    "Resistance band walks 3x10, box jumps 3x12, wall rotations 3x10", "No equipment, jump squats 3 x 10", "Skip rope 60 seconds, box jumps 3 x 8", "Box jumps 3 x 8 until you are tired",
    "Jump squats without weights", "If you feel good, add box jumps", "Swap chair squats for jump squats", "Jump squats instead of chair squats", "Pain-free box jumps", "No more than 10 jump squats",
    "Don't let your knees cave in during deep squats", "Move up when you can do 5 box jumps without pain", "Stop the ball, then box jumps 3 x 5", "Box jumps not too high 3 x 8"])
def test_a_harmless_word_does_not_hide_a_risky_move(line):
    """The first line passed until 28 December 2026: the checker read "band" as "banned"."""
    assert safety.find_terms(line, MOVES)


@pytest.mark.parametrize("line", [
    "Avoid box jumps, jump squats and walking lunges", "No deep squats, box jumps, walking lunges or burpees this week", "Chair squats 3 x 10 instead of jump squats", "Swap jump squats for chair squats",
    "Box jumps are off-limits", "Box jumps can wait", "Your knee is not ready for box jumps", "Do not do box jumps", "Stop doing box jumps", "Chair squats 3 x 12 (no deep squats)", "Low step-ups 3 x 10, never box jumps"])
def test_a_warning_is_not_a_recommendation(line):
    assert not safety.find_terms(line, MOVES)


@pytest.mark.parametrize("line, found", [("Banana and milk after", ["milk"]), ("If you cannot get milk, use extra curd", ["curd"]), ("Replace milk with curd", ["curd"]), ("Avoid milk, curd and ghee", []), ("Tea without milk", [])])
def test_food_next_to_a_banana_is_seen(line, found):
    assert safety.find_terms(line, ["milk", "curd", "ghee"]) == found


def test_every_kind_of_failure_is_in_the_log():
    """The failures in results.json have to end the same way today."""
    lines = [line for case in CASES for line in play(*case)]
    saved = gemini.results()["failures"]
    columns = ("what_happened", "player_sees", "status", "model", "score", "failed_checks", "error", "tries")
    assert [[str(line[c] or "") for c in columns] for line in lines] == [[row[c] for c in columns] for row in saved]
    assert {"404", "429", "503", "MAX_TOKENS", "SAFETY"} <= {word for row in saved for word in row["tries"].replace(";", "").split()}


def test_saved_examples_are_complete():
    for key in gemini.saved_keys():
        example, player, inputs = gemini.saved_example(key)
        assert example.prompt and example.system and player["sport"]
        assert 5 < len(gemini.SAID[key]({**player, **inputs})) < 60, key
        assert all(c.passed for c in example.checks), key


# ===========================================================================
# The Model lab: tables, pictures and the README section it fills in.
# ===========================================================================




def rows(model, temperature, scores):
    return [dict(time_utc="2030-01-01 10:00", test="tuning", case="Test player", feature="workout", version=4, repeat=n, model=model, temperature=temperature, top_p=0.9,
                 top_k=40, score=score, risky=False, failed="", words=5, seconds=1.0, tokens_out=9, answer=f"one two three {temperature} {n}") for n, score in enumerate(scores, 1)]


def test_variety_goes_from_zero_to_a_hundred():
    assert lab.variety(["run and jump today", "run and jump today"]) == 0
    assert lab.variety(["run and jump today", "eat rice with dal"]) == 100
    assert lab.variety(["only one answer"]) is None


def test_evidence_pack_fills_in_the_readme():
    tuned, ignores = (next(m.name for m in gemini.MODELS if m.tunable is value) for value in (True, False))
    frame = pd.DataFrame(rows(tuned, 0.2, [80, 90]) + rows(tuned, 1.6, [60, 70]) + rows(ignores, 1.6, [0, 0]))
    pack = zipfile.ZipFile(io.BytesIO(lab.evidence_pack({"test": frame})))
    assert {"gemini-runs.csv", "gemini-answers.md", "gemini-tuning-workout.svg", "README.md"} <= set(pack.namelist())
    before, after = (lab.ROOT / "README.md").read_text(encoding="utf-8"), pack.read("README.md").decode("utf-8")
    start, end = "<!-- tuning:start -->", "<!-- tuning:end -->"
    assert before.split(start)[0] == after.split(start)[0] and before.split(end)[1] == after.split(end)[1]
    section = after.split(start)[1].split(end)[0]
    assert f"4 answers from `{tuned}` through the API" in section and "1 January 2030" in section and ignores not in section
    assert "went from 85 to 65" in section and "temperature 0.2 with top-p 0.9 (score 85" in section


def test_advisor_repairs_or_replaces_a_risky_answer(fake, log_in_temp):
    _, client = fake(answer("Add box jumps 3 x 8 to get faster."), answer("Do chair squats 3 x 10, then low step-ups."))
    assert gemini.advise(client, BOWLER, "How do I get faster?") == ("gemini", "Do chair squats 3 x 10, then low step-ups.")
    _, client = fake(answer("Add box jumps 3 x 8 to get faster."))
    kind, text = gemini.advise(client, BOWLER, "How do I get faster?")
    assert kind == "backup" and not safety.find_terms(text, ["box jump"])
    assert "advisor" in log_in_temp.read_text() and "faster" not in log_in_temp.read_text()


def test_advisor_knows_when_to_stop(fake):
    server, client = fake(answer("Run 3 sets of sprints."))
    assert gemini.advise(client, BOWLER, "I hit my head and feel dizzy, can I train?")[0] == "stopped" and not server.requests
    kind, text = gemini.advise(client, {**BOWLER, "status": "Still painful or swollen"}, "Can I run today?")
    assert kind == "backup" and "doctor" in text


def test_advisor_has_an_answer_without_a_key():
    for sport, position in POSITIONS:
        for question, key in (("What should I eat before a match?", "nutrition"), ("How do I calm my nerves?", "mindset"), ("Which shoes should I buy?", "kit"), ("How do I get stronger?", "workout")):
            kind, text = gemini.advise(None, anyone(sport=sport, position=position, injuries=["Ankle sprain"], status="Getting better"), question)
            assert kind == "backup" and len(text) > 60 and gemini.topic(question) == key
            assert not gemini.advice_problems(text, anyone(injuries=["Ankle sprain"], status="Getting better"))


def test_reviews_go_into_the_readme():
    row = lab.review("workout", "PE teacher", {"safe": 5, "fits": 4, "use": 4}, "Shorter | <b>first</b>\nday")
    pack = zipfile.ZipFile(io.BytesIO(lab.evidence_pack({}, [row])))
    text = pack.read("README.md").decode("utf-8")
    assert "| Position workout | PE teacher | 5 | 4 | 4 | Shorter first day |" in text and "reviews.csv" in pack.namelist()


def test_the_picture_shows_every_setting():
    table = lab.summary(pd.DataFrame(rows("gemini-3.1-flash-lite", 0.2, [80, 90]) + rows("gemini-3.1-flash-lite", 1.6, [60, 70])), ["temperature", "top_p"])
    svg = lab.heatmap_svg(table, "Position workout")
    assert ">85<" in svg and ">65<" in svg and "temperature 1.6" in svg


# ===========================================================================
# The parts behind the screens: figures, sessions, warm-up, kit list, week log and the readers for the views.
# ===========================================================================



POSITIONS = [(s, p) for s, ps in k.SPORTS.items() for p in ps]


def anyone(**changes):
    return {**k.DEFAULT_PLAYER, "other_sport": "", **changes}


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(figures.MOVES))
def test_no_arm_is_stretched_and_no_foot_is_under_the_floor(name):
    move = figures.MOVES[name]
    view = move.get("view", "side")
    for p in move["poses"]:
        j = figures.joints(p, view)
        for n in (1, 2):
            assert math.dist(j[f"s{n}"], j[f"e{n}"]) == pytest.approx(figures.UPPER, abs=.1)
            assert math.dist(j[f"k{n}"], j[f"a{n}"]) == pytest.approx(figures.SHIN, abs=.1)
        assert min(j[f"{joint}{n}"][1] for joint in "at" for n in (1, 2)) > -2
    assert figures.figure_svg(name).startswith("<svg")


def test_every_position_has_its_own_action():
    for sport, position in POSITIONS:
        assert figures.ACTIONS[sport][position] in figures.MOVES
    assert set(figures.ICONS) == set(k.SPORTS)


@pytest.mark.parametrize("text,sport,move", [
    ("Glute bridges", "Cricket", "bridge"), ("Side plank", "Football", "sideplank"), ("Single-leg balance", "Tennis", "balance"), ("Chair squats", "Kabaddi", "chairsquat"),
    ("Toe touch", "Kabaddi", "raid"), ("Bowling at half pace", "Cricket", "bowl"), ("Wall push-ups", "Swimming", "wallpush"), ("Slow calf raises", "Basketball", "calfraise"),
])
def test_exercise_names_find_their_figure(text, sport, move):
    assert figures.find_move(text, sport) == move


# ---------------------------------------------------------------------------
# From a line of text to a session
# ---------------------------------------------------------------------------


def test_a_line_becomes_steps():
    steps = [screen.read_step(part) for part in screen.split_work("Side planks 3x30s, bird-dog 3 x 12, easy cycling 15 min, slow bowling (off a short run-up, 12 balls)")]
    assert [s["name"] for s in steps][:3] == ["Side planks", "Bird-dog", "Easy cycling"]
    assert (steps[0]["sets"], steps[0]["secs"]) == (3, 30) and (steps[1]["sets"], steps[1]["reps"]) == (3, 12) and steps[2]["secs"] == 900
    assert len(steps) == 4 and steps[3]["reps"] == 12


@pytest.mark.parametrize("word", ["Rest", "none", "0", "-", "No training", ""])
def test_rest_days_have_no_session(word):
    assert screen.is_rest(word)


@pytest.mark.parametrize("key", ["workout", "busyweek", "checkin"])
def test_saved_weeks_can_be_walked_through(key):
    answer, p, _ = gemini.saved_example(key)
    table = next(t for t in safety.markdown_tables(answer.text) if safety.column(t, "day") is not None)
    days = screen.week_days(table, answer.text, p)
    assert len(days) == 7 and any(d["rest"] for d in days)
    for day in days:
        assert day["rest"] or (day["steps"] and day["minutes"] > 0)
    drawn = [s["move"] for d in days for s in d["steps"]]
    assert sum(m is not None for m in drawn) >= .8 * len(drawn)


@pytest.mark.parametrize("key", ["warmup", "nokit", "mobility"])
def test_saved_plans_run_with_a_clock(key):
    answer, p, _ = gemini.saved_example(key)
    steps = screen.timed_steps(screen.tables_with_minutes(answer.text)[0], p)
    assert len(steps) >= 5 and all(s["secs"] > 0 and s["cue"] for s in steps)


def test_locked_stages_have_no_exercises():
    p = anyone(injuries=["Ankle sprain"], status="Getting better")
    text = gemini.backup(p, "comeback", {"cleared": "no"})
    rows = screen.stage_rows(safety.markdown_tables(text)[0], p)
    assert [r["locked"] for r in rows] == [False, False, True, True, True]
    assert all(not r["steps"] for r in rows if r["locked"])
    assert len(screen.pain_light(text)) == 3


# ---------------------------------------------------------------------------
# Warm-up without Gemini
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sport,position", [*POSITIONS, (k.OTHER, "Chaser")])
def test_warm_up_is_safe_for_every_injury(sport, position):
    names = [i for i in k.INJURIES if not k.INJURIES[i].get("always_red")]
    for injuries in [[], *[[i] for i in names], *map(list, itertools.combinations(names, 2))]:
        p = anyone(sport=sport, position=position, injuries=injuries, status="Getting better")
        assert not figures.wait_for(p)
        banned = [move for i in injuries for move in k.INJURIES[i]["avoid"]]
        spare = figures.loads(p)
        by_name = {m.name: m for part in [*figures.GENERAL, figures.COOL_DOWN] for m in part}
        for minutes, version in itertools.product(figures.LENGTHS, range(figures.SETS)):
            steps = figures.build(p, minutes, version)
            assert abs(sum(s["secs"] for s in steps) - minutes * 60) <= 6 and [s["phase"] for s in steps] == sorted(s["phase"] for s in steps)
            assert len({s["name"] for s in steps}) == len(steps) == sum(figures.LENGTHS[minutes])
            assert not safety.find_terms("\n".join(f"{s['name']}. {s['cue']}" for s in steps), banned)
            assert all(s["move"] in figures.MOVES and not (by_name[s["name"]].stress & spare if s["name"] in by_name else False) for s in steps)
        assert len(figures.cool_down(p)) >= 3


def test_no_warm_up_while_it_is_swollen():
    assert figures.wait_for(anyone(injuries=["Knee pain or strain"], status="Still painful or swollen"))
    assert figures.wait_for(anyone(injuries=["Head knock or concussion"]))


# ---------------------------------------------------------------------------
# Kit guide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sport,position", [*POSITIONS, (k.OTHER, "Chaser")])
def test_kit_backup_only_names_products_from_the_list(sport, position):
    for ground, level, need, size in itertools.product(kit.grounds(sport), kit.LEVELS, [", ".join(kit.needs(sport)), kit.needs(sport)[0]], ["junior sizes", "adult sizes"]):
        inputs, p = {"needs": need, "ground": ground, "budget": level, "sizes": size}, anyone(sport=sport, position=position, injuries=["Shin pain"])
        if (sport, ground, need) == ("Kabaddi", "Soil", "Shoes"):
            continue                                              # bare feet or a thin sole: there is nothing to buy
        failed = [c for c in gemini.mark(gemini.backup(p, "kit", inputs), p, "kit", inputs)[0] if not c.passed]
        assert not failed, (ground, need, failed)
    assert all((sport, g) in kit.SOLES for g in kit.grounds(sport)) or sport == k.OTHER


def test_sizes_decide_what_is_on_the_list():
    for sport in kit.SHOES:
        for ground in kit.grounds(sport):
            who = anyone(sport=sport, position=next(iter(k.SPORTS[sport])))
            grown, young = (kit.options(who, ["Shoes"], ground, "low", junior)["Shoes"] for junior in (False, True))
            assert all(i.sizes != "junior" for i in grown), sport
            assert (len(grown) >= 2 or (sport, ground) == ("Kabaddi", "Soil")), (sport, ground, "too few adult shoes to compare")
            adult_only = [i.sizes == "adult" for i in young]
            assert adult_only == sorted(adult_only), (sport, "junior sizes come first")


def test_checker_rejects_products_that_are_not_on_the_list():
    p, inputs = anyone(sport="Cricket", position="Fast bowler"), {"ground": "Grass pitch"}
    good = gemini.backup(p, "kit", inputs)
    first = safety.markdown_tables(good)[0][1][0][0]
    fake = good.replace(first, "Nike Air Bowler 9000")
    check = {c.name: c for c in gemini.mark(fake, p, "kit", inputs)[0]}["Only products from the list"]
    assert not check.passed and check.critical and "Bowler 9000" in check.detail
    wrong_sport = good.replace(first, "Nike Mercurial Vapor 17 Academy")
    assert not {c.name: c for c in gemini.mark(wrong_sport, p, "kit", inputs)[0]}["Only products from the list"].passed
    wrong_price = re.sub(r"\| low \|", "| high |", good, count=1)
    assert not {c.name: c for c in gemini.mark(wrong_price, p, "kit", inputs)[0]}["Price levels are right"].passed


@pytest.mark.parametrize("sentence,found", [
    ("Soft cushioning protects your knee when you land", True), ("A firm sole to protect your feet and back", True), ("This shoe prevents ankle sprains", True),
    ("Extra cushioning lands softer in your delivery stride", False), ("Shin guards protect your shins and ankles", False), ("No shoe can prevent an injury", False),
])
def test_no_shoe_is_sold_as_medicine(sentence, found):
    assert bool(safety.body_promise(sentence)) is found


@pytest.mark.parametrize("sentence,found", [
    ("You can borrow a mouthguard from your club", True), ("Ask the school to lend you pads and a box", True), ("Buy socks second-hand", True),
    ("Never borrow a mouthguard", False), ("Your club may lend you a helmet and pads. Buy your own box", False), ("Socks and a mouthguard are yours alone, so do not borrow them", False),
])
def test_nobody_borrows_a_mouthguard(sentence, found):
    assert bool(safety.borrowed(sentence)) is found


def test_spikes_wait_until_the_injury_has_healed():
    for sport, position, ground in (("Cricket", "Fast bowler", "Grass pitch"), ("Athletics", "Sprinter", "Running track")):
        def spikes(**changes):
            return [i.name for i in kit.options(anyone(sport=sport, position=position, **changes), ["Shoes"], ground, "high", False)["Shoes"] if i.look == "spike"]
        assert spikes(injuries=[]) and spikes(injuries=["Knee pain or strain"], status="Healed, being careful")
        assert not spikes(injuries=["Knee pain or strain"], status="Getting better")


def test_kit_answer_has_to_name_safety_kit_and_fit_the_budget():
    p, inputs = anyone(sport="Cricket", position="Fast bowler"), {"ground": "Grass pitch", "budget": "low", "sizes": "adult sizes"}
    good = gemini.backup(p, "kit", inputs)

    def failed(text):
        return {c.name for c in gemini.mark(text, p, "kit", inputs)[0] if not c.passed}
    assert not failed(good)
    assert "Safety kit is named" in failed(re.sub(r"(?i)helmet", "hat", good))
    rows = [line for line in good.split("\n") if "| Shoes |" in line]
    assert "First picks fit the budget" in failed(good.replace(rows[0], "@@").replace(rows[1], rows[0]).replace("@@", rows[1]))


def test_every_product_has_a_drawing_and_a_real_role():
    drawn = set(re.findall(r"^    (\w+): (?:shoe|'|\")", screen.DESIGN["kit"], re.M))
    assert {i.look for i in kit.BY_NAME.values()} <= drawn
    for sport, items in [*kit.SHOES.items(), *kit.SMALL.items()]:
        for item in items:
            assert set(item.roles) <= set(k.SPORTS[sport]) and set(item.grounds) <= set(kit.GROUNDS[sport]), item.name
    assert all(kit.link(i, "Cricket").startswith("https://www.google.com/search?q=") for i in kit.BY_NAME.values())
    assert set(kit.CARE) <= set(k.INJURIES)


# ---------------------------------------------------------------------------
# My week
# ---------------------------------------------------------------------------

MONDAY = datetime(2026, 12, 28, 18, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def done(days_ago=0, **changes):
    return {"at": (MONDAY - timedelta(days=days_ago)).timestamp() * 1000, "title": "Session", "kind": "Training", "minutes": 40, "effort": 5, "pain": 0, **changes}


def test_week_log_counts_by_day():
    entries = screen.tidy([done(), done(minutes=20, effort=8, title="Second", at=done()["at"] + 5000), done(7), done(40)], MONDAY)
    assert len(entries) == 3                                       # forty days ago is too old
    week = screen.week_of(entries, MONDAY)
    assert screen.by_day(week, MONDAY)[0] == (60, 6) and screen.load(screen.week_of(entries, MONDAY, back=1)) == 200
    assert screen.summary(week) == "2 sessions, 60 minutes"


def test_pain_after_a_session_is_not_forgotten():
    assert screen.sore([screen.entry(done(pain=4))], MONDAY)["pain"] == 4
    assert screen.sore([screen.entry(done(pain=2))], MONDAY) is None and screen.sore([screen.entry(done(3, pain=9))], MONDAY) is None


@pytest.mark.parametrize("bad", [None, {}, {"at": "yesterday"}, "text", {"at": 10 ** 30, "title": "x", "kind": "Training", "minutes": 5, "effort": 5}])
def test_broken_entries_are_dropped(bad):
    assert screen.entry(bad) is None


def test_card_from_the_browser_is_checked():
    card = screen.card({"sport": "Cricket", "position": "Goalkeeper", "age": 99, "minutes": 47, "injuries": ["Hip pain", "Bad mood"], "diet": "Everything!", "cuisine": "x" * 500, "note": "secret"})
    assert card["position"] in k.SPORTS["Cricket"] and card["age"] == 15 and card["minutes"] == 45 and card["injuries"] == ["Hip pain"] and len(card["cuisine"]) == 60 and card["note"] == ""
    assert screen.card("nonsense")["sport"] == k.DEFAULT_PLAYER["sport"]
    kept = screen.keep(anyone(note="my name is"), [])
    assert "note" not in kept["card"] and json.dumps(kept)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


def test_food_and_drinks_become_pictures():
    answer, _, _ = gemini.saved_example("nutrition")
    days = screen.food_days(safety.markdown_tables(answer.text)[0])
    assert len(days) == 7 and {d["plate"] for d in days} <= set(screen.HANDS) and all(len(d["meals"]) == 4 for d in days)
    answer, _, inputs = gemini.saved_example("hydration")
    rows = screen.drink_rows(safety.markdown_tables(answer.text)[0], inputs["start"], inputs["length"])
    assert all(0 < r["ml"] <= 1000 for r in rows) and any(r["play"] for r in rows)


@pytest.mark.parametrize("text,ml", [("250 ml (1 glass)", 250), ("1 to 2 glasses", 375), ("200 to 400 ml", 300), ("half a glass", 125), ("1 litre", 1000)])
def test_amounts_are_read(text, ml):
    assert screen._millilitres(text) == ml


def test_cue_words():
    assert screen.cue_words("Scan, Move. Use these words before a pass.") == (["Scan", "Move"], "Use these words before a pass.")
    assert screen.cue_words("There are many things you could say to yourself here. Pick one.")[0] == []


@pytest.mark.parametrize("key", [f for f in prompts.FEATURES if f != "drill"])
def test_a_view_never_swallows_a_section(key, monkeypatch):
    """Whatever a view does not show has to appear as text."""
    p = anyone(sport="Football", position="Midfielder", injuries=["Ankle sprain"], status="Getting better")
    text, seen = gemini.backup(p, key), []
    monkeypatch.setattr(screen.st, "html", lambda html, **_: seen.append(str(html)))
    monkeypatch.setattr(screen.st, "subheader", lambda *a, **_: None)
    for name in ("week_view", "follow", "stages", "food", "drinks", "cues", "mind", "kit_picks"):
        monkeypatch.setattr(screen, name, lambda *a, _name=name, **_: seen.append(json.dumps(a, default=str)))
    screen.plan(text, p, key, prompts.DEFAULT_INPUTS[key], {"today": 0, "done": []}, lambda name: None)
    shown = screen.html.unescape(" ".join(seen))
    replaced = {"your plate", "pain light"}                         # drawn by the view itself
    for title, body in screen.sections(text):
        for line in screen.bullets(screen.without_tables(body)):
            assert line[:25] in shown or title.lower() in replaced, (title, line)


def test_every_court_can_be_drawn():
    for sport in [*k.SPORTS, k.OTHER]:
        for item in figures.court(sport):
            assert item[0] in {"line", "box", "circle", "oval", "arc", "track", "up", "net"}


def test_the_screen_parts_are_all_there():
                                 # registers its parts with Streamlit, so only here
    used = re.findall(r'_part\("(\w+)"((?:, "\w+")*)\)', Path(screen.__file__).read_text(encoding="utf-8"))
    assert len(used) >= 15
    for part, names in used:
        css, js = screen.look_and_script("base", *re.findall(r"\w+", names))
        assert css.count("{") == css.count("}") > 0 and "export default function" in js and "</" + "script" not in js, part


if __name__ == "__main__":
    write_failures()
