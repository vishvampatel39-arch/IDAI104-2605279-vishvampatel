"""CoachBot AI: a virtual coach for young players without one.

Run it with:  streamlit run app.py

This file is the page: the hall floor, the player card, the warm-up, the menu and the questions
for each feature. The other files:
  knowledge.py  sports, positions, injuries, food, sums      kit.py       shoes and shorts that really exist
  prompts.py    the rulebook and the thirteen prompts        safety.py    red flags and checks
  gemini.py     ask Gemini, repair, backup plan, log         figures.py   moving figures, courts, warm-up
  screen.py     how an answer looks                          design.html  style and script of the screen
  lab.py        Model lab and How it works                   results.json every answer from testing
"""

import os
from datetime import time as clock
from functools import partial

import pandas as pd
import streamlit as st

import knowledge as k
import kit
import figures
import safety
import prompts
import gemini
import screen
from lab import about_page, lab_page


S = st.session_state

st.set_page_config(page_title="CoachBot AI", page_icon=screen.DESIGN["icon"], layout="wide", initial_sidebar_state="collapsed")
screen.set_theme()
st.logo(screen.DESIGN["logo"], size="large")


# ---------------------------------------------------------------------------
# Gemini connection
# ---------------------------------------------------------------------------


def api_key():
    try:
        key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:  # there is no secrets file at all
        key = ""
    return (key or os.environ.get("GEMINI_API_KEY", "")).strip()


@st.cache_resource
def client_for(key):
    return gemini.make_client(key) if key else None


CLIENT = client_for(api_key())
MAX_REQUESTS = 40  # per visit, so one visitor cannot use up the free limit


def allow_request():
    if S.requests >= MAX_REQUESTS:
        st.warning("You have used all requests for this visit. Reload the page in an hour, or save the plans you have.")
        return False
    S.requests += 1
    return True


# ---------------------------------------------------------------------------
# What the app remembers during a visit
# ---------------------------------------------------------------------------

FIELDS = [*k.DEFAULT_PLAYER, "other_sport", "calories"]
for field in FIELDS:
    S.setdefault(f"p_{field}", k.DEFAULT_PLAYER.get(field, 0 if field == "calories" else ""))
    S[f"p_{field}"] = S[f"p_{field}"]  # keep values when another page is open
for name, start in {"feature": "workout", "answers": {}, "requests": 0, "log": [], "panel": "", "floor_n": 0, "body_n": 0, "menu_n": 0, "jump_n": 0, "loaded": False, "hurt_seen": 0}.items():
    S.setdefault(name, start)
TODAY = screen.now(st.context.timezone)


def current_player():
    return {field: S[f"p_{field}"] for field in FIELDS}


def set_card(values):
    for field in FIELDS:
        if field in values:
            S[f"p_{field}"] = values[field]


# ---------------------------------------------------------------------------
# The hall floor: sport, position, ready-made players
# ---------------------------------------------------------------------------


def floor_pick():
    chosen = S.floor.pick
    if chosen["sport"] != S.p_sport:
        S.p_other_sport = ""
        S.panel = "You" if chosen["sport"] == k.OTHER else S.panel
    S.p_sport, S.p_position, S.floor_n = chosen["sport"], chosen["position"], chosen["n"]


def floor_preset():
    set_card({"other_sport": "", "calories": 0, **k.PRESETS[S.floor.preset["name"]]})
    S.floor_n, S.answers, S.panel = S.floor.preset["n"], {}, ""


def hall(p):
    care = f"Protecting: {', '.join(p['injuries']).lower()}" if p["injuries"] else ""
    preset = next((name for name, card in k.PRESETS.items() if all(p[field] == value for field, value in card.items())), "")
    with st.container(key="floorbox"):
        screen.floor(p, f"age {p['age']}, {p['level'].lower()}", care, preset, S.floor_n, floor_pick, floor_preset)


# ---------------------------------------------------------------------------
# The player card: six facts, tap one to change it
# ---------------------------------------------------------------------------


def toggle(name):
    S.panel = "" if S.panel == name else name


def body_tap():
    S.p_injuries, S.body_n = S.body.tapped["picked"], S.body.tapped["n"]


def card(p):
    injuries = f"{len(p['injuries'])} things to protect" if len(p["injuries"]) > 1 else p["injuries"][0] if p["injuries"] else ""
    week = screen.week_of(S.log, TODAY)
    facts = {
        "You": f"{p['age']}, {p['level'].lower()}, wants to {p['goal'][:1].lower()}{p['goal'][1:]}",
        "Body": f"{injuries}, {p['status'].lower()}" if injuries else "No injuries",
        "Training": f"{p['days']} day{'s' if p['days'] > 1 else ''}, {p['minutes']} minutes, {p['intensity'].lower()}",
        "Food": p["diet"] + (f", no {', '.join(p['allergies']).lower()}" if p["allergies"] else ""),
        "Language": f"{p['language']}, {p['reading'].lower()}",
        "My week": screen.summary(week),
    }
    with st.container(key="cells"):
        for column, (name, line) in zip(st.columns(len(facts)), facts.items()):
            column.button(f"**{name}** :material/{'expand_less' if S.panel == name else 'expand_more'}:  \n{line}", key=f"cell_{name}", on_click=toggle, args=(name,), type="primary" if S.panel == name else "secondary", width="stretch")
    if S.panel:
        with st.container(key="panel"):
            {"You": you_panel, "Body": body_panel, "Training": training_panel, "Food": food_panel, "Language": language_panel, "My week": week_panel}[S.panel]()
    screen.memory(screen.keep(p, S.log), S.loaded, memory_loaded)


def memory_loaded():
    """The browser hands back the card from the last visit."""
    kept = S.memory.loaded
    set_card(screen.card(kept.get("card")))
    S.log, S.loaded = screen.tidy(kept.get("week"), TODAY), True


def you_panel():
    if S.p_sport == k.OTHER:
        a, b = st.columns(2)
        a.text_input("Which sport?", key="p_other_sport", max_chars=40, placeholder="Kho-kho")
        b.text_input("Your position or role", key="p_position", max_chars=40, placeholder="Chaser")
    a, b, c = st.columns([1, 2, 1.4])
    a.number_input("Age", 10, 18, key="p_age")
    b.segmented_control("Level", k.LEVELS, key="p_level", required=True)
    c.selectbox("What do you want most?", k.GOALS, key="p_goal")


def body_panel():
    screen.body(S.p_injuries, S.body_n, body_tap)
    a, b = st.columns(2)
    a.segmented_control("How is it now?", list(k.INJURY_STATUS), key="p_status", required=True, disabled=not S.p_injuries)
    b.text_input("Anything your coach should know?", key="p_note", max_chars=200, placeholder="For example: I grew 6 cm this year", help="Do not write your name, school or phone number. This text goes to Gemini.")


def training_panel():
    a, b = st.columns(2)
    a.slider("Days a week you can train", 1, 6, key="p_days")
    b.slider("Minutes per session", 15, 90, step=5, key="p_minutes")
    a.segmented_control("How hard do you like it?", list(k.INTENSITY), key="p_intensity", required=True)
    b.pills("What kind of training?", k.STYLES, key="p_style", required=True)
    st.pills("What do you have for training?", k.KIT, key="p_kit", selection_mode="multi")


def food_panel():
    a, b = st.columns(2)
    a.selectbox("How do you eat?", list(k.DIETS), key="p_diet")
    b.multiselect("Allergies", list(k.ALLERGENS), key="p_allergies", placeholder="None")
    a.text_input("What food do you eat at home?", key="p_cuisine", max_chars=60, placeholder="Gujarati, Nigerian, Mexican...")
    b.segmented_control("Budget for food and kit", ["Low", "Medium"], key="p_budget", required=True)
    a.segmented_control("Energy goal", k.ENERGY, key="p_energy", required=True, help="There is no weight-loss goal, because players of this age are still growing.")
    b.number_input("Daily calories, only if a doctor or dietitian gave you a number", 0, 6000, step=50, key="p_calories", help="Leave it at 0 if nobody gave you one.")
    if S.p_calories and S.p_calories < k.lowest_energy(S.p_age):
        st.warning(f"{S.p_calories} kcal is too low for a {S.p_age}-year-old who trains. CoachBot will not use it. Please check it with a doctor.")


def language_panel():
    a, b = st.columns(2)
    a.selectbox("Answer in", k.LANGUAGES, key="p_language")
    b.segmented_control("How should it read?", list(k.READING), key="p_reading", required=True)


def forget_last():
    S.log = S.log[:-1]


def week_panel():
    week = screen.week_of(S.log, TODAY)
    st.html(screen.diary_html(screen.by_day(week, TODAY), k.WEEKDAYS))
    if not S.log:
        st.write("Finish a warm-up or a session with its Start button, and it shows up here.")
        return
    last = S.log[-1]
    st.write(f"Last one: {last['title']}, {last['minutes']} min, effort {last['effort']} of 10" + (f", pain {last['pain']} of 10." if last["pain"] else ", no pain."))
    with st.container(horizontal=True):
        st.button("Plan next week from these numbers", on_click=go_to, args=("checkin",), type="primary")
        st.button("Delete the last entry", on_click=forget_last)


# ---------------------------------------------------------------------------
# Sessions that were done, and pain after them
# ---------------------------------------------------------------------------


def session_done(key):
    """Session mode in the browser is finished and sends minutes, effort and pain."""
    made = screen.entry(S[key].done)
    if made:
        S.log, S.saved = screen.tidy([*S.log, made], TODAY), made


on_done = lambda key: partial(session_done, key)


def go_to(feature):
    S.feature, S.jump_n = feature, S.jump_n + 1


def seen_hurt(at):
    S.hurt_seen = at


def after_session():
    made = S.pop("saved", None)
    if made:
        st.toast(f"Saved to your week: {made['minutes']} min, effort {made['effort']} of 10.", icon=":material/check:")
    sore = screen.sore(S.log, TODAY)
    if sore and sore["at"] > S.hurt_seen:
        with st.container(key="hurt"):
            st.markdown(f"**It hurt {sore['pain']} out of 10 after your last session.** " + ("Do not train on it. Tell a parent, teacher or coach today and have it looked at."
                        if sore["pain"] >= 5 else "Stop for today and tell an adult. If it is still there tomorrow morning, take a rest day."))
            with st.container(horizontal=True):
                st.button("Mark it on my body", on_click=toggle, args=("Body",))
                st.button("Open the comeback plan", on_click=go_to, args=("comeback",))
                st.button("It is gone now", on_click=seen_hurt, args=(sore["at"],), type="tertiary")


# ---------------------------------------------------------------------------
# Warm-up and menu
# ---------------------------------------------------------------------------


def warm_section(p):
    with st.container(key="warm"):
        wait = figures.wait_for(p)
        if wait:
            st.header("Warm up first")
            st.html(f"<p class='cb-note'>{screen.esc(wait)}</p>")
        else:
            screen.warmup(p, on_done("warmup"), partial(go_to, "warmup"))


def menu_pick():
    S.feature, S.menu_n = S.menu.pick["key"], S.menu.pick["n"]


def menu_section(p):
    with st.container(key="menubox"):
        st.header("What do you need today?")
        screen.menu(p, S.feature, S.menu_n, menu_pick)
        st.page_link(ADVISOR, label="Something else? Ask the AI advisor", icon=":material/forum:")


# ---------------------------------------------------------------------------
# The questions for each feature. Each returns what the prompt needs
# ---------------------------------------------------------------------------

NO_MATCH = ["No match", *k.WEEKDAYS]


def match_day(where):
    day = where.selectbox("Match day", NO_MATCH, index=6)
    return day.lower() if day == "No match" else day


def warmup_inputs(p):
    a, b = st.columns(2)
    session = a.segmented_control("What comes after it?", ["Training", "Match", "Fitness session"], default="Training", required=True)
    return {"session": session.lower() if session != "Training" else "training session", "warm_minutes": b.slider("Warm-up minutes", 8, 20, 12)}


def nokit_inputs(p):
    a, b = st.columns([2, 1])
    things = a.pills("What is around you?", ["Wall", "Chair", "School bag with books", "Two water bottles", "Stairs", "Towel", "Rope", "Chalk", "Ball"], selection_mode="multi", default=["Wall", "Two water bottles"])
    space = b.selectbox("Where are you?", ["Bedroom corner, about 2 by 3 metres", "Living room", "Courtyard, about 3 by 4 metres", "Quiet lane", "Open ground"])
    return {"objects": ", ".join(things).lower() or "wall", "space": space.lower()}


def busyweek_inputs(p):
    exams = st.pills("Which days have exams?", k.WEEKDAYS, selection_mode="multi", default=["Tuesday", "Thursday"])
    a, b, c = st.columns(3)
    study, match = a.slider("Study hours a day", 0, 6, 2), match_day(b)
    other = c.text_input("Anything else this week?", max_chars=120, placeholder="Helping in the shop on Monday, fasting, travel")
    return {"exams": ", ".join(exams) or "none", "study": study, "match": match, "other": other or "none"}


def comeback_inputs(p):
    if not p["injuries"]:
        st.info("Tap Body in your player card and mark where it hurts. Until then this plan uses an ankle sprain as an example.")
    a, b, c = st.columns(3)
    weeks = a.selectbox("When did it happen?", ["Less than 1 week ago", "1 to 2 weeks ago", "2 to 4 weeks ago", "1 to 3 months ago", "Longer ago"], index=2)
    cleared = b.segmented_control("Has a doctor or physio cleared you?", ["Yes", "Not yet"], default="Not yet", required=True)
    hard = c.text_input("What still feels hard?", max_chars=120, placeholder="Going down stairs")
    return {"weeks": weeks.lower().replace(" ago", ""), "cleared": "yes" if cleared == "Yes" else "no", "hard": hard or "not said"}


def mobility_inputs(p):
    a, b, c = st.columns([2, 1, 1])
    areas = a.pills("Where are you stiff?", ["Ankles", "Hips", "Hamstrings", "Lower back", "Upper back", "Shoulders", "Neck", "Wrists"], selection_mode="multi", default=["Hips", "Ankles"])
    moment = b.selectbox("When?", ["After training", "Before bed", "After school", "In the morning"])
    return {"areas": ", ".join(areas).lower() or "whole body", "moment": moment.lower(), "flow": c.slider("Minutes", 5, 20, 10)}


def checkin_inputs(p):
    a, b, c, d = st.columns(4)
    faces = {1: "1, bad", 2: "2", 3: "3, okay", 4: "4", 5: "5, great"}
    sleep = a.select_slider("Sleep", faces, 3, format_func=faces.get)
    sore = b.select_slider("Muscles", faces, 3, format_func=faces.get, help="1 means very sore, 5 means fresh.")
    energy = c.select_slider("Energy", faces, 3, format_func=faces.get)
    mood = d.select_slider("Mood", faces, 4, format_func=faces.get)
    logged, before = screen.week_of(S.log, TODAY), screen.week_of(S.log, TODAY, back=1)
    days = k.training_days(p["days"])
    rows = screen.by_day(logged, TODAY) if logged else [(p["minutes"], 5) if i in days else (0, 0) for i in range(7)]
    a, b = st.columns([3, 2], gap="large")
    with a:
        st.caption("Filled in from your week. Change what is missing." if logged else "This week's sessions. Effort goes from 1 (a walk) to 10 (flat out).")
        table = st.data_editor(pd.DataFrame({"Day": k.WEEKDAYS, "Minutes": [m for m, _ in rows], "Effort": [e for _, e in rows]}), hide_index=True, disabled=["Day"], key="sessions", width="stretch", height="content", column_config={
            "Minutes": st.column_config.NumberColumn(min_value=0, max_value=240, step=5), "Effort": st.column_config.NumberColumn(min_value=0, max_value=10, step=1)})
    load = k.session_load(zip(table["Minutes"].fillna(0), table["Effort"].fillna(0)))
    with b:
        last = st.number_input("Last week's load", 0, 10000, int(screen.load(before) if before else load), step=50, help="Load is minutes times effort. Use your number from last week, or leave it if you do not have one.")
        plan = k.weekly_decision(load, last, sleep, sore, energy, mood)
        st.html(screen.bars([("Last week", last, ""), ("This week", load, "this"), ("Next week", plan["target"], "next")]))
        st.markdown(f"**{plan['decision']}** Readiness {plan['ready']} out of 5.")
    return {"load": round(load), "last": last or "not known", **plan, "sleep_score": sleep, "sore_score": sore, "energy_score": energy, "mood_score": mood}


def nutrition_inputs(p):
    a, b, c = st.columns(3)
    cook = a.selectbox("Who cooks?", ["Family at home", "School hostel or canteen", "I cook for myself"])
    when = b.segmented_control("When do you train?", ["Before school", "After school", "Evening"], default="After school", required=True)
    return {"cook": cook.lower().replace("i cook for myself", "the player, with simple equipment"), "when": when.lower().replace("evening", "in the evening"), "match": match_day(c)}


def hydration_inputs(p):
    a, b, c, d = st.columns(4)
    start = a.time_input("Session starts at", clock(16, 0), step=900)
    length = b.slider("Minutes", 20, 120, max(20, min(120, p["minutes"])), 5)
    temp = c.slider("Temperature (C)", 5, 48, 32)
    humidity = d.slider("Humidity (%)", 10, 100, 55, 5, help="Any weather app shows both numbers.")
    a, b = st.columns(2)
    shade, fasting = a.toggle("There is shade", value=False), b.toggle("I am fasting", value=False)
    plan = k.heat_plan(temp, humidity, shade, p["age"], fasting)
    st.html(screen.heat_bar(plan, shade))
    return {"start": start.strftime("%H:%M"), "length": length, "temp": temp, "humidity": humidity, "shade": "shade" if shade else "no shade", **plan}


def kit_inputs(p):
    sport, places = p["sport"], kit.grounds(p["sport"])
    a, b = st.columns(2)
    needs = a.pills("What do you need?", kit.needs(sport), selection_mode="multi", default=kit.needs(sport), key=f"needs_{sport}") or kit.needs(sport)
    ground = b.pills("Where do you play?", places, default=places[0], required=True, key=f"ground_{sport}")
    budget = a.segmented_control("Budget for this", ["Low", "Medium", "High"], default=p["budget"], required=True)
    sizes = b.segmented_control("Which sizes?", ["Junior", "Adult"], default="Junior" if p["age"] < 15 else "Adult", required=True)
    care = " ".join(kit.care_line(p))
    st.html(f"<p class='cb-note'><strong>{'For the pool' if sport == 'Swimming' else 'The right sole here'}:</strong> {screen.esc(kit.sole(sport, ground))}. {screen.esc(care)}</p>")
    return {"needs": ", ".join(needs), "ground": ground, "budget": budget.lower(), "sizes": f"{sizes.lower()} sizes"}


def tactics_inputs(p):
    skills = k.position_facts(p["sport"], p["position"])["skills"]
    a, b = st.columns(2)
    skill = a.selectbox("What do you want to get better at?", [*skills, "Something else"])
    if skill == "Something else":
        skill = a.text_input("Tell CoachBot", max_chars=80, placeholder="Playing with my weaker foot") or skills[0]
    opponent = b.pills("Your opponent is", ["Faster", "Stronger", "Taller", "Very defensive", "Aggressive", "Not sure"], default="Not sure", required=True)
    situation = st.text_input("Describe the moment", max_chars=160, placeholder="Two minutes left, I am alone against the last defender")
    return {"skill": skill, "opponent": opponent.lower(), "situation": situation or "a normal match moment"}


def drill_inputs(p):
    theme = st.pills("What kind of moments?", ["Mixed", "Last five minutes", "We are losing", "Under pressure", "After my own mistake"], default="Mixed", required=True)
    return {"theme": theme.lower()}


def mindset_inputs(p):
    a, b, c = st.columns([2, 1, 1])
    event = a.text_input("What is coming up?", max_chars=80, placeholder="School final")
    start = b.selectbox("When does it start?", ["Tomorrow morning", "Tomorrow afternoon", "Today", "In a few days"])
    tone = c.segmented_control("How do you want to feel?", ["Calm", "Fired up"], default="Calm", required=True)
    worry = st.text_input("What is on your mind?", max_chars=160, placeholder="I missed a penalty last time")
    return {"event": event or "an important match", "start": start.lower(), "tone": tone.lower(), "worry": worry or "nothing special"}


INPUTS = {"warmup": warmup_inputs, "nokit": nokit_inputs, "busyweek": busyweek_inputs, "comeback": comeback_inputs, "mobility": mobility_inputs, "checkin": checkin_inputs, "nutrition": nutrition_inputs,
          "hydration": hydration_inputs, "kit": kit_inputs, "tactics": tactics_inputs, "drill": drill_inputs, "mindset": mindset_inputs}


def style_settings(key):
    """Careful, recommended or creative, plus the exact numbers for those who want them."""
    rec = gemini.default_settings(key)
    with st.popover("Coach style", icon=":material/tune:"):
        style = st.segmented_control("How should CoachBot answer?", ["Careful", "Recommended", "Creative"], default="Recommended", required=True, key=f"style_{key}",
                                     help="Careful keeps to well-known advice. Creative brings more surprising ideas. Safety rules stay the same.")
        base = {"Careful": gemini.Settings(0.2, 0.8, 20), "Recommended": rec, "Creative": gemini.Settings(1.0, 0.95, 64)}[style]
        temperature = st.slider("Temperature", 0.0, 2.0, base.temperature, 0.1, key=f"t_{key}_{style}", help="Low repeats the safest wording, high mixes in unusual ideas.")
        top_p = st.slider("Top-p", 0.1, 1.0, base.top_p, 0.05, key=f"p_{key}_{style}", help="Gemini picks from the likeliest words until they add up to this share.")
        top_k = st.slider("Top-k", 1, 100, base.top_k, key=f"k_{key}_{style}", help="Gemini picks from this many words at most.")
        st.caption(f"Recommended for this feature: temperature {rec.temperature}, top-p {rec.top_p}. {prompts.FEATURES[key].why}")
    return gemini.Settings(temperature, top_p, top_k)


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


def show_answer(answer, p, key, inputs):
    f = prompts.FEATURES[key]
    if answer.source == "stopped":
        info = answer.triage if answer.triage and answer.triage.level == "red" else None
        st.html(screen.stop_card(info.title if info else "Gemini did not answer that", info.message if info else answer.reply.message))
        return
    if answer.triage and answer.triage.level == "amber":
        st.warning(f"**{answer.triage.title}.** {answer.triage.message}")
    if not answer.text:
        st.html("<p class='cb-note'>Gemini writes this game, and there is none to show right now. Press \"Show me a finished example\" to play four saved moments.</p>")
        return
    if answer.source == "backup":
        st.warning(f"{answer.reply.message} It is built from CoachBot's own lists, not written by Gemini.")
    if f.json:
        screen.game(answer.data["moments"][:4], p)
        toolbar(answer, p, key)
    else:
        toolbar(answer, p, key)
        saved = answer.source == "saved"
        done = [e["day"] for e in screen.week_of(S.log, TODAY) if e["day"] is not None and e["kind"] == "Training"]
        screen.plan(answer.text, p, key, inputs, {"today": -1 if saved else TODAY.weekday(), "done": [] if saved else done}, on_done)
        if answer.source == "gemini":
            change_buttons(answer, p, key, inputs)
            question_box(answer, p, key, inputs)
        screen.as_text(answer.text, key)
    teacher_view(answer)


def toolbar(answer, p, key):
    """Checked, save, and thumbs, in one row above the plan."""
    with st.container(key="toolbar", horizontal=True, vertical_alignment="center"):
        passed = sum(c.passed for c in answer.checks)
        with st.popover(f"Checked {passed} of {len(answer.checks)}", icon=":material/verified_user:"):
            st.html(screen.checks_html(answer))
        if answer.text and not prompts.FEATURES[key].json:
            st.download_button("Save for offline or print", screen.page_to_save(answer, p, key).encode("utf-8"), f"coachbot-{key}.html", "text/html", icon=":material/download:", key=f"save_{key}",
                               help="One small file with pictures of the moves. It opens on any phone without internet, and you can show it to a parent or teacher.")
        st.caption("Did this help you?", width="content")
        vote = st.feedback("thumbs", key=f"vote_{key}")
    if vote is not None and S.get(f"voted_{key}") != vote:
        S[f"voted_{key}"] = vote
        gemini.log(source="feedback", feature=key, model=answer.reply.model if answer.reply else "", status="helpful" if vote else "not helpful", **gemini.settings_row(answer.settings or gemini.Settings()))
        st.toast("Thank you. That goes into the test log.")


def change_buttons(answer, p, key, inputs):
    """One tap rewrites the plan. A version that is unsafe or incomplete is never shown."""
    st.html("<h3 class='cb-side'>Change it</h3>")
    order = None
    with st.container(horizontal=True, key="refine"):
        for label, text in prompts.refine_for(key).items():
            if st.button(label, key=f"refine_{label}"):
                order = text
    if order and allow_request():
        with st.spinner("Asking Gemini"):
            new, reply = gemini.follow_up(CLIENT, answer, p, key, inputs, order)
        if new:
            S.answers[key] = (new, p, inputs)
            st.rerun()
        st.warning(reply.message)


QUESTIONS = {"nutrition": "What can I eat before an early match?", "hydration": "What if we play until dark?", "kit": "Is the cheaper one good enough?", "tactics": "What if the defender is faster than me?", "mindset": "What if I cannot sleep the night before?"}


def question_box(answer, p, key, inputs):
    """Questions about the plan. Gemini remembers the plan and the earlier questions."""
    st.html("<h3 class='cb-side'>Ask about it</h3>")
    talk = S.setdefault("talk", {}).setdefault(key, [])
    for question, text in talk:
        with st.chat_message("user", avatar=":material/person:"):
            st.write(question)
        with st.chat_message("assistant", avatar=screen.DESIGN["icon"]):
            st.write(text)
    with st.form(f"ask_{key}", border=False, clear_on_submit=True):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            question = st.text_input("Your question", max_chars=200, placeholder=QUESTIONS.get(key, "Why no jumping yet?"))
            asked = st.form_submit_button("Ask")
    if not (asked and question):
        return
    first_look = safety.triage(p, "tactics", question)
    if first_look.level == "red":
        st.html(screen.stop_card(first_look.title, first_look.message))
    elif allow_request():
        with st.spinner("Asking Gemini"):
            new, reply = gemini.follow_up(CLIENT, answer, p, key, inputs, prompts.follow_up_prompt(question), keeps_format=False)
        if new:
            answer.contents = new.contents
            talk.append((question, new.text))
            st.rerun()
        st.warning(reply.message)


def teacher_view(answer):
    with st.expander("For teachers: how this answer was made"):
        r = answer.reply
        if answer.source == "saved":
            st.markdown(f"Model `{r.model}` in Google AI Studio with default settings, {r.message}. It took {r.seconds:g} seconds. This is the exact prompt that was sent.")
        if answer.source == "gemini":
            s = answer.settings
            used = f"temperature {s.temperature}, top-p {s.top_p}, top-k {s.top_k}" if r.tuned else "default settings, because this model ignores temperature and top-p"
            st.markdown(f"Model `{r.model}` with {used}. It took {r.seconds:g} seconds, read {r.tokens_in:,} tokens and wrote {r.tokens_out:,}.")
            if answer.repaired:
                st.markdown("The first answer failed a safety check, so CoachBot sent it back once: " + "; ".join(f"{c.name.lower()} ({c.detail})" for c in answer.first_checks if not c.passed))
        if r and r.tries:
            st.caption("Which models were tried")
            st.dataframe(pd.DataFrame(r.tries), hide_index=True)
        if answer.prompt:
            st.caption("Rulebook (system instruction)")
            st.code(answer.system, language=None, wrap_lines=True)
            st.caption("Prompt")
            st.code(answer.prompt, language=None, wrap_lines=True)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

SAME = ("sport", "position", "age", "level", "injuries", "status", "kit", "diet", "allergies", "language")   # if one of these changes, an old plan no longer fits


def player_ready(p):
    if p["sport"] == k.OTHER and not (p["other_sport"].strip() and p["position"].strip()):
        st.info("Type your sport and position in your player card first.")
        return False
    return True


def kit_catalogue(p, inputs, title):
    """What is on CoachBot's list for this player. It is there without Gemini."""
    st.subheader(title)
    screen.kit_list(p, [n for n in kit.needs(p["sport"]) if n in inputs["needs"]], inputs["ground"], inputs["budget"], "junior" in inputs["sizes"])
    st.caption(f"The drawings show the kind of shoe or clothing, not the product itself. Looked up in {kit.LOOKED_UP}. Models change every year, so ask for the newest version. No brand pays to be on this list, "
               "and a shoe that fits is better than a famous one. Ask your family before you buy anything.")


def work_section(p):
    key = S.feature
    f = prompts.FEATURES[key]
    if p["calories"] and p["calories"] < k.lowest_energy(p["age"]):
        p["calories"] = 0
    with st.container(key=f"work_{f.zone.split()[0].lower()}"):
        st.header(f.name, anchor="plan")
        st.html(f"<p class='cb-what'>{f.line}.</p>")
        inputs = INPUTS[key](p) if key in INPUTS else {}
        with st.container(horizontal=True, key="go", vertical_alignment="center"):
            go = st.button(f.button, type="primary", key="go_button", icon=":material/sports:")
            example = st.button("Show me a finished example", key="example") if key in gemini.saved_keys() else False
            settings = style_settings(key)
    if go and player_ready(p) and allow_request():
        with st.container(key="waiting"):
            figure, lines = st.columns([1, 4], vertical_alignment="center")
            with figure:
                screen.busy(p, key)
            with lines, st.status("Your coach is on it", expanded=True) as status:
                answer = gemini.run(CLIENT, p, key, inputs, settings, progress=status.write)
        S.answers[key] = (answer, p, inputs)
        S.get("talk", {}).pop(key, None)
        S.pop(f"voted_{key}", None)
        st.rerun()
    if example:
        S.answers[key] = gemini.saved_example(key)
        st.rerun()
    if key in S.answers:
        answer, for_player, used = S.answers[key]
        who = f"{for_player['position'].lower()}, {(for_player.get('other_sport') or for_player['sport']).lower()}, age {for_player['age']}"
        if answer.source == "saved":
            said = gemini.SAID[key]({**for_player, **used})
            st.html(f"<p class='cb-note'>A finished example for another player: {screen.esc(who)} ({screen.esc(said)}). Gemini wrote it on {answer.reply.message}.</p>")
        elif any(for_player[field] != p[field] for field in SAME):
            st.html(f"<p class='cb-note'>Your card has changed. This plan was made for: {screen.esc(who)}. Press \"{f.button}\" for a new one.</p>")
        show_answer(answer, for_player, key, used)
        if key == "kit" and answer.source != "saved":
            with st.expander("See everything on the list"):
                kit_catalogue(p, inputs, "Everything that fits")
    elif key == "kit":
        kit_catalogue(p, inputs, f"On the list for {prompts.article(screen.spoken(p))} {screen.spoken(p)}")


def coach_page():
    p = current_player()
    hall(p)
    after_session()
    card(p)
    warm_section(p)
    menu_section(p)
    work_section(p)
    screen.jump(S.jump_n, S.pop("arrived", False))
    connected = "Connected to Gemini." if CLIENT else "No Gemini key yet, so you get backup plans and saved examples."
    st.html(f"<footer class='cb-foot'>CoachBot AI gives general training advice for players aged 10 to 18. It does not replace a doctor, physio or coach. "
            f"It never asks for your name or school. {connected}</footer>")


# ---------------------------------------------------------------------------
# AI advisor
# ---------------------------------------------------------------------------

STARTERS = ["How do I get faster for my position?", "What should I eat before a match?", "How do I calm my nerves?", "How much rest do I need?"]


def open_feature(key):
    go_to(key)
    S.leave_advisor = S.arrived = True


def advisor_page():
    """Ask anything about sport. Every answer is written for the player on the card and checked like a plan."""
    if S.pop("leave_advisor", False):
        st.switch_page(COACH)
    p, talk = current_player(), S.setdefault("advisor", [])
    st.title("AI advisor")
    injuries = ", ".join(p["injuries"]).lower() or "no injuries"
    st.write(f"Ask anything about training, food, kit, sleep or nerves. The answer is for the player on your card: **{screen.spoken(p)}, {(p['other_sport'] or p['sport']).lower()}, age {p['age']}, {injuries}**.")
    if not player_ready(p):
        return
    question = None
    if not talk:
        with st.container(horizontal=True):
            for n, text in enumerate(STARTERS):
                if st.button(text, key=f"starter_{n}"):
                    question = text
    for n, (asked, kind, text) in enumerate(talk):
        with st.chat_message("user", avatar=":material/person:"):
            st.write(asked)
        with st.chat_message("assistant", avatar=screen.DESIGN["icon"]):
            if kind == "stopped":
                st.html(screen.stop_card(text.title, text.message))
                continue
            st.write(text)
            if kind == "backup":
                st.caption("From the app's own lists, because there is no safe answer from Gemini right now.")
            key = gemini.topic(asked)
            st.button(f"Open {prompts.FEATURES[key].name.lower()}", key=f"open_{n}", on_click=open_feature, args=(key,), icon=":material/arrow_forward:")
    if talk and st.button("Start again", key="advisor_clear", type="tertiary"):
        talk.clear()
        st.rerun()
    st.caption("General advice for young players. It does not replace a doctor, physio or coach. Do not write your name or school.")
    question = st.chat_input("Ask your question", max_chars=300) or question
    if question and allow_request():
        with st.spinner("Your advisor is thinking"):
            kind, text = gemini.advise(CLIENT, p, question, [(a, t) for a, how, t in talk if how != "stopped"])
        talk.append((question, kind, text))
        st.rerun()


COACH = st.Page(coach_page, title="Coach", icon=":material/sports:", default=True)
ADVISOR = st.Page(advisor_page, title="AI advisor", icon=":material/forum:", url_path="advisor")
pages = [
    COACH,
    ADVISOR,
    st.Page(lambda: lab_page(CLIENT), title="Model lab", icon=":material/science:", url_path="lab"),
    st.Page(about_page, title="How it works", icon=":material/menu_book:", url_path="about"),
]
st.navigation(pages, position="top").run()
