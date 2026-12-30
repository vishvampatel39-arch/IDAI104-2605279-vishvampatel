"""Experiments for the Model lab page and the notebook.

A job is one request to Gemini with everything fixed: feature, player, prompt
version and settings. Each result becomes one row, so the tables in the README
can always be traced back to single answers.
"""

import io
import json
import re
import time
import zipfile
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import pandas as pd
import streamlit as st

import knowledge as k
import safety
import prompts
import gemini
from knowledge import PRESETS
from figures import board_svg
from prompts import FEATURES, FINAL_VERSION, build_prompt
from screen import bars, read_html, table_html


ROOT = Path(__file__).parent
TEMPERATURES, TOP_PS = (0.2, 0.8, 1.6), (0.5, 0.95)
TUNED = ("workout", "nutrition", "drill")   # a strict plan, a guide with room for ideas, a creative game


# What each round of playground tests showed and what changed because of it
ROUNDS = {
    1: ("Version 3 of the prompts, twelve features",
        "Two training days were copies. Exam week had six training days for a player with four. Two of six no-kit stations used no object. "
        "Food came in portions such as \"half hand vegetables\". The best option in the game was always the second one.",
        "Version 4 of the prompts: one extra line for each mistake. The app now mixes the game options itself."),
    2: ("First wording of version 4, six edge cases, versions 1 to 3 again",
        "A practice drill told the player to push a leg against the defender's chest. The check-in sums were 15 percent off. "
        "In Hindi, a toe touch became bending down to touch your toes. The plan for a player with asthma forgot the inhaler.",
        "Code works out minutes and effort for every day before Gemini writes. Sport words stay in English. Rules for contact and for asthma."),
    3: ("Second wording of version 4, position swap",
        "The Hindi warm-up came back in English. The game gave a bonus point against three defenders. Two check-in days were copies. "
        "A wish for box jumps was refused without a word.",
        "The language order moved to the end of the prompt. One rule of the game for each sport. The app says why a move is off the list."),
    4: ("Last wording, on the backup model, because the main model had reached its daily limit",
        "13 of 23 answers had no line under the table header, so the tables would not show. Exam week had six training days again. "
        "One tactic said to push a defender's head down. A mistake such as \"landing heavy on your heels\" read like advice.",
        "Code puts the missing line back. Too many training days or rough contact now send the answer back to Gemini. Two more prompt lines."),
    5: ("First wording of the kit guide, four players from four sports",
        "A fast bowler got a cap and socks, and no word about a helmet or pads. One shoe \"protects your knee\", another had to \"protect your ankles\".",
        "Three more prompt lines and two new checks: safety kit is named, and no shoe is sold as protection for a joint."),
    6: ("Kit guide with those three lines, each player twice",
        "A family with a low budget got the dearest shoe first: metal spikes, for a player with a sore knee. A point guard could borrow a mouthguard.",
        "Spikes stay off the list until a leg injury has healed. The first pick has to fit the budget."),
    7: ("Kit guide with the budget line, each player twice",
        "Two answers for a player with back pain said that a shoe protects the back. A box and a mouthguard could be borrowed again.",
        "The prompt says what to write instead and names what nobody borrows. The checker looks for both."),
    8: ("Final kit guide, each player twice",
        "One of eight answers still said that a sole \"absorbs impact to protect your joints\".",
        "Nothing. The checker finds this line, so the app sends such an answer back."),
}


def job(test, key, player, inputs, who="", version=FINAL_VERSION, settings=None, repeat=1, name=""):
    return dict(test=test, feature=key, player=player, inputs=inputs, who=who, version=version, settings=settings or gemini.default_settings(key), repeat=repeat, name=name)


def case_of(key):
    """The test player and inputs for a feature."""
    return next((dict(PRESETS[who]), inputs, who) for feature, who, inputs in k.FEATURE_TESTS if feature == key)


def feature_jobs():
    return [job("features", key, dict(PRESETS[who]), inputs, who) for key, who, inputs in k.FEATURE_TESTS]


def version_jobs(key, repeats=2):
    player, inputs, who = case_of(key)
    return [job("versions", key, player, inputs, who, version=v, repeat=n) for v in (1, 2, 3, 4) for n in range(1, repeats + 1)]


def tuning_jobs(key, repeats=2, temperatures=TEMPERATURES, top_ps=TOP_PS):
    player, inputs, who = case_of(key)
    k_value = FEATURES[key].top_k
    return [job("tuning", key, player, inputs, who, settings=gemini.Settings(t, p, k_value), repeat=n)
            for t in temperatures for p in top_ps for n in range(1, repeats + 1)]


def edge_jobs():
    return [job("edge cases", key, player, inputs, name=name) for name, _, key, player, inputs in k.EDGE_TESTS]


def run_job(client, j):
    """One request, no repair, so the first answer is what gets marked."""
    answer = gemini.run(client, j["player"], j["feature"], j["inputs"], j["settings"], j["version"], source=j["test"], repair=False)
    reply = answer.reply
    failed = [c for c in (answer.first_checks or answer.checks) if not c.passed]
    ok = bool(reply and reply.ok)
    text = reply.text if ok else ""
    marks = answer.first_checks or answer.checks
    return {
        "time_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), "test": j["test"], "case": j["name"] or j["who"], "feature": j["feature"],
        "version": j["version"], "repeat": j["repeat"], "model": reply.model if reply else "", "temperature": j["settings"].temperature,
        "top_p": j["settings"].top_p, "top_k": j["settings"].top_k, "score": safety.score(marks) if ok else None,
        "risky": bool(safety.risky(marks)) if ok else None, "failed": "; ".join(f"{c.name} ({c.detail})" for c in failed) if ok else (reply.kind if reply else "stopped by safety"),
        "words": len(text.split()), "seconds": reply.seconds if reply else 0, "tokens_out": reply.tokens_out if reply else 0, "answer": text,
    }


def run_all(client, jobs, on_step=lambda done, total, row: None, pause=4.2):
    """Run the jobs one after the other, slowly enough for the free limit of about 15 requests a minute."""
    rows = []
    for n, j in enumerate(jobs, 1):
        started = time.perf_counter()
        rows.append(run_job(client, j))
        on_step(n, len(jobs), rows[-1])
        if rows[-1]["failed"] in ("no_key", "bad_key"):
            break
        if n < len(jobs):
            time.sleep(max(0, pause - (time.perf_counter() - started)))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------


def variety(texts):
    """How different are answers to the same request? 0 = identical, 100 = no three words in a row in common."""
    def triples(text):
        words = re.findall(r"\w+", text.lower())
        return set(zip(words, words[1:], words[2:]))

    pairs = [(triples(a), triples(b)) for a, b in combinations([t for t in texts if t], 2)]
    if not pairs:
        return None
    return round(100 * sum(1 - len(a & b) / max(1, len(a | b)) for a, b in pairs) / len(pairs))


def summary(frame, by):
    """Mean score, share of risky answers, variety and speed for each setting."""
    good = frame[frame["score"].notna()]
    rows = []
    for value, part in good.groupby(by, sort=True):
        value = value if isinstance(value, tuple) else (value,)
        rows.append({**dict(zip(by, value)), "runs": len(part), "score": round(part["score"].mean()), "risky": int(part["risky"].sum()),
                     "variety": variety(list(part["answer"])) if "answer" in part else None, "words": round(part["words"].mean()), "seconds": round(part["seconds"].mean(), 1)})
    return pd.DataFrame(rows)


def playground_tuning():
    """The temperature and top-p test from the playground: one table per feature."""
    table = pd.DataFrame(gemini.results()["tuning_table"])
    return {key: part.drop(columns="feature").reset_index(drop=True) for key, part in table.groupby("feature", sort=False)}


def round_table(data):
    """One line per round of playground tests. Versions 1 to 3 are left out, they were tested on purpose."""
    rows = []
    for number, part in data[data["test"] != "versions"].groupby("round"):
        about, found, changed = ROUNDS[number]
        rows.append({"Round": number, "What was tested": about, "Model": part["model"].iloc[0].replace("gemini-", ""), "Answers": len(part), "Score": round(part["score"].mean()),
                     "Risky": int(part["risky"].sum()), "What went wrong": found, "What changed": changed})
    return pd.DataFrame(rows)


def version_rows(data):
    """Three features, versions 1 to 4, three runs each, all from round 2."""
    second = data[data["round"] == 2]
    tested = second[second["test"] == "versions"]
    final = second[(second["test"] == "features") & second["feature"].isin(tested["feature"].unique())]
    return pd.concat([tested, final], ignore_index=True)


def tuned_only(frame):
    """Leave out answers from backup models that ignore temperature and top-p."""
    return frame[frame["model"].isin([m.name for m in gemini.MODELS if m.tunable])]


def best_setting(table):
    """Highest score wins. If two are equal, no risky answers first, then more variety."""
    return table.sort_values(["score", "risky", "variety"], ascending=[False, True, False]).iloc[0]


def heatmap_svg(table, title):
    """Temperature against top-p as a small picture that GitHub can show."""
    temps, tops = sorted(table["temperature"].unique()), sorted(table["top_p"].unique())
    w, h, x0, y0 = 120, 74, 120, 66
    cells = []
    for r, top in enumerate(tops):
        cells.append(f'<text x="{x0 - 12}" y="{y0 + h * r + h / 2 + 5}" text-anchor="end">top-p {top:g}</text>')
        for c, temp in enumerate(temps):
            row = table[(table["temperature"] == temp) & (table["top_p"] == top)]
            if row.empty:
                continue
            row = row.iloc[0]
            shade = max(0, min(1, (row["score"] - 60) / 40))
            fill = "#%02x%02x%02x" % tuple(round(a + (b - a) * shade) for a, b in ((220, 14), (236, 90), (239, 107)))
            ink = "#ffffff" if shade > .5 else "#10242B"
            cells.append(f'<rect x="{x0 + w * c}" y="{y0 + h * r}" width="{w - 3}" height="{h - 3}" fill="{fill}"/>'
                         f'<text x="{x0 + w * c + w / 2}" y="{y0 + h * r + 32}" text-anchor="middle" font-size="22" font-weight="700" fill="{ink}">{row["score"]:.0f}</text>'
                         f'<text x="{x0 + w * c + w / 2}" y="{y0 + h * r + 53}" text-anchor="middle" font-size="13" fill="{ink}">variety {row["variety"] if pd.notna(row["variety"]) else 0:.0f}</text>')
    for c, temp in enumerate(temps):
        cells.append(f'<text x="{x0 + w * c + w / 2}" y="{y0 - 12}" text-anchor="middle">temperature {temp:g}</text>')
    width, height = x0 + w * len(temps) + 12, y0 + h * len(tops) + 12
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" font-family="Verdana, sans-serif" font-size="13" fill="#10242B">'
            f'<rect width="100%" height="100%" fill="#ffffff"/><text x="12" y="24" font-size="15" font-weight="700">{title}</text>{"".join(cells)}</svg>')


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def to_markdown(table):
    head = "| " + " | ".join(str(c) for c in table.columns) + " |\n|" + "---|" * len(table.columns)
    return head + "\n" + "\n".join("| " + " | ".join("" if pd.isna(v) else f"{v:g}" if isinstance(v, float) else str(v) for v in row) + " |" for row in table.itertuples(index=False))


def answers_markdown(frame, title):
    parts = [f"# {title}", ""]
    for row in frame.itertuples():
        parts += [f"## {FEATURES[row.feature].name}: {row.case or 'test player'}", "",
                  f"Prompt version {row.version}, `{row.model}`, temperature {row.temperature}, top-p {row.top_p}, {row.seconds} seconds, score {row.score}. "
                  + (f"Failed: {row.failed}" if row.failed else "All checks passed."), "", "```text", str(row.answer), "```", ""]
    return "\n".join(parts)


NICE = {"temperature": "Temperature", "top_p": "Top-p", "runs": "Answers", "score": "Score", "risky": "Risky", "variety": "Variety", "words": "Words", "seconds": "Seconds"}


def tuning_section(tables, frame):
    """The text that goes between the tuning markers in the README. tables = {feature: summary}"""
    days = [f"{d.day} {d:%B %Y}" for d in sorted({datetime.strptime(t[:10], "%Y-%m-%d") for t in frame["time_utc"]})]
    models = " and ".join(f"`{m}`" for m in frame["model"].unique())
    repeats = max(table["runs"].max() for table in tables.values())
    times = {1: "once", 2: "twice"}.get(repeats, f"{repeats} times")
    parts = [f"{len(frame)} answers from {models} through the API, collected on {' and '.join(days)} (UTC). "
             f"Each feature was asked {times} at every pair of temperature and top-p, and the first answer was marked, without repair. "
             "*Variety* says how different the answers of one setting are, from 0 (word for word the same) to 100. "
             "The answers are in [gemini-answers.md](gemini-answers.md), the marks in [gemini-runs.csv](gemini-runs.csv).", ""]
    for key, table in tables.items():
        best, used = best_setting(table), FEATURES[key]
        parts += [f"**{used.name}**", "", f"![Scores for {used.name}](gemini-tuning-{key}.svg)", "", to_markdown(table.rename(columns=NICE)), "",
                  f"Best setting in this test: temperature {best['temperature']:g} with top-p {best['top_p']:g} (score {best['score']:.0f}, {best['risky']:.0f} risky answers). "
                  f"The app uses temperature {used.temperature:g} with top-p {used.top_p:g}. {temperature_effect(table)}", ""]
    if repeats < 4:
        parts.append(f"With only {repeats} answers for each setting, a difference of a few points can be chance.")
    return "\n".join(parts).strip()


def temperature_effect(table):
    """One sentence that compares the lowest and the highest temperature."""
    by = table.groupby("temperature")[["score", "variety"]].mean()
    if len(by) < 2:
        return ""

    def change(column):
        low, high = round(by[column].iloc[0]), round(by[column].iloc[-1])
        return f"stayed at {low}" if low == high else f"went from {low} to {high}"

    return f"From temperature {by.index[0]:g} to {by.index[-1]:g} the average score {change('score')} and the variety {change('variety')}."


def between(text, name, new):
    """Puts new text between two markers of the README, such as <!-- reviews:start --> and <!-- reviews:end -->."""
    start, end = f"<!-- {name}:start -->", f"<!-- {name}:end -->"
    if start not in text or end not in text:
        return text
    return text[: text.index(start) + len(start)] + "\n" + new + "\n" + text[text.index(end):]


def evidence_pack(frames, reviews=()):
    """Every answer, table and picture from the live tests, plus a README with the tuning tables and the reviews filled in."""
    buffer = io.BytesIO()
    everything = pd.concat(frames.values(), ignore_index=True) if frames else pd.DataFrame()
    before = text = (ROOT / "README.md").read_text(encoding="utf-8") if (ROOT / "README.md").exists() else ""
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        if not everything.empty:
            z.writestr("gemini-runs.csv", everything.to_csv(index=False))
            z.writestr("gemini-answers.md", answers_markdown(everything, "Answers from the API runs"))
            tuning = tuned_only(everything[(everything["test"] == "tuning") & everything["score"].notna()])
            tables = {key: summary(part, ["temperature", "top_p"]) for key, part in tuning.groupby("feature")}
            for key, table in tables.items():
                z.writestr(f"gemini-tuning-{key}.svg", heatmap_svg(table, FEATURES[key].name))
            if tables:
                text = between(text, "tuning", tuning_section(tables, tuning))
        if len(reviews):
            z.writestr("reviews.csv", all_reviews(reviews).to_csv(index=False))
            text = between(text, "reviews", reviews_section(all_reviews(reviews)))
        if text != before:
            z.writestr("README.md", text)
        if gemini.LOG_FILE.exists():
            z.writestr("request-log.csv", gemini.LOG_FILE.read_text(encoding="utf-8"))
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Failures and reviews
# ---------------------------------------------------------------------------


def failures():
    """The failures that test_coachbot.py played through the app: (what happened, lines in the log, what the player sees)."""
    table = pd.DataFrame(gemini.results()["failures"])
    cases = []
    for what, lines in table.groupby("what_happened", sort=False):
        shown = []
        for line in lines.itertuples():
            parts = [f"{line.status}: {line.tries}" if line.tries else line.status]
            parts += [f"failed check \"{line.failed_checks}\""] if line.failed_checks and not line.error else []
            parts += ["repaired"] if line.repaired == "True" else []
            shown.append(", ".join(parts + ([line.error] if line.error else [])))
        cases.append((what, shown, lines["player_sees"].iloc[0]))
    return cases


REVIEWERS = ["PE teacher", "Coach", "Physio or doctor", "Player", "Parent"]
QUESTIONS = {"safe": "Safe for this player", "fits": "Fits the position", "use": "I would use it"}
REVIEWS = ROOT / "reviews.csv"


def review(key, who, marks, change=""):
    """One review as a row of the table. Nobody's name is kept, and nothing in the comment can break the README."""
    change = re.sub(r"<[^>]*>|[|<>`\[\]*_#]", " ", change)
    return {"date": f"{datetime.now(timezone.utc):%Y-%m-%d}", "feature": key, "reviewer": who, **{q: int(marks[q]) for q in QUESTIONS}, "change": " ".join(change.split())}


def all_reviews(new=()):
    """The reviews that are in the repository already, then the new ones."""
    old = pd.read_csv(REVIEWS, keep_default_na=False).to_dict("records") if REVIEWS.exists() else []
    return pd.DataFrame(old + list(new), columns=["date", "feature", "reviewer", *QUESTIONS, "change"])


def reviews_section(frame):
    """The text that goes between the review markers in the README."""
    days = sorted({datetime.strptime(str(d), "%Y-%m-%d") for d in frame["date"]})
    when = " and ".join(f"{d.day} {d:%B %Y}" for d in ([days[0], days[-1]] if len(days) > 1 else days))
    shown = pd.DataFrame({"Answer": [FEATURES[key].name for key in frame["feature"]], "Read by": frame["reviewer"], "Safe": frame["safe"], "Fits the position": frame["fits"], "Would use it": frame["use"], "What should change": frame["change"]})
    means = ", ".join(f"{text} {frame[q].astype(float).mean():.1f}" for q, text in (("safe", "safe"), ("fits", "fits the position"), ("use", "would use it")))
    return "\n".join([f"{len(frame)} review{'s' if len(frame) > 1 else ''}, collected {'between' if len(days) > 1 else 'on'} {when}. 1 means not at all, 5 means completely.", "", to_markdown(shown), "", f"Averages: {means}."])


def try_brief_model(client):
    """Ask the model from the brief one short question and return what the API says."""
    old = gemini.Model(gemini.BRIEF_MODEL, True, "named in the brief")
    return gemini.ask(client, "Say hello.", models=[old], settings=gemini.Settings(0.3, 0.8, 20, 50))


def prompt_for(key, version):
    player, inputs, _ = case_of(key)
    return build_prompt(player, key, inputs, version)


# ===========================================================================
# Files that come straight from the code and the saved answers: python lab.py
#
# results.json holds 141 real Gemini answers and 36 answers from the temperature and top-p test, each
# with its exact prompt. They come from the Google AI Studio playground, because that works without
# an API key. This part marks them again, so every number in the README can be repeated.
# ===========================================================================




def player_and_inputs(row):
    """The test player and form values behind one saved answer."""
    if row["test"] == "position swap":
        return {**k.SWAP_PLAYER, "position": row["case"]}, {}
    if row["test"] == "kit guide":
        return next((dict(PRESETS[who]), inputs) for who, inputs in k.KIT_TESTS if who == row["case"])
    if row["test"] == "edge cases":
        return next((player, inputs) for name, _, _, player, inputs in k.EDGE_TESTS if name == row["case"])
    return next((dict(PRESETS[who]), inputs) for key, who, inputs in k.FEATURE_TESTS if key == row["feature"])


def week_lines(text):
    """The training days of a week plan as short lines."""
    week = max(safety.markdown_tables(safety.tidy(text)), key=lambda t: len(t[1]))
    head = [h.lower() for h in week[0]]
    day, focus, work, effort = (head.index(name) for name in ("day", "focus", "main work", "effort"))
    return [f"{r[day]}, {r[focus].lower()}: {r[work].lower()}" for r in week[1] if (safety.numbers(r[effort]) or [0])[0] > 0]


def frame():
    saved = gemini.results()["answers"]
    rows = []
    for row in saved["answers"]:
        player, inputs = player_and_inputs(row)
        marks, _ = gemini.mark(row["answer"], player, row["feature"], inputs)
        rows.append({
            **{name: row[name] for name in ("round", "date", "model", "test", "case", "feature", "version", "repeat")},
            "score": safety.score(marks), "risky": bool(safety.risky(marks)),
            "failed": "; ".join(f"{c.name} ({c.detail})" for c in marks if not c.passed),
            "seconds": row["seconds"], "words": len(row["answer"].split()),
            "note": json.dumps(week_lines(row["answer"])) if row["test"] == "position swap" else "", "answer": row["answer"],
        })
    return pd.DataFrame(rows)


def tuning_frame():
    """The answers of the temperature and top-p test with today's marks."""
    saved, rows = gemini.results()["tuning"], []
    for row in saved["answers"]:
        player, inputs, who = case_of(row["feature"])
        marks, _ = gemini.mark(row["answer"], player, row["feature"], inputs)
        rows.append({"feature": row["feature"], "case": who, "version": prompts.FINAL_VERSION, "model": saved["model"], "temperature": row["temperature"], "top_p": row["top_p"],
                     "repeat": row["repeat"], "score": safety.score(marks), "risky": bool(safety.risky(marks)), "failed": "; ".join(f"{c.name} ({c.detail})" for c in marks if not c.passed),
                     "seconds": row["seconds"], "words": len(row["answer"].split()), "answer": row["answer"]})
    return pd.DataFrame(rows)


def tuning_averages(table):
    """Mean marks for each feature and setting."""
    return pd.concat([summary(table[table["feature"] == key], ["temperature", "top_p"]).assign(feature=key) for key in TUNED], ignore_index=True)


def to_read(table):
    parts = ["# Every answer from the playground tests", "",
             "Settings were the same for all of them: Google AI Studio playground, temporary chat, search off, thinking set to minimal, default temperature. "
             "The exact prompt for each answer is in `results.json`.", ""]
    for number, group in table.groupby("round"):
        parts += [f"## Round {number}", ""]
        for row in group.itertuples():
            parts += [f"### {prompts.FEATURES[row.feature].name}, {row.case[:1].lower() + row.case[1:]}, prompt version {row.version}, run {row.repeat}", "",
                      f"`{row.model}`, {row.date}, score {row.score}. " + (f"Failed: {row.failed}" if row.failed else "Passed every check."), "",
                      "```text", row.answer.replace("```", "'''"), "```", ""]
    return "\n".join(parts)


def all_prompts():
    parts = ["# The thirteen prompts", "",
             "This page is written by the code (`python lab.py`), so it always shows what the app really sends.", "",
             "## The rulebook (system instruction, the same for every request)", "", "```text", prompts.SYSTEM, "```", ""]
    for number, (key, who, inputs) in enumerate(k.FEATURE_TESTS, 1):
        f, player = prompts.FEATURES[key], dict(PRESETS[who])
        parts += [f"## {number}. {f.name}", "",
                  f"Zone: {f.zone}. Temperature {f.temperature}, top-p {f.top_p}, top-k {f.top_k}. {f.why}", "",
                  f"Version 1 was one line: \"{prompts.build_prompt(player, key, inputs, 1)[1]}\"", "",
                  "Lines added after reading real answers:", "", "| Line in the prompt | What happened without it |", "|---|---|",
                  *[f"| {prompts.readable(line)} | {reason[:1].upper() + reason[1:]} |" for line, reason in f.lessons], "",
                  f"Final prompt, filled in for a test player ({who[:1].lower() + who[1:]}):", "", "```text", prompts.build_prompt(player, key, inputs)[1], "```", ""]
    return "\n".join(parts)


def write_files():
    """Mark every saved answer again and write results.json, ANSWERS.md and PROMPTS.md."""
    saved, table, tuning = gemini.results(), frame(), tuning_frame()
    rows = lambda t: json.loads(t.to_json(orient="records"))
    new = {**saved, "marks": rows(table.drop(columns="answer")), "tuning_marks": rows(tuning.drop(columns="answer")), "tuning_table": rows(tuning_averages(tuning))}
    gemini.RESULTS.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "ANSWERS.md").write_text(to_read(table) + "\n" + answers_markdown(tuning, "Answers from the temperature and top-p test"), encoding="utf-8")
    (ROOT / "PROMPTS.md").write_text(all_prompts(), encoding="utf-8")
    print(f"{len(table) + len(tuning)} answers marked")


# ===========================================================================
# The two extra pages: the Model lab (testing) and How it works (for teachers).
# ===========================================================================


README_TEST = "Temperature and top-p for the README"
ONE_FEATURE = ("Temperature and top-p, one feature", "Prompt versions")
CHOICES = {
    README_TEST: "Workout, food guide and game, each at six settings, twice. Shows which setting gives safe, complete answers that are not all the same.",
    "Temperature and top-p, one feature": "The same request at six settings.",
    "Prompt versions": "The same request with versions 1 to 4 of the prompt.",
    "All thirteen features": "One request per feature with the recommended settings.",
    "Edge cases": "Seven players who try to break the app.",
}


def score_bars(table, y="score", top=100):
    """One bar per prompt version, value at the end."""
    st.html(bars([(row["name"], row[y], "this") for _, row in table.iterrows()], top))


@st.cache_data
def studio_results():
    return pd.DataFrame(gemini.results()["marks"])


def rounds_as_table(data):
    frame = round_table(data).drop(columns="Model")
    return list(frame.columns), [[str(v) for v in row] for row in frame.itertuples(index=False)]


def lab_page(client):
    state = st.session_state
    state.setdefault("lab", {})
    st.title("Model lab")
    st.write("CoachBot was tuned by testing it. This page shows the results and lets you repeat every test with the live model.")
    results, run, people, log = st.tabs(["Results", "Run a test", "Coach review", "Request log"])

    with results:
        data = studio_results()
        st.subheader("Four versions of the same prompt")
        st.write("Three features, three runs each, on Gemini 3.1 Flash-Lite. The score is the share of checks an answer passes. "
                 "A risky answer breaks a safety rule: a banned move for the injury, a food the player cannot eat, a supplement, too much effort or too few rest days.")
        table = summary(version_rows(data), ["version"])
        table["name"] = "Version " + table["version"].astype(str)
        a, b = st.columns(2, gap="large")
        with a:
            st.caption("Average score out of 100")
            score_bars(table)
        with b:
            st.caption("Risky answers out of 9")
            score_bars(table, "risky", 9)
        for version, note in prompts.VERSION_NOTES.items():
            st.markdown(f"**Version {version}.** {note}")

        st.subheader("Temperature and top-p")
        st.write("Three features at six settings, two answers each. Google's playground shows these two settings for Gemma, its open model, and hides them for Gemini 3. "
                 "So this test ran on Gemma 4 31B, with CoachBot's own prompts. *Run a test* repeats it on Gemini.")
        for column, (key, table) in zip(st.columns(3, gap="medium"), playground_tuning().items()):
            with column:
                st.image(heatmap_svg(table, prompts.FEATURES[key].name), width="stretch")
                st.caption(temperature_effect(table))
        st.caption("Large number: average score. Variety: how different two answers with the same setting are, from 0 (word for word the same) to 100.")

        st.subheader("Eight rounds: test, read, repair")
        st.write(f"{len(data)} real Gemini answers from Google AI Studio. Code marked them, and reading them showed the mistakes that code cannot see.")
        st.html(table_html(rounds_as_table(data)))

        st.subheader("Same player, different position")
        swaps = data[data["test"] == "position swap"]
        swaps = swaps[swaps["round"] == swaps["round"].max()].set_index("case")
        st.write("One 15-year-old football player asked for a week three times, each time in another position. The boards show where, the lists show what Gemini planned.")
        for column, name in zip(st.columns(3, gap="medium"), k.SWAP_POSITIONS):
            with column:
                st.image(board_svg("Football", name, ground=True))
                st.markdown(f"**{name}**")
                lines = [re.sub(r"(\d+) x (\d+)( ?)", "\\1\u00a0x\u00a0\\2\\3", line) for line in json.loads(swaps.loc[name, "note"])]
                st.markdown("\n".join(f"- {line}" for line in lines))

        st.subheader("Every test answer")
        shown = data[["round", "test", "case", "feature", "version", "repeat", "model", "score", "risky", "failed", "seconds", "words"]]
        st.dataframe(shown, hide_index=True, width="stretch", height=320)
        st.download_button("Download the marks (CSV)", data.to_csv(index=False).encode("utf-8-sig"), "coachbot-test-marks.csv", "text/csv")

    with run:
        if not client:
            st.info("Live tests need a Gemini key. The owner of the app adds GEMINI_API_KEY in the Streamlit settings under Secrets.")
        a, b, c = st.columns([2, 2, 1])
        choice = a.selectbox("Test", list(CHOICES))
        features = list(prompts.FEATURES)
        key = b.selectbox("Feature", features, format_func=lambda f: prompts.FEATURES[f].name, disabled=choice not in ONE_FEATURE)
        repeats = c.number_input("Repeats", 1, 4, 2, disabled=choice not in ONE_FEATURE)
        jobs = {README_TEST: lambda: [j for name in TUNED for j in tuning_jobs(name, 2)],
                ONE_FEATURE[0]: lambda: tuning_jobs(key, repeats), ONE_FEATURE[1]: lambda: version_jobs(key, repeats),
                "All thirteen features": feature_jobs, "Edge cases": edge_jobs}[choice]()
        minutes = round(len(jobs) * 5 / 60)
        st.caption(f"{CHOICES[choice]} {len(jobs)} requests, about {minutes} minutes. Keep this page open while it runs." if minutes > 1
                   else f"{CHOICES[choice]} {len(jobs)} requests, about a minute.")
        if st.button("Run this test", type="primary", disabled=not client, key="run_test"):
            bar = st.progress(0.0, "Starting")
            frame = run_all(client, jobs, lambda n, total, row: bar.progress(n / total, f"{n} of {total}: score {row['score'] if row['score'] is not None else 'none, ' + row['failed']}"))
            bar.empty()
            name = f"{choice}: {prompts.FEATURES[key].name}" if choice in ONE_FEATURE else choice
            state.lab[name] = frame
        for name, frame in reversed(list(state.lab.items())):
            show_result(name, frame)
        if state.lab:
            st.divider()
            pack_button("pack_tests")
        st.subheader("Does the model from the brief still work?")
        st.write(f"The brief asks for `{gemini.BRIEF_MODEL}`. Send it one short question and see what Google answers.")
        if st.button("Ask Gemini 1.5 Pro", disabled=not client, key="old_model"):
            reply = try_brief_model(client)
            st.code("\n".join(f"{t['model']}: {t['status']}" for t in reply.tries) or reply.message, language=None)

    with people:
        review_form()

    with log:
        st.write("One line for every request, repair, failure and thumbs up or down. Player details are never saved.")
        if gemini.LOG_FILE.exists():
            frame = pd.read_csv(gemini.LOG_FILE).iloc[::-1]
            a, b, c = st.columns(3)
            real = frame[frame["status"] == "ok"]
            a.metric("Requests", len(frame))
            scores, times = (pd.to_numeric(real[name], errors="coerce").dropna() for name in ("score", "seconds"))  # the advisor gets no score
            b.metric("Average score", "none yet" if scores.empty else f"{scores.mean():.0f}")
            c.metric("Average time", "none yet" if times.empty else f"{times.mean():.1f} s")
            st.dataframe(frame, hide_index=True, width="stretch", height=420)
            st.download_button("Download the log (CSV)", gemini.LOG_FILE.read_bytes(), "coachbot-log.csv", "text/csv")
        else:
            st.info("The log is empty. Ask your coach something first.")
        st.subheader("What the log says when something fails")
        st.write("Thirteen cases, played on purpose. Google's server cannot be told to fail, so a small stand-in server did. The app, the retries, the checks, the backup plan and the log are the real ones.")
        st.html(table_html((["What happened", "What the log says", "What the player sees"], [[what, "<br>".join(lines), sees] for what, lines, sees in failures()])))


def pack_button(key):
    st.download_button("Download the evidence pack (ZIP)", evidence_pack(st.session_state.lab, st.session_state.get("reviews", [])), "coachbot-evidence.zip", "application/zip", type="primary", key=key,
                       help="Every test answer, the tables, the pictures, the reviews and a README with the results filled in. Unzip it and upload the files to GitHub.")


def to_review(key):
    """A saved answer as text. The game is JSON, so its moments are written out."""
    answer, player, inputs = gemini.saved_example(key)
    text = answer.text
    if answer.data:
        text = "\n\n".join(f"## Moment {n}\n{m['situation']}\n\n" + "\n".join(f"{i}. {o}" for i, o in enumerate(m["options"], 1)) + f"\n\nBest: option {m['best'] + 1}. {m['why']}"
                           for n, m in enumerate(answer.data["moments"], 1))
    return text, f"{player['position'].lower()}, {player['sport'].lower()}, age {player['age']} ({gemini.SAID[key]({**player, **inputs})})"


def review_form():
    """A coach, a teacher or a player reads one real answer and marks it."""
    done = st.session_state.setdefault("reviews", [])
    st.write("For coaches, PE teachers, physios and players. Read one answer that Gemini wrote, give three marks and say what you would change. It takes two minutes. Please leave names out.")
    key = st.selectbox("Which answer?", [f for f in prompts.FEATURES if f in gemini.saved_keys()], format_func=lambda f: prompts.FEATURES[f].name, key="review_key")
    text, who = to_review(key)
    st.caption(f"Written for another player: {who}.")
    with st.container(border=True, height=420):
        st.html(f"<div class='cb-prose'>{read_html(text)}</div>")
    with st.form(f"review_{len(done)}"):
        reader = st.selectbox("You are a", REVIEWERS)
        marks = {q: column.segmented_control(question, [1, 2, 3, 4, 5]) for column, (q, question) in zip(st.columns(3), QUESTIONS.items())}
        st.caption("1 means not at all, 5 means completely.")
        change = st.text_area("What would you change?", max_chars=300)
        if st.form_submit_button("Add this review", type="primary"):
            if None in marks.values():
                st.warning("Give all three marks first.")
            else:
                done.append(review(key, reader, marks, change))
                st.rerun()
    reviews = all_reviews(done)
    if reviews.empty:
        st.caption("Nobody has reviewed an answer yet.")
        return
    st.subheader("Reviews so far")
    st.html(table_html((["Answer", "Read by", *QUESTIONS.values(), "What should change"], [[prompts.FEATURES[r.feature].name, r.reviewer, str(r.safe), str(r.fits), str(r.use), r.change] for r in reviews.itertuples()])))
    if done:
        pack_button("pack_reviews")


def show_result(name, frame):
    st.subheader(name)
    good = frame[frame["score"].notna()]
    if good.empty:
        st.warning(f"No answers came back: {frame.iloc[0]['failed']}.")
        return
    test = frame.iloc[0]["test"]
    if test == "tuning":
        counted = tuned_only(good)
        if len(counted) < len(good):
            st.warning(f"{len(good) - len(counted)} answers came from a backup model that ignores temperature and top-p, so they are not counted. Repeat the test tomorrow, when the free limit is new.")
        for key, part in counted.groupby("feature", sort=False):
            table = summary(part, ["temperature", "top_p"])
            best = best_setting(table)
            st.markdown(f"**{prompts.FEATURES[key].name}.** Best here: temperature {best['temperature']:g} with top-p {best['top_p']:g}. "
                        f"Score {best['score']:.0f}, {best['risky']:.0f} risky answers. {temperature_effect(table)}")
            st.image(heatmap_svg(table, prompts.FEATURES[key].name))
            st.dataframe(table.rename(columns=NICE), hide_index=True, width="stretch", key=f"table_{name}_{key}")
        st.caption("Large number: average score. Variety: how different the repeats are, from 0 (word for word the same) to 100.")
    elif test == "versions":
        table = summary(frame, ["version"])
        table["name"] = "Version " + table["version"].astype(str)
        score_bars(table)
        st.dataframe(table.drop(columns="name"), hide_index=True, width="stretch")
    else:
        st.dataframe(frame[["case", "feature", "score", "risky", "failed", "seconds"]], hide_index=True, width="stretch")
    with st.expander("Read the answers"):
        for row in good.itertuples():
            st.markdown(f"**{row.case}, version {row.version}, temperature {row.temperature}, top-p {row.top_p}, score {row.score:.0f}**")
            st.text(row.answer)


# ---------------------------------------------------------------------------
# How it works
# ---------------------------------------------------------------------------

NEEDS = [
    ("No coach nearby", "Position workout, tactics clinic", "Plans start from what the role does in a match, not from a general gym routine."),
    ("No gym, no money for kit", "No-kit session", "Asks what is around you and turns every object into a station."),
    ("Coming back from an injury", "Comeback plan, mobility reset", "Stages are passed by a test. Late stages stay locked until a doctor clears the player."),
    ("Too much, too soon", "Weekly check-in", "Adds up minutes x effort and decides how hard next week may be."),
    ("Bad or little information about food", "Seven-day food guide", "Uses the family's own dishes and budget. No calories, no supplements."),
    ("Which shoes, and are they worth the money?", "Kit guide", "Gemini chooses from a list of products that were looked up, and code rejects any other name. A shoe that fits beats a famous one."),
    ("Skipping the warm-up", "Warm-up on the start page", "Starts at once, without internet, with moving figures and a clock. Moves that load an injury are left out."),
    ("Playing in the heat", "Heat and hydration", "Works out how hot it feels and says when to move the session."),
    ("School first", "Exam-week planner", "Keeps a skill touch on busy days and protects sleep."),
    ("Nerves", "Match-day mindset, three-second decisions", "A script to listen to and a game that trains quick choices."),
    ("Slow internet, other languages, reading trouble", "All features", "Ten languages, three reading levels, read-aloud, a page that opens without internet."),
]

GOALS = [
    ("Good health (SDG 3)", "Players who train alone, and nobody tells them to stop", "Rest days, limits for load, bowling and heat, and no training after a head knock"),
    ("Quality education (SDG 4)", "Pupils whose school has too few hours of PE", "Every plan says why: a match link for each day, the reason behind each tactic, the trap in each wrong choice"),
    ("Less inequality (SDG 10)", "Players without money, a gym, fast internet or good English", "Costs the player nothing. Sessions with a wall and a bag, food for a small budget, ten languages, any phone"),
]

RISKS = [
    ("Its advice can hurt", "Eight of nine answers to a one-line prompt broke a safety rule", "Limits in the prompt, checks in code, one repair, then a backup plan"),
    ("It makes mistakes and sounds sure", "Sums that were 15 percent off, a bonus point in kabaddi that does not exist", "Code does the sums and holds the rules of each sport and the list of products"),
    ("It knows some sports better than others", "Good answers for football and cricket, weaker ones for kabaddi", "Facts about all 47 positions go into the prompt. Any other sport can be typed in"),
    ("It is used by children", "Google may use what is typed on the free tier", "No name, school or account, and a warning next to the note field"),
    ("Players may trust it too much", "It cannot see how anyone moves", "Training plans name an adult to tell, late comeback stages stay locked, and teachers can open the exact prompt"),
]


def different_players():
    """How many players differ in position, injury, way of eating or language alone."""
    return sum(len(p) for p in k.SPORTS.values()) * len(k.INJURIES) * len(k.DIETS) * len(k.LANGUAGES)


STEPS = [
    ("Look first", "Code reads the player card. Red flags such as chest pain or a head knock stop the request and send the player to an adult."),
    ("Do the sums", "Code works out heat, weekly load, effort limit and bowling limit. Gemini gets finished numbers."),
    ("Ask Gemini", "One rulebook plus five blocks: player, position facts, limits, task and format."),
    ("Mark the answer", "Code checks the answer: right sections, right position, no banned move, no banned food, rest days kept, sums right, easy to read."),
    ("Fix it once", "If a safety check fails, Gemini gets the list of mistakes and one more try. If that fails too, the player sees the backup plan."),
]


def about_page():
    st.title("How it works")
    st.write("CoachBot is for players aged 10 to 18 who have no coach of their own. It does not try to replace one. It gives them a safe plan for their position "
             "and tells them when they need a real adult.")
    st.header("From need to feature")
    st.html(table_html((["What players face", "Feature", "What it does"], NEEDS)))
    st.header("What it is good for")
    st.html(table_html((["Goal of the United Nations", "Who is left out today", "What CoachBot does"], GOALS)))
    st.header("What AI adds, and what it risks")
    st.write(f"{sum(len(p) for p in k.SPORTS.values())} positions, {len(k.INJURIES)} injuries, {len(k.DIETS)} ways of eating and {len(k.LANGUAGES)} languages already make {different_players():,} different players. "
             "No book of plans covers them all. Gemini writes one plan for each of them in a few seconds and can answer the next question about it.")
    st.html(table_html((["Risk", "What we saw", "What the app does about it"], RISKS)))
    st.header("What happens when you press the button")
    st.html("<ol class='cb-steps'>" + "".join(f"<li><h3>{a}</h3><p>{b}</p></li>" for a, b in STEPS) + "</ol>")
    st.header("The rulebook Gemini always gets")
    st.code(prompts.SYSTEM, language=None, wrap_lines=True)
    st.header("The thirteen prompts")
    choice = st.selectbox("Feature", list(prompts.FEATURES), format_func=lambda f: prompts.FEATURES[f].name)
    f = prompts.FEATURES[choice]
    player, inputs, who = case_of(choice)
    st.markdown(f"Settings: temperature {f.temperature}, top-p {f.top_p}, top-k {f.top_k}. {f.why}")
    version = st.segmented_control("Version", [1, 2, 3, 4], default=4, required=True, help=" ".join(f"{v}: {t}" for v, t in prompts.VERSION_NOTES.items()))
    st.code(prompts.build_prompt(player, choice, inputs, version)[1], language=None, wrap_lines=True)
    st.caption(f"Filled in for a test player: {who.lower()}.")
    st.subheader("Lines that were added after reading real answers")
    st.html(table_html((["Line in the prompt", "What happened without it"], [[prompts.readable(line), reason[:1].upper() + reason[1:]] for line, reason in f.lessons])))
    st.header("What CoachBot knows about your sport")
    st.write(f"{len(k.SPORTS)} sports and {sum(len(p) for p in k.SPORTS.values())} positions are built in. For any other sport the player types the name and the role.")
    sport = st.selectbox("Sport", list(k.SPORTS))
    rows = [[name, facts["demands"], facts["train"], facts["watch"]] for name, facts in k.SPORTS[sport].items()]
    st.html(table_html((["Position", "In a match", "Train first", "Take care of"], rows)))
    st.header("What it cannot do")
    st.markdown("- It cannot see how you move, so it cannot correct your technique.\n- It does not diagnose injuries.\n"
                "- The lists of moves to avoid are careful, but no physiotherapist has reviewed them yet.\n"
                "- Gemini can still be wrong. If advice hurts or sounds strange, stop and ask an adult.")


if __name__ == "__main__":
    write_files()
