"""Text of an answer as HTML: sections, tables that fold on a phone, notes, and a page to save.
The moving parts further down get their style and script from design.html."""

import hashlib
import html
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import markdown
import pandas as pd
import streamlit as st
from streamlit import config

import knowledge as k
import kit
import figures
from figures import board_svg, figure_svg, find_move
from safety import column, effort_cap, markdown_tables, numbers, table_load
from prompts import FEATURES, ZONES, role


INK, SOFT, FLOOR = "#10242B", "#5B7078", "#0E5A6B"
VOICES = {"English": "en-GB", "Hindi": "hi-IN", "Gujarati": "gu-IN", "Marathi": "mr-IN", "Tamil": "ta-IN", "Spanish": "es-ES",
          "French": "fr-FR", "Portuguese": "pt-BR", "Arabic": "ar", "Swahili": "sw-KE"}

esc = html.escape


def sections(text):
    """Split an answer at its ## headings: [(title, body), ...]."""
    parts, title, body = [], "", []
    for line in text.splitlines():
        heading = re.match(r"\s*#{1,4}\s+(.*)", line)
        if heading:
            if title or "".join(body).strip():
                parts.append((title, "\n".join(body).strip()))
            title, body = heading.group(1).strip().strip("*").strip(), []
        else:
            body.append(line)
    parts.append((title, "\n".join(body).strip()))
    return [p for p in parts if p[0] or p[1]]


def inline(text):
    """**bold** and *italic* inside a table cell. Everything else is escaped."""
    text = esc(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    return re.sub(r"&lt;br\s*/?&gt;", "<br>", text)


def table_html(table):
    """On a wide screen a table, on a phone one card per row."""
    head, rows = table
    cells = "".join(f"<th scope='col'>{inline(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td data-label='{esc(head[i], quote=True)}'>{inline(c)}</td>" for i, c in enumerate(row)) + "</tr>" for row in rows)
    return f"<table class='cb-table'><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>"


def to_html(body):
    """Markdown to HTML. Tags inside the answer are shown as text, so nothing in it can run."""
    made = markdown.markdown(html.escape(body, quote=False), extensions=["tables", "sane_lists", "nl2br"])
    return re.sub(r"&lt;br\s*/?&gt;", "<br>", made)


def without_tables(body):
    return "\n".join(l for l in body.splitlines() if not l.strip().startswith("|")).strip()


def read_html(text):
    """The whole answer to read: headings, tables that fold on a phone, and text."""
    return "".join((f"<h3>{esc(name)}</h3>" if name else "") + "".join(table_html(t) for t in markdown_tables(body)) + to_html(without_tables(body)) for name, body in sections(text))


# ---------------------------------------------------------------------------
# Small pictures made of HTML
# ---------------------------------------------------------------------------

HEAT_STEPS = ["Normal", "Warm", "Hot", "Very hot", "Too hot"]


def heat_bar(plan, shade):
    """The heat decision, before Gemini is asked."""
    steps = "".join(f"<li class='{'on' if i == plan['level'] else ''}'>{name}</li>" for i, name in enumerate(HEAT_STEPS))
    sun = "" if shade else " Full sun can add up to 8 degrees, so the app plans for that."
    return (f"<div class='cb-heat level-{plan['level']}'><ol>{steps}</ol><p><strong>It feels like {plan['feels']} C.</strong> {esc(plan['call'])}{sun} "
            f"During play: {plan['low']} to {plan['high']} ml every 20 minutes.</p></div>")


def stop_card(title, message):
    return f"<section class='cb-stopcard' role='alert'><h2>{esc(title)}</h2><p>{esc(message)}</p></section>"


def notes(parts):
    """The short sections of an answer, side by side."""
    return "<div class='cb-notes'>" + "".join(f"<section><h3>{esc(title)}</h3><div class='cb-prose'>{to_html(body)}</div></section>" for title, body in parts) + "</div>"


def stop_box(title, body):
    return f"<section class='cb-stop'><h3>{esc(title)}</h3>{to_html(body)}</section>"


def bars(rows, best=None):
    """Named bars with the number at the end: [(name, value, colour class), ...]."""
    top = max([value for _, value, _ in rows] + [best or 1])
    return "<ul class='cb-bars'>" + "".join(f"<li><span>{esc(name)}</span><i><b class='{look}' style='width:{100 * value / top:.0f}%'></b></i><strong>{value:,.0f}</strong></li>" for name, value, look in rows) + "</ul>"


def diary_html(days, names):
    """Seven days of the player's own log. The bar is minutes, the number under it is effort."""
    top = max([minutes for minutes, _ in days] + [60])
    cells = "".join(f"<li><i><b style='height:{100 * minutes / top:.0f}%'></b></i><strong>{name[:3]}</strong><span>{f'{minutes} min' if minutes else 'free'}</span><span>{f'effort {effort}' if minutes else '&nbsp;'}</span></li>" for (minutes, effort), name in zip(days, names))
    return f"<ol class='cb-diary'>{cells}</ol>"


def checks_html(answer):
    """The checklist behind the "Checked" button."""
    rows = "".join(f"<li class='{'ok' if c.passed else 'no'}'><strong>{esc(c.name)}</strong><span>{esc(c.detail)}</span></li>" for c in answer.checks)
    fixed = ""
    if answer.repaired:
        names = ", ".join(c.name.lower() for c in answer.first_checks if not c.passed and c.critical)
        fixed = f"<p class='cb-fixed'>CoachBot sent the first answer back because of: {esc(names)}. This is the corrected one.</p>"
    return f"<div class='cb-checks'>{fixed}<ul>{rows}</ul></div>"


# ---------------------------------------------------------------------------
# A page to save: one file, works offline, prints on A4
# ---------------------------------------------------------------------------


def pictures(steps):
    """Two still figures for every exercise: where it starts and where it goes."""
    seen, items = set(), []
    for s in steps:
        if s.get("move") and s["name"].lower() not in seen and len(items) < 16:
            seen.add(s["name"].lower())
            items.append(f"<li>{figure_svg(s['move'], 0)}{figure_svg(s['move'], 1)}<b>{esc(s['name'])}</b><span>{esc(' '.join(x for x in (s.get('dose', ''), s.get('each', '')) if x))}</span></li>")
    return f"<section><h2>Your moves in pictures</h2><ul class='moves'>{''.join(items)}</ul></section>" if items else ""


def printable(title, player, text, board, source_line, steps=()):
    parts = []
    for name, body in sections(text):
        tables = "".join(table_html(t) for t in markdown_tables(body))
        stop = " class='stop'" if re.search(r"\bstop\b", name, re.I) else ""
        parts.append(f"<section{stop}><h2>{esc(name)}</h2>{tables}{to_html(without_tables(body))}</section>")
    who = f"{esc(player['position'])}, {esc(player.get('other_sport') or player['sport'])}, age {player['age']}"
    return f"""<!doctype html><html lang="{VOICES.get(player['language'], 'en')[:2]}"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>CoachBot: {esc(title)}</title><style>
body {{ font: 16px/1.5 'Atkinson Hyperlegible', system-ui, sans-serif; color: {INK}; margin: 0 auto; max-width: 900px; padding: 20px; }}
header {{ background: {FLOOR}; color: #fff; padding: 16px 20px; display: flex; gap: 20px; align-items: center; justify-content: space-between; }}
header svg {{ width: 200px; height: auto; flex: none; }} h1 {{ font-size: 30px; line-height: 1.1; margin: 0 0 4px; }} header p {{ margin: 0; }}
h2 {{ font-size: 21px; margin: 26px 0 6px; padding-top: 8px; border-top: 3px solid {FLOOR}; }} .stop {{ border-left: 6px solid #D64545; padding-left: 14px; }} .stop h2 {{ border: 0; }}
table {{ border-collapse: collapse; width: 100%; font-size: 14.5px; }} th, td {{ text-align: left; vertical-align: top; padding: 7px 10px 7px 0; border-bottom: 1px solid #C9D8DB; }}
.moves {{ list-style: none; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 12px; }} .moves li {{ border: 1px solid #C9D8DB; padding: 8px 10px; break-inside: avoid; }} .moves svg {{ width: 48%; height: 84px; }} .moves b, .moves span {{ display: block; font-size: 14.5px; line-height: 1.3; }}
footer {{ margin-top: 28px; font-size: 13.5px; color: {SOFT}; }} section {{ break-inside: avoid; }}
@media (max-width: 640px) {{ header svg {{ display: none; }} thead {{ display: none; }} tr {{ display: block; padding: 8px 0; border-bottom: 2px solid #C9D8DB; }} td {{ display: block; border: 0; padding: 2px 0; }} td::before {{ content: attr(data-label) ": "; font-weight: 700; }} }}
@media print {{ body {{ padding: 0; font-size: 12.5px; }} header {{ print-color-adjust: exact; -webkit-print-color-adjust: exact; }} }}
</style><header><div><h1>{esc(title)}</h1><p>{who}</p></div>{board}</header>{''.join(parts)}{pictures(steps)}
<footer>{esc(source_line)} General training advice for young players. It does not replace a doctor, physio or coach.</footer></html>"""


def week_load(text):
    return table_load(markdown_tables(text))


# ===========================================================================
# Turns parts of an answer into plain data for the moving parts of the screen.
#
# Gemini sends text with tables. A plate, a glass or a timeline needs names and numbers.
# If a part cannot be read, the function returns nothing and the app shows the text instead.
# ===========================================================================


clean = lambda text: re.sub(r"[*_`]", "", text).strip().strip('"\u201c\u201d')
HANDS = {"easy": ["2 fists", "1 fist", "1 palm"], "medium": ["1 and a half fists", "1 and a half fists", "1 palm"], "hard": ["1 fist", "2 fists", "1 palm"]}


def bullets(body):
    """The points of a list, without the marks in front."""
    return [clean(m.group(1)) for m in re.finditer(r"^\s*(?:[-*\u2022]|\d+[.)])\s+(.+)$", body, re.M)]


def food_days(table):
    """Seven days with a kind of plate and the meals."""
    head, rows = table
    day, plate = column(table, "day"), column(table, "plate")
    if day is None or plate is None:
        return []
    days = []
    for row in rows:
        kind = next((k for k in HANDS if k in row[plate].lower()), "medium")
        days.append({"day": clean(row[day]), "plate": kind, "meals": [[clean(head[i]), clean(c)] for i, c in enumerate(row) if i not in (day, plate) and clean(c)]})
    return days


def _millilitres(text):
    """'250 ml (1 glass)' is 250, '1 to 2 glasses' is 375."""
    ml = re.search(r"(\d+)\s*(?:(?:-|to|\u2013)\s*(\d+)\s*)?ml", text, re.I)
    if ml:
        return (int(ml.group(1)) + int(ml.group(2) or ml.group(1))) / 2
    count = numbers(text.replace("half", "0.5"))
    if re.search(r"glass|cup", text, re.I) and count:
        return 250 * sum(count[:2]) / len(count[:2])
    if re.search(r"lit(re|er)", text, re.I) and count:
        return 1000 * count[0]
    return 250


def _minutes(text):
    m = re.search(r"(\d{1,2})[:.](\d{2})\s*(am|pm)?", text, re.I)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + 12 if (m.group(3) or "").lower() == "pm" else int(m.group(1))
    return hour * 60 + int(m.group(2))


def drink_rows(table, start, length):
    """One entry per drink. Drinks that sit close together, or inside the session, count as training."""
    at = {"time": column(table, "time"), "drink": column(table, "drink"), "much": column(table, "how much", "amount"), "how": column(table, "remember")}
    if None in (at["time"], at["much"]):
        return []
    cell = lambda row, name: clean(row[at[name]]) if at[name] is not None else ""
    rows = [{"time": cell(r, "time"), "drink": cell(r, "drink") or "Water", "amount": re.sub(r"\s*\(.*\)", "", cell(r, "much")), "how": cell(r, "how"), "ml": _millilitres(cell(r, "much")),
             "sport": bool(re.search(r"sport|home-?made|electrolyte|lemon", cell(r, "drink"), re.I)), "at": _minutes(cell(r, "time"))} for r in table[1]]
    first = _minutes(str(start)) or 0
    for r in rows:
        r["play"] = r["at"] is not None and first <= r["at"] <= first + float(length)
    if any(r["sport"] for r in rows):                 # Gemini may move the session to a cooler hour. The sports drink shows where it went
        times = [r["at"] for r in rows if r["sport"] and r["at"] is not None]
        for r in rows:
            r["play"] = r["at"] is not None and bool(times) and min(times) <= r["at"] <= max(times)
    return rows


def script_parts(body):
    """The listening script in short pieces, cut at (pause)."""
    parts = [clean(re.sub(r"\s+", " ", p)) for p in re.split(r"[(\[]pause[)\]]|\n\s*\n", body, flags=re.I)]
    return [p for p in parts if p]


def cue_words(body):
    """The two cue words and the sentence about them."""
    text = clean(re.sub(r"\s+", " ", re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", body, flags=re.M)))
    first, _, rest = text.partition(". ")
    words = [clean(w).strip(".") for w in re.split(r",|/|;|\band\b|&", first) if clean(w)]
    if not 1 <= len(words) <= 3 or any(len(w.split()) > 3 for w in words):
        return [], text
    return words, rest.strip()


# ===========================================================================
# Turns a line such as "Side planks 3x30s, bird-dog 3x12, passing 20 min" into steps
# that the session screen can count: sets, repeats or seconds, and a figure to copy.
# ===========================================================================


SETS = re.compile(r"(\d+)\s*(?:x|\u00d7|sets?\s+(?:of|x))\s*(\d+)(?:\s*(?:-|to|\u2013)\s*(\d+))?\s*[- ]?(seconds?|secs?|s|minutes?|mins?|min|metres?|m)?\b", re.I)
TIME = re.compile(r"(\d+(?:\.\d+)?)\s*[- ]?(minutes?|mins?|min|seconds?|secs?|sec|s)\b", re.I)
COUNT = re.compile(r"(\d+)\s*(balls|overs?|reps?|repeats|times|deliveries|throws|shots|kicks|passes|serves|laps|lengths|x)\b(?!\s*\d)", re.I)
SIDES = re.compile(r"\b(each|per)\s+(side|leg|arm|way|foot|direction)\b|\beach\b(?!\w)|\bboth (sides|legs|arms)\b", re.I)
REST = re.compile(r"^\s*(none|no training|rest( day)?|full rest|off|recovery( day)?|0|-|)\s*(\(.*\))?\s*\.?\s*$", re.I)


def split_work(text):
    """Cut at commas, semicolons, plus signs and "then", but not inside brackets or numbers."""
    text = re.sub(r"[*_`]", "", text)
    parts, depth, start = [], 0, 0
    for m in re.finditer(r"[()]|,(?!\d)|;|\+|\.\s+(?=[A-Z0-9])|\bthen\b|<br\s*/?>", text):
        if m.group() == "(":
            depth += 1
        elif m.group() == ")":
            depth = max(0, depth - 1)
        elif not depth:
            parts.append(text[start:m.start()])
            start = m.end()
    parts.append(text[start:])
    return [p.strip(" .:-") for p in parts if p.strip(" .:-")]


def _seconds(number, unit):
    return round(float(number) * (60 if unit.lower().startswith("m") else 1))


def read_step(text, sport="", position=""):
    """One exercise: name, how much, and how the session screen has to count it."""
    step = {"sets": 1, "reps": 0, "secs": 0, "each": "", "dose": ""}
    left, sides = text, SIDES.search(text)
    m = SETS.search(text)
    if m:
        unit = (m.group(4) or "").lower()
        step["sets"] = max(1, min(8, int(m.group(1))))
        if unit.startswith("s") or unit.startswith("min"):
            step["secs"] = _seconds(m.group(2), unit)
            step["dose"] = f"{step['sets']} x {m.group(2)} {'sec' if unit.startswith('s') else 'min'}"
        elif unit == "m" and int(m.group(2)) <= 4:          # "3 x 2 m" are minutes, "5 x 10 m" are metres
            step["secs"], step["dose"] = int(m.group(2)) * 60, f"{step['sets']} x {m.group(2)} min"
        elif unit in ("m", "metre", "metres"):
            step["dose"] = f"{step['sets']} x {m.group(2)} m"
        else:
            step["reps"] = int(m.group(3) or m.group(2))
            step["dose"] = f"{step['sets']} x {m.group(2)}" + (f"-{m.group(3)}" if m.group(3) else "")
        left = text[:m.start()] + " " + text[m.end():]
    else:
        m = TIME.search(text)
        if m:
            step["secs"] = _seconds(m.group(1), m.group(2))
            step["dose"] = f"{m.group(1)} {'min' if m.group(2).lower().startswith('m') else 'sec'}"
            left = text[:m.start()] + " " + text[m.end():]
        elif COUNT.search(text) and "/" not in text and "%" not in text:
            m = COUNT.search(text)
            word = "times" if m.group(2).lower() in ("x", "rep", "reps", "repeats") else m.group(2).lower()
            step["reps"], step["dose"] = int(m.group(1)), f"{m.group(1)} {word}"
            left = text[:m.start()] + " " + text[m.end():]
    if sides:
        word = sides.group(2) or "side"
        step["each"] = f"each {word}"
        left = SIDES.sub(" ", left)
    name = re.sub(r"\(\s*\)", " ", left)
    name = re.sub(r"\b(reps?|repeats?|repetitions?|times|sets?)\b\.?", " ", name) if m else name
    name = re.sub(r"^\s*(of|for|and|x)\b|\b(of|for|and|at|with|x)\s*$", " ", re.sub(r"\s+", " ", name)).strip(" .,:;-")
    step["name"] = (name[:1].upper() + name[1:]) if name else text.strip()
    step["move"] = find_move(text, sport, position)
    return step


def cue_for(step, tips):
    """A short cue: first what Gemini wrote for this move, then CoachBot's own list."""
    for title, text, move in tips:
        if move and move == step["move"] or title.lower().rstrip("s") in step["name"].lower():
            return text
    name = step["name"].lower().rstrip("s")
    for e in k.EXERCISES:
        if e["name"].lower() == name or e["name"].lower() in name:
            return e["cue"][:1].upper() + e["cue"][1:] + "."
    return ""


def read_tips(text, sport=""):
    """The list under "Three moves to get right": [(name, cue, move), ...]."""
    tips = []
    for m in re.finditer(r"^\s*(?:[-*]|\d+\.)\s+\**([^:*\n]{3,40})\**\s*:\**\s*(.+)$", text, re.M):
        name = m.group(1).strip()
        if name.lower() not in ("easier", "harder", "green", "amber", "red"):
            tips.append((name, re.sub(r"[*_]", "", m.group(2)).strip(), find_move(name, sport)))
    return tips


def is_rest(work, minutes=None, effort=None):
    return bool(REST.match(work or "")) or minutes == 0 or effort == 0


def week_days(table, text, player):
    """A week plan as data for the week screen."""
    head, rows = table
    sport, position = player["sport"], player["position"]
    tips = read_tips(text, sport)
    at = {"day": column(table, "day") or 0, "focus": column(table, "focus"), "school": column(table, "school"), "work": column(table, "main", "training"),
          "minutes": column(table, "minute"), "effort": column(table, "effort"), "link": column(table, "link"), "lights": column(table, "lights")}
    days = []
    for row in rows:
        cell = {name: re.sub(r"[*_`]", "", row[i]).strip() if i is not None and i < len(row) else "" for name, i in at.items()}
        minutes, effort = (numbers(cell["minutes"]) or [0])[0], (numbers(cell["effort"]) or [0])[0]
        rest = is_rest(cell["work"], minutes, effort)
        steps = [] if rest else [read_step(part, sport, position) for part in split_work(cell["work"])]
        for step in steps:
            step["cue"] = cue_for(step, tips)
        days.append({"day": cell["day"], "focus": cell["focus"], "school": cell["school"], "work": cell["work"], "minutes": 0 if rest else minutes, "effort": 0 if rest else effort,
                     "link": cell["link"], "lights": cell["lights"], "rest": rest, "steps": steps})
    return days


def timed_steps(table, player):
    """Rows with minutes: a warm-up, a mobility flow or stations. Each row is one step with a clock."""
    minutes, name, how = column(table, "minute"), column(table, "move", "station"), column(table, "how to", "what to", "how it")
    if minutes is None or name is None:
        return []
    why, easier, thing = column(table, "why", "match action"), column(table, "easier"), column(table, "object")
    clean = lambda row, i: re.sub(r"[*_`]", "", row[i]).strip() if i is not None and i < len(row) else ""
    steps = []
    for row in table[1]:
        value = numbers(row[minutes])
        if not value or value[0] <= 0:
            continue
        title, about, thing_text = clean(row, name), clean(row, how), clean(row, thing)
        title = f"Station {title}" if title.isdigit() else title
        steps.append({"name": title, "sets": 1, "reps": 0, "secs": round(value[0] * 60), "each": "", "dose": f"{value[0]:g} min", "cue": about, "why": clean(row, why), "easier": clean(row, easier),
                      "object": thing_text[:1].upper() + thing_text[1:], "move": find_move(title, player["sport"], player["position"]) or find_move(about, player["sport"], player["position"])})
    return steps


def stage_rows(table, player):
    """A comeback table as data for the staircase."""
    at = {"goal": column(table, "goal"), "work": column(table, "do this", "what to"), "up": column(table, "move up", "test"), "back": column(table, "go back", "back if")}
    rows = []
    for row in table[1]:
        cell = {name: re.sub(r"[*_`]", "", row[i]).strip() if i is not None and i < len(row) else "" for name, i in at.items()}
        locked = bool(re.search(r"\block", cell["work"], re.I))
        rows.append({**cell, "goal": cell["goal"][:1].upper() + cell["goal"][1:], "locked": locked, "steps": [] if locked else stage_steps(cell["work"], player)})
    return rows


def pain_light(text):
    """What to do at green, amber and red: Gemini's own words if they are there, else CoachBot's."""
    said = {m.group(1).lower(): re.sub(r"[*_]", "", m.group(2)).strip() for m in re.finditer(r"^\s*[-*]\s+\**(green|amber|red)\**[^:\n]*:\**\s*(.+)$", text, re.M | re.I)}
    usual = {"green": "Carry on as planned.", "amber": "Take a rest day, then go back one stage.", "red": "Stop for today and tell an adult. Have it looked at before you train again."}
    return [f"{said.get(c, '')[:1].upper()}{said.get(c, '')[1:]}" or usual[c] for c in usual]


def stage_steps(work, player):
    """The exercises of one comeback stage."""
    steps = [read_step(part, player["sport"], player["position"]) for part in split_work(work)]
    for step in steps:
        step["cue"] = cue_for(step, [])
    return steps


def tables_with_minutes(text):
    return [t for t in markdown_tables(text) if column(t, "minute") is not None]


# ===========================================================================
# My week: what the player did, how hard it was and whether it hurt.
#
# The entries come from session mode. They live in this browser visit. If the player ticks
# "Remember on this device", the browser keeps a copy, and nobody else ever sees it.
# Everything that comes back from the browser is checked here first, because it can be old or edited.
# ===========================================================================


KEEP_DAYS, KINDS = 28, ("Warm-up", "Training", "Comeback", "Mobility", "Home session")


def now(zone):
    """The player's own time. A phone without a known time zone gets India's, where the app was made."""
    try:
        return datetime.now(ZoneInfo(zone or "Asia/Kolkata"))
    except Exception:  # an unknown name from the browser
        return datetime.now(ZoneInfo("Asia/Kolkata"))


def entry(value):
    """One finished session, or None if something about it is not right."""
    try:
        made = {"at": int(value["at"]), "title": str(value["title"])[:80], "kind": value["kind"] if value["kind"] in KINDS else "Training", "minutes": max(1, min(240, int(value["minutes"]))),
                "effort": max(1, min(10, int(value["effort"]))), "pain": max(0, min(10, int(value.get("pain") or 0))), "day": int(value["day"]) if value.get("day") in range(7) else None}
        datetime.fromtimestamp(made["at"] / 1000)
        return made
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def tidy(entries, today):
    """The last four weeks, oldest first, without doubles."""
    first = (today - timedelta(days=KEEP_DAYS)).timestamp() * 1000
    good = {e["at"]: e for e in map(entry, entries if isinstance(entries, list) else []) if e and first <= e["at"] <= today.timestamp() * 1000 + 86_400_000}
    return [good[at] for at in sorted(good)]


def week_of(entries, today, back=0):
    """The entries of this week (Monday to Sunday), or of a week before."""
    monday = (today - timedelta(days=today.weekday() + 7 * back)).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = monday.timestamp() * 1000, (monday + timedelta(days=7)).timestamp() * 1000
    return [e for e in entries if start <= e["at"] < end]


def by_day(entries, today):
    """Minutes and average effort for each weekday."""
    days = [[0, 0] for _ in range(7)]
    for e in entries:
        slot = days[datetime.fromtimestamp(e["at"] / 1000, today.tzinfo).weekday()]
        slot[1] = (slot[0] * slot[1] + e["minutes"] * e["effort"]) / (slot[0] + e["minutes"])
        slot[0] += e["minutes"]
    return [(minutes, round(effort)) for minutes, effort in days]


def load(entries):
    return sum(e["minutes"] * e["effort"] for e in entries)


def summary(entries):
    if not entries:
        return "Nothing logged yet"
    minutes = sum(e["minutes"] for e in entries)
    return f"{len(entries)} session{'s' if len(entries) > 1 else ''}, {minutes} minute{'s' if minutes > 1 else ''}"


def sore(entries, today):
    """The last session of the past day, if it hurt 3 or more afterwards."""
    recent = [e for e in entries if e["at"] >= (today.timestamp() - 86_400) * 1000]
    return recent[-1] if recent and recent[-1]["pain"] >= 3 else None


# ---------------------------------------------------------------------------
# The player card, as it comes back from the browser
# ---------------------------------------------------------------------------

CHOICES = {"level": k.LEVELS, "goal": k.GOALS, "intensity": list(k.INTENSITY), "style": k.STYLES, "status": list(k.INJURY_STATUS), "diet": list(k.DIETS), "budget": ["Low", "Medium"], "energy": k.ENERGY,
           "language": k.LANGUAGES, "reading": list(k.READING)}
LISTS = {"injuries": list(k.INJURIES), "allergies": list(k.ALLERGENS), "kit": k.KIT}
RANGES = {"age": (10, 18), "days": (1, 6), "minutes": (15, 90), "calories": (0, 6000)}


def card(kept):
    """Only values the card really offers. Anything else falls back to the standard card."""
    kept = kept if isinstance(kept, dict) else {}
    made = {**k.DEFAULT_PLAYER, "other_sport": "", "calories": 0}
    for name, options in CHOICES.items():
        if kept.get(name) in options:
            made[name] = kept[name]
    for name, options in LISTS.items():
        if isinstance(kept.get(name), list):
            made[name] = [v for v in options if v in kept[name]]
    for name, (low, high) in RANGES.items():
        if isinstance(kept.get(name), int) and low <= kept[name] <= high:
            made[name] = kept[name]
    made["minutes"] = 5 * round(made["minutes"] / 5)
    for name, longest in {"cuisine": 60, "other_sport": 40}.items():
        made[name] = str(kept.get(name) or "")[:longest]
    sport = kept.get("sport")
    if sport == k.OTHER:
        made.update(sport=sport, position=str(kept.get("position") or "")[:40])
    elif sport in k.SPORTS:
        made.update(sport=sport, position=kept["position"] if kept.get("position") in k.SPORTS[sport] else next(iter(k.SPORTS[sport])))
    return made


def keep(player, entries):
    """What the browser may store. The free note stays out, because it can hold private things."""
    return {"card": {name: value for name, value in player.items() if name != "note"}, "week": entries}


# ===========================================================================
# The parts of the screen that are more than a form: the hall floor, the body, session mode.
#
# Each part is a small Streamlit component with one part of design.html: the style on top, the
# script below it. Python hands over plain data and gets a short message back when the player
# taps something.
# ===========================================================================


DESIGN = dict(re.findall(r"<!-- part: (\w+) -->\n(.*?)(?=\n+<!-- part: |\Z)", (Path(__file__).parent / "design.html").read_text(encoding="utf-8"), re.S))
THEME = {
    "font": "Atkinson Hyperlegible Next, Atkinson Hyperlegible, sans-serif", "headingFont": "Sofia Sans Extra Condensed, Arial Narrow, sans-serif",
    "headingFontSizes": ["3.1rem", "2.5rem", "1.8rem", "1.4rem"], "headingFontWeights": [800, 800, 800, 700], "baseFontSize": 17, "baseRadius": "4px", "showWidgetBorder": True,
    "light.primaryColor": "#0E5A6B", "light.backgroundColor": "#FFFFFF", "light.secondaryBackgroundColor": "#EEF5F6", "light.textColor": "#10242B", "light.borderColor": "#C9D8DB", "light.linkColor": "#0B6E83",
    "dark.primaryColor": "#7CCBDA", "dark.backgroundColor": "#0D2027", "dark.secondaryBackgroundColor": "#17323B", "dark.textColor": "#EAF4F5", "dark.borderColor": "#2B4851", "dark.linkColor": "#7CCBDA",
}


def set_theme():
    """Colours and letters. They are set here and not in a .streamlit folder, so the project is one flat list of files.
    The app follows the light or dark setting of the phone or computer."""
    if config.get_option("theme.light.primaryColor") != THEME["light.primaryColor"]:
        for name, value in THEME.items():
            config.set_option(f"theme.{name}", value)
        config.set_option("client.toolbarMode", "viewer")
        config.set_option("browser.gatherUsageStats", False)
        st.rerun()
    st.html(DESIGN["fonts"])
    st.html(DESIGN["page"])


def look_and_script(*files):
    """Streamlit wants style and script apart, so this takes them out of the files."""
    texts = [DESIGN[file] for file in files]
    return ["\n".join(found for text in texts for found in re.findall(rf"<{tag}[^>]*>\n(.*?)</{tag}>", text, re.S)) for tag in ("style", "script")]


def _part(name, *files):
    css, js = look_and_script("base", *files)
    return st.components.v2.component(f"coachbot_{name}", html=f'<div class="{name}"></div>', css=css, js=js)


_floor = _part("floor", "figure", "floor")

# Names that are too long to stand next to each other on a phone
TAGS = {"Doubles front-court player": "Front court", "Doubles rear-court player": "Rear court", "Singles player": "Singles", "Serve-and-volley player": "Serve and volley", "All-court player": "All-court",
        "Doubles net player": "Net player", "Middle-distance runner": "Middle distance", "Long-distance runner": "Long distance", "Butterfly swimmer": "Butterfly", "Corner defender": "Corner", "Cover defender": "Cover"}


@st.cache_data
def _courts():
    """Lines, positions and moves for every sport. They never change, so they are built once."""
    courts, names = {}, ["ready", *figures.ICONS.values()]
    for sport in [*k.SPORTS, k.OTHER]:
        roles = [{"name": n, "spots": f["spots"], "demands": f["demands"], "tag": TAGS.get(n, n), "move": figures.move_for(sport, n)} for n, f in k.SPORTS.get(sport, {}).items()]
        courts[sport] = {"lines": figures.court(sport), "size": figures.SIZES.get(sport, 66), "roles": roles}
        names += [r["move"] for r in roles]
    sports = [{"name": s, "move": figures.ICONS.get(s, "ready")} for s in courts]
    return {"sports": sports, "courts": courts, "moves": figures.moves_json(names)}


def floor(player, about, care, preset, n, on_pick, on_preset):
    data = {**_courts(), "sport": player["sport"], "sportname": player.get("other_sport", ""), "position": player["position"], "about": about, "care": care, "presets": list(k.PRESETS), "preset": preset, "n": n,
            "unknown": "Type your sport and position below, and Gemini works out what they ask of you."}
    return _floor(data=data, key="floor", on_pick_change=on_pick, on_preset_change=on_preset)


_body = _part("body", "body")


def body(picked, n, on_tap):
    """Tap where it hurts. Sends back the whole list of injuries."""
    return _body(data={"names": list(k.INJURIES), "picked": picked, "n": n}, key="body", on_tapped_change=on_tap)


_warmup = _part("warmup", "figure", "session", "warmup")
ALWAYS = ["ready", "drink"]                          # session mode needs these for breaks


def spoken(player):
    """The role inside a sentence. Typed roles such as "Chaser" get a small letter too."""
    name = role(player) or "player"
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def warmup(player, on_done, on_longer):
    """Warm up at once, without Gemini. Comes back with how long and how hard it was."""
    everything = figures.everything(player)
    names = [step["move"] for sets in everything["lengths"].values() for steps in sets for step in steps] + [step["move"] for step in everything["cool"]]
    data = {**everything, "line": figures.line(player, spoken(player)), "about": f"{player['sport']}{player['position']}{player['injuries']}", "moves": figures.moves_json(names + ALWAYS)}
    return _warmup(data=data, key="warmup", on_done_change=on_done, on_longer_change=on_longer)


_kit = _part("kit", "kit")


def _card(item, sport, why="", check=""):
    return {"name": item.name, "look": item.look, "level": kit.LEVELS.index(item.price) + 1, "price": kit.LEVEL_TEXT[item.price], "sizes": kit.SIZE_NOTE[item.sizes] if item.brand else "", "must": item.must, "brand": item.brand,
            "why": why or item.good[:1].upper() + item.good[1:] + ".", "check": check, "link": kit.link(item, sport)}


def kit_list(player, wanted, ground, level, junior):
    """What is on CoachBot's list, before Gemini is asked."""
    found = kit.options(player, wanted, ground, level, junior)
    groups = []
    for kind, items in found.items():
        first = items[:4]
        if len(items) > 4 and not any(player["position"] in i.roles for i in first):      # always show one that is made for this position
            first[3] = next((i for i in items[4:] if player["position"] in i.roles), first[3])
        if first:
            groups.append({"kind": kind, "items": [_card(i, player["sport"]) for i in first]})
    empty = f"No shoes to buy here. On this ground it is {kit.sole(player['sport'], ground)}." if "Shoes" in wanted and not found["Shoes"] else ""
    return _kit(data={"groups": groups, "empty": empty}, key="kitlist")


def kit_picks(table, sport, key="kitpicks"):
    """The products Gemini chose, with its reasons."""
    at = {name: column(table, name) for name in ("product", "why", "check")}
    groups = {}
    for row in table[1]:
        item = kit.find(row[at["product"]], kit.SMALL.get(sport, ()))
        if item:
            groups.setdefault(item.kind, []).append(_card(item, sport, *[re.sub(r"[*_`]", "", row[at[n]]).strip() if at[n] is not None else "" for n in ("why", "check")]))
    return _kit(data={"groups": [{"kind": kind, "items": items} for kind, items in groups.items()], "empty": ""}, key=key)


_menu = _part("menu", "figure", "menu")
MENU = {"warmup": "legswing", "nokit": "press", "busyweek": "study", "comeback": "stepup", "mobility": "hipflexor", "checkin": "clipboard", "nutrition": "eat", "hydration": "drink", "kit": "lace",
        "tactics": "coachboard", "drill": "decide", "mindset": "calm"}


def menu(player, chosen, n, on_pick):
    """The thirteen features as tiles with a moving player."""
    shows = {"workout": figures.move_for(player["sport"], player["position"]), **MENU}
    zones = [{"name": zone, "line": line, "features": [{"key": f.key, "name": f.name, "line": f.line, "move": shows[f.key]} for f in FEATURES.values() if f.zone == zone]} for zone, line in ZONES.items()]
    return _menu(data={"zones": zones, "chosen": chosen, "n": n, "role": f"{player['sport']} {player['position']}", "moves": figures.moves_json(shows.values())}, key="menu", on_pick_change=on_pick)


# ---------------------------------------------------------------------------
# Plans you can follow
# ---------------------------------------------------------------------------

_week = _part("week", "figure", "session", "plan", "week")
_follow = _part("follow", "figure", "session", "plan", "follow")
_stages = _part("stages", "figure", "session", "plan", "stages")


def _id(text):
    """Changes with every new answer, so that a plan starts at the top again."""
    return hashlib.md5(text.encode()).hexdigest()[:10]


def week_view(table, text, player, cap, today, done, on_done, key="week"):
    """Seven days with a figure for every exercise."""
    days = week_days(table, text, player)
    moves = figures.moves_json([s["move"] for d in days for s in d["steps"]] + ["sit", *ALWAYS])
    return _week(data={"id": _id(text), "days": days, "cap": cap, "today": today, "done": done, "moves": moves, "lang": VOICES[player["language"]]}, key=key, on_done_change=on_done)


def follow(steps, text, player, title, button, word, why, save, on_done, kind, key="follow"):
    """Rows with minutes that run one after the other."""
    data = {"id": _id(text + title), "steps": steps, "title": title, "button": button, "word": word, "whyword": why, "save": save, "kind": kind, "moves": figures.moves_json([s["move"] for s in steps] + ALWAYS),
            "lang": VOICES[player["language"]]}
    return _follow(data=data, key=key, on_done_change=on_done)


def stages(rows, light, text, player, on_done, key="stages"):
    """The comeback staircase."""
    own = figures.move_for(player["sport"], player["position"])
    moves = figures.moves_json([s["move"] for r in rows for s in r["steps"]] + ["walk", "bridge", "balance", own, *ALWAYS])
    return _stages(data={"id": _id(text), "stages": rows, "light": light, "own": own, "moves": moves, "lang": VOICES[player["language"]]}, key=key, on_done_change=on_done)


# ---------------------------------------------------------------------------
# Food, drinks, tactics, mindset and the game
# ---------------------------------------------------------------------------

_food, _drinks, _cues, _mind, _game, _memory = _part("food", "food"), _part("drinks", "drinks"), _part("cues", "cues"), _part("mind", "mind"), _part("game", "figure", "game"), _part("memory", "memory")


def food(days, shopping, text, today, key="food"):
    return _food(data={"id": _id(text), "days": days, "hands": HANDS, "shopping": shopping, "today": today}, key=key)


def drinks(rows, text, key="drinks"):
    return _drinks(data={"id": _id(text), "rows": rows}, key=key)


def cues(table, key="cues"):
    return _cues(data={"rows": [[clean(c) for c in row[:3]] for row in table[1]]}, key=key)


def mind(moments, script, reset, words, how, player, text, key="mind"):
    return _mind(data={"id": _id(text), "moments": moments, "script": script, "reset": reset, "words": words, "how": how, "lang": VOICES[player["language"]]}, key=key)


def game(moments, player, key="game"):
    move = figures.move_for(player["sport"], player["position"])
    return _game(data={"id": _id(str(moments)), "moments": moments, "role": spoken(player), "move": move, "moves": figures.moves_json([move])}, key=key)


def memory(keep, loaded, on_loaded):
    """Keeps the card and the log in the browser, if the player wants that."""
    return _memory(data={"keep": keep, "loaded": loaded}, key="memory", on_loaded_change=on_loaded)


_jump = _part("jump", "jump")


def jump(n, arrived=False):
    """Moves the page down to the chosen feature when n goes up, or when the player arrives from the advisor."""
    return _jump(data={"n": n, "arrived": arrived}, key="jump")


_busy = _part("busy", "figure", "busy")


def busy(player, key):
    """A moving player while Gemini writes. The browser keeps it moving although Python is waiting."""
    move = MENU.get(key) or figures.move_for(player["sport"], player["position"])
    return _busy(data={"move": move, "moves": figures.moves_json([move])}, key="busy")


# ===========================================================================
# Puts an answer on the screen.
#
# Every feature has its own view: a week you can walk through, a staircase, plates, glasses, a game.
# A view only takes over the parts it can read. Everything else appears as text under it, and the
# whole answer is always there as text too, so nothing that Gemini wrote gets lost.
# ===========================================================================


LEAD = {"workout": "this week's aim", "busyweek": "the deal this week", "checkin": "what your week says", "comeback": "where you are now", "hydration": "today's call", "tactics": "the one idea", "kit": "what to look for"}


class Parts:
    """The sections of an answer. A view takes what it can show, the rest stays."""

    def __init__(self, text):
        self.text, self.left = text, sections(text)

    def take(self, *words):
        """Remove the first section whose title has one of these words and return its text."""
        for i, (title, body) in enumerate(self.left):
            if any(w in title.lower() for w in words):
                self.left.pop(i)
                return body
        return ""

    def table(self, *columns, number=0):
        """The table that has one of these columns. Text next to the table stays."""
        found = []
        for i, (title, body) in enumerate(self.left):
            for table in markdown_tables(body):
                if column(table, *columns) is not None:
                    found.append((i, title, body, table))
        if len(found) <= number:
            return None
        i, title, body, table = found[number]
        rest = without_tables(body)
        self.left[i] = (title, rest)
        return table

    def drop_empty(self):
        self.left = [(t, b) for t, b in self.left if b.strip()]


# ---------------------------------------------------------------------------
# One view per feature. Each returns True if it could show the main part
# ---------------------------------------------------------------------------


def _show_week(parts, p, inputs, week, on_done):
    table = parts.table("day")
    if not table:
        return False
    week_view(table, parts.text, p, effort_cap(p), week["today"], week["done"], on_done("week"))
    return True


def _show_follow(parts, p, title, button, word, why, on_done, number=0, save=True, kind=None, key="follow"):
    table = parts.table("minute", number=number)
    steps = timed_steps(table, p) if table else []
    if not steps:
        return False
    follow(steps, parts.text, p, title, button, word, why, save, on_done(key), kind or title, key=key)
    return True


def _show_warmup(parts, p, inputs, week, on_done):
    if not _show_follow(parts, p, "Warm-up", "Start warm-up", "moves", "Why:", on_done):
        return False
    if markdown_tables(parts.text)[1:]:
        st.subheader("Cool-down")
        _show_follow(parts, p, "Cool-down", "Start cool-down", "moves", "Why:", on_done, save=False, key="cooldown")
    return True


def _nokit(parts, p, inputs, week, on_done):
    name = parts.left[0][0]
    if name.lower() not in ("check your space", "stations"):
        about = parts.left.pop(0)[1]
        st.html(f"<h3 class='cb-title'>{esc(name)}</h3><div class='cb-lead'>{to_html(about)}</div>")
    return _show_follow(parts, p, name, "Start the session", "stations", "Copies:", on_done, kind="Home session")


def _mobility(parts, p, inputs, week, on_done):
    return _show_follow(parts, p, "Mobility flow", "Start the flow", "moves", "Why:", on_done, kind="Mobility")


def _comeback(parts, p, inputs, week, on_done):
    table = parts.table("stage")
    if not table:
        return False
    parts.take("pain light")
    stages(stage_rows(table, p), pain_light(parts.text), parts.text, p, on_done("stages"))
    return True


def _nutrition(parts, p, inputs, week, on_done):
    table = parts.table("plate")
    days = food_days(table) if table else []
    if not days:
        return False
    parts.take("your plate")
    food(days, bullets(parts.take("shopping")), parts.text, week["today"])
    return True


def _hydration(parts, p, inputs, week, on_done):
    table = parts.table("time")
    rows = drink_rows(table, inputs.get("start", "16:00"), inputs.get("length", 60)) if table else []
    if not rows:
        return False
    drinks(rows, parts.text)
    return True


def _tactics(parts, p, inputs, week, on_done):
    table = parts.table("if you see", "see")
    if not table or len(table[0]) < 3:
        return False
    cues(table)
    return True


def _mindset(parts, p, inputs, week, on_done):
    table = parts.table("when")
    if not table:
        return False
    moments = [[clean(c) for c in (row + ["", ""])[:3]] for row in table[1]]
    script, reset = script_parts(parts.take("listen")), bullets(parts.take("reset"))
    words, how = cue_words(parts.take("cue words"))
    mind(moments, script, reset, words, how, p, parts.text)
    if how and not words:
        parts.left.append(("Your two cue words", how))
    return True


def _show_kit(parts, p, inputs, week, on_done):
    table = parts.table("product")
    if not table:
        return False
    kit_picks(table, p["sport"])
    return True


VIEWS = {"workout": _show_week, "busyweek": _show_week, "checkin": _show_week, "warmup": _show_warmup, "nokit": _nokit, "mobility": _mobility, "comeback": _comeback, "nutrition": _nutrition, "hydration": _hydration,
         "tactics": _tactics, "mindset": _mindset, "kit": _show_kit}


def plan(text, p, key, inputs, week, on_done):
    """Show a whole answer. week says which day it is and which days are done."""
    parts = Parts(text)
    lead = parts.take(LEAD[key]) if key in LEAD else ""
    if lead:
        st.html(f"<div class='cb-lead'>{to_html(lead)}</div>")
    if not VIEWS[key](parts, p, inputs, week, on_done):
        for title, body in parts.left:
            for table in markdown_tables(body):
                st.html(table_html(table))
    parts.left = [(title, without_tables(body)) for title, body in parts.left]
    parts.drop_empty()
    warning = r"\bstop\b|heat signs"
    short = [part for part in parts.left if not re.search(warning, part[0], re.I)]
    if short:
        st.html(notes(short))
    for title, body in parts.left:
        if re.search(warning, title, re.I):
            st.html(stop_box(title, body))


def as_text(text, key):
    """The answer the way Gemini wrote it, and its tables for a spreadsheet."""
    with st.expander("The whole answer as text"):
        for title, body in sections(text):
            if title:
                st.markdown(f"**{title}**")
            for table in markdown_tables(body):
                st.html(table_html(table))
            prose = without_tables(body)
            if prose:
                st.html(f"<div class='cb-prose'>{to_html(prose)}</div>")
        for n, (head, rows) in enumerate(markdown_tables(text)[:1]):
            sheet = pd.DataFrame(rows, columns=head).to_csv(index=False).encode("utf-8-sig")
            st.download_button("Download the table (CSV)", sheet, f"coachbot-{key}.csv", "text/csv", key=f"csv_{key}_{n}")


def steps_of(text, p, key):
    """Every exercise in an answer, for the pictures on the page to save."""
    steps = []
    for table in markdown_tables(text):
        if key in ("workout", "busyweek", "checkin") and column(table, "day") is not None:
            steps += [s for day in week_days(table, text, p) for s in day["steps"]]
        elif key == "comeback" and column(table, "stage") is not None:
            steps += [s for row in stage_rows(table, p) for s in row["steps"]]
        elif key in ("warmup", "nokit", "mobility"):
            steps += timed_steps(table, p)
    return steps


def page_to_save(answer, p, key):
    """One HTML file that works without internet and prints on A4."""
    source = {"gemini": f"Written by {answer.reply.model if answer.reply else 'Gemini'} and checked by CoachBot AI.", "saved": "Saved Gemini answer from testing."}.get(answer.source, "Backup plan from CoachBot AI.")
    return printable(FEATURES[key].name, p, answer.text, board_svg(p["sport"], p["position"]), source, steps_of(answer.text, p, key))
