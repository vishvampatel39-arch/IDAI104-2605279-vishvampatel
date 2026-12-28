"""Moving stick players for every position and exercise.

A move is a short loop of poses. A pose says where the hip is, how far the body
leans, where the feet stand and what the arms do. Knees and elbows are worked out
from that (two-bone inverse kinematics), so a planted foot stays planted and no
arm ever gets longer.

The browser plays the loops (design.html reads the same numbers). Python draws
single poses for the page you can print and for the tests.

Units: a player is about 100 high. x runs to the right, y runs up, the floor is 0.
Angles of arms and legs count from hanging straight down (0) towards the front (90)
to straight up (180). A lean of 0 is upright, 90 is flat on the front, -90 flat on the back.
"""

import math
import random
import re
from dataclasses import dataclass

from knowledge import INJURIES, OTHER, SPORTS, position_facts


TORSO, NECK, HEAD, UPPER, FORE, THIGH, SHIN, FOOT = 29, 13.5, 7.4, 15.5, 15, 23, 22.5, 8
ANKLE = 3                                     # the ankle joint sits this high above the sole
SIDES = {"side": (0, 0), "front": (8.6, 4.6)}  # half the width of the shoulders and of the hips

# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------


def pose(hip=(0, 48), lean=0, f1=(1, 0, 0), f2=(-2, 0, 0), h1=("a", 4, 16), h2=("a", -4, 8), move=600, hold=0, **more):
    """One key pose. move = milliseconds to get here, hold = how long to stay.

    f1, f2   near and far foot: (x, height of the sole, direction of the toes) or ("a", thigh, shin, toes)
    h1, h2   near and far hand: (x, y) or ("a", upper arm, forearm)
    more     arch (bend of the back), look (direction of the head), lift (jump height),
             ball (x, y, r) or ("hand", r), toolangle (of a bat, stick or racket in the near hand)
    """
    return dict(hip=hip, lean=lean, f1=f1, f2=f2, h1=h1, h2=h2, move=move, hold=hold, **more)


def run_loop(ms, knee=60, back=-28, lean=10, lift=5, heel=-100, arm=48, **more):
    """Four poses of a running stride. A bigger knee and lift make it faster."""
    a = dict(f1=("a", knee, min(6, knee - 72), 0), f2=("a", back, back - 40, -66), h1=("a", -arm, -arm + 82), h2=("a", arm, arm + 92), lift=lift)
    b = dict(f1=("a", 10, -10, 0), f2=("a", 24, heel, -60), h1=("a", -6, 78), h2=("a", 6, 88), lift=0)
    c = dict(f1=a["f2"], f2=a["f1"], h1=a["h2"], h2=a["h1"], lift=lift)
    d = dict(f1=b["f2"], f2=b["f1"], h1=b["h2"], h2=b["h1"], lift=0)
    return [pose(hip=(0, None), lean=lean, move=ms, **p, **more) for p in (a, b, c, d)]


LIE = dict(lean=-90, look=-90)                                  # on the back, head to the left
FLAT = ("a", 82, 87)                                           # an arm resting on the floor next to the body
KNEES_UP = dict(f1=(24, 0, 0), f2=(21, 0, 0))
ALL_FOURS = dict(hip=(-9, 25.6), lean=87, look=70, f1=("a", 0, -90, 180), f2=("a", 0, -90, 180), h1=(21, 3), h2=(19, 3))
TABLE = ("a", 176, 92, 90)                                       # hip and knee bent at right angles, lying down

# ---------------------------------------------------------------------------
# Exercises
# ---------------------------------------------------------------------------

MOVES = {
    "squat": dict(poses=[pose(move=900, hold=250), pose(hip=(-10, 28), lean=34, h1=("a", 78, 84), h2=("a", 74, 80), move=1200, hold=250)]),
    "chairsquat": dict(chair=-17, poses=[pose(move=900, hold=250), pose(hip=(-15, 27.5), lean=30, f1=(3, 0, 0), h1=("a", 76, 84), h2=("a", 72, 80), move=1300, hold=350)]),
    "lunge": dict(poses=[pose(hip=(0, 43), f1=(17, 0, 0), f2=(-19, 5, -52), h1=(3, 47), h2=(1, 47), move=900, hold=200),
                         pose(hip=(-1, 27), lean=4, f1=(17, 0, 0), f2=(-19, 6, -58), h1=(3, 31), h2=(1, 31), move=1100, hold=300)]),
    "hinge": dict(backstick=True, poses=[pose(h1=("a", 8, 14), h2=("a", 4, 10), move=1000, hold=250), pose(hip=(-10, 45), lean=68, look=52, h1=("a", 2, 8), h2=("a", -2, 4), move=1300, hold=300)]),
    "bridge": dict(poses=[pose(hip=(1, 7), **LIE, **KNEES_UP, h1=FLAT, h2=FLAT, move=800, hold=250),
                          pose(hip=(-2.6, 21.5), lean=-120, look=-90, **KNEES_UP, h1=FLAT, h2=FLAT, move=900, hold=700)]),
    "onelegbridge": dict(poses=[pose(hip=(1, 7), **LIE, f1=(24, 0, 0), f2=("a", 128, 124, 95), h1=FLAT, h2=FLAT, move=800, hold=250),
                                pose(hip=(-2.6, 21.5), lean=-120, look=-90, f1=(24, 0, 0), f2=("a", 118, 114, 90), h1=FLAT, h2=FLAT, move=900, hold=700)]),
    "stepup": dict(step=(10, 26, 12), poses=[pose(hip=(-1, 47.6), lean=8, f1=(17, 12, 0), f2=(-7, 0, 0), h1=("a", -20, 30), h2=("a", 26, 60), move=900, hold=150),
                                             pose(hip=(17, 60), lean=2, f1=(17, 12, 0), f2=("a", 62, -8, 0), h1=("a", 30, 78), h2=("a", -24, 40), move=900, hold=350)]),
    "calfraise": dict(wall=30, poses=[pose(h1=(28, 62), move=1200, hold=250), pose(hip=(4, 54.4), f1=(4.1, 6.3, -52), f2=(1.1, 6.3, -52), h1=(28, 68), move=900, hold=500)]),
    "wallsit": dict(wall=-16, poses=[pose(hip=(-8.6, 25.6), f1=(14, 0, 0), f2=(12, 0, 0), h1=("a", 34, 70), h2=("a", 30, 66), move=900, hold=500),
                                     pose(hip=(-8.6, 24.8), f1=(14, 0, 0), f2=(12, 0, 0), h1=("a", 34, 70), h2=("a", 30, 66), move=900, hold=500)]),
    "sideleg": dict(poses=[pose(hip=(-2, 7), **LIE, f1=("a", 91, 91, 78), f2=("a", 88, 88, 74), h1=("a", 86, 90), h2=("a", 262, 262), move=1100, hold=200),
                           pose(hip=(-2, 7), **LIE, f1=("a", 126, 126, 108), f2=("a", 88, 88, 74), h1=("a", 86, 90), h2=("a", 262, 262), move=1100, hold=300)]),
    "ballsqueeze": dict(poses=[pose(hip=(1, 7), **LIE, **KNEES_UP, h1=FLAT, h2=FLAT, ball=(16.5, 25.5, 7.6), move=700, hold=300),
                               pose(hip=(1, 7), **LIE, **KNEES_UP, h1=FLAT, h2=FLAT, ball=(16.5, 25.5, 6.2), move=700, hold=900)]),
    "deadbug": dict(poses=[pose(hip=(2, 7), **LIE, f1=TABLE, f2=TABLE, h1=("a", 180, 180), h2=("a", 178, 178), move=900, hold=100),
                           pose(hip=(2, 7), **LIE, f1=("a", 103, 98, 90), f2=TABLE, h1=("a", 180, 180), h2=("a", 254, 254), move=1100, hold=300),
                           pose(hip=(2, 7), **LIE, f1=TABLE, f2=TABLE, h1=("a", 180, 180), h2=("a", 178, 178), move=900, hold=100),
                           pose(hip=(2, 7), **LIE, f1=TABLE, f2=("a", 103, 98, 90), h1=("a", 254, 254), h2=("a", 178, 178), move=1100, hold=300)]),
    "birddog": dict(poses=[pose(**ALL_FOURS, move=900, hold=150),
                           pose(**{**ALL_FOURS, "h1": ("a", 98, 98), "f2": ("a", -88, -90, 200)}, move=1100, hold=600),
                           pose(**ALL_FOURS, move=900, hold=150),
                           pose(**{**ALL_FOURS, "h2": ("a", 98, 98), "f1": ("a", -88, -90, 200)}, move=1100, hold=600)]),
    "sideplank": dict(poses=[pose(hip=(5.6, 10.6), lean=-74, look=-74, f1=(50.4, 0, 20), f2=(49.6, 0, 20), h1=("a", 178, 178), h2=("a", 0, -88), move=900, hold=200),
                             pose(hip=(6.4, 13.2), lean=-79, look=-79, f1=(50.4, 0, 20), f2=(49.6, 0, 20), h1=("a", 178, 178), h2=("a", 0, -88), move=900, hold=1400)]),
    "plank": dict(poses=[pose(hip=(-4.4, 13.6), lean=80, look=76, f1=(-49.4, 5, -90), f2=(-48.6, 5, -90), h1=("a", 0, 90), h2=("a", -2, 88), move=1200, hold=300),
                         pose(hip=(-4.4, 14.6), lean=82, look=78, f1=(-49.4, 5, -90), f2=(-48.6, 5, -90), h1=("a", 0, 90), h2=("a", -2, 88), move=1200, hold=300)]),
    "pushup": dict(poses=[pose(hip=(-5.4, 22.8), lean=71, look=66, f1=(-48.4, 5, -90), f2=(-47.8, 5, -90), h1=(24, 3), h2=(22, 3), move=900, hold=200),
                          pose(hip=(-3.2, 10.2), lean=88, look=80, f1=(-48.4, 5, -90), f2=(-47.8, 5, -90), h1=(24, 3), h2=(22, 3), move=1000, hold=200)]),
    "wallpush": dict(wall=36, poses=[pose(hip=(-1, 47), lean=14, f1=(-12, 0, 0), f2=(-14, 0, 0), h1=(34, 62), h2=(34, 60), move=900, hold=200),
                                     pose(hip=(6.2, 44.4), lean=24, f1=(-12, 1, -8), f2=(-14, 1, -8), h1=(34, 62), h2=(34, 60), move=1000, hold=250)]),
    "row": dict(anchor=(56, 60), poses=[pose(hip=(-2, 47), lean=2, f1=(6, 0, 0), f2=(-8, 0, 0), h1=(26, 64), h2=(25, 63), move=900, hold=150),
                                        pose(hip=(-3, 47), lean=-4, f1=(6, 0, 0), f2=(-8, 0, 0), h1=(4, 57), h2=(3, 56), move=800, hold=450)]),
    "pullapart": dict(view="front", band=True, poses=[pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=(7, 64), h2=(7, 64), move=900, hold=150),
                                                      pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=(38, 72), h2=(38, 72), move=800, hold=450)]),
    "antirotation": dict(anchor=(-56, 62), poses=[pose(hip=(0, 45), lean=4, f1=(5, 0, 0), f2=(-7, 0, 0), h1=(10, 62), h2=(9, 62), move=900, hold=200),
                                                  pose(hip=(0, 45), lean=4, f1=(5, 0, 0), f2=(-7, 0, 0), h1=(31, 64), h2=(30, 64), move=900, hold=900)]),
    "wallslide": dict(view="front", poses=[pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=("a", 78, 172), h2=("a", 78, 172), move=1300, hold=200),
                                           pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=("a", 146, 176), h2=("a", 146, 176), move=1300, hold=300)]),
    "press": dict(view="front", bottles=True, poses=[pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=("a", 48, 176), h2=("a", 48, 176), move=1000, hold=200),
                                                     pose(f1=(7, 0, -20), f2=(7, 0, -20), h1=("a", 166, 178), h2=("a", 166, 178), move=900, hold=250)]),
    "sprint": dict(poses=run_loop(135, knee=80, back=-32, lean=15, lift=7, heel=-112, arm=58)),
    "run": dict(poses=run_loop(185)),
    "jog": dict(poses=run_loop(250, knee=42, back=-22, lean=6, lift=2.5, heel=-72, arm=34)),
    "walk": dict(poses=[pose(hip=(0, None), lean=2, f1=("a", 26, 18, 8), f2=("a", -20, -34, -28), h1=("a", -24, -10), h2=("a", 24, 36), move=360),
                        pose(hip=(0, None), lean=2, f1=("a", 2, -4, 0), f2=("a", 14, -38, -20), h1=("a", 0, 10), h2=("a", 0, 12), move=360),
                        pose(hip=(0, None), lean=2, f1=("a", -20, -34, -28), f2=("a", 26, 18, 8), h1=("a", 24, 36), h2=("a", -24, -10), move=360),
                        pose(hip=(0, None), lean=2, f1=("a", 14, -38, -20), f2=("a", 2, -4, 0), h1=("a", 0, 12), h2=("a", 0, 10), move=360)]),
    "fastfeet": dict(poses=[pose(hip=(0, None), lean=8, f1=("a", 52, -26, -20), f2=("a", 6, -12, 0), h1=("a", -26, 62), h2=("a", 30, 116), lift=1, move=130),
                            pose(hip=(0, None), lean=8, f1=("a", 6, -12, 0), f2=("a", 52, -26, -20), h1=("a", 30, 116), h2=("a", -26, 62), lift=1, move=130)]),
    "highknees": dict(poses=[pose(hip=(0, None), lean=2, f1=("a", 92, 4, -10), f2=("a", 3, -3, -30), h1=("a", -34, 56), h2=("a", 40, 128), lift=2, move=230),
                             pose(hip=(0, None), lean=2, f1=("a", 3, -3, -30), f2=("a", 92, 4, -10), h1=("a", 40, 128), h2=("a", -34, 56), lift=2, move=230)]),
    "skiprope": dict(rope=True, poses=[pose(hip=(0, 46), h1=(12, 52), h2=(11, 52), f1=(1, 0, -10), f2=(-2, 0, -10), move=170, turn=0),
                                       pose(hip=(0, 53), h1=(12, 58), h2=(11, 58), f1=(1, 7, -38), f2=(-2, 7, -38), move=170, turn=1)]),
    "jumpstick": dict(poses=[pose(move=500, hold=350), pose(hip=(-8, 33), lean=36, h1=("a", -46, -30), h2=("a", -50, -34), move=420, hold=80),
                             pose(hip=(2, 64), lean=2, f1=(1, 14, -48), f2=(-2, 14, -48), h1=("a", 140, 156), h2=("a", 136, 152), move=260, hold=40),
                             pose(hip=(-8, 31), lean=34, h1=("a", 60, 72), h2=("a", 56, 68), move=280, hold=1100)]),
    "sidebound": dict(view="front", poses=[pose(hip=(-15, 42), lean=-4, f1=("a", 44, -40, -30), f2=(-10, 0, -20), h1=("a", 44, 60), h2=("a", 36, 60), move=260, hold=800),
                                           pose(hip=(0, 53), lean=0, f1=("a", 26, 16, -50), f2=("a", 26, 16, -50), h1=("a", 74, 100), h2=("a", 74, 100), move=240),
                                           pose(hip=(15, 42), lean=4, f1=(-10, 0, -20), f2=("a", 44, -40, -30), h1=("a", 36, 60), h2=("a", 44, 60), move=240, hold=800),
                                           pose(hip=(0, 53), lean=0, f1=("a", 26, 16, -50), f2=("a", 26, 16, -50), h1=("a", 74, 100), h2=("a", 74, 100), move=240)]),
    "chestthrow": dict(wall=60, poses=[pose(hip=(-6, 46), lean=2, f1=(4, 0, 0), f2=(-14, 0, 0), h1=(8, 66), h2=(7, 64), ball=(14, 67, 6), move=260, hold=350),
                                       pose(hip=(-3, 46), lean=9, f1=(4, 0, 0), f2=(-14, 2, -14), h1=(29, 70), h2=(28, 68), ball=(35, 70, 6), move=200),
                                       pose(hip=(-3, 46), lean=9, f1=(4, 0, 0), f2=(-14, 2, -14), h1=(29, 70), h2=(28, 68), ball=(53, 70, 6), move=190),
                                       pose(hip=(-4, 46), lean=6, f1=(4, 0, 0), f2=(-14, 1, -8), h1=(24, 68), h2=(23, 66), ball=(30, 68, 6), move=280)]),
    "shuffle": dict(view="front", poses=[pose(hip=(-14, 38), lean=0, f1=(15, 0, -20), f2=(15, 0, -20), h1=("a", 30, 96), h2=("a", 30, 96), move=260),
                                                     pose(hip=(-2, 41), lean=0, f1=(12, 0, -20), f2=(5, 2, -20), h1=("a", 30, 96), h2=("a", 30, 96), move=230),
                                                     pose(hip=(14, 38), lean=0, f1=(15, 0, -20), f2=(15, 0, -20), h1=("a", 30, 96), h2=("a", 30, 96), move=260, hold=120),
                                                     pose(hip=(2, 41), lean=0, f1=(5, 2, -20), f2=(12, 0, -20), h1=("a", 30, 96), h2=("a", 30, 96), move=230)]),
    "bandwalk": dict(view="front", legband=True, poses=[pose(hip=(-8, 41), f1=(9, 0, -20), f2=(9, 0, -20), h1=("a", 26, 120), h2=("a", 26, 120), move=520, hold=150),
                                                                    pose(hip=(0, 39), f1=(17, 0, -20), f2=(17, 0, -20), h1=("a", 26, 120), h2=("a", 26, 120), move=520, hold=200),
                                                                    pose(hip=(8, 41), f1=(9, 0, -20), f2=(9, 0, -20), h1=("a", 26, 120), h2=("a", 26, 120), move=520, hold=150),
                                                                    pose(hip=(0, 39), f1=(17, 0, -20), f2=(17, 0, -20), h1=("a", 26, 120), h2=("a", 26, 120), move=520, hold=200)]),
    "stephold": dict(poses=[pose(hip=(-14, 48), f1=(-13, 0, 0), f2=(-16, 0, 0), move=700, hold=300),
                            pose(hip=(7, 44), lean=14, f1=(8, 0, 0), f2=("a", -34, -62, -60), h1=("a", 66, 80), h2=("a", -52, -40), move=700, hold=1500)]),
    "cycle": dict(bike=True, poses=[pose(hip=(-13, 47), lean=44, look=30, h1=(27, 46), h2=(26, 46), f1=(2 + 7 * math.cos(math.radians(a)) - 3, 11 + 7 * math.sin(math.radians(a)), -12),
                                         f2=(2 - 7 * math.cos(math.radians(a)) - 3, 11 - 7 * math.sin(math.radians(a)), -12), turn=-a, move=150) for a in range(360, 0, -45)]),
    "box": dict(poses=[pose(hip=(-2, 45), lean=6, f1=(8, 0, 0), f2=(-12, 1, -14), h1=(10, 74), h2=(13, 72), move=180, hold=220),
                       pose(hip=(1, 45), lean=10, f1=(8, 0, 0), f2=(-12, 2, -20), h1=(36, 78), h2=(13, 74), move=140, hold=90),
                       pose(hip=(-2, 45), lean=6, f1=(8, 0, 0), f2=(-12, 1, -14), h1=(10, 74), h2=(13, 72), move=180, hold=220),
                       pose(hip=(2, 45), lean=12, f1=(8, 0, 0), f2=(-12, 3, -26), h1=(13, 74), h2=(37, 77), move=140, hold=90)]),
    "balance": dict(view="front", poses=[pose(hip=(-2, 47), lean=-3, f1=("a", 32, -22, -20), f2=(-1, 0, -20), h1=("a", 72, 78), h2=("a", 72, 78), move=1300, hold=100),
                                         pose(hip=(-2, 47), lean=3, f1=("a", 32, -22, -20), f2=(-1, 0, -20), h1=("a", 80, 86), h2=("a", 64, 70), move=1300, hold=100)]),
    "balancecatch": dict(view="front", poses=[pose(hip=(-2, 47), f1=("a", 32, -22, -20), f2=(-1, 0, -20), h1=(16, 62), h2=(12, 62), ball=(2, 66, 6), move=420, hold=150),
                                              pose(hip=(-2, 47), f1=("a", 32, -22, -20), f2=(-1, 0, -20), h1=(18, 72), h2=(14, 72), ball=(2, 108, 6), move=460)]),
    "anklerock": dict(wall=30, poses=[pose(hip=(-4, 42.4), lean=5, f1=(9, 0, 0), f2=(-17, 3, -30), h1=(28, 66), h2=(28, 64), move=1100, hold=200),
                                      pose(hip=(4, 38), lean=6, f1=(9, 0, 0), f2=(-17, 6, -52), h1=(28, 66), h2=(28, 64), move=1100, hold=400)]),
    "hipflexor": dict(poses=[pose(hip=(-5, 26), f1=(19, 0, 0), f2=("a", 2, -90, 180), h1=(8, 38), h2=(6, 38), move=1300, hold=250),
                             pose(hip=(5, 23.4), lean=-3, f1=(19, 0, 0), f2=("a", -26, -90, 180), h1=(14, 34), h2=(12, 34), move=1300, hold=1200)]),
    "catcow": dict(poses=[pose(**{**ALL_FOURS, "look": 118}, arch=9, move=1700, hold=350), pose(**{**ALL_FOURS, "look": 44}, arch=-6, move=1700, hold=350)]),
    "openbook": dict(poses=[pose(hip=(1, 7), **LIE, **KNEES_UP, h1=("a", 104, 104), h2=FLAT, move=1700, hold=300),
                            pose(hip=(1, 7), **LIE, **KNEES_UP, h1=("a", 180, 180), h2=FLAT, move=900),
                            pose(hip=(1, 7), **LIE, **KNEES_UP, h1=("a", 262, 262), h2=FLAT, move=900, hold=900),
                            pose(hip=(1, 7), **LIE, **KNEES_UP, h1=("a", 180, 180), h2=FLAT, move=900)]),
    "armcircles": dict(poses=[pose(h1=("a", a, a + 6), h2=("a", a - 10, a - 4), move=420) for a in (0, 90, 180, 270)]),
    "quadstretch": dict(wall=30, poses=[pose(f1=("a", -6, -164, -160), f2=(1, 0, 0), h1=(-8, 49), h2=(28, 70), move=1500, hold=500),
                                        pose(f1=("a", -14, -168, -160), f2=(1, 0, 0), h1=(-10, 50), h2=(28, 70), move=1500, hold=900)]),
    "calfstretch": dict(wall=36, poses=[pose(hip=(0, 43.5), lean=14, f1=(12, 0, 0), f2=(-19, 0, 0), h1=(34, 66), h2=(34, 64), move=1500, hold=400),
                                        pose(hip=(5, 41.4), lean=18, f1=(12, 0, 0), f2=(-19, 0, 0), h1=(34, 66), h2=(34, 64), move=1500, hold=1200)]),
    "fold": dict(poses=[pose(move=1600, hold=250), pose(hip=(-7, 47), lean=112, look=128, h1=("a", 8, 10), h2=("a", 4, 6), move=1800, hold=1000)]),
    "inchworm": dict(cut=True, poses=[pose(hip=(-16, 47), lean=0, f1=(-10, 0, 0), f2=(-12, 0, 0), move=900, hold=150),
                            pose(hip=(-18, 46), lean=128, look=140, f1=(-10, 0, 0), f2=(-12, 0, 0), h1=(6, 4), h2=(4, 4), move=1000, hold=200),
                            pose(hip=(24, 23), lean=71, look=66, f1=(-18, 5, -80), f2=(-20, 5, -80), h1=(53, 3), h2=(51, 3), move=1500, hold=300)]),
    "legswing": dict(wall=30, poses=[pose(hip=(4, 47.6), lean=4, f1=("a", -34, -52, -60), f2=(3, 0, 0), h1=("a", 20, 30), h2=(28, 66), move=620),
                                     pose(hip=(4, 47.6), lean=-4, f1=("a", 56, 50, 40), f2=(3, 0, 0), h1=("a", -24, -10), h2=(28, 66), move=620)]),
    "twist": dict(view="front", poses=[pose(f1=(8, 0, -20), f2=(8, 0, -20), h1=(33, 72), h2=(-20, 70), lean=3, move=1000, hold=250),
                                       pose(f1=(8, 0, -20), f2=(8, 0, -20), h1=(-20, 70), h2=(33, 72), lean=-3, move=1000, hold=250)]),
    "kneetochest": dict(poses=[pose(hip=(2, 7), **LIE, f1=("a", 150, 60, 30), f2=("a", 92, 88, 82), h1=FLAT, h2=FLAT, move=1300, hold=200),
                               pose(hip=(2, 7), **LIE, f1=("a", 206, 98, 70), f2=("a", 92, 88, 82), h1=(-6, 24), h2=(-7, 23), move=1300, hold=1200)]),
    "sidelunge": dict(view="front", poses=[pose(hip=(0, 43), f1=(19, 0, -20), f2=(19, 0, -20), h1=("a", 40, 130), h2=("a", 40, 130), move=1100, hold=150),
                                           pose(hip=(12, 33), lean=6, f1=(12, 0, -20), f2=(33, 0, -20), h1=("a", 40, 130), h2=("a", 40, 130), move=1100, hold=600),
                                           pose(hip=(0, 43), f1=(19, 0, -20), f2=(19, 0, -20), h1=("a", 40, 130), h2=("a", 40, 130), move=1100, hold=150),
                                           pose(hip=(-12, 33), lean=-6, f1=(33, 0, -20), f2=(12, 0, -20), h1=("a", 40, 130), h2=("a", 40, 130), move=1100, hold=600)]),
    "climber": dict(poses=[pose(hip=(-5, 28), lean=78, look=68, f1=("a", 82, -58, -80), f2=(-46, 5, -80), h1=(24, 3), h2=(22, 3), move=170, hold=60),
                           pose(hip=(-5, 29), lean=78, look=68, f1=("a", 34, -104, -130), f2=("a", -22, -88, -100), h1=(24, 3), h2=(22, 3), move=150),
                           pose(hip=(-5, 28), lean=78, look=68, f1=(-46, 5, -80), f2=("a", 82, -58, -80), h1=(24, 3), h2=(22, 3), move=170, hold=60),
                           pose(hip=(-5, 29), lean=78, look=68, f1=("a", -22, -88, -100), f2=("a", 34, -104, -130), h1=(24, 3), h2=(22, 3), move=150)]),
    "crunch": dict(poses=[pose(hip=(2, 7), **LIE, **KNEES_UP, h1=("a", 236, 60), h2=("a", 234, 58), move=900, hold=200),
                          pose(hip=(2, 7), lean=-62, look=-44, **KNEES_UP, h1=("a", 210, 50), h2=("a", 208, 48), move=900, hold=300)]),
    "superman": dict(poses=[pose(hip=(-4, 6), lean=90, look=90, f1=("a", -90, -90, 200), f2=("a", -90, -90, 200), h1=("a", 90, 90), h2=("a", 90, 90), move=1000, hold=200),
                            pose(hip=(-4, 6), lean=76, look=66, f1=("a", -102, -102, 196), f2=("a", -100, -100, 196), h1=("a", 106, 106), h2=("a", 104, 104), move=1000, hold=700)]),
    "breathe": dict(view="front", poses=[pose(f1=(6, 0, -20), f2=(6, 0, -20), h1=("a", 14, 10), h2=("a", 14, 10), move=3200, hold=300),
                                         pose(hip=(0, 48.6), f1=(6, 0, -20), f2=(6, 0, -20), h1=("a", 118, 150), h2=("a", 118, 150), move=2800, hold=300)]),
    "seatedheel": dict(chair=-17, poses=[pose(hip=(-15, 27), lean=4, f1=(6, 0, 0), f2=(4, 0, 0), h1=(6, 31), h2=(4, 31), move=1000, hold=200),
                                         pose(hip=(-15, 27), lean=4, f1=(9.1, 6.3, -52), f2=(7.1, 6.3, -52), h1=(6, 33), h2=(4, 33), move=900, hold=500)]),
    "childpose": dict(poses=[pose(**ALL_FOURS, move=1700, hold=200),
                             pose(hip=(-26, 13.5), lean=96, look=112, f1=("a", 64, -90, 180), f2=("a", 62, -90, 180), h1=("a", 88, 88), h2=("a", 86, 86), move=1900, hold=1600)]),
    "burpee": dict(poses=[pose(move=420, hold=150), pose(hip=(-14, 24), lean=62, look=44, f1=(-6, 1, -10), f2=(-8, 1, -10), h1=(14, 4), h2=(12, 4), move=380),
                          pose(hip=(-14, 22.8), lean=71, look=66, f1=(-57, 5, -90), f2=(-56.4, 5, -90), h1=(15, 3), h2=(13, 3), move=330, hold=180),
                          pose(hip=(-14, 24), lean=62, look=44, f1=(-6, 1, -10), f2=(-8, 1, -10), h1=(14, 4), h2=(12, 4), move=330),
                          pose(hip=(2, 62), lean=2, f1=(1, 13, -48), f2=(-2, 13, -48), h1=("a", 164, 172), h2=("a", 160, 168), move=330)]),
    "bearcrawl": dict(poses=[pose(hip=(-14, 29), lean=86, look=70, f1=(-12, 5, -55), f2=(-31, 5, -60), h1=(24, 3), h2=(8, 4), move=360),
                             pose(hip=(-14, 29), lean=86, look=70, f1=(-31, 5, -60), f2=(-12, 5, -55), h1=(8, 4), h2=(24, 3), move=360)]),
    "jack": dict(view="front", poses=[pose(hip=(0, 47.6), f1=(5, 0, -20), f2=(5, 0, -20), h1=("a", 10, 14), h2=("a", 10, 14), move=300),
                                      pose(hip=(0, 45), f1=(20, 0, -20), f2=(20, 0, -20), h1=("a", 150, 166), h2=("a", 150, 166), move=300)]),
    "pelvictilt": dict(poses=[pose(hip=(1, 7), **LIE, **KNEES_UP, h1=FLAT, h2=FLAT, arch=-3.5, move=1200, hold=400),
                              pose(hip=(1, 8.4), lean=-93, look=-90, **KNEES_UP, h1=FLAT, h2=FLAT, arch=1.5, move=1200, hold=700)]),
    "hipcircle": dict(view="front", poses=[pose(hip=(x, y), lean=-x * .9, f1=(11 - x, 0, -20), f2=(11 + x, 0, -20), h1=("a", 52, -46), h2=("a", 52, -46), move=520) for x, y in ((8, 45.6), (0, 47), (-8, 45.6), (0, 44.6))]),
    "buttkick": dict(poses=run_loop(190, knee=22, back=-12, lean=6, lift=2, heel=-128, arm=30)),
    "butterflysit": dict(view="front", poses=[pose(hip=(0, 8), f1=("a", 76, -84, -10), f2=("a", 76, -84, -10), h1=("a", 14, -40), h2=("a", 14, -40), move=1500, hold=300),
                                              pose(hip=(0, 8), f1=("a", 86, -76, -10), f2=("a", 86, -76, -10), h1=("a", 14, -40), h2=("a", 14, -40), move=1500, hold=900)]),
    "study": dict(chair=-22, desk=(-1, 44, 33), poses=[pose(hip=(-20, 25), lean=16, look=40, f1=(4, 0, 0), f2=(1, 0, 0), h1=(14, 37), h2=(7, 37), move=900, hold=250),
                                                       pose(hip=(-20, 25), lean=18, look=44, f1=(4, 0, 0), f2=(1, 0, 0), h1=(22, 37), h2=(7, 37), move=900, hold=250)]),
    "eat": dict(plate=(24, 0), poses=[pose(hip=(-12, 7), lean=18, look=30, f1=("a", 134, 6, 0), f2=("a", 128, -4, 0), h1=(24, 8), h2=(8, 12), move=900, hold=350),
                                      pose(hip=(-12, 7), lean=8, look=12, f1=("a", 134, 6, 0), f2=("a", 128, -4, 0), h1=(6, 45), h2=(8, 12), move=900, hold=600)]),
    "drink": dict(sun=True, bottle=True, poses=[pose(h1=(14, 56), h2=("a", -6, 6), toolangle=176, move=900, hold=500),
                                                pose(lean=-4, look=-24, h1=(8, 89), h2=("a", -10, 2), toolangle=118, move=800, hold=1300)]),
    "coachboard": dict(easel=True, poses=[pose(hip=(-22, 48), f1=(-20, 0, 0), f2=(-25, 0, 0), h1=(4, 74), h2=("a", -10, 20), move=800, hold=700),
                                          pose(hip=(-22, 48), lean=4, f1=(-20, 0, 0), f2=(-25, 0, 0), h1=(6, 60), h2=("a", -10, 20), move=800, hold=700)]),
    "lace": dict(poses=[pose(hip=(-4, 25), lean=60, look=84, f1=(19, 0, 0), f2=("a", 2, -90, 180), h1=(24, 11), h2=(17, 11), move=450, hold=120),
                        pose(hip=(-4, 25), lean=55, look=80, f1=(19, 0, 0), f2=("a", 2, -90, 180), h1=(32, 20), h2=(9, 18), move=450, hold=200)]),
    "clipboard": dict(clip=True, poses=[pose(look=26, h1=(18, 66), h2=(13, 60), move=700, hold=250), pose(look=30, h1=(21, 63), h2=(13, 60), move=700, hold=250)]),
    "decide": dict(arrows=True, poses=[pose(hip=(-26, 40), lean=22, look=8, f1=(-15, 0, 0), f2=(-31, 0, 0), h1=("a", 34, 92), h2=("a", 30, 88), ball=(-6, 6, 6), move=420, hold=60),
                                       pose(hip=(-26, 42.5), lean=20, look=6, f1=(-15, 0, 0), f2=(-31, 0, 0), h1=("a", 34, 96), h2=("a", 30, 92), ball=(-6, 6, 6), move=420, hold=60)]),
    "calm": dict(view="front", poses=[pose(hip=(0, 7.4), f1=("a", 80, -86, -10), f2=("a", 80, -86, -10), h1=("a", 34, 12), h2=("a", 34, 12), move=2600, hold=200),
                                      pose(hip=(0, 9), look=0, f1=("a", 82, -85, -10), f2=("a", 82, -85, -10), h1=("a", 38, 14), h2=("a", 38, 14), move=2600, hold=200)]),
    "sit": dict(poses=[pose(hip=(-6, 7), lean=10, f1=(20, 0, 0), f2=(17, 0, 0), h1=(14, 27), h2=(12, 26), move=2200, hold=200),
                       pose(hip=(-6, 7), lean=7, f1=(20, 0, 0), f2=(17, 0, 0), h1=(14, 27), h2=(12, 26), move=2200, hold=200)]),
    "ready": dict(poses=[pose(hip=(-4, 40), lean=22, f1=(7, 0, 0), f2=(-9, 0, 0), h1=("a", 34, 92), h2=("a", 30, 88), move=520, hold=60),
                         pose(hip=(-4, 42.5), lean=20, f1=(7, 0, 0), f2=(-9, 0, 0), h1=("a", 34, 96), h2=("a", 30, 92), move=520, hold=60)]),
    "anklecircle": dict(wall=30, poses=[pose(f1=("a", 34, 4, 24), f2=(1, 0, 0), h1=("a", 10, 20), h2=(28, 66), move=520),
                                        pose(f1=("a", 34, 4, -34), f2=(1, 0, 0), h1=("a", 10, 20), h2=(28, 66), move=520)]),
}

# ---------------------------------------------------------------------------
# What each position does in a match
# ---------------------------------------------------------------------------

LOW = dict(hip=(-5, 34), lean=38, look=22)

MOVES.update({
    "keeper": dict(cut=True, view="front", poses=[pose(hip=(0, 38), f1=(14, 0, -20), f2=(14, 0, -20), h1=("a", 40, 110), h2=("a", 40, 110), ball=(44, 112, 6), move=420, hold=500),
                                                    pose(hip=(13, 57), lean=24, f1=("a", 6, -20, -50), f2=("a", 34, 30, -50), h1=(47, 95), h2=(-37, 98), ball=(42, 101, 6), move=330, hold=420),
                                                    pose(hip=(4, 36), lean=4, f1=(14, 0, -20), f2=(14, 0, -20), h1=(9, 62), h2=(2, 62), ball=(6, 63, 6), move=420, hold=500)]),
    "header": dict(poses=[pose(hip=(-8, 34), lean=30, h1=("a", -40, -20), h2=("a", -44, -24), f1=(1, 0, 0), f2=(-6, 0, 0), ball=(52, 118, 6), move=420, hold=80),
                          pose(hip=(-2, 64), lean=-14, look=-10, f1=("a", -10, -58, -60), f2=("a", 6, -40, -60), h1=("a", 66, 110), h2=("a", -40, 10), ball=(16, 112, 6), move=300),
                          pose(hip=(2, 62), lean=16, look=26, f1=("a", 6, -30, -50), f2=("a", 14, -20, -50), h1=("a", 20, 80), h2=("a", -50, 0), ball=(24, 108, 6), move=130),
                          pose(hip=(-2, 40), lean=22, f1=(6, 0, 0), f2=(-6, 0, 0), h1=("a", 20, 70), h2=("a", -20, 40), ball=(74, 84, 6), move=330, hold=400)]),
    "shot": dict(poses=[pose(hip=(-8, 44), lean=10, f1=("a", -52, -124, -150), f2=(2, 0, 0), h1=("a", 46, 70), h2=("a", -58, -40), ball=(14, 6, 6), move=420, hold=160),
                        pose(hip=(1, 45), lean=-4, f1=(13, 3, -28), f2=(2, 0, 0), h1=("a", -20, 10), h2=("a", 40, 60), ball=(23, 7, 6), move=150),
                        pose(hip=(5, 46.5), lean=-10, f1=("a", 74, 62, 40), f2=(2, 1, -10), h1=("a", -50, -20), h2=("a", 70, 90), ball=(72, 34, 6), move=190, hold=420)]),
    "pass": dict(poses=[pose(hip=(-5, 45), lean=8, f1=("a", -28, -74, -80), f2=(2, 0, 0), h1=("a", 30, 60), h2=("a", -36, -10), ball=(14, 6, 6), move=420, hold=200),
                        pose(hip=(2, 46), lean=4, f1=(15, 3, -8), f2=(2, 0, 0), h1=("a", -14, 20), h2=("a", 24, 50), ball=(25, 6, 6), move=170),
                        pose(hip=(4, 46.6), lean=2, f1=("a", 40, 30, 14), f2=(2, 0, 0), h1=("a", -30, 6), h2=("a", 38, 64), ball=(70, 6, 6), move=230, hold=420)]),
    "dribble": dict(poses=[{**q, "ball": (x, 6, 6)} for q, x in zip(run_loop(175, knee=56, lean=16), (24, 30, 26, 30))]),
    "bowl": dict(cut=True, poses=[pose(hip=(-22, 56), lean=-10, f1=("a", 44, -46, -20), f2=("a", 2, -26, -50), h1=("a", 60, 150), h2=("a", 150, 170), ball=("hand", 4.5), move=320, hold=60),
                                    pose(hip=(-8, 45), lean=-18, look=-6, f1=(-20, 2, -20), f2=("a", 62, 40, 24), h1=("a", -70, -76), h2=("a", 172, 178), ball=("hand", 4.5), move=240),
                                    pose(hip=(5, 45.4), lean=14, look=4, f1=("a", -40, -58, -60), f2=(17, 0, 0), h1=("a", 184, 184), h2=("a", 40, 100), ball=("hand", 4.5), move=210),
                                    pose(hip=(9, 43), lean=46, look=26, f1=("a", -24, -84, -80), f2=(17, 0, 0), h1=("a", 62, 58), h2=("a", -40, -60), ball=(66, 60, 4.5), move=170),
                                    pose(hip=(13, 44), lean=52, look=30, f1=("a", 24, -60, -60), f2=(17, 0, 0), h1=("a", -20, -30), h2=("a", -70, -50), ball=(90, 30, 4.5), move=230, hold=420)]),
    "bat": dict(tool="bat", poses=[pose(hip=(-6, 40), lean=22, look=14, f1=(6, 0, 0), f2=(-12, 0, 0), h1=(1, 52), h2=(-1, 56), toolangle=196, ball=(80, 30, 4), move=520, hold=350),
                                   pose(hip=(2, 38), lean=26, look=24, f1=(20, 0, 0), f2=(-12, 2, -20), h1=(16, 46), h2=(14, 50), toolangle=8, ball=(24, 10, 4), move=300),
                                   pose(hip=(4, 39), lean=20, look=18, f1=(20, 0, 0), f2=(-12, 3, -26), h1=(30, 66), h2=(28, 69), toolangle=112, ball=(84, 26, 4), move=230, hold=480)]),
    "wicketkeeper": dict(poses=[pose(hip=(-9, 17), lean=36, look=16, f1=(4, 0, 0), f2=(-2, 0, 0), h1=(19, 20), h2=(18, 19), ball=(80, 40, 4), move=420, hold=300),
                                pose(hip=(-7, 26), lean=32, look=10, f1=(4, 0, 0), f2=(-2, 0, 0), h1=(22, 36), h2=(21, 34), ball=(25, 38, 4), move=300, hold=420)]),
    "jumpshot": dict(poses=[pose(hip=(-6, 36), lean=20, f1=(3, 0, 0), f2=(-3, 0, 0), h1=(12, 58), h2=(12, 54), ball=(16, 60, 6.5), move=460, hold=220),
                            pose(hip=(0, 62), lean=0, f1=(1, 12, -48), f2=(-3, 12, -48), h1=(12, 108), h2=(13, 102), ball=(17, 112, 6.5), move=300, hold=60),
                            pose(hip=(0, 63), lean=0, f1=(1, 13, -48), f2=(-3, 13, -48), h1=(20, 114), h2=(16, 104), ball=(52, 132, 6.5), move=190),
                            pose(hip=(-2, 45), lean=6, f1=(2, 0, 0), f2=(-4, 0, 0), h1=(24, 98), h2=(12, 82), ball=(80, 104, 6.5), move=330, hold=380)]),
    "bounce": dict(poses=[pose(hip=(-6, 37), lean=30, look=10, f1=(8, 0, 0), f2=(-14, 2, -16), h1=(17, 38), h2=("a", 46, 96), ball=(18, 31, 6.5), move=230),
                          pose(hip=(-6, 36), lean=31, look=10, f1=(8, 0, 0), f2=(-14, 2, -16), h1=(18, 30), h2=("a", 46, 96), ball=(20, 7, 6.5), move=210)]),
    "layup": dict(cut=True, poses=[pose(hip=(-18, 46), lean=14, f1=(-14, 0, 0), f2=("a", -30, -84, -80), h1=(2, 58), h2=(2, 54), ball=(6, 56, 6.5), move=360, hold=60),
                                     pose(hip=(6, 66), lean=4, f1=("a", 84, 0, -20), f2=("a", -12, -30, -60), h1=(18, 124), h2=(18, 98), ball=(20, 129, 6.5), move=360, hold=200),
                                     pose(hip=(14, 40), lean=16, f1=(18, 0, 0), f2=(8, 0, 0), h1=("a", 40, 90), h2=("a", 20, 70), ball=(40, 140, 6.5), move=360, hold=300)]),
    "rebound": dict(view="front", poses=[pose(hip=(0, 34), f1=(12, 0, -20), f2=(12, 0, -20), h1=("a", 50, 100), h2=("a", 50, 100), ball=(4, 142, 6.5), move=460, hold=200),
                                         pose(hip=(0, 64), f1=(9, 13, -75), f2=(9, 13, -75), h1=(9, 119), h2=(6, 119), ball=(1, 124, 6.5), move=320, hold=160),
                                         pose(hip=(0, 34), f1=(14, 0, -20), f2=(14, 0, -20), h1=(9, 62), h2=(8, 62), ball=(0, 62, 6.5), move=360, hold=420)]),
    "block": dict(view="front", net=True, poses=[pose(hip=(0, 36), f1=(10, 0, -20), f2=(10, 0, -20), h1=("a", 60, 140), h2=("a", 60, 140), move=460, hold=240),
                                                 pose(hip=(0, 66), f1=(8, 15, -75), f2=(8, 15, -75), h1=("a", 166, 176), h2=("a", 166, 176), move=300, hold=260)]),
    "set": dict(poses=[pose(hip=(-3, 41), lean=2, look=-22, f1=(5, 0, 0), f2=(-6, 0, 0), h1=(9, 90), h2=(6, 91), ball=(9, 99, 6.5), move=360, hold=60),
                       pose(hip=(0, 48), lean=0, look=-20, f1=(5, 1, -10), f2=(-6, 1, -10), h1=(13, 104), h2=(10, 105), ball=(14, 116, 6.5), move=220),
                       pose(hip=(0, 48), lean=0, look=-24, f1=(5, 0, 0), f2=(-6, 0, 0), h1=(13, 102), h2=(10, 103), ball=(20, 144, 6.5), move=380),
                       pose(hip=(-2, 44), lean=2, look=-24, f1=(5, 0, 0), f2=(-6, 0, 0), h1=(10, 95), h2=(7, 96), ball=(12, 122, 6.5), move=300)]),
    "spike": dict(cut=True, poses=[pose(hip=(-16, 36), lean=26, f1=(-10, 0, 0), f2=(-20, 0, 0), h1=("a", -56, -40), h2=("a", -50, -34), ball=(24, 140, 6.5), move=460, hold=100),
                                     pose(hip=(-2, 66), lean=-14, look=-6, f1=("a", -20, -84, -80), f2=("a", -10, -70, -80), h1=("a", 206, 300), h2=("a", 128, 150), ball=(20, 128, 6.5), move=300, hold=60),
                                     pose(hip=(2, 66), lean=12, look=10, f1=("a", 6, -40, -60), f2=("a", 12, -34, -60), h1=("a", 158, 152), h2=("a", 40, 60), ball=(27, 121, 6.5), move=130),
                                     pose(hip=(6, 42), lean=26, f1=(12, 0, 0), f2=(2, 0, 0), h1=("a", 40, 34), h2=("a", -20, 20), ball=(84, 20, 6.5), move=320, hold=380)]),
    "dig": dict(poses=[pose(hip=(-8, 29), lean=34, look=8, f1=(12, 0, 0), f2=(-12, 3, -30), h1=(34, 37), h2=(33, 37), ball=(64, 96, 6.5), move=420, hold=160),
                       pose(hip=(-7, 30), lean=32, look=8, f1=(12, 0, 0), f2=(-12, 3, -30), h1=(35, 40), h2=(34, 40), ball=(30, 50, 6.5), move=300),
                       pose(hip=(-4, 34), lean=26, look=0, f1=(12, 0, 0), f2=(-12, 4, -34), h1=(35, 50), h2=(34, 50), ball=(38, 128, 6.5), move=380, hold=240)]),
    "stickrun": dict(tool="hockey", poses=[{**q, "h1": ("a", 4, 26), "h2": ("a", 12, 52), "toolangle": 32, "ball": (x, 4, 4)} for q, x in zip(run_loop(190, knee=54, lean=40, look=24), (52, 56, 52, 56))]),
    "stickhit": dict(tool="hockey", poses=[pose(hip=(-6, 42), lean=28, look=26, f1=(8, 0, 0), f2=(-14, 0, 0), h1=(-13, 62), h2=(-11, 66), toolangle=232, ball=(28, 4, 4), move=460, hold=260),
                                           pose(hip=(2, 40), lean=34, look=34, f1=(18, 0, 0), f2=(-14, 2, -20), h1=(16, 40), h2=(14, 46), toolangle=14, ball=(28, 4, 4), move=230),
                                           pose(hip=(5, 42), lean=24, look=20, f1=(18, 0, 0), f2=(-14, 4, -30), h1=(32, 60), h2=(29, 65), toolangle=98, ball=(92, 10, 4), move=210, hold=420)]),
    "sticktackle": dict(tool="hockey", poses=[pose(hip=(-8, 34), lean=42, look=24, f1=(8, 0, 0), f2=(-16, 2, -20), h1=(18, 32), h2=(9, 38), toolangle=62, ball=(64, 4, 4), move=460, hold=240),
                                              pose(hip=(2, 26), lean=56, look=30, f1=(24, 0, 0), f2=(-18, 5, -44), h1=(36, 14), h2=("a", -40, -20), toolangle=82, ball=(62, 4, 4), move=330, hold=460)]),
    "dragflick": dict(cut=True, tool="hockey", poses=[pose(hip=(-16, 30), lean=48, look=40, f1=(-34, 3, -30), f2=(8, 0, 0), h1=(-10, 34), h2=(-5, 43), toolangle=-14, ball=(-20, 4, 4), move=520, hold=140),
                                                        pose(hip=(2, 27), lean=50, look=36, f1=(-30, 6, -48), f2=(20, 0, 0), h1=(20, 33), h2=(16, 42), toolangle=18, ball=(33, 4, 4), move=330),
                                                        pose(hip=(10, 34), lean=34, look=20, f1=(-22, 8, -56), f2=(22, 0, 0), h1=(39, 48), h2=(33, 54), toolangle=74, ball=(94, 46, 4), move=230, hold=420)]),
    "raid": dict(poses=[pose(hip=(-12, 38), lean=20, look=10, f1=(-4, 0, 0), f2=(-20, 1, -12), h1=("a", 46, 100), h2=("a", 30, 90), move=340, hold=160),
                                    pose(hip=(-7, 33), lean=2, look=12, f1=("a", 88, 82, 26), f2=(-14, 0, 0), h1=("a", 60, 80), h2=("a", -50, -30), move=260, hold=260),
                                    pose(hip=(-16, 37), lean=16, look=10, f1=(-10, 1, -12), f2=(-26, 1, -12), h1=("a", 50, 104), h2=("a", 24, 84), move=280, hold=140),
                                    pose(hip=(-2, 27), lean=54, look=34, f1=(20, 0, 0), f2=(-26, 5, -44), h1=("a", 84, 88), h2=("a", -30, -20), move=300, hold=320)]),
    "anklehold": dict(poses=[pose(hip=(-12, 24), lean=48, look=26, f1=(2, 0, 0), f2=(-14, 3, -28), h1=("a", 34, 70), h2=("a", 26, 64), move=460, hold=420),
                             pose(hip=(0, 18), lean=74, look=50, f1=(14, 0, 0), f2=("a", -52, -88, 190), h1=(50, 8), h2=(48, 12), move=240, hold=520)]),
    "dash": dict(poses=[pose(hip=(-14, 32), lean=30, look=16, f1=(-4, 0, 0), f2=(-20, 2, -20), h1=("a", 44, 108), h2=("a", 36, 100), move=460, hold=340),
                        pose(hip=(4, 36), lean=40, look=22, f1=(18, 0, 0), f2=(-20, 7, -54), h1=("a", 88, 96), h2=("a", 80, 88), move=230, hold=460)]),
    "smash": dict(cut=True, tool="racket", poses=[pose(hip=(-8, 36), lean=8, look=-12, f1=(6, 0, 0), f2=(-14, 0, 0), h1=("a", 214, 150), h2=("a", 130, 150), toolangle=250, ball=(22, 146, 3), move=440, hold=140),
                                                    pose(hip=(-2, 62), lean=-10, look=-16, f1=("a", -6, -70, -70), f2=("a", 14, -40, -60), h1=("a", 210, 214), h2=("a", 120, 140), toolangle=238, ball=(15, 132, 3), move=280),
                                                    pose(hip=(2, 62), lean=10, look=6, f1=("a", 10, -40, -60), f2=("a", -10, -50, -60), h1=("a", 170, 166), h2=("a", 30, 60), toolangle=158, ball=(21, 134, 3), move=120),
                                                    pose(hip=(4, 42), lean=26, look=16, f1=(14, 0, 0), f2=(-10, 2, -20), h1=("a", 44, 40), h2=("a", -30, 10), toolangle=50, ball=(92, 40, 3), move=300, hold=420)]),
    "netlunge": dict(tool="racket", poses=[pose(hip=(-16, 43), lean=6, f1=(-8, 0, 0), f2=(-22, 0, 0), h1=("a", 50, 110), h2=("a", -20, 20), toolangle=130, ball=(56, 84, 3), move=460, hold=240),
                                                       pose(hip=(4, 27), lean=22, look=8, f1=(24, 0, 0), f2=(-26, 5, -50), h1=("a", 96, 100), h2=("a", -70, -64), toolangle=112, ball=(54, 62, 3), move=330, hold=460)]),
    "racketready": dict(tool="racket", poses=[pose(hip=(-4, 40), lean=16, f1=(8, 0, 0), f2=(-10, 1, -10), h1=("a", 74, 150), h2=("a", 60, 120), toolangle=150, move=300, hold=60),
                                              pose(hip=(-4, 43), lean=15, f1=(8, 0, 0), f2=(-10, 2, -16), h1=("a", 78, 154), h2=("a", 60, 124), toolangle=146, move=300, hold=60),
                                              pose(hip=(-1, 42), lean=18, f1=(8, 0, 0), f2=(-10, 2, -16), h1=("a", 104, 108), h2=("a", 30, 100), toolangle=100, move=150, hold=200)]),
    "forehand": dict(tool="racket", poses=[pose(hip=(-7, 41), lean=6, f1=(8, 0, 0), f2=(-14, 0, 0), h1=("a", -74, -70), h2=("a", 80, 96), toolangle=-96, ball=(74, 50, 3.4), move=480, hold=220),
                                           pose(hip=(2, 41), lean=10, f1=(14, 0, 0), f2=(-14, 2, -20), h1=("a", 62, 70), h2=("a", 10, 60), toolangle=88, ball=(48, 56, 3.4), move=260),
                                           pose(hip=(4, 44), lean=6, f1=(14, 0, 0), f2=(-14, 4, -34), h1=("a", 130, 216), h2=("a", -20, 30), toolangle=250, ball=(92, 84, 3.4), move=220, hold=420)]),
    "serve": dict(tool="racket", poses=[pose(hip=(-4, 45), lean=-2, look=-20, f1=(-12, 0, 0), f2=(8, 0, 0), h1=("a", -56, -30), h2=("a", 156, 164), toolangle=-40, ball=(18, 108, 3.4), move=600, hold=60),
                                        pose(hip=(-1, 41), lean=-14, look=-30, f1=(-12, 2, -20), f2=(8, 0, 0), h1=("a", 236, 160), h2=("a", 160, 168), toolangle=292, ball=(16, 140, 3.4), move=380, hold=80),
                                        pose(hip=(6, 56), lean=8, look=-10, f1=(-4, 8, -60), f2=(8, 7, -52), h1=("a", 176, 176), h2=("a", 60, 100), toolangle=172, ball=(14, 143, 3.4), move=230),
                                        pose(hip=(12, 42), lean=30, look=18, f1=("a", -24, -80, -80), f2=(18, 0, 0), h1=("a", 30, 10), h2=("a", 0, 60), toolangle=20, ball=(98, 60, 3.4), move=260, hold=420)]),
    "volley": dict(tool="racket", poses=[pose(hip=(-6, 40), lean=16, f1=(6, 0, 0), f2=(-10, 0, 0), h1=("a", 30, 120), h2=("a", 40, 110), toolangle=168, ball=(80, 82, 3.4), move=400, hold=220),
                                         pose(hip=(3, 36), lean=20, f1=(18, 0, 0), f2=(-14, 3, -30), h1=("a", 88, 112), h2=("a", 20, 80), toolangle=140, ball=(48, 88, 3.4), move=230, hold=60),
                                         pose(hip=(4, 36), lean=22, f1=(18, 0, 0), f2=(-14, 3, -30), h1=("a", 92, 100), h2=("a", 10, 70), toolangle=118, ball=(92, 62, 3.4), move=190, hold=380)]),
    "longjump": dict(cut=True, poses=[pose(hip=(-30, 50), lean=2, f1=(-28, 0, 0), f2=("a", 66, -20, 0), h1=("a", 60, 140), h2=("a", -50, 30), move=300, hold=40),
                                        pose(hip=(-8, 72), lean=-10, look=-6, f1=("a", -26, -70, -70), f2=("a", 20, -40, -50), h1=("a", 160, 170), h2=("a", 200, 190), move=300),
                                        pose(hip=(12, 58), lean=34, look=20, f1=("a", 84, 60, 40), f2=("a", 80, 56, 40), h1=("a", 84, 84), h2=("a", 78, 78), move=300),
                                        pose(hip=(18, 22), lean=36, look=20, f1=(36, 0, 0), f2=(33, 0, 0), h1=("a", 70, 80), h2=("a", 64, 74), move=230, hold=520)]),
    "shotput": dict(poses=[pose(hip=(-10, 32), lean=-24, look=-30, f1=(-16, 0, 0), f2=(14, 0, 0), h1=(-14, 68), h2=("a", 60, 80), ball=("hand", 5), move=620, hold=240),
                           pose(hip=(2, 44), lean=4, look=0, f1=(-14, 4, -40), f2=(16, 0, 0), h1=(12, 80), h2=("a", 20, 100), ball=("hand", 5), move=280),
                           pose(hip=(8, 47), lean=16, look=10, f1=(-10, 9, -62), f2=(16, 0, 0), h1=("a", 138, 138), h2=("a", -30, 30), ball=(44, 104, 5), move=130),
                           pose(hip=(9, 46), lean=18, look=12, f1=(-10, 9, -62), f2=(16, 0, 0), h1=("a", 124, 126), h2=("a", -34, 20), ball=(98, 118, 5), move=240, hold=420)]),
})


def _stroke(arms, **more):
    """A swimming loop: the body stays flat on the water, arms and kick change."""
    return dict(water=True, poses=[pose(**{**dict(hip=(-8, 20), move=230, lean=88, look=84), **more, **a}) for a in arms])


def _crawl(kind):
    loop = []
    for n in range(8):
        a = 90 - 45 * n if kind == "front" else 90 + 45 * n
        kick = 9 if n % 2 else -9
        base = -92 if kind == "front" else 92
        loop.append(dict(h1=("a", a, a), h2=("a", a + 180, a + 180),
                         f1=("a", base + kick, base + kick * 1.4, 180 if kind == "front" else 20), f2=("a", base - kick, base - kick * 1.4, 180 if kind == "front" else 20)))
    return loop


MOVES.update({
    "crawl": {**_stroke(_crawl("front"))},
    "backstroke": {**dict(water=True, poses=[pose(hip=(8, 20), lean=-88, look=-86, move=230, **a) for a in _crawl("back")])},
    "breaststroke": _stroke([dict(h1=("a", 90, 90), h2=("a", 90, 90), f1=("a", -92, -92, 180), f2=("a", -92, -92, 180), move=420, hold=420),
                             dict(h1=("a", 50, 96), h2=("a", 46, 92), f1=("a", -78, -100, 180), f2=("a", -76, -98, 180), lean=76, look=62, move=360),
                             dict(h1=("a", 24, 100), h2=("a", 20, 96), f1=("a", -30, -138, 250), f2=("a", -26, -134, 250), lean=66, look=50, move=300, hold=60)]),
    "butterfly": _stroke([dict(h1=("a", 92, 92), h2=("a", 88, 88), f1=("a", -96, -88, 180), f2=("a", -96, -88, 180), move=340, hold=160),
                          dict(h1=("a", 0, 20), h2=("a", -4, 16), f1=("a", -84, -104, 180), f2=("a", -84, -104, 180), move=260),
                          dict(h1=("a", -80, -78), h2=("a", -84, -82), f1=("a", -100, -90, 180), f2=("a", -100, -90, 180), lean=70, look=58, move=240),
                          dict(h1=("a", -190, -186), h2=("a", -194, -190), f1=("a", -92, -96, 180), f2=("a", -92, -96, 180), lean=74, look=62, move=240),
                          dict(h1=("a", -268, -268), h2=("a", -272, -272), f1=("a", -86, -100, 180), f2=("a", -86, -100, 180), lean=84, move=240)]),
})

# Sport and position -> the action that shows it best
ACTIONS = {
    "Football": {"Goalkeeper": "keeper", "Centre-back": "header", "Full-back": "sprint", "Midfielder": "pass", "Winger": "dribble", "Striker": "shot"},
    "Cricket": {"Fast bowler": "bowl", "Spin bowler": "bowl", "Batter": "bat", "Wicketkeeper": "wicketkeeper", "All-rounder": "bat"},
    "Basketball": {"Point guard": "bounce", "Shooting guard": "jumpshot", "Small forward": "layup", "Power forward": "rebound", "Centre": "rebound"},
    "Volleyball": {"Setter": "set", "Outside hitter": "spike", "Opposite": "spike", "Middle blocker": "block", "Libero": "dig"},
    "Field hockey": {"Goalkeeper": "keeper", "Defender": "sticktackle", "Midfielder": "stickrun", "Forward": "stickhit", "Drag-flicker": "dragflick"},
    "Kabaddi": {"Raider": "raid", "Corner defender": "anklehold", "Cover defender": "dash", "All-rounder": "raid"},
    "Badminton": {"Singles player": "netlunge", "Doubles front-court player": "racketready", "Doubles rear-court player": "smash"},
    "Tennis": {"Baseliner": "forehand", "Serve-and-volley player": "serve", "All-court player": "forehand", "Doubles net player": "volley"},
    "Athletics": {"Sprinter": "sprint", "Middle-distance runner": "run", "Long-distance runner": "jog", "Jumper": "longjump", "Thrower": "shotput"},
    "Swimming": {"Freestyle sprinter": "crawl", "Distance freestyler": "crawl", "Backstroker": "backstroke", "Breaststroker": "breaststroke", "Butterfly swimmer": "butterfly"},
}
ICONS = {"Football": "shot", "Cricket": "bowl", "Basketball": "jumpshot", "Volleyball": "spike", "Field hockey": "stickhit", "Kabaddi": "raid", "Badminton": "smash",
         "Tennis": "serve", "Athletics": "sprint", "Swimming": "crawl"}


# ---------------------------------------------------------------------------
# From numbers to joints
# ---------------------------------------------------------------------------


def _ray(point, angle, length):
    """A point at some distance. 0 is straight down, 90 to the front, 180 up."""
    a = math.radians(angle)
    return point[0] + length * math.sin(a), point[1] - length * math.cos(a)


def _bones(root, target, first, second, bend):
    """Angles of two bones so that the far end lands on the target. bend = -1 for elbows, 1 for knees."""
    dx, dy = target[0] - root[0], target[1] - root[1]
    reach = min(first + second - .01, max(abs(first - second) + .01, math.hypot(dx, dy)))
    base = math.degrees(math.atan2(dx, -dy))
    inside = math.degrees(math.acos(max(-1, min(1, (first ** 2 + reach ** 2 - second ** 2) / (2 * first * reach)))))
    a = base + bend * inside
    joint = _ray(root, a, first)
    return a, math.degrees(math.atan2(target[0] - joint[0], -(target[1] - joint[1])))


def joints(p, view="side"):
    """All points of one pose: {name: (x, y)}."""
    shoulder_w, hip_w = SIDES[view]
    lift, floating = p.get("lift", 0), p["hip"][1] is None
    hip = (p["hip"][0], 0 if floating else p["hip"][1])
    lean = p["lean"]
    neck = _ray(hip, 180 - lean, TORSO)
    look = p.get("look", lean * .55 if abs(lean) < 70 else lean)
    across = (math.cos(math.radians(lean)), -math.sin(math.radians(lean)))
    out = {"hip": hip, "neck": neck, "head": _ray(neck, 180 - look, NECK)}
    middle = ((hip[0] + neck[0]) / 2, (hip[1] + neck[1]) / 2)
    arch = p.get("arch", 0)
    out["back"] = (middle[0] - across[0] * arch, middle[1] - across[1] * arch)
    for n, side in ((1, 1), (2, -1)):
        turn = side if view == "front" else 1   # the far limb mirrors the near one when we look from the front
        s = (neck[0] + across[0] * side * shoulder_w, neck[1] + across[1] * side * shoulder_w)
        h = (hip[0] + across[0] * side * hip_w, hip[1] + across[1] * side * hip_w)
        arm, leg = p[f"h{n}"], p[f"f{n}"]
        if arm[0] == "a":
            a, b = arm[1] * turn, arm[2] * turn
        else:
            target = (hip_x(p, view) + turn * arm[0] if view == "front" else arm[0], arm[1])
            a, b = _bones(s, target, UPPER, FORE, turn if view == "front" else -1)
        elbow = _ray(s, a, UPPER)
        out[f"s{n}"], out[f"e{n}"], out[f"w{n}"] = s, elbow, _ray(elbow, b, FORE)
        if leg[0] == "a":
            a, b, toes = leg[1] * turn, leg[2] * turn, leg[3]
        else:
            target = (hip_x(p, view) + turn * leg[0] if view == "front" else leg[0], leg[1] + ANKLE)
            a, b = _bones(h, target, THIGH, SHIN, turn)
            toes = leg[2]
        knee = _ray(h, a, THIGH)
        ankle = _ray(knee, b, SHIN)
        t = math.radians(toes)
        out[f"p{n}"], out[f"k{n}"], out[f"a{n}"] = h, knee, ankle
        out[f"t{n}"] = (ankle[0] + turn * FOOT * math.cos(t), ankle[1] + FOOT * math.sin(t))
    if floating:   # a stride: put the lowest foot on the floor, then add the jump
        down = min(out[j][1] for j in ("a1", "a2", "t1", "t2")) - ANKLE
        out = {j: (x, y - down + lift) for j, (x, y) in out.items()}
    return out


def ball_spot(p, j):
    """Where the ball is: (x, y, r). ("hand", r) keeps it in the near hand."""
    if p["ball"][0] != "hand":
        return p["ball"]
    r, (x0, y0), (x1, y1) = p["ball"][1], j["e1"], j["w1"]
    return x1 + (x1 - x0) * (r + 1) / FORE, y1 + (y1 - y0) * (r + 1) / FORE, r


def hip_x(p, view):
    """In a front view hands and feet are measured from the hip, so both sides mirror."""
    return p["hip"][0]


def move_for(sport, position):
    return ACTIONS.get(sport, {}).get(position, "ready")


# Words in an exercise name -> the move that shows it. The first line that fits wins.
# A sport in front means that the words only count there ("toe touch" is a raid in kabaddi and a stretch elsewhere).
WORDS = [
    ("Kabaddi", r"toe touch|hand touch|\braids?\b|bonus|baulk|escape", "raid"), ("Kabaddi", r"ankle hold|thigh hold|chain", "anklehold"), ("Kabaddi", r"dash|\bblock", "dash"),
    ("Cricket", r"bowl|run-?ups?\b|deliver|overs?\b|yorker|seam|wrist spin", "bowl"), ("Cricket", r"\bbat(ting|s)?\b|cover drive|strokes?\b", "bat"), ("Cricket", r"keeping|squat catch|glove", "wicketkeeper"),
    ("Basketball", r"dribbl|handling|crossover", "bounce"), ("Basketball", r"lay-?ups?|finish", "layup"), ("Basketball", r"shoot|shots?\b|free throw", "jumpshot"), ("Basketball", r"rebound|box(ing)? out", "rebound"),
    ("Football", r"dribbl|run with the ball", "dribble"), ("Football", r"shoot|shots?\b|finishing", "shot"), ("Football", r"header|heading", "header"), ("Football", r"\bsaves?\b|div(e|ing)|goal kick", "keeper"),
    ("Football", r"pass(ing|es)?\b|first touch|(?<!toe )touch(es)?\b|half[- ]turn|juggl|ball control|crossing", "pass"),
    ("Volleyball", r"spik|approach jump|hitting|attack", "spike"), ("Volleyball", r"\bblock", "block"), ("Volleyball", r"\bsett?(ing|s)?\b(?! of)|overhead pass", "set"), ("Volleyball", r"dig|platform|pass(ing|es)?\b|receive", "dig"),
    ("Field hockey", r"drag", "dragflick"), ("Field hockey", r"dribbl|stick work|ball carr|running with", "stickrun"), ("Field hockey", r"tackle|intercept", "sticktackle"), ("Field hockey", r"hit|shot|shoot|pass|push|receiv", "stickhit"),
    ("Badminton", r"smash|clears?\b|overhead", "smash"), ("Badminton", r"net shot|net play|footwork|lunge", "netlunge"), ("Badminton", r"drive|racket|shadow|rally", "racketready"),
    ("Tennis", r"serv", "serve"), ("Tennis", r"volley|net play|split[- ]step", "volley"), ("Tennis", r"forehand|backhand|ground ?stroke|rally|shadow swing|racket", "forehand"),
    ("Athletics", r"throw|\bput\b|release", "shotput"), ("Athletics", r"take-?off|long jump|approach run", "longjump"), ("Athletics", r"starts?\b|blocks?\b", "sprint"),
    ("Swimming", r"butterfly", "butterfly"), ("Swimming", r"breaststroke", "breaststroke"), ("Swimming", r"backstroke", "backstroke"), ("Swimming", r"freestyle|crawl|swim|kick set|lengths?\b", "crawl"),
    ("", r"burpee", "burpee"), ("", r"bear (crawl|walk)", "bearcrawl"), ("", r"jumping jack|star jump|side straddle", "jack"), ("", r"pelvic tilt", "pelvictilt"), ("", r"hip circle|hula", "hipcircle"),
    ("", r"(heel|butt|bum) (flick|kick|curl)s?|kick your heels", "buttkick"), ("", r"butterfly (stretch|sit|pose)|seated groin", "butterflysit"),
    ("", r"ball squeeze|adductor squeeze|squeeze (a|the) (ball|towel|pillow)|copenhagen", "ballsqueeze"),
    ("", r"(single|one)[- ]leg(ged)?( glute| hip)? bridge", "onelegbridge"), ("", r"bridge|hip thrust|hip lift", "bridge"),
    ("", r"dead[- ]?bug", "deadbug"), ("", r"bird[- ]?dog", "birddog"), ("", r"side[- ]plank", "sideplank"), ("", r"mountain climber", "climber"), ("", r"plank|bear hold", "plank"),
    ("", r"wall (push|press)|push-?ups? (on|against)|incline push", "wallpush"), ("", r"(push|press)[- ]?ups?\b", "pushup"),
    ("", r"wall (slide|angel)|slide (your )?arms", "wallslide"), ("", r"pull[- ]?aparts?|face pull|pull apart", "pullapart"), ("", r"pallof|anti-?rotation|twist you", "antirotation"),
    ("", r"(?<!in a )(?<!th)\brows?\b|rowing|band pull", "row"), ("", r"(overhead|shoulder|bottle|military) press|press .*bottle", "press"),
    ("", r"seated (heel|calf)|(heel|calf) raises? (while )?(sitting|seated)", "seatedheel"), ("", r"(calf|calves|heel|toe) (raise|lift|drop)s?", "calfraise"),
    ("", r"(chair|box|bench) squat|sit[- ]to[- ]stand|squats? (to|on) (a |the )?(chair|box|bench)", "chairsquat"), ("", r"wall[- ](sit|squat)", "wallsit"),
    ("", r"jump(ing)? squat|squat jump|(box|broad|vertical|tuck|standing) jump|jump and (stick|hold|freeze|land)|(landing|land) (drill|control|practice|hold)|pogo", "jumpstick"),
    ("", r"side(ways)? (bound|hop|jump)|lateral (bound|hop|jump)|(jump|hop)s? (sideways|side to side|over and back)|skater|line hops?", "sidebound"),
    ("", r"(side|lateral|cossack) (lunge|squat)|cossack|groin|adductor|step wide|inner[- ]thigh", "sidelunge"),
    ("", r"hip flexor|kneeling (hip|lunge)|half[- ]kneel|lunge stretch|runner'?s lunge", "hipflexor"), ("", r"lunge|split squat|split stance", "lunge"),
    ("", r"squat", "squat"), ("", r"step[- ]?(up|down)s?", "stepup"), ("", r"hinge|deadlift|good morning|\brdl", "hinge"),
    ("", r"side[- ]lying leg|leg (raise|lift)s?|clam", "sideleg"), ("", r"superman|back extension|prone", "superman"), ("", r"\bcrunch|sit[- ]?ups?\b|curl[- ]?up", "crunch"),
    ("", r"open book|thread the needle|(supine|lying|floor)\b.*(twist|rotation)|knee (drop|roll)s?", "openbook"), ("", r"knees?[- ]to[- ]chest|hug .*knee", "kneetochest"),
    ("", r"cat\W+(and )?(cow|camel)|cat stretch|arch and round", "catcow"), ("", r"child'?s? pose", "childpose"),
    ("", r"quad(riceps)?\b|front (of the )?thigh|foot .*behind", "quadstretch"), ("", r"(calf|calves|achilles|lower[- ]leg) (stretch|wall)|calf .*stretch|heel flat", "calfstretch"),
    ("", r"ankle (rock|mobil|dorsi|bend|stretch)|knee[- ]to[- ]wall", "anklerock"), ("", r"ankle|foot circle", "anklecircle"),
    ("", r"leg swings?|swing .*leg", "legswing"), ("", r"arm (circle|swing)s?|shoulder (circle|roll|rotation)s?|swing .*arms", "armcircles"),
    ("", r"hamstring|forward fold|toe touch|touch (your |the )?toes|roll[- ]?down|fold", "fold"), ("", r"inch ?worm|walk-?outs?", "inchworm"),
    ("", r"(wall|trunk|torso|body|upper[- ]back|spine|hip) (rotation|twist|turn)s?|rotations?\b|\btwists?\b|thoracic", "twist"),
    ("", r"(band|side|lateral|monster|crab)[- ](walk|step)s?|band\b.*\bwalks?|side-walk", "bandwalk"), ("", r"shuffle|side ?step|defensive (slide|stance)|lateral|sideways", "shuffle"),
    ("", r"high[- ]knees?|knee lifts?|march|\ba-?skips?", "highknees"), ("", r"(skip(ping)?|jump) ?rope|rope (jump|skip)", "skiprope"),
    ("", r"(fast|quick|light) (feet|foot|taps)|foot (tap|fire)s?|ladder|toe taps?|on the spot", "fastfeet"), ("", r"\bskips?\b|skipping", "highknees"),
    ("", r"sprint|accelerat|(ten|10|20|twenty)[- ]?(m|metres?)\b.*(start|run|burst)|falling start|flying", "sprint"),
    ("", r"cycl|\bbike|pedal", "cycle"), ("", r"swim|\bpool\b", "crawl"), ("", r"box(ing|er)?\b|punch|jab", "box"),
    ("", r"balance.*catch|catch.*(one leg|balance)", "balancecatch"), ("", r"(single|one)[- ]leg|stand on one|balance", "balance"),
    ("", r"wall.*(ball|catch|throw|pass)|ball.*(wall|throw)|chest pass|reaction (catch|ball)|catch(es|ing)?\b|throws?\b", "chestthrow"), ("Basketball", r"pass", "chestthrow"),
    ("", r"(change|changes) of direction|\bcuts?\b|cutting", "shuffle"), ("", r"fast start|quick start", "sprint"), ("", r"stop[- ]start|turns?\b", "run"), ("", r"ball taps?", "fastfeet"),
    ("", r"tempo|interval|strides?\b|zig-?zag|shuttle|cones?|weave|\bruns?\b|running|chase|press(ing)?\b", "run"), ("", r"jog", "jog"),
    ("", r"step and (hold|stick|balance)|hold the landing|stop and hold", "stephold"), ("", r"walk|stroll|straight-line|cool[- ]?down", "walk"), ("", r"breath|relax", "breathe"), ("", r"stretch", "fold"),
]
SEATED = {"seatedheel", "butterflysit", "row", "sit"}   # the only moves drawn sitting down
WORDS = [(sport, re.compile(words, re.I), move) for sport, words, move in WORDS]


def find_move(text, sport="", position=""):
    """The move that shows an exercise, or None when no name fits. No picture is better than a wrong one."""
    seated = re.search(r"\b(seated|sitting)\b", text, re.I)
    for only, words, move in WORDS:
        if (not only or only == sport) and words.search(text):
            return None if seated and move not in SEATED else move
    if re.search(r"\b(match|game|team|normal|full) ?(day|training|practice|session|play)?\b", text, re.I) and position:
        return move_for(sport, position)
    return None


# ---------------------------------------------------------------------------
# One pose as a picture
# ---------------------------------------------------------------------------

TOOLS = {"bat": 25, "racket": 21, "hockey": 34}


def _line(points, color, width):
    d = "M" + "L".join(f"{x:.1f} {-y:.1f}" for x, y in points)
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


def _scenery(move, soft):
    out = []
    if "wall" in move:
        out.append(f'<path d="M{move["wall"]} 0V-104" stroke="{soft}" stroke-width="3" stroke-linecap="round"/>')
    if "step" in move:
        x, w, h = move["step"]
        out.append(f'<rect x="{x}" y="{-h}" width="{w}" height="{h}" fill="{soft}"/>')
    if "chair" in move:
        x = move["chair"]
        out.append(f'<path d="M{x + 11} 0V-20H{x - 9}M{x - 9} 0V-46" fill="none" stroke="{soft}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>')
    if move.get("water"):
        out.append(f'<path d="M-62 -15q7.75 -5 15.5 0t15.5 0t15.5 0t15.5 0t15.5 0t15.5 0t15.5 0t15.5 0" fill="none" stroke="{soft}" stroke-width="2.6" stroke-linecap="round"/>')
    if move.get("net"):
        out.append(f'<path d="M-46 -98H46M-46 -82H46M-46 0V-98M46 0V-98" fill="none" stroke="{soft}" stroke-width="2"/>')
    if "desk" in move:
        x, w, h = move["desk"]
        out.append(f'<path d="M{x} {-h}H{x + w}M{x + w - 5} {-h}V0" fill="none" stroke="{soft}" stroke-width="3.4" stroke-linecap="round"/><path d="M{x + 9} {-h - 3}h19" stroke="#FF8A1F" stroke-width="3.4" stroke-linecap="round"/>')
    if "plate" in move:
        out.append(f'<ellipse cx="{move["plate"][0]}" cy="-2.5" rx="13" ry="3.4" fill="{soft}"/><ellipse cx="{move["plate"][0]}" cy="-4.5" rx="6.5" ry="2.6" fill="#FF8A1F"/>')
    if move.get("sun"):
        out.append('<circle cx="42" cy="-92" r="8" fill="#FF8A1F"/><path d="M42 -108v-5M42 -76v5M26 -92h-5M58 -92h5M30.7 -103.3l-3.5 -3.5M53.3 -80.7l3.5 3.5M53.3 -103.3l3.5 -3.5M30.7 -80.7l-3.5 3.5" stroke="#FF8A1F" stroke-width="3" stroke-linecap="round"/>')
    if move.get("easel"):
        out.append(f'<path d="M14 -92H56V-50H14ZM24 -50L18 0M46 -50L52 0" fill="none" stroke="{soft}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/><path d="M22 -60q8 -20 24 -20m-6 -4l6 4l-5 5" fill="none" stroke="#FF8A1F" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>')
    if move.get("arrows"):
        out.append(f'<g fill="none" stroke="{soft}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="6 6"><path d="M8 -14L40 -62M8 -10H48"/><path d="M8 -8L42 -30" stroke="#FF8A1F"/></g>')
    if move.get("bike"):
        out.append(f'<g fill="none" stroke="{soft}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="-25" cy="-14" r="13"/><circle cx="31" cy="-14" r="13"/>'
                   f'<path d="M-25 -14L-12 -38L20 -36L31 -14M-12 -38L2 -14L-25 -14M2 -14L20 -36L19 -44L28 -45M-17 -43H-7"/></g>')
    return "".join(out)


def figure_svg(name, at=None, body="#0E5A6B", far="#8FB0B7", bib="#FF8A1F", soft="#C9D8DB", box=None, attributes=""):
    """A still picture of a move. at = which key pose, by default the most typical one."""
    move = MOVES[name]
    view = move.get("view", "side")
    p = move["poses"][move.get("still", len(move["poses"]) // 2) if at is None else at]
    j = joints(p, view)
    parts = [_scenery(move, soft)]
    for n, color in ((2, far if view == "side" else body), (1, body)):
        if n == 1:
            back = j["back"]
            control = (2 * back[0] - (j["hip"][0] + j["neck"][0]) / 2, 2 * back[1] - (j["hip"][1] + j["neck"][1]) / 2)
            torso = f'M{j["hip"][0]:.1f} {-j["hip"][1]:.1f}Q{control[0]:.1f} {-control[1]:.1f} {j["neck"][0]:.1f} {-j["neck"][1]:.1f}'
            if view == "front":
                parts.append(_line([j["p2"], j["s2"], j["s1"], j["p1"], j["p2"]], bib, 7).replace('fill="none"', f'fill="{bib}"'))
        leg = _line([j[f"p{n}"], j[f"k{n}"], j[f"a{n}"], j[f"t{n}"]], color, 7.6)
        arm = _line([j[f"s{n}"], j[f"e{n}"], j[f"w{n}"]], color, 6.2)
        parts.append(leg)
        if n == 1 and view == "side":
            parts.append(f'<path d="{torso}" fill="none" stroke="{bib}" stroke-width="13" stroke-linecap="round"/>')
        parts.append(arm)
        if n == 1:
            parts.append(f'<circle cx="{j["head"][0]:.1f}" cy="{-j["head"][1]:.1f}" r="{HEAD}" fill="{body}"/>')
    if move.get("tool"):
        parts.append(_tool(move["tool"], j["w1"], p.get("toolangle", 90), soft, body))
    if move.get("band"):
        parts.append(_line([j["w1"], j["w2"]], bib, 2.4))
    if "anchor" in move:
        parts.append(_line([j["w1"], move["anchor"]], bib, 2.4))
    if move.get("clip"):
        parts.append(f'<path d="M12 -54L20 -76L32 -72L24 -50Z" fill="{soft}"/>')
    if move.get("bottle"):
        a, b = _ray(j["w1"], p["toolangle"], -5), _ray(j["w1"], p["toolangle"], 9)
        parts += [_line([a, b], soft, 7), _line([b, _ray(b, p["toolangle"], 4)], bib, 3.4)]
    if move.get("legband"):
        parts.append(_line([j["k1"], j["k2"]], bib, 2.8))
    if move.get("bottles"):
        parts += [f'<rect x="{j[w][0] - 3:.1f}" y="{-j[w][1] - 9:.1f}" width="6" height="16" rx="2" fill="{soft}"/>' for w in ("w1", "w2")]
    if move.get("backstick"):
        a = 180 - p["lean"]
        parts.append(_line([_ray(j["hip"], a + 180, 8), _ray(j["hip"], a, TORSO + NECK + 10)], soft, 2.6))
    if "ball" in p:
        x, y, r = ball_spot(p, j)
        parts.append(f'<circle cx="{x:.1f}" cy="{-y:.1f}" r="{r}" fill="{bib}"/>')
    x0, y0, w, h = box or (-64, -118, 128, 124)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {w} {h}" {attributes}>{"".join(parts)}</svg>'


def _tool(kind, hand, angle, soft, body):
    end = _ray(hand, angle, TOOLS[kind])
    grip = _ray(hand, angle, 9 if kind == "bat" else 12)
    if kind == "bat":
        return _line([hand, grip], soft, 2.6) + _line([grip, end], soft, 6.4)
    if kind == "racket":
        middle = _ray(hand, angle, TOOLS[kind] - 1)
        return _line([hand, grip], soft, 2.4) + (f'<ellipse cx="{middle[0]:.1f}" cy="{-middle[1]:.1f}" rx="6.5" ry="9" fill="none" stroke="{soft}" stroke-width="2.4" '
                                                 f'transform="rotate({180 - angle:.0f} {middle[0]:.1f} {-middle[1]:.1f})"/>')
    hook = _ray(end, angle + 88, 6)
    return _line([hand, end, hook], soft, 3)


def moves_json(names):
    """The numbers the browser needs for these moves."""
    return {n: MOVES[n] for n in dict.fromkeys(names) if n in MOVES}


# ===========================================================================
# The playing area of each sport, as data.
#
# Every court is a list of painted lines on a 420 x 270 drawing (x to the right, y towards
# the viewer). The browser tilts it into a hall floor you can tap (design.html). Python draws
# the flat version for the page you can print.
#
#   ["line", x1, y1, x2, y2, colour, dashed]      ["box", x, y, w, h, colour, fill]
#   ["circle", x, y, r, colour, fill]              ["oval", x, y, rx, ry, colour, dashed]
#   ["arc", x, y, r, from, to, colour]             degrees, 0 = to the right, 90 = towards the viewer
#   ["up", [[x, y, z], ...], colour, width]        something that stands: a goal, a net, stumps
#   ["net", [[x, y, z], ...]]                      the see-through part of a goal or net
#
# Colours: w chalk, y yellow, r red, s soft, k water. Real measures are kept where they fit.
# Goals and nets are drawn taller, because the players on the board are much larger than life.
# ===========================================================================


FLOOR, FLOOR_DARK, INK, BIB = "#0E5A6B", "#0A4654", "#10242B", "#FF8A1F"
PAINT = {"w": "#F2FAFA", "y": "#FFC93C", "r": "#F0685B", "s": "#7FB0BA", "k": "#17798F"}


def _goal(x, y, half, high, deep):
    """A goal frame. deep < 0 when the net hangs to the left."""
    a, b = y - half, y + half
    return [["net", [[x, a, 0], [x, a, high], [x + deep, a, high * .75], [x + deep, a, 0]]], ["net", [[x + deep, a, 0], [x + deep, a, high * .75], [x + deep, b, high * .75], [x + deep, b, 0]]],
            ["net", [[x, b, 0], [x, b, high], [x + deep, b, high * .75], [x + deep, b, 0]]], ["up", [[x, a, 0], [x, a, high], [x, b, high], [x, b, 0]], "w", 2.6]]


def _net(x, y1, y2, low, high):
    return [["net", [[x, y1, low], [x, y1, high], [x, y2, high], [x, y2, low]]], ["up", [[x, y1, 0], [x, y1, high]], "s", 3], ["up", [[x, y2, 0], [x, y2, high]], "s", 3],
            ["up", [[x, y1, high], [x, y2, high]], "w", 2.6]]


def _stumps(x, y):
    return [["up", [[x, y + d, 0], [x, y + d, 21]], "w", 2] for d in (-5, 0, 5)] + [["up", [[x, y - 6, 21], [x, y + 6, 21]], "w", 1.6]]


COURTS = {
    "Football": [
        ["box", 20, 12, 380, 246, "w"], ["line", 210, 12, 210, 258, "w"], ["circle", 210, 135, 34, "w"], ["circle", 210, 135, 2.4, "w", "w"],
        ["box", 20, 62, 60, 146, "w"], ["box", 20, 102, 20, 66, "w"], ["circle", 60, 135, 2, "w", "w"], ["arc", 60, 135, 33, -53, 53, "w"],
        ["box", 340, 62, 60, 146, "w"], ["box", 380, 102, 20, 66, "w"], ["circle", 360, 135, 2, "w", "w"], ["arc", 360, 135, 33, 127, 233, "w"],
        ["arc", 20, 12, 7, 0, 90, "w"], ["arc", 20, 258, 7, -90, 0, "w"], ["arc", 400, 12, 7, 90, 180, "w"], ["arc", 400, 258, 7, 180, 270, "w"],
        *_goal(20, 135, 19, 24, -12), *_goal(400, 135, 19, 24, 12)],
    "Cricket": [
        ["oval", 214, 135, 236, 158, "w", True], ["box", 90, 114, 248, 42, "y", "y"], ["line", 108, 106, 108, 164, "w"], ["line", 320, 106, 320, 164, "w"],
        ["line", 93, 104, 93, 166, "w"], ["line", 335, 104, 335, 166, "w"], ["line", 84, 119, 108, 119, "w"], ["line", 84, 151, 108, 151, "w"],
        ["line", 320, 119, 344, 119, "w"], ["line", 320, 151, 344, 151, "w"], *_stumps(93, 135), *_stumps(335, 135)],
    "Basketball": [
        ["line", -40, 19, 396, 19, "w"], ["line", -40, 251, 396, 251, "w"], ["line", 396, 19, 396, 251, "w"], ["line", 178, 19, 178, 251, "w"],
        ["circle", 178, 135, 28, "w"], ["box", 306, 97, 90, 76, "y", "y"], ["circle", 306, 135, 28, "w"], ["line", 348, 33, 396, 33, "w"], ["line", 348, 237, 396, 237, "w"],
        ["arc", 371, 135, 104.5, 103, 257, "w"], ["arc", 371, 135, 19, 90, 270, "w"],
        ["up", [[404, 135, 0], [404, 135, 78], [380, 135, 84]], "s", 4], ["net", [[380, 119, 72], [380, 119, 98], [380, 151, 98], [380, 151, 72]]],
        ["up", [[380, 119, 72], [380, 119, 98], [380, 151, 98], [380, 151, 72], [380, 119, 72]], "w", 2.4], ["up", [[380, 129, 76], [366, 129, 76], [366, 141, 76], [380, 141, 76]], "r", 3]],
    "Volleyball": [
        ["box", 30, 45, 360, 180, "w"], ["line", 210, 45, 210, 225, "w"], ["line", 150, 45, 150, 225, "w"], ["line", 270, 45, 270, 225, "w"], *_net(210, 34, 236, 34, 62)],
    "Field hockey": [
        ["box", 20, 21, 380, 228, "w"], ["line", 210, 21, 210, 249, "w"], ["line", 115, 21, 115, 249, "w"], ["line", 305, 21, 305, 249, "w"],
        ["arc", 20, 127, 60, -90, 0, "y"], ["line", 80, 127, 80, 143, "y"], ["arc", 20, 143, 60, 0, 90, "y"], ["arc", 400, 127, 60, 180, 270, "y"], ["line", 340, 127, 340, 143, "y"],
        ["arc", 400, 143, 60, 90, 180, "y"], ["circle", 47, 135, 2, "w", "w"], ["circle", 373, 135, 2, "w", "w"], *_goal(20, 135, 15, 20, -10), *_goal(400, 135, 15, 20, 10)],
    "Kabaddi": [
        ["box", 54, 15, 312, 240, "w"], ["line", 54, 39, 366, 39, "w"], ["line", 54, 231, 366, 231, "w"], ["line", 210, 15, 210, 255, "w"],
        ["line", 120, 39, 120, 231, "y"], ["line", 300, 39, 300, 231, "y"], ["line", 96, 39, 96, 231, "r", True], ["line", 324, 39, 324, 231, "r", True]],
    "Badminton": [
        ["box", 29, 52, 362, 166, "w"], ["line", 29, 65, 391, 65, "w"], ["line", 29, 205, 391, 205, "w"], ["line", 156, 52, 156, 218, "w"], ["line", 264, 52, 264, 218, "w"],
        ["line", 50, 52, 50, 218, "w"], ["line", 370, 52, 370, 218, "w"], ["line", 29, 135, 156, 135, "w"], ["line", 264, 135, 391, 135, "w"], *_net(210, 48, 222, 20, 42)],
    "Tennis": [
        ["box", 27, 50, 366, 170, "w"], ["line", 27, 72, 393, 72, "w"], ["line", 27, 198, 393, 198, "w"], ["line", 111, 72, 111, 198, "w"], ["line", 309, 72, 309, 198, "w"],
        ["line", 111, 135, 309, 135, "w"], ["line", 27, 135, 34, 135, "w"], ["line", 386, 135, 393, 135, "w"], *_net(210, 38, 232, 0, 28)],
    "Athletics": [
        *[["track", 12 + 7 * i, 24 + 7 * i, 396 - 14 * i, 222 - 14 * i, "w"] for i in range(5)], ["line", 96, 218, 96, 246, "y"], ["line", 330, 218, 330, 246, "w"],
        ["box", 96, 88, 96, 13, "s"], ["box", 192, 82, 44, 25, "y", "y"], ["line", 180, 88, 180, 101, "w"],
        ["circle", 236, 172, 11, "w"], ["line", 246, 166, 330, 132, "w", True], ["line", 246, 178, 330, 200, "w", True]],
    "Swimming": [
        ["box", 20, 22, 380, 226, "w", "k"], *[["line", 20, 22 + 45.2 * i, 400, 22 + 45.2 * i, "y", True] for i in range(1, 5)],
        *[["line", 42, 44.6 + 45.2 * i, 378, 44.6 + 45.2 * i, "s"] for i in range(5)],
        *[item for i in range(5) for item in (["net", [[20, 34 + 45.2 * i, 0], [20, 34 + 45.2 * i, 13], [20, 55 + 45.2 * i, 13], [20, 55 + 45.2 * i, 0]]], ["up", [[20, 34 + 45.2 * i, 13], [20, 55 + 45.2 * i, 13]], "w", 3])]],
}
GENERIC = [["box", 30, 25, 360, 220, "w"], ["line", 210, 25, 210, 245, "w"], ["circle", 210, 135, 34, "w"], ["circle", 210, 135, 82, "y"]]

# How tall a player stands on each board. Crowded boards get smaller players.
SIZES = {"Football": 50, "Field hockey": 56, "Kabaddi": 62, "Athletics": 56, "Swimming": 44, "Basketball": 66, "Volleyball": 66, "Cricket": 66, "Badminton": 70, "Tennis": 66}


def court(sport):
    return COURTS.get(sport, GENERIC)


# ---------------------------------------------------------------------------
# The flat drawing
# ---------------------------------------------------------------------------


def _shape(item):
    kind, a = item[0], item[1:]
    look = lambda c, dashed=False, fill=None: (f'fill="{PAINT[fill]}" fill-opacity=".22"' if fill and fill != "w" else f'fill="{PAINT["w"]}"' if fill else 'fill="none"') + \
        f' stroke="{PAINT[c]}" stroke-width="2"' + (' stroke-dasharray="7 6"' if dashed else "")
    if kind == "line":
        return f'<line x1="{a[0]:g}" y1="{a[1]:g}" x2="{a[2]:g}" y2="{a[3]:g}" {look(a[4], len(a) > 5 and a[5])}/>'
    if kind == "box":
        return f'<rect x="{a[0]:g}" y="{a[1]:g}" width="{a[2]:g}" height="{a[3]:g}" {look(a[4], fill=a[5] if len(a) > 5 else None)}/>'
    if kind == "track":
        return f'<rect x="{a[0]:g}" y="{a[1]:g}" width="{a[2]:g}" height="{a[3]:g}" rx="{a[3] / 2:g}" {look(a[4])}/>'
    if kind == "circle":
        return f'<circle cx="{a[0]:g}" cy="{a[1]:g}" r="{a[2]:g}" {look(a[3], fill=a[4] if len(a) > 4 else None)}/>'
    if kind == "oval":
        return f'<ellipse cx="{a[0]:g}" cy="{a[1]:g}" rx="{a[2]:g}" ry="{a[3]:g}" {look(a[4], len(a) > 5 and a[5])}/>'
    if kind == "arc":
        x, y, r, start, end, color = a
        p = [(x + r * math.cos(math.radians(d)), y + r * math.sin(math.radians(d))) for d in (start, end)]
        return f'<path d="M{p[0][0]:.1f} {p[0][1]:.1f}A{r} {r} 0 {int(end - start > 180)} 1 {p[1][0]:.1f} {p[1][1]:.1f}" {look(color)}/>'
    return ""  # goals and nets only stand up in the tilted view


def board_svg(sport, position, ground=False):
    """The court from above, with every position marked and the chosen one lit. ground paints the floor behind it."""
    dots = "".join(f'<circle cx="{x}" cy="{y}" r="9" fill="{FLOOR_DARK}" stroke="{PAINT["w"]}" stroke-width="1.5"/>'
                   for name, facts in SPORTS.get(sport, {}).items() if name != position for x, y in facts["spots"])
    facts = position_facts(sport, position)
    size = 13 if len(facts["short"]) < 3 else 11
    dots += "".join(f'<circle cx="{x}" cy="{y}" r="17" fill="{BIB}"/><text x="{x}" y="{y + size * .36:.1f}" text-anchor="middle" font-size="{size}" font-weight="800" fill="{INK}">{facts["short"]}</text>'
                    for x, y in facts["spots"])
    x, y, w, h = 0, 0, 420, 270
    for item in court(sport):
        if item[0] == "oval":                      # a cricket ground is bigger and rounder than the other courts
            x, y, w, h = item[1] - item[3] - 4, item[2] - item[4] - 4, 2 * item[3] + 8, 2 * item[4] + 8
    paint = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{FLOOR}"/>' if ground else ""
    return (f'<svg class="cb-board" viewBox="{x} {y} {w} {h}" role="img" aria-label="{sport} board with the {position} position marked" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="Verdana, sans-serif">{paint}{"".join(_shape(i) for i in court(sport))}{dots}</svg>')


# ===========================================================================
# The warm-up on the home screen. It starts at once, without internet and without Gemini.
#
# The order never changes: get warm, loosen up, wake up the muscles, find your balance, and
# only then the player's own match action, first slowly and then a little faster. The FIFA 11+
# programme has the same parts (source in the README). Moves that load an injured area are left out.
# ===========================================================================


PHASES = ["Get warm", "Loosen up", "Wake up your muscles", "Find your balance", "Match speed"]
LENGTHS = {5: (1, 1, 1, 1, 2), 8: (1, 2, 2, 1, 2), 12: (2, 3, 3, 2, 2)}   # minutes: how many moves from each phase
SETS = 3                                                                  # different versions behind "Other moves"


@dataclass(frozen=True)
class Move:
    name: str
    figure: str
    cue: str
    stress: frozenset = frozenset()   # what it loads, same words as in knowledge.INJURIES
    helps: frozenset = frozenset()    # what it is good for, same words as in knowledge.SPORTS


def _m(name, figure, cue, stress="", helps=""):
    return Move(name, figure, cue, frozenset(stress.split()), frozenset(helps.split()))


GENERAL = [
    [   # get warm
        _m("Easy jog", "jog", "Slow enough to talk. Shake your hands loose.", "impact", "endurance speed"),
        _m("Brisk walk with big arms", "walk", "Swing your arms from the shoulder and breathe through your nose."),
        _m("Side steps", "shuffle", "Stay low and do not cross your feet. Change direction half way.", "adductor", "agility reaction"),
        _m("Shadow boxing", "box", "Light feet, soft fists. Breathe out with every punch.", "", "upper reaction"),
        _m("Heel flicks", "buttkick", "Heels up behind you, quick and quiet steps.", "impact hamstring", "speed power"),
        _m("Knee lifts", "highknees", "Knees to hip height, arms swing along.", "impact hipflex", "speed power agility"),
        _m("Jumping jacks", "jack", "Small jumps, land on the front of your feet.", "impact overhead heel", "power landing"),
    ],
    [   # loosen up
        _m("Leg swings", "legswing", "Hold on to something. Let the leg swing loosely, change legs half way.", "hipflex hamstring adductor", "speed power landing"),
        _m("Arm circles", "armcircles", "Start small, get bigger, change direction half way.", "", "upper reaction"),
        _m("Hip circles", "hipcircle", "Big slow circles, change direction half way.", "", "agility balance core"),
        _m("Ankle circles", "anklecircle", "Draw slow circles with your toes, change feet half way.", "", "landing agility balance endurance"),
        _m("Ankle rock", "anklerock", "One foot in front, push the knee slowly forward. The heel stays down.", "deep_knee", "landing strength speed"),
        _m("Trunk turns", "twist", "Turn from the ribs, slowly, and let your eyes follow.", "lumbar", "core upper"),
        _m("Hand walk", "inchworm", "Walk your hands out and back. Bend your knees if your legs feel tight.", "wrist support hamstring lumbar", "core mobility"),
        _m("Cat and cow", "catcow", "On hands and knees, round your back and arch it slowly.", "wrist", "core mobility"),
    ],
    [   # wake up your muscles
        _m("Half squats", "squat", "Sit back half way, chest up. Slow down, quick up.", "deep_knee", "strength power"),
        _m("Glute bridge", "bridge", "On your back, push through your heels and squeeze at the top.", "", "strength speed"),
        _m("Calf raises", "calfraise", "Slowly up, even slower down.", "heel", "speed landing endurance"),
        _m("Step-back lunges", "lunge", "Step back, knee towards the floor, push up again. Change legs.", "deep_knee hipflex", "strength balance"),
        _m("Side lunges", "sidelunge", "Small step to the side, sit into the hip, push back.", "deep_knee adductor", "agility strength"),
        _m("Push-ups against a wall", "wallpush", "A wall, a tree or a goalpost. Body straight, slow down, strong push.", "wrist", "upper"),
        _m("Dead bug", "deadbug", "On your back, lower one arm and the other leg. Your lower back stays down.", "", "core"),
        _m("Side plank", "sideplank", "A straight line from head to feet. Change sides half way.", "support", "core"),
        _m("Hip hinge", "hinge", "Push your hips back with a flat back, then stand tall.", "", "strength core power"),
    ],
    [   # find your balance
        _m("Stand on one leg", "balance", "Soft knee, eyes on one point. Change legs half way.", "", "balance landing core"),
        _m("Step and hold", "stephold", "Step in any direction and freeze for three seconds.", "", "agility landing balance"),
        _m("Jump and stick", "jumpstick", "Small jump, soft landing, freeze.", "impact deep_knee", "power landing"),
    ],
]

# The player's own action: (name, cue, what it loads) slowly, and the same a little faster
OWN = {
    "keeper": (("Slow saves on your feet", "Step across, hands behind a pretend ball, push it away.", ""), ("Quick saves on your feet", "Two fast steps, then the save. No diving yet.", "cutting")),
    "header": (("Footwork for a header", "Back, side, forward. Eyes on a pretend ball.", ""), ("Small jumps for a header, no ball", "Swing both arms and land on two feet.", "impact")),
    "sprint": (("Walk that turns into a run", "Walk ten metres and let it get faster by itself.", "impact"), ("Three faster runs", "Build up to about three quarters of your top speed. Walk back.", "impact sprint")),
    "pass": (("Short passes, or pretend ones", "Side of the foot. Look up before the ball comes.", ""), ("Look, pass, move", "Look over your shoulder, pass, then three quick steps.", "cutting")),
    "dribble": (("Slow dribble", "A small touch with every step, both feet.", ""), ("Dribble and change pace", "Slow, slow, then three fast steps.", "cutting sprint")),
    "shot": (("Slow kicking action", "Stand next to the ball and swing through it gently.", "adductor"), ("Three shots at half power", "Two steps, clean contact, low into the corner.", "adductor hamstring hipflex")),
    "bowl": (("Bowl from a standstill", "Front arm high, finish past your front knee. No run-up.", "lumbar overhead"), ("Bowl off five easy steps", "Half speed first, then a little faster.", "lumbar overhead impact")),
    "bat": (("Slow drives without a ball", "Step, high elbow, hold the finish for a second.", ""), ("Drives at match speed", "Quick feet first, then the bat.", "cutting")),
    "wicketkeeper": (("Crouch, rise, catch", "Rise with a pretend ball and give with your hands.", "deep_knee"), ("Quick steps to both sides", "Crouch, two steps, gloves together.", "deep_knee cutting")),
    "bounce": (("Dribble on the spot", "Fingertips, soft knees, eyes up. No ball? Pretend.", ""), ("Slow, slow, go", "Two easy bounces, then push past a pretend defender.", "cutting")),
    "jumpshot": (("Shooting form up close", "Elbow under the ball, hold the follow-through.", "overhead"), ("Step into your shot", "One, two, small jump, soft landing.", "overhead impact")),
    "layup": (("Walk the lay-up steps", "Say the steps out loud. Both sides.", ""), ("Easy lay-ups", "Half speed, land on two feet.", "overhead impact")),
    "rebound": (("Turn and box out slowly", "Find a pretend opponent, turn your back, arms wide.", ""), ("Small jumps with both arms up", "Reach high, land softly, stay balanced.", "overhead impact")),
    "set": (("Set to yourself", "Hands like a bowl above your forehead, push from your legs.", "overhead"), ("Move, stop, set", "Two quick steps, feet still, then set.", "overhead cutting")),
    "spike": (("Approach steps without a jump", "Slow first step, quick last two, arms back.", ""), ("Approach with a small jump", "Swing both arms, land on two feet.", "overhead impact")),
    "block": (("Block steps along the net", "Side step, stop, hands up. No jump.", "overhead"), ("Small block jumps", "Hands high and firm, land softly.", "overhead impact")),
    "dig": (("Low arms, side to side", "Arms flat, hips low, two steps each way.", "adductor"), ("Move first, dig second", "A friend points or throws. Get your feet there early.", "adductor cutting")),
    "sticktackle": (("Block tackle in slow motion", "Stick flat, left hand low, body behind it.", "deep_knee"), ("Step in, tackle, step out", "Two quick steps, stick down, back into position.", "deep_knee cutting")),
    "stickrun": (("Walk with the ball on your stick", "Ball in front of your right foot. Look up every third step.", ""), ("Carry and turn", "Jog, turn out of trouble, go again.", "impact cutting")),
    "stickhit": (("Easy push passes", "Step next to the ball and push through it.", ""), ("Receive and shoot at half power", "First touch in front of you, quick feet, push it low.", "cutting")),
    "dragflick": (("Drag steps without a ball", "Long step, low stick, let the hips turn.", "lumbar deep_knee"), ("Drag flicks at half power", "The same steps. Smooth, not hard.", "lumbar deep_knee")),
    "raid": (("Raid steps at walking speed", "Stay low, reach for a pretend toe, step back.", ""), ("Quick raid and escape", "Three fast steps in, one touch, turn and go.", "impact cutting")),
    "anklehold": (("Walk in and sit low for the hold", "Hips low, head to the side, hands close around the air.", "deep_knee"), ("Fast first step to the ankle", "React to a friend's foot, touch it and let go at once.", "deep_knee cutting")),
    "dash": (("Low push steps", "Short steps against the air, shoulder low, back flat.", ""), ("Three quick dash starts", "Two hard steps, then stop under control.", "impact cutting sprint")),
    "netlunge": (("Slow steps to the net", "Racket foot last, heel first, push back.", ""), ("Small hop, then go", "A friend points at a corner, you move there and back.", "impact cutting")),
    "racketready": (("Racket up, soft hands", "Small pushes in front of your chest.", ""), ("Fast drives without a shuttle", "Short swings. The racket always comes back up.", "")),
    "smash": (("Slow overhead swings", "Side on, elbow high, reach up.", "overhead"), ("Overhead swings with a switch of the feet", "Turn your hips and land balanced.", "overhead impact")),
    "forehand": (("Forehands and backhands without a ball", "Shoulders turn first, finish high.", ""), ("Side steps, stop, swing", "Three quick steps, set your feet, swing.", "cutting")),
    "serve": (("Serve without a ball", "Slow toss, reach up, loose arm.", "overhead"), ("Serves at half speed", "Smooth first. Speed comes from rhythm.", "overhead")),
    "volley": (("Volleys without a ball", "Short punch, racket head up.", ""), ("Small hop and volley", "Hop, step across, block the ball.", "impact")),
    "run": (("Steady jog", "Easy breathing, relaxed shoulders.", "impact"), ("Three strides at race speed", "About eighty metres each. Walk back.", "impact sprint")),
    "jog": (("Very easy jog", "You can still talk in full sentences.", "impact"), ("Three quicker strides", "A little faster each time, never flat out.", "impact sprint")),
    "longjump": (("Walk your last three steps", "Long, short, tall.", ""), ("Take off from five easy steps", "Tall body, land on two feet in the sand.", "impact sprint")),
    "shotput": (("Throwing steps without a weight", "Push from your legs. The arm comes last.", ""), ("Standing throws at half power", "Light ball, smooth push, finish balanced.", "lumbar overhead")),
    "crawl": (("Easy first lengths", "Long strokes. Breathe out in the water.", "overhead"), ("Four half lengths, a little faster", "Build up, then swim easily to the wall.", "overhead")),
    "backstroke": (("Easy first lengths on your back", "Hips high, head still.", "overhead"), ("Four half lengths, a little faster", "Build up, then swim easily to the wall.", "overhead")),
    "breaststroke": (("Easy first lengths, long glide", "Count to two in every glide.", "adductor deep_knee"), ("Four half lengths, a little faster", "Quicker kick, same long glide.", "adductor deep_knee")),
    "butterfly": (("Easy kicks and single-arm strokes", "Two kicks for every stroke.", "overhead lumbar"), ("Four half lengths, a little faster", "Breathe low, keep the rhythm.", "overhead lumbar")),
    "ready": (("Your main action in slow motion", "Do it at walking speed, on both sides.", ""), ("Your main action, a little faster", "Half speed first, then three quarters.", "impact cutting")),
}
WALK = _m("Walk through your first five minutes", "walk", "Walk where you play and point at what you will watch.")
KICK = _m("Easy kicking on your back", "backstroke", "Small kicks, hips high, arms relaxed at your sides.")
AGAIN = "Same speed, eyes up now. Look for teammates and space."

COOL_DOWN = [
    _m("Slow walk", "walk", "Let your breathing come down."),
    _m("Front-of-thigh stretch", "quadstretch", "Hold on to something, heel to seat. Change legs half way.", "deep_knee"),
    _m("Hip stretch, half kneeling", "hipflexor", "Tuck your hips under. Change legs half way.", "hipflex deep_knee"),
    _m("Calf stretch", "calfstretch", "Back heel down, lean forward. Change legs half way.", "heel"),
    _m("Reach for your toes, sitting", "seatedheel", "Slide your heels, bend forward only as far as it feels easy.", "hamstring lumbar"),
    _m("Open book", "openbook", "On your side, open the top arm and follow it with your eyes."),
    _m("Knees to chest", "kneetochest", "On your back, hug your knees gently.", ""),
    _m("Five slow breaths", "breathe", "In through the nose, longer out through the mouth."),
]


def loads(player):
    """Everything the player's injuries should be spared from."""
    return frozenset().union(*(INJURIES[i]["stress"] for i in player["injuries"])) if player["injuries"] else frozenset()


def wait_for(player):
    """The reason why there is no warm-up for this player today, or an empty text."""
    first = next((i for i in player["injuries"] if INJURIES[i].get("always_red")), "")
    if first:
        return f"{first} on your card? Then a doctor has to clear you before you warm up for anything."
    if player["injuries"] and player["status"] == "Still painful or swollen":
        return "Your card says it still hurts or is swollen. Let it settle and have it looked at first. CoachBot has no warm-up for that."
    return ""


PARTS = {"Ankle sprain": "ankle", "Knee pain or strain": "knee", "Hamstring strain": "hamstring", "Groin strain": "groin", "Shin pain": "shin", "Lower back pain": "lower back", "Shoulder pain": "shoulder",
         "Wrist or elbow pain": "wrist or elbow", "Heel or Achilles pain": "heel", "Hip pain": "hip"}


def line(player, role):
    """What stands under the title: who it is made for and what is left out."""
    parts = [PARTS[i] for i in player["injuries"] if i in PARTS]
    text = f"Made for {'an' if role[:1].lower() in 'aeiou' else 'a'} {role}. It starts right away, without internet."
    if parts:
        text += f" Moves that load your {' or your '.join(parts)} are left out."
    if "Asthma" in player["injuries"]:
        text += " Take the longest one, and keep your inhaler within reach."
    return text


def own_actions(player):
    """The last two moves: what this position does in a match, slowly and then faster."""
    figure, spare = move_for(player["sport"], player["position"]) if player["sport"] != OTHER else "ready", loads(player)
    slow, fast = (_m(name, figure, cue, stress) for name, cue, stress in OWN[figure])
    calm = KICK if player["sport"] == "Swimming" else WALK
    if slow.stress & spare:
        slow = calm
    if fast.stress & spare:
        fast = Move("Once more, looking around", slow.figure, AGAIN) if player["sport"] != "Swimming" else Move("The same, a little longer", slow.figure, "Stay easy. Speed can wait until you are healed.")
    return [slow, fast]


def _step(move, seconds, phase):
    return {"name": move.name, "move": move.figure, "cue": move.cue, "secs": seconds, "phase": phase, "sets": 1, "reps": 0, "each": "", "dose": ""}


def build(player, minutes, version=0):
    """One warm-up: a list of steps with a figure, a cue and seconds."""
    spare, wants = loads(player), set(position_facts(player["sport"], player["position"])["builds"])
    mix = random.Random(f"{player['sport']}{player['position']}{version}")
    steps, count = [], LENGTHS[minutes]
    seconds = round(minutes * 60 / sum(count))
    for phase, moves in enumerate(GENERAL):
        pool = [m for m in moves if not m.stress & spare]
        mix.shuffle(pool)
        pool.sort(key=lambda m: -len(m.helps & wants))
        if version and len(pool) > count[phase]:       # "Other moves" starts further down the list
            turn = version * count[phase] % len(pool)
            pool = pool[turn:] + pool[:turn]
        steps += [_step(m, seconds, phase) for m in pool[: count[phase]]]
    return steps + [_step(m, seconds, len(GENERAL)) for m in own_actions(player)]


def cool_down(player):
    spare = loads(player)
    return [_step(m, 45, 0) for m in COOL_DOWN if not m.stress & spare][:6]


def everything(player):
    """All versions at once, so that the screen can switch without asking the server."""
    return {"lengths": {str(m): [build(player, m, v) for v in range(SETS)] for m in LENGTHS}, "cool": cool_down(player), "phases": PHASES}
