#!/usr/bin/env python3
"""The 3D mark at the top of every build (the owner, 2026-11-17): lib/mark3d.py makes its shapes — the business's own
vector logo, exactly, or a seal with their initials — build_demo.py puts it in every hero with its flat stand-in,
fetch_images.py --logo fetches their file where it is never published, the deploys stage the runtime into 3d/,
and check_demo.py refuses a live page whose 3D script is missing. Offline, temp folders, the standard library only
(the browser side — WebGL, fallbacks, reduced motion — is checked with Playwright when the runtime changes)."""
import contextlib, copy, io, json, math, pathlib, random, re, shutil, struct, sys, tempfile, time
import xml.etree.ElementTree as ET
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import build_demo as B
import check_demo as CD
import fetch_images as FI
from lib import mark3d as M
from lib import photo_sources as PS

_REAL_SWITCH = B.mark3d_on
B.mark3d_on = lambda: True          # these checks are about the mark; whether config.yaml has it on today is one check below
B.mark3d_logo_on = lambda: True     # …and their own logo as the mark, whatever demo_build.mark3d_logo says today
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="mark3d-test-"))
SITE = "https://blueoakfarm.com"
checks = {}


def pts(flat):
    return list(zip(flat[0::2], flat[1::2]))


def ok(fn):
    """A check that raises is a check that failed — and the checks after it still run."""
    try:
        return bool(fn())
    except Exception:
        return False


# ── initials and the seal ─────────────────────────────────────────────────────
want = {"Hethah Family Farm": "HFF", "The Lilewtim Apple": "LA", "Smith & Jones": "S&J", "218 Honey": "218", "Muwgpi": "M",
        "Kajaj's Kekjavm": "KK", "T's Sugar Cakes": "TSC", "Panadería Lupita": "PL", "JR Plumbing, Inc.": "JR",
        "Lofwim Siepehe Company": "LS", "Rock and Roll Diner": "RRD", "Rock and Roll": "R&R", "": "", "!!!": ""}
checks["initials: stop words, possessives, accents, a leading number, '&' between two names"] = all(M.initials(k) == v for k, v in want.items())
seal = M.seal("Hethah Family Farm", "fraunces")
checks["the seal: two rings (each an outline with one hole) and the letters, 8.6 units across"] = (
    seal["kind"] == "seal" and seal["label"] == "HFF" and seal["w"] == seal["h"] == 8.6
    and len(seal["shapes"][0]["h"]) == 1 and len(seal["shapes"][1]["h"]) == 1 and len(seal["shapes"]) >= 5)
fits = True
for face in M.glyphs():
    for t in ("M", "HW", "S&J", "218", "QQQ", "WWW", "III", "&"):
        mk = M.seal("x", face, t)
        reach = max((x * x + y * y) ** .5 for s in mk["shapes"][2:] for x, y in pts(s["o"]))
        fits &= reach <= 3.5 and all(len(s["o"]) >= 6 for s in mk["shapes"])
checks["every face, every width of initials stays inside the inner ring (r 3.56)"] = fits
checks["all six type pairs have a display face with A–Z, 0–9 and &"] = (
    set(M.FACE) == set(B.FONTS) == set(M.MATERIAL_FOR) and all(M.FACE[k] in M.glyphs() for k in M.FACE)
    and all(set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789&") <= set(f["glyphs"]) for f in M.glyphs().values()))
b_holes = {face: sum(len(s["h"]) for s in M.seal("x", face, "B")["shapes"][2:]) for face in M.glyphs()}
checks["a letter's counters are holes (B has two in every face), not solid lumps"] = set(b_holes.values()) == {2}
checks["the initials can be overridden; anything but A–Z 0–9 & is dropped; nothing to set is a MarkError"] = (
    M.seal("Blue Oak Farm", "oswald", "b.o")["label"] == "BO" and M.seal("x", "nope", "Z")["label"] == "Z")
try:
    M.seal("!!!", "fraunces"); checks["…and a name with no letter is a MarkError"] = False
except M.MarkError:
    checks["…and a name with no letter is a MarkError"] = True

# the letters the seal sets by itself (review #17, L7): a joined single letter is theirs, no real word is dropped,
# and letters that spell something unfortunate fall back — on the automatic path only
joined = {"A&W": "A&W", "A & W": "A&W", "A&W Cvnevcmem Tree Farm": "A&W", "The A&W Drive-In": "A&W", "S&S Farm": "S&S",
          "S & S Auto": "S&S", "A-1 Auto Repair": "A1", "A1 Auto Repair": "A1", "K-9 Kennels": "K9", "A+ Plumbing": "AP",
          "A Cut Above": "CA", "Type-A Fitness": "TAF"}
checks["initials: a single letter joined to its neighbour by & - + is theirs (A&W, S&S, A-1, K-9, A+); a spaced article is not"] = (
    ok(lambda: all(M.initials(k) == v for k, v in joined.items())))
opens = {"By the Gkemus": "BG", "In Stitches": "IS", "On Point Barbershop": "OPB", "To Go Pizza": "TGP", "At Home Care": "AHC",
         "For Paws Grooming": "FPG", "Bar S Ranch": "BSR", "Sjaic S Produce Co.": "SSP", "Lazy A Ranch": "LAR", "Rent A Center": "RAC",
         "Triple A Plumbing": "TAP", "A Plus Tutoring": "APT", "The S Bar": "SB", "A 1 Auto Repair": "A1", "A - 1 Towing": "A1"}
keeps = {"A Cut Above": "CA", "Kajaj's Kekjavm": "KK", "The Lilewtim Apple": "LA", "Mom s Diner": "MD", "Home away from a home": "HAF"}
checks["initials: the small word a name opens with and its lone capital letter are the name's own (By the Gkemus, In Stitches, Bar S Ranch, Lazy A Ranch, A 1)"] = (
    ok(lambda: all(M._letters(k) == v for k, v in opens.items())))
checks["…while an opening article, a possessive that lost its mark and a small 'a' in mid-name are still left out"] = (
    ok(lambda: all(M._letters(k) == v for k, v in keeps.items())))
whole = {"In & Out Burgers": "IOB", "A to Z Rentals": "AZR", "AT&T Store": "ATS", "The Co-Op": "CO", "2 Brothers Pizza": "2BP",
         "1234567 Auto": "A", "24 Hour Fitness": "24", "S Bar Ranch": "SBR", "Smith & Jones Plumbing": "SJP", "Farm 484": "F",
         "Karen`s Kuchens": "KK", "Rock & Roll": "R&R"}
checks["initials: no real word of the name is dropped (In & Out, A to Z, AT&T, Co-Op, 2 Brothers); a number is set whole or not at all"] = (
    ok(lambda: all(M.initials(k) == v for k, v in whole.items())))
unfortunate = {"Wakdepz Tree Farm": ("WTF", "WT"), "Treu Idufu Tafraz ScujCane": ("TIT", "TI"), "Pezgik Me STL Moruri Mowlacu": ("PMS", "PM"),
               "Nasumi Akabuzi Gallery": ("NAG", "NA"), "Sgailw’s Siesi Co.": ("SS", "S"), "Smith & Mason": ("S&M", "S"),
               "First Union Church Kitchen": ("FUC", "F"), "Kountry Kitchen Kafe": ("KKK", "KK"), "Anderson Sewing Studio": ("ASS", "AS")}
checks["initials: letters that spell something unfortunate lose the last one, or keep only the first (WTF → WT, SS → S, S&M → S, FUC → F)"] = (
    ok(lambda: all(M.initials(k) == v[1] for k, v in unfortunate.items())))
checks["…initials_note(name) says so in one plain sentence naming both, and is empty when nothing was changed"] = ok(lambda: all(
    f"would read {v[0]}" in M.initials_note(k) and f"set as {v[1]} instead" in M.initials_note(k) for k, v in unfortunate.items()) and M.initials_note("Hethah Family Farm") == "" and M.initials_note("A&W") == "" and M.initials_note("") == "")
# the third check (P30–P33): letters NFKD leaves whole, a number in mid-name, capitals that open a name, particles
folded = {"Phở Đức": "PD", "Đà Lạt Bakery": "DLB", "Đông Phương Restaurant": "DPR", "Øresund Café": "OC", "Ærø Imports": "AI",
          "Œuvre Gallery": "OG", "Þór Fitness": "TF", "Straße Deli": "SD", "Łódź Pierogi": "LP"}
checks["initials: a letter NFKD leaves whole is still the name's (Đ → D, Ø → O, Æ → A, ß → ss): Phở Đức is PD, never PU"] = (
    ok(lambda: all(M.initials(k) == v for k, v in folded.items())))
numbers = {"Pwuzajvh 31 Farm": "P31", "Dishor’s Reifk 307": "DR", "Roheb Roirt on 34": "RR", "Farm 484": "F", "2D Acres": "2D",
           "1234567 Auto": "A", "Route 66 Diner": "R66", "Pier 1 Imports": "P1I", "2 Brothers Pizza": "2BP", "218 Honey": "218",
           "007 Ranch": "007", "10th Street Deli": "10S", "3rd Street Bakery": "3SB"}
checks["initials: a number is set whole where it fits and left out where it does not, never cut to its first digit (Pwuzajvh 31 Farm → P31, Farm 484 → F)"] = (
    ok(lambda: all(M.initials(k) == v for k, v in numbers.items())))
capitals = {"RKJ Ranch": "RKJ", "JR Plumbing, Inc.": "JR", "ABC": "ABC", "ATP Agtmaegasn": "ATP", "The KC Quibpebc Company": "KC",
            "XS Farms": "XS", "AT&T Store": "ATS", "BLUE OAK FARM": "BOF", "MY PLACE CAFE": "MPC", "Blue Oak Farm": "BOF"}
checks["initials: two or three capitals that open a name are its letters (RKJ Ranch, JR Plumbing, ABC) — but not in a name set all in capitals"] = (
    ok(lambda: all(M.initials(k) == v for k, v in capitals.items())))
particles = {"Casa de la Luna": "CL", "Crème de la Crème Bakery": "CCB", "Salon du Monde": "SM", "La Cocina": "LC",
             "De Luca's Deli": "DLD", "Taqueria El Rancho": "TER", "Hiw-ba-ciiif": "H", "Co-op Market": "CM", "The Co-Op": "CO",
             "Farm-to-table Kitchen": "FTT", "Type-A Fitness": "TAF", "Salt + Stone": "S&S", "A+ Plumbing": "AP", "Rock + Roll Cafe": "RRC"}
checks["initials: de / de la in mid-name are left out, never the word a name opens with; syllables joined by hyphens are one word; a spaced + joins like &"] = (
    ok(lambda: all(M.initials(k) == v for k, v in particles.items())))
more = {"Friesen Family Seeds": ("FFS", "FF"), "Kufd Yuzd Services": ("KYS", "KY"), "P.O.S. Systems": ("POS", "PO")}
checks["initials: FFS, KYS and POS step back like the rest"] = ok(lambda: all(
    M.initials(k) == v[1] and f"would read {v[0]}" in M.initials_note(k) for k, v in more.items()))
checks["initials_note: a name in another script says which letters no face carries, and what was set from the rest"] = ok(lambda: (
    M.initials("Αθήνα Grill") == "G" and "do not carry" in M.initials_note("Αθήνα Grill") and "set as G" in M.initials_note("Αθήνα Grill")
    and M.initials_note("Phở Đức") == "" and M.initials_note("Panadería Lupita") == ""))
# the fourth check: what the new rules got wrong on names outside the vault
plain = {"BIG Burger Bar": "BBB", "GAY Street Cafe": "GSC", "HOT Yoga Studio": "HYS", "RED Barn Farm": "RBF", "PIG Out BBQ": "POB",
         "FUN Zone Arcade": "FZA", "MY Place Cafe": "MPC", "BJ's Wholesale": "BW", "BJ Plumbing": "BP", "TLC Pet Care": "TLC",
         "LA Fitness": "LA", "RKJ Ranch": "RKJ"}
checks["initials: a WORD written in capitals is one word of the name (BIG Burger Bar is BBB, never BIG), and capitals that would be screened fall back to the name's initials (BJ's Wholesale is BW)"] = (
    ok(lambda: all(M.initials(k) == v for k, v in plain.items())))
theirs = {"Phở Đà Lạt": "PDL", "Phở Đà Nẵng": "PDN", "Banh Mi Da Nang": "BMD", "Lady Di's Tea Room": "LDT", "Pizza by Di": "PD",
          "De La Torre Tires": "DLT", "Phở An": "PA", "Quán Ăn Ngon": "QAN", "The An Family Bakery": "AFB",
          "Jins a Smoij and a Sfomuvu": "JSS", "In & Out Burgers": "IOB", "A & W": "A&W", "Casa de la Luna": "CL"}
checks["initials: de / da / di are left out only where they are written small and carried no accent (Đà Lạt, Lady Di, De La Torre keep theirs); Ăn and a closing An are no article; 'and a Spatula' is"] = (
    ok(lambda: all(M.initials(k) == v for k, v in theirs.items())))
inside = {"Kaʻena Point Tours": "KPT", "Hawaiʻi Coffee Co": "HC", "Kauaʻi Kayak Rentals": "KKR", "Ka'ena Point Tours": "KPT",
          "Ni'ihau Shell Shop": "NSS", "Kapa'a Fish Market": "KFM", "O'Brien's Pub": "OP", "D'Angelo's Pizza": "DP",
          "Kajaj's Kekjavm": "KK", "Salt+Stone": "S&S", "Salt&Stone": "S&S", "A+ Plumbing": "AP"}
checks["initials: an apostrophe or ʻokina inside a word joins it (Ka'ena, Hawaiʻi, O'Brien are one word each) and is no 'letter the faces do not carry'; a glued + between two words joins like &"] = (
    ok(lambda: all(M.initials(k) == v for k, v in inside.items()) and M.initials_note("Kaʻena Point Tours") == ""))
units = {"Highway 2A Diner": "H2A", "Unit 7B Storage": "U7B", "24/7 Plumbing": "247", "1-800-Flowers": "F", "Car Wash 2000": "CW",
         "7-Eleven": "7E", "Pwuzajvh 31 Farm": "P31"}
checks["initials: 2A and 7B are one unit, 24/7 and 1-800 one number — and a number that is left out is said so (initials_note names it)"] = (
    ok(lambda: all(M.initials(k) == v for k, v in units.items()) and "(484) does not fit" in M.initials_note("Farm 484")
       and "(1800) does not fit" in M.initials_note("1-800-Flowers") and "(2000)" in M.initials_note("Car Wash 2000")
       and M.initials_note("Pwuzajvh 31 Farm") == "" and M.initials_note("Highway 2A Diner") == ""))
checks["initials: GAY, GOD and SHT step back like the rest (Gail Asher Yoga is GA, with the note)"] = ok(lambda: (
    M.initials("Gail Asher Yoga") == "GA" and "would read GAY" in M.initials_note("Gail Asher Yoga")
    and M.initials("Sweet Hot Tamales") == "SH" and M.initials("Great Old Diner") == "GO"))
# the fifth check: a number glued to letters, one-word names that hold two, 'n' for 'and', capitals passed over
glued_n = {"4X4 Outfitters": "4X4", "4x4 Off Road": "4X4", "H2O Spa": "H2O", "Gr8 Burgers": "GR8", "Route66 Diner": "R66", "Club21": "C21",
           "Area51": "A51", "Studio54 Salon": "S54", "Fit4Life Gym": "F4L", "Bar 5x5 Ranch": "BR", "3rd Street Bakery": "3SB",
           "24hr Fitness": "24F", "360Clean": "360", "A1 Auto Repair": "A1", "2D Acres": "2D", "Highway 2A Diner": "H2A"}
checks["initials: a number glued to letters is whole where it fits in three (4X4, H2O, R66) and left out, with a note, where it does not (Bar 5x5 Ranch)"] = (
    ok(lambda: all(M.initials(k) == v for k, v in glued_n.items()) and "(5x5) does not fit" in M.initials_note("Bar 5x5 Ranch")
       and M.initials_note("4X4 Outfitters") == "" and M.initials_note("Route66 Diner") == ""))
one_word = {"JVEdloswoucz": "JVE", "TWCiszizch": "TWC", "HujtApcap": "HA", "PujsarKurf": "PK", "McDonald's": "M", "DeLuca": "D",
            "iHop": "I", "MpBbihu Apnup Farms": "MAF", "ChehpBeghr Farms": "CF", "VinMacib Family Farm": "VFF"}
checks["initials: a name written as one word may hold two (HujtApcap) or initials and a word (JVEdloswoucz) — never McDonald, DeLuca or iHop, and never a word of a longer name"] = (
    ok(lambda: all(M.initials(k) == v for k, v in one_word.items())))
n_and = {"Bjuud n Gbol Farm": "BGF", "Rock n Roll Pizza": "RRP", "Rock-N-Roll Sushi": "RRS", "Burgers n Fries": "B&F",
         "Rock and Roll Pizza": "RRP", "Pick N Pull Auto": "PPA", "IT Pros": "IT", "Casa de La Luna": "CL"}
checks["initials: a small n between two words is 'and' (Bjuud n Gbol Farm is BGF); IT opens a name as its letters; an article after de is left out however it is capitalised"] = (
    ok(lambda: all(M.initials(k) == v for k, v in n_and.items())))
checks["initials_note: capitals a name opens with that are passed over (PMS Plumbing is PP) are said so, like any other change"] = ok(lambda: (
    M.initials("PMS Plumbing") == "PP" and "opens with PMS" in M.initials_note("PMS Plumbing") and "set as PP" in M.initials_note("PMS Plumbing")
    and M.initials("BJ's Wholesale") == "BW" and "opens with BJ" in M.initials_note("BJ's Wholesale") and M.initials_note("RKJ Ranch") == ""))
_t0 = time.time(); M.initials("x" * 40000); M.initials_note("x-y" * 20000)
checks["initials: a junk name of 40,000 letters is answered at once (it took 16 s)"] = time.time() - _t0 < 1.0
checks["…the seal carries that note; initials given in the spec are set exactly as given, never screened"] = ok(lambda: (
    M.seal("Wakdepz Tree Farm")["label"] == "WT" and "WTF" in M.seal("Wakdepz Tree Farm").get("note", "")
    and M.seal("Wakdepz Tree Farm", "fraunces", "WTF")["label"] == "WTF" and "note" not in M.seal("Wakdepz Tree Farm", "fraunces", "WTF")
    and M.seal("x", "oswald", "S&M")["label"] == "S&M" and "note" not in M.seal("Hethah Family Farm")))


# every pair of letters in every face (review #11): a letter is nested on its own and spaced by its outline, so no
# letter is ever a hole of its neighbour (Baskerville RA, KA, AA were) and no two letters touch
def bbox(flat):
    return min(flat[0::2]), max(flat[0::2]), min(flat[1::2]), max(flat[1::2])


def seal_faults(face, t):
    letters = M.seal("x", face, t)["shapes"][2:]
    bad = set()
    for s in letters:
        o, bo = pts(s["o"]), bbox(s["o"])
        for h in s["h"]:
            bh = bbox(h)
            if bh[0] < bo[0] or bh[1] > bo[1] or bh[2] < bo[2] or bh[3] > bo[3] or not all(M.inside(p, o) for p in pts(h)):
                bad.add("a hole outside its own letter")
        for u in letters:
            bu = bbox(u["o"])
            if u is not s and not (bu[1] < bo[0] or bo[1] < bu[0] or bu[3] < bo[2] or bo[3] < bu[2]) and any(M.inside(p, o) for p in pts(u["o"])):
                bad.add("two letters overlap")
    return bad


CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789&"
pair_faults = {f"{face} {a}{b}": sorted(why) for face in M.glyphs() for a in CHARS for b in CHARS for why in [seal_faults(face, a + b)] if why}
if pair_faults:
    print("  seal pairs:", len(pair_faults), dict(list(pair_faults.items())[:6]))
checks["the seal: all 37 x 37 pairs in all six faces — every hole inside its own letter, no letter reaching into the next"] = not pair_faults
ra = M.seal("Riverside Auto", "baskerville")
ra_flat = re.findall(r'<path d="([^"]*)"', M.flat_svg(ra, "matte", "#f1cf7d"))
checks["…Baskerville RA is an R and an A, each with its counter, in 3D and in the flat stand-in alike"] = (
    ra["label"] == "RA" and [len(s["h"]) for s in ra["shapes"]] == [1, 1, 1, 1] and [d.count("M") for d in ra_flat] == [2, 2, 2, 2]
    and bbox(ra["shapes"][2]["o"])[1] < bbox(ra["shapes"][3]["o"])[0])
wide = max(max(math.hypot(x, y) for s in M.seal("x", face, a + b + c)["shapes"][2:] for x, y in pts(s["o"]))
           for face in M.glyphs() for a, b, c in ("WWW", "MMM", "W&W", "QJQ", "AVA", "RAK", "7V7"))
checks["…and three wide letters spaced that way still sit inside the inner ring"] = wide <= 3.5

# ── their own logo, from its vector file ──────────────────────────────────────
D = ROOT / "svg"; D.mkdir()


def svg(body, name="logo.svg", attrs='viewBox="0 0 200 100"'):
    (D / name).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {attrs}>{body}</svg>')
    return D / name


def refused(body, needle, **kw):
    try:
        M.from_svg(svg(body, **kw))
    except M.MarkError as e:
        return needle in str(e)
    return False


lg = M.from_svg(svg('<style>.a{fill:#1b4d3e}</style><rect width="200" height="100" fill="#f4efe6"/>'
                    '<g transform="translate(10 10)"><circle class="a" cx="40" cy="40" r="38"/><circle cx="40" cy="40" r="20" fill="#f4efe6"/></g>'
                    '<path class="a" d="M110 10 h70 a10 10 0 0 1 10 10 v50 q0 20 -20 20 h-60 z M125 30 v30 h30 v-30 z"/>'))
checks["a logo: the background plate is dropped, what is drawn in its colour is cut out, a path's inner loop is a hole"] = (
    lg["kind"] == "logo" and len(lg["shapes"]) == 2 and [len(s["h"]) for s in lg["shapes"]] == [1, 1]
    and all(s["c"] == "#1b4d3e" for s in lg["shapes"]))
checks["…scaled into 10 x 6.4 units, centred, y up"] = (
    lg["w"] == 10.0 and lg["h"] <= 6.4 and abs(max(x for s in lg["shapes"] for x, _ in pts(s["o"])) - 5) < 0.02
    and abs(min(x for s in lg["shapes"] for x, _ in pts(s["o"])) + 5) < 0.02)
ring = lg["shapes"][0]
checks["…the circle kept its size through the group's transform (r 38 of 180 wide → 2.11 units)"] = (
    abs((max(x for x, _ in pts(ring["o"])) - min(x for x, _ in pts(ring["o"]))) / 2 - 38 * 10 / 180) < 0.03)
white = M.from_svg(svg('<circle cx="50" cy="50" r="40" fill="#123456"/><rect x="40" y="40" width="20" height="20" fill="#fff"/>'))
checks["white on a logo with no plate is a cut-out of the shape under it"] = len(white["shapes"]) == 1 and len(white["shapes"][0]["h"]) == 1
allwhite = M.from_svg(svg('<circle cx="50" cy="50" r="40" fill="#fff"/><rect x="120" y="20" width="50" height="50" fill="white"/>'))
checks["an all-white logo (made for a dark page) is kept whole"] = len(allwhite["shapes"]) == 2 and not any(s["h"] for s in allwhite["shapes"])
tr = M.from_svg(svg('<g transform="translate(100 0) scale(2)"><rect x="0" y="0" width="10" height="20"/></g>'
                    '<rect x="0" y="0" width="20" height="40" transform="rotate(90 10 20)"/>', attrs='viewBox="-10 0 210 100"'))
checks["transforms nest (translate · scale) and rotate about a point"] = (
    len(tr["shapes"]) == 2 and abs(tr["w"] / tr["h"] - 130 / 40) < 0.01)
arc = M.path_loops("M10 50 A40 40 0 1 1 90 50 A40 40 0 1 1 10 50 Z")
xs, ys = [p[0] for p in arc[0]], [p[1] for p in arc[0]]
checks["an arc path is the circle it draws (two half-turns, r 40)"] = (
    len(arc) == 1 and abs(min(xs) - 10) < 0.5 and abs(max(xs) - 90) < 0.5 and abs(min(ys) - 10) < 0.5 and abs(max(ys) - 90) < 0.5)
checks["relative and shorthand commands (m l h v c s q t z, implicit line-tos) close where they should"] = (
    len(M.path_loops("m10 10 20 0 0 20 -20 0z m40 0 h20 v20 h-20z M100 10 c10 0 10 10 0 10 s-10 10 0 10 q5 5 0 10 t0 10 z")) == 3)
use = M.from_svg(svg('<defs><rect id="b" width="10" height="10"/></defs><use href="#b"/><use xlink:href="#b" x="30"/>'))
checks["<use> draws what it points at, at its x/y; <defs> alone draws nothing"] = len(use["shapes"]) == 2 and abs(use["w"] - 10.0) < 0.01
css = M.from_svg(svg('<style>.st0{fill:#AA3311;} .st1{fill:none;stroke:none}</style><rect class="st0" width="50" height="20"/>'
                     '<rect class="st1" y="30" width="50" height="20"/><rect y="60" width="50" height="20" style="fill:rgb(0, 128, 0)"/>'))
checks["an Illustrator-style <style> block and inline style give the fills; a shape with neither fill nor stroke draws nothing"] = (
    [s["c"] for s in css["shapes"]] == ["#aa3311", "#008000"])
checks["color(): #abc, #aabbcc, rgb(), a name; a gradient or currentColor is None"] = (
    M.color("#ABC") == "#aabbcc" and M.color("rgb(255, 0, 10)") == "#ff000a" and M.color("Navy") == "#000080"
    and M.color("url(#g)") is None and M.color("currentColor") is None)
checks["refused: live text (lettering must be outlines)"] = refused('<text x="1" y="20">Farm</text>', "live text")
checks["refused: a picture in an SVG wrapper"] = refused('<image href="a.png" width="9" height="9"/>', "picture embedded")
checks["refused: strokes only — nothing filled to extrude"] = refused('<path d="M0 0L10 10" fill="none" stroke="#000"/>', "no filled shape")
checks["refused: hairlines (under 2% of the box is solid)"] = refused(
    '<rect width="200" height="0.2"/><rect y="99.8" width="200" height="0.2"/>', "hairlines only")
checks["refused: an illustration (too many points)"] = refused(
    "".join(f'<circle cx="{(i % 20) * 10 + 5}" cy="{(i // 20) * 10 + 5}" r="4"/>' for i in range(160)), "too detailed")
(D / "ent.svg").write_text('<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"><rect width="9" height="9"/></svg>')
(D / "not.svg").write_text("<html><body>404</body></html>")
(D / "bad.svg").write_text("<svg><rect")
def _why(name):
    try:
        M.from_svg(D / name)
    except M.MarkError as e:
        return str(e)
    return ""
checks["refused: XML entities, a page that is not SVG, a broken file — each with its reason"] = (
    "entities" in _why("ent.svg") and "not an SVG" in _why("not.svg") and "not well-formed" in _why("bad.svg") and "cannot be read" in _why("none.svg"))
checks["refused: truncated path data says so, never a crash"] = refused('<path d="M10 10 L20"/>', "ends in the middle")

# ── the parse layer, as reviewed: arc flags, units, <use> and nested viewports, budgets, broken files ─────────
def why(body, **kw):
    """Why this drawing is refused ('' when it is accepted). Anything but a MarkError escapes — and fails the check."""
    try:
        M.from_svg(svg(body, **kw))
    except M.MarkError as e:
        return str(e)
    return ""


def verdict(body, **kw):
    """'ok', 'refused', or the name of the exception that got out of from_svg (which must never happen)."""
    try:
        M.from_svg(svg(body, **kw))
    except M.MarkError:
        return "refused"
    except BaseException as e:
        return type(e).__name__
    return "ok"


def same(a, b, tol=1e-9):
    """Two sets of loops, point for point."""
    return len(a) == len(b) and all(len(x) == len(y) and all(abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol for p, q in zip(x, y))
                                    for x, y in zip(a, b))


def alike(body_a, body_b, tol=0.0015, **kw):
    """Two drawings that must give the same mark: the same shapes, holes and colours in the same order, and each outline
    the same set of points to within a rounding step (where an outline starts is the drawing's business)."""
    a, b = M.from_svg(svg(body_a, **kw)), M.from_svg(svg(body_b, name="other.svg", **kw))
    loops = lambda m: [pts(l) for s in m["shapes"] for l in [s["o"]] + s["h"]]  # noqa: E731
    met = lambda x, y: len(x) == len(y) and all(any(abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol for q in y) for p in x)  # noqa: E731
    return (abs(a["w"] - b["w"]) <= tol and abs(a["h"] - b["h"]) <= tol and [(len(s["h"]), s.get("c")) for s in a["shapes"]]
            == [(len(s["h"]), s.get("c")) for s in b["shapes"]] and len(loops(a)) == len(loops(b))
            and all(met(x, y) and met(y, x) for x, y in zip(loops(a), loops(b))))


def box(loops):
    return (min(p[0] for l in loops for p in l), min(p[1] for l in loops for p in l),
            max(p[0] for l in loops for p in l), max(p[1] for l in loops for p in l))


def path_refused(d, needle=""):
    try:
        M.path_loops(d)
    except M.MarkError as e:
        return needle in str(e)
    return False


LOGO_BYTES = b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100"><rect width="90" height="40"/><circle cx="150" cy="50" r="40"/></svg>'


def kind_of(data):
    """The class of the refusal these bytes get ('' when they are read)."""
    try:
        M.from_bytes(data, "logo.svg")
    except M.MarkError as e:
        return type(e).__name__
    return ""


PL = M.path_loops
# compact arc flags (#15, #22): SVG reads an arc's two flags one digit each, with or without anything between them
checks["compact arc flags (SVGO 1.x, Heroicons): 'a10 10 0 100-20' is flags 1 0, then 0 -20 — the circle its spaced form draws"] = ok(lambda: (
    same(PL("M12 22a10 10 0 100-20 10 10 0 000 20z"), PL("M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z"))
    and max(abs(v - w) for v, w in zip(box(PL("M12 22a10 10 0 100-20 10 10 0 000 20z")), (2, 2, 22, 22))) < 0.05))
checks["…a rounded square written that way is 24 x 24; 'a1 1 0 01.5.5' is flags 0 1, then .5 .5"] = ok(lambda: (
    max(abs(v - w) for v, w in zip(box(PL("M4 0h16a4 4 0 014 4v16a4 4 0 01-4 4H4a4 4 0 01-4-4V4a4 4 0 014-4z")), (0, 0, 24, 24))) < 1e-6
    and same(PL("M0 0a1 1 0 01.5.5z"), PL("M0 0a1 1 0 0 1 .5 .5z")) and len(PL("M0 0a1 1 0 01.5.5z")[0]) >= 3))
checks["…a run of arcs with every kind of gluing equals its spaced form"] = ok(lambda: same(
    PL("M38.131 46.363a19.607 19.607 0 01.342-10.465 3.815 3.815 0 001.418-.773 8.098 8.098 0 0013.136 3.45 14.479 14.479 0 01-14.896 7.788z"),
    PL("M38.131 46.363a19.607 19.607 0 0 1 .342-10.465 3.815 3.815 0 0 0 1.418-.773 8.098 8.098 0 0 0 13.136 3.45 14.479 14.479 0 0 1-14.896 7.788z")))
checks["…an arc flag that is not 0 or 1 is refused, as is a path with a character that is no command or one that does not start with a move"] = (
    path_refused("M0 0a5 5 0 2 0 5 5z", "arc flag") and path_refused("M0 0a5 5 0 1e5 5 5 9z") and path_refused("M0 0 L10 10 X 5 5 Z")
    and path_refused("L10 10 20 0z") and path_refused("M0 0 L1e999 5 5 5z") and len(PL("M0,0 L10,0 10,10z")) == 1)
checks["…and a logo saved that way is their logo, not a refusal that blames the file"] = ok(lambda: alike(
    '<path d="M12 22a10 10 0 100-20 10 10 0 000 20z"/><path d="M30 2h16a4 4 0 014 4v12a4 4 0 01-4 4H30z"/>',
    '<path d="M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z"/><path d="M30 2h16a4 4 0 0 1 4 4v12a4 4 0 0 1-4 4H30z"/>')
    and len(M.from_svg(svg('<path d="M12 22a10 10 0 100-20 10 10 0 000 20z"/><path d="M30 2h16a4 4 0 014 4v12a4 4 0 01-4 4H30z"/>'))["shapes"]) == 2)
checks["from_bytes(data, name) is from_svg for bytes not on disk; NotSVG (a MarkError) marks a file that is no SVG drawing at all"] = ok(lambda: (
    M.from_bytes(LOGO_BYTES, "logo.svg") == M.from_svg(svg(LOGO_BYTES.decode().split(">", 1)[1].rsplit("<", 1)[0], attrs='viewBox="0 0 200 100"'))
    and issubclass(M.NotSVG, M.MarkError)
    and all(kind_of(d) == "NotSVG" for d in (b"<html><body><svg/></body></html>", b"<svg><rect", b"\x00\x01\x02", b"", b"x" * (M.MAX_SVG_BYTES + 1)))
    and kind_of(b'<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">Farm</text></svg>') == "MarkError"))
checks["every refusal names the file, the ones from deep inside a path too"] = (
    why('<path d="M10 10 L20"/>').startswith("logo.svg") and why('<text x="1" y="20">Farm</text>').startswith("logo.svg"))

# lengths (#13): units and percentages are worked out, never read as bare numbers
LETTERS = "".join(f'<rect x="{x}" y="30" width="40" height="60" fill="#fff"/>' for x in (30, 95, 160, 225))
VB = 'viewBox="0 0 300 120"'
checks["a background written width=\"100%\" is the same mark as one written in units — the % is of the viewBox"] = ok(lambda: alike(
    '<rect width="100%" height="100%" fill="#0f172a"/>' + LETTERS, '<rect width="300" height="120" fill="#0f172a"/>' + LETTERS, attrs=VB))
checks["…cx/cy/r, x/y and a <use>'s x in % are placed where a browser puts them (r is % of the viewBox diagonal / √2)"] = ok(lambda: alike(
    '<defs><rect id="u" width="30" height="30" fill="#0a0"/></defs><circle cx="50%" cy="50%" r="25%" fill="#123"/>'
    '<rect x="0" y="45%" width="100%" height="10%" fill="#c00"/><use xlink:href="#u" x="75%"/>',
    '<circle cx="200" cy="100" r="79.0569415" fill="#123"/><rect x="0" y="90" width="400" height="20" fill="#c00"/>'
    '<rect x="300" width="30" height="30" fill="#0a0"/>', attrs='viewBox="0 0 400 200"'))
checks["…with no viewBox the % is of the file's own width and height; mm, pt and in are 96 to the inch"] = ok(lambda: alike(
    '<rect width="50%" height="1in" fill="#123"/><rect x="80mm" y="72pt" width="20" height="20" fill="#c00"/>',
    '<rect width="200" height="96" fill="#123"/><rect x="302.3622" y="96" width="20" height="20" fill="#c00"/>', attrs='width="400" height="200"'))
checks["…a length that cannot be worked out exactly (em, calc, a word; % with nothing to take it of) is a refusal, not a guess"] = (
    "length" in why('<rect width="10em" height="5em"/>') and "length" in why('<rect width="calc(100% - 4px)" height="5"/>')
    and "%" in why('<rect width="100%" height="50%"/>', attrs="") and "length" in why('<circle cx="left" cy="5" r="5"/>'))

# <use>, nested <svg> and <symbol> (#14): followed however deep, placed by x / y / width / height / viewBox
DEEP = '<defs><circle id="p" cx="100" cy="40" r="30" fill="#c00"/></defs>{}<rect width="40" height="40" fill="#123456"/><use xlink:href="#p" x="5" y="5"/>{}'
checks["a <use> nine groups deep is drawn like any other (it was skipped without a word past six)"] = ok(lambda: (
    alike(DEEP.format("<g>" * 9, "</g>" * 9), DEEP.format("", "")) and len(M.from_svg(svg(DEEP.format("<g>" * 9, "</g>" * 9)))["shapes"]) == 2))
checks["two nested <svg x y width height viewBox> side by side land side by side, each scaled into its own frame"] = ok(lambda: alike(
    '<svg x="0" y="0" width="100" height="100" viewBox="0 0 10 10"><rect x="1" y="1" width="8" height="8" fill="#123456"/></svg>'
    '<svg x="100" y="0" width="100" height="100" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#c00"/></svg>',
    '<rect x="10" y="10" width="80" height="80" fill="#123456"/><circle cx="150" cy="50" r="40" fill="#c00"/>'))
checks["…a nested <svg> with only x / y is moved there; one with a % size takes it of the frame around it"] = ok(lambda: alike(
    '<svg x="0" y="0"><rect x="10" y="10" width="80" height="80" fill="#123456"/></svg><svg x="100" width="50%" viewBox="0 0 50 50">'
    '<circle cx="25" cy="25" r="20" fill="#c00"/></svg>',
    '<rect x="10" y="10" width="80" height="80" fill="#123456"/><circle cx="150" cy="50" r="40" fill="#c00"/>'))
checks["a <symbol viewBox> is scaled to the width and height its <use> gives it"] = ok(lambda: alike(
    '<symbol id="s" viewBox="0 0 10 10"><rect width="10" height="10" fill="#123456"/></symbol>'
    '<use xlink:href="#s" width="100" height="100"/><circle cx="170" cy="50" r="50" fill="#c00"/>',
    '<rect width="100" height="100" fill="#123456"/><circle cx="170" cy="50" r="50" fill="#c00"/>', attrs='viewBox="0 0 220 100"'))
ILLUS = '<path d="M-20 -30h40v20h-25v40h-15z" fill="#123456"/>'
checks["…Illustrator's Symbols export (viewBox centred on 0,0, <use x=-w/2 y=-h/2> with a flipping matrix) sits where it was drawn"] = ok(lambda: alike(
    f'<symbol id="a" viewBox="-20 -30 40 60">{ILLUS}</symbol><use xlink:href="#a" width="40" height="60" x="-20" y="-30" '
    'transform="matrix(2 0 0 -2 100 80)" overflow="visible"/><rect x="150" y="20" width="40" height="120" fill="#c00"/>',
    f'<g transform="matrix(2 0 0 -2 100 80)">{ILLUS}</g><rect x="150" y="20" width="40" height="120" fill="#c00"/>', attrs='viewBox="0 0 200 160"'))
BAR = '<rect y="120" width="200" height="10" fill="#c00"/>'
TALL = {"attrs": 'viewBox="0 0 200 140"'}        # an artboard that holds the bar (what lies off the artboard is not drawn)
checks["…preserveAspectRatio: by default the viewBox is fitted whole and centred; 'none' stretches it; xMaxYMid sits right"] = ok(lambda: (
    alike('<svg width="200" height="100" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>' + BAR, '<rect x="50" width="100" height="100"/>' + BAR, **TALL)
    and alike('<svg width="200" height="100" viewBox="0 0 10 10" preserveAspectRatio="none"><rect width="10" height="10"/></svg>' + BAR,
              '<rect width="200" height="100"/>' + BAR, **TALL)
    and alike('<svg width="200" height="100" viewBox="0 0 10 10" preserveAspectRatio="xMaxYMid meet"><rect width="10" height="10"/></svg>' + BAR,
              '<rect x="100" width="100" height="100"/>' + BAR, **TALL)))
checks["…the file's own stretch is kept (preserveAspectRatio none with a width and height); one stretched by the page alone is refused"] = ok(lambda: (
    M.from_svg(svg('<circle cx="50" cy="50" r="50"/>', attrs='width="400" height="100" viewBox="0 0 100 100" preserveAspectRatio="none"'))["h"] == 2.5
    and M.from_svg(svg('<circle cx="50" cy="50" r="50"/>', attrs='width="1em" height="1em" viewBox="0 0 100 100"'))["w"] == 6.4
    and M.from_svg(svg('<circle cx="50" cy="50" r="50"/>', attrs='width="100%" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid meet"'))["w"] == 6.4
    and "stretched" in why('<circle cx="50" cy="50" r="50"/>', attrs='width="100%" height="100%" viewBox="0 0 100 100" preserveAspectRatio="none"')))
checks["…what a nested frame crops is not guessed: wholly outside it is not drawn, partly outside is a refusal, overflow=visible shows all"] = ok(lambda: (
    alike('<svg width="100" height="100"><rect width="60" height="60"/><circle cx="500" cy="50" r="40"/></svg>' + BAR, '<rect width="60" height="60"/>' + BAR, **TALL)
    and "crops" in why('<svg width="100" height="100"><rect width="60" height="60"/><circle cx="100" cy="50" r="40"/></svg>' + BAR, **TALL)
    and "crops" in why('<svg width="200" height="100" viewBox="0 0 10 10" preserveAspectRatio="xMinYMin slice"><circle cx="5" cy="5" r="5"/></svg>' + BAR, **TALL)
    and alike('<svg width="100" height="100" overflow="visible"><rect width="60" height="60"/><circle cx="150" cy="50" r="40"/></svg>' + BAR,
              '<rect width="60" height="60"/><circle cx="150" cy="50" r="40"/>' + BAR, **TALL)))
checks["…except an upright box, which a frame cuts square — that cut is exact (a viewBox fitted by 'slice' shows the middle of it)"] = ok(lambda: (
    alike('<svg width="200" height="100" viewBox="0 0 10 10" preserveAspectRatio="xMinYMin slice"><rect width="10" height="10"/></svg>' + BAR, '<rect width="200" height="100"/>' + BAR, **TALL)
    and alike('<svg x="20" y="10" width="100" height="50"><rect x="-30" y="20" width="60" height="60"/></svg>' + BAR, '<rect x="20" y="30" width="30" height="30"/>' + BAR, **TALL)))
checks["a <use> that refers back to itself is refused; one that points at nothing draws nothing, as in a browser"] = (
    "refers back to itself" in why('<g id="a"><rect width="40" height="40"/><use xlink:href="#a" x="50"/></g>')
    and ok(lambda: alike('<rect width="40" height="40"/><use xlink:href="#gone" x="50"/><use xlink:href="other.svg#b"/>', '<rect width="40" height="40"/>')))
SW = '<g requiredExtensions="http://ns.adobe.com/AdobeIllustrator/10.0/"><rect width="500" height="5"/></g><g><rect width="50" height="50"/></g><g><circle cx="200" cy="25" r="25"/></g>'
checks["a <switch> draws its first child a browser can draw and no other; one that depends on the reader's language is refused"] = (
    ok(lambda: alike(f"<switch>{SW}</switch>", '<rect width="50" height="50"/>'))
    and "language" in why('<switch><g systemLanguage="es"><rect width="5" height="5"/></g><g><rect width="50" height="50"/></g></switch>'))
checks["web-page content inside the drawing (a foreignObject a browser shows) is refused like live text; Illustrator's private one is not shown"] = (
    "foreignObject" in why('<rect width="50" height="50"/><foreignObject width="90" height="20"><p xmlns="http://www.w3.org/1999/xhtml">Farm</p></foreignObject>')
    and "foreignObject" in why('<switch><foreignObject requiredExtensions="http://www.w3.org/1999/xhtml" width="9" height="9"><p xmlns="http://www.w3.org/1999/xhtml">Farm</p>'
                               '</foreignObject><g><rect width="50" height="50"/></g></switch>')
    and ok(lambda: alike('<switch><foreignObject requiredExtensions="http://ns.adobe.com/AdobeIllustrator/10.0/" width="1" height="1"><x>pgf</x></foreignObject>'
                         '<g><rect width="50" height="50"/></g></switch>', '<rect width="50" height="50"/>')))
checks["small print read as a browser reads it: d=\"none\", rx=\"auto\" (square: no length as an attribute), the first of a duplicated id, a <symbol> never drawn unless used"] = ok(lambda: (
    alike('<path d="none"/><rect width="60" height="30" rx="auto" ry="10"/><symbol id="s"><rect width="500" height="5"/></symbol>'
          '<defs><circle id="d" cx="100" cy="15" r="15"/><rect id="d" width="500" height="500"/></defs><use href="#d"/>',
          '<rect width="60" height="30"/><circle cx="100" cy="15" r="15"/>')
    and alike('<rect width="60" height="30" ry="10"/>', '<rect width="60" height="30" rx="10" ry="10"/>')
    and "symbol" in why('<symbol id="s" viewBox="0 0 10 10" width="50" height="50"><rect width="10" height="10"/></symbol><use href="#s"/>')
    and alike('<defs><rect id="r" width="60" height="30"/></defs><use href="#r" width="100%" height="100%"/>', '<rect width="60" height="30"/>', attrs="")))
checks["a transform is read whole or not at all: commas and several in a row are fine; a broken or CSS one is a refusal"] = (
    ok(lambda: alike('<rect width="10" height="20" transform="translate(100,0),scale(2) rotate(90 5 10)"/>' + BAR,
                     '<rect x="90" y="10" width="40" height="20"/>' + BAR, **TALL))
    and all("transform" in why(f'<rect width="10" height="20" {t}/>' + BAR, **TALL) for t in (
        'transform="matrix(1 0 0 1)"', 'transform="rotate(abc)"', 'transform="spin(3)"', 'transform="translate(5) junk"',
        'style="transform:rotate(45deg)"', 'transform="rotate(1e999)"')))

# budgets (#16): the work is counted while it is done, so no file — however small — keeps from_svg busy
def spent(body, **kw):
    t = time.time()
    r = why(body, **kw)
    return r, time.time() - t


def bomb(k):
    """k rects in a group, used k times by a group, used k times by the next … five levels: k^5 shapes from 1.5 KB."""
    return ('<defs><g id="l0">' + '<rect width="1" height="1"/>' * k + "</g>"
            + "".join('<g id="l{}">{}</g>'.format(i, '<use href="#l{}"/>'.format(i - 1) * k) for i in (1, 2, 3)) + "</defs>" + '<use href="#l3"/>' * k)


r, t = spent(bomb(12))
checks["a 1.5 KB file whose <use>s multiply into 250,000 shapes is refused in about a second, not ten"] = "too detailed" in r and t < 7
if t < 7:                            # only once the visits are counted: before that this one never came back
    r, t = spent(bomb(40))
    checks["…and the 4 KB one that never finished (100 million shapes) is refused as fast"] = "too detailed" in r and t < 7
r, t = spent('<path d="{}"/>'.format("".join(f"M{(i % 100) * 10} {(i // 100) * 10}h7v7h-7z" for i in range(6000))), attrs='viewBox="0 0 1000 640"')
checks["6,000 dots saved as one path are refused before every dot is compared with every other"] = "too detailed" in r and t < 5
r, t = spent('<path d="M0 0{}V-50H0Z"/>'.format("".join(f"l.5 {1 + i * .05:.2f}l.5 -{1 + i * .05:.2f}" for i in range(10000))), attrs='viewBox="0 0 1000 1000"')
checks["one 200 KB sawtooth outline cannot keep the simplifier busy (20 s before): refused or read within its step budget"] = t < 10
# (fourth check, 2026-11-17) a pass that was never charged: every shape is checked against every frame round it, so
# 33,000 copies of a dot under 195 nested <svg> frames cost 7 s in a 23 KB file — and were then ACCEPTED, so on a
# slower machine the 15 s clock, not the steps, would have decided. The steps decide now, the same on every machine.
_frames = ('<path d="M20 20H80V80H20Z" fill="#c33"/><defs><path id="p" d="M50 50h1v1z"/><g id="G">' + '<use href="#p"/>' * 1000 + "</g></defs>"
           + '<svg width="100" height="100">' * 194 + '<svg width="1" height="1">' + '<use href="#G"/>' * 33 + "</svg>" * 195)
r, t = spent(_frames, attrs='viewBox="0 0 100 100" width="100" height="100"')
checks["33,000 dots under 195 nested frames are refused by the step budget (they were accepted after 7 uncounted seconds)"] = "too detailed" in r and t < 6
checks["…while a real logo's few frames cost next to nothing: a clipped shape in two nested <svg> is read as before"] = (
    verdict('<svg width="200" height="100"><svg width="200" height="100"><rect x="20" y="20" width="60" height="60" fill="#c33"/></svg></svg>') == "ok")
# …nor can a file whose cost hides where points are not counted: a <use> bomb of something that draws nothing, of one
# huge class or attribute read again at every use, of specks that are never shapes, or under a pile of nested frames
def fan(inner, k=30):
    """`inner` (an element with id="l0") drawn k^3 times through three levels of <use>."""
    return ("<defs>" + inner + "".join('<g id="l{}">{}</g>'.format(i, '<use href="#l{}"/>'.format(i - 1) * k) for i in (1, 2)) + "</defs>"
            + '<use href="#l2"/>' * k)


HIDDEN = {
    "a group of 3,000 titles": fan('<g id="l0">' + "<title/>" * 3000 + "</g>"),
    "a class with 15,000 declarations": "<style>.a{" + "".join(f"p{i}:1;" for i in range(15000)) + "}</style>" + fan('<g id="l0" class="a"><rect width="1" height="1" fill="none"/></g>'),
    "a 150 KB path that is all moves": fan('<path id="l0" d="{}"/>'.format("M0 0" * 37000)),
    "a 150 KB transform": fan('<g id="l0" transform="{}"><rect width="1" height="1" fill="none"/></g>'.format("translate(1)" * 12000)),
    "a text of 20,000 empty spans": fan('<text id="l0">' + "<tspan/>" * 20000 + "</text>"),
    "27,000 specks, white and black by turns": fan('<g id="l0"><rect width=".001" height=".001" fill="#fff"/><rect width=".001" height=".001"/></g>')
                                               + '<rect width="100" height="100"/>',
    "150 nested frames round 250,000 points": '<svg width="1e6" height="1e6" x="0">' * 150 + '<path d="M0 0{}z"/>'.format("h1v1" * 120000) + "</svg>" * 150}
t0, slowest = time.time(), ("", 0.0)
for k, body in HIDDEN.items():
    r, t = spent(body)
    slowest = max(slowest, (k, t), key=lambda kv: kv[1])
if slowest[1] >= 10:
    print("  hidden costs:", round(time.time() - t0, 1), "s; slowest", slowest)
checks["…nor one whose cost hides where no point is counted: " + ", ".join(HIDDEN)] = slowest[1] < 10
random.seed(7)
def blob(cx, cy, r, segs=8):
    q = [(cx + r * random.uniform(.7, 1.15) * math.cos(2 * math.pi * i / segs), cy + r * random.uniform(.7, 1.15) * math.sin(2 * math.pi * i / segs)) for i in range(segs)]
    return f"M{q[0][0]:.0f} {q[0][1]:.0f}" + "".join(f"Q{(a[0] + b[0]) / 2 + (a[1] - b[1]) / 5:.0f} {(a[1] + b[1]) / 2 + (b[0] - a[0]) / 5:.0f} {b[0]:.0f} {b[1]:.0f}"
                                                   for a, b in zip(q, q[1:] + q[:1])) + "z"
traced = M.from_svg(svg('<path fill="#1d3557" fill-rule="evenodd" d="M0 0H10000V6400H0Z{}"/>'.format(
    "".join(blob(400 + (i % 25) * 384, 400 + (i // 25) * 400, 130) for i in range(375))), attrs='viewBox="0 0 10000 6400"'))
checks["an honest traced logo (one plate, 375 islands, 60 KB) is still read whole: the budgets are far above what a logo costs"] = (
    len(traced["shapes"]) == 1 and len(traced["shapes"][0]["h"]) == 375)

# broken files (L6): whatever is wrong with a file ends as a MarkError — never another exception, never a NaN in the page
BROKEN = {"a <use> with a word for x": '<defs><rect id="p" width="9" height="9"/></defs><use xlink:href="#p" x="left"/>',
          "a <use> with y=abc": '<defs><rect id="b" width="9" height="9"/></defs><use href="#b" x="" y="abc"/>',
          "3,000 nested groups": "<g>" * 3000 + '<rect width="9" height="9"/>' + "</g>" * 3000,
          "an infinite arc radius": '<path d="M0 0A1e999 1e999 0 0 0 10 10L0 10z"/>',
          "an infinite rotation": '<rect width="9" height="9" transform="rotate(1e999)"/>',
          "an infinite skew": '<rect width="9" height="9" transform="skewX(1e999)"/>',
          "a viewBox with no size": '<svg viewBox="0 0 0 0" width="50" height="50"><rect width="9" height="9"/></svg>',
          "a polygon with a word in it": '<polygon points="0,0 nan,5 5,5 9,0"/>',
          "one rule 20,000 times longer than it is thick (its height would round to 0)": '<rect width="21.79" height="0.001"/>'}
EITHER = {"an infinite colour": '<rect width="9" height="9" fill="rgb(1e999,0,0)"/>',
          "a size no float can divide by": '<svg width="1e-320" height="40" viewBox="0 0 1e200 1e-200" preserveAspectRatio="none"><rect width="9" height="9"/></svg>',
          "the only dark shape has no height": '<rect width="50" height="50" fill="#fff"/><path d="M0 5h10h5"/>',
          "coordinates past what a float can square": '<rect width="1e200" height="1e200"/><rect x="1e200" width="1e200" height="1e200" fill="#c00"/>',
          "a huge finite arc": '<path d="M0 0A1e308 1e308 0 0 0 10 10L0 10z"/><rect width="5" height="5"/>',
          "a tangent at 90 degrees": '<rect width="9" height="9" transform="skewX(90)"/><rect x="20" width="9" height="9"/>'}
got = {k: verdict(v) for k, v in {**BROKEN, **EITHER}.items()}
if any(got[k] != "refused" for k in BROKEN) or any(got[k] not in ("ok", "refused") for k in EITHER):
    print("  broken files:", got)
checks["broken files end as a MarkError, never as another exception: " + ", ".join(BROKEN)] = all(got[k] == "refused" for k in BROKEN)
checks["…and what is only odd is read or refused, never a crash: " + ", ".join(EITHER)] = all(got[k] in ("ok", "refused") for k in EITHER)
checks["color() itself never raises: an infinite or missing channel is no colour"] = ok(lambda: (
    M.color("rgb(1e999,0,0)") is None and M.color("rgb(nan,0,0)") is None and M.color("rgb(1,2)") is None and M.color("rgb(10%, 20%, 30%)") == "#1a334d"))

# encodings (L8): the text is decoded here and the entity rule reads the decoded text
ENT = '<!DOCTYPE svg [<!ENTITY a "M0 0h9v9h-9z">]><svg xmlns="http://www.w3.org/2000/svg"><path d="&a;"/></svg>'
PLAIN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><title>Café</title><rect width="90" height="40"/><circle cx="150" cy="50" r="40"/></svg>'
(D / "ent16.svg").write_bytes(('<?xml version="1.0" encoding="UTF-16"?>' + ENT).encode("utf-16"))
(D / "ent16le.svg").write_bytes(ENT.encode("utf-16-le"))
(D / "u8.svg").write_text(PLAIN, encoding="utf-8")
(D / "u8bom.svg").write_bytes(b"\xef\xbb\xbf" + PLAIN.encode("utf-8"))
(D / "u16.svg").write_bytes(('<?xml version="1.0" encoding="UTF-16"?>' + PLAIN).encode("utf-16"))
(D / "u16be.svg").write_bytes(('<?xml version="1.0" encoding="utf-16"?>' + PLAIN).encode("utf-16-be"))
(D / "l1.svg").write_bytes(('<?xml version="1.0" encoding="ISO-8859-1"?>' + PLAIN).encode("latin-1"))
(D / "junk.svg").write_bytes(PLAIN.encode("utf-8").replace(b"Caf\xc3\xa9", b"Caf\xff\xfe"))
(D / "odd.svg").write_bytes(('<?xml version="1.0" encoding="cp037"?>' + PLAIN).encode("ascii", "replace"))
checks["refused: XML entities in a UTF-16 file too (the rule reads the decoded text, not the bytes)"] = (
    "entities" in _why("ent16.svg") and "no byte-order mark" in _why("ent16le.svg"))
u8 = M.from_svg(D / "u8.svg")["shapes"]
# as a browser decodes an SVG image: UTF-8 whatever the first line says, or UTF-16 with its byte-order mark; nothing else
(D / "l1ascii.svg").write_bytes(('<?xml version="1.0" encoding="ISO-8859-1"?>' + PLAIN.replace("é", "e")).encode("latin-1"))
(D / "u32.svg").write_bytes(b"\xff\xfe\x00\x00" + PLAIN.encode("utf-32-le"))
checks["…while an honest UTF-8, BOM-marked or UTF-16 (with its mark) SVG is read like any other, and so is any first line over plain ASCII"] = ok(lambda: all(
    M.from_svg(D / n)["shapes"] == u8 for n in ("u8bom.svg", "u16.svg", "l1ascii.svg", "odd.svg")) and len(u8) == 2)
checks["…and what a browser shows nothing of is refused, saying so: Latin-1 with an accent, UTF-16 with no byte-order mark, UTF-32, junk"] = (
    "not the UTF-8 text" in _why("l1.svg") and "no byte-order mark" in _why("u16be.svg") and "UTF-32" in _why("u32.svg")
    and "not the UTF-8 text" in _why("junk.svg"))

# self-crossing outlines of any size (L9)
def zigzag(n, ripple, eight=False):
    """A circle — or a figure-eight, which crosses itself at its middle — of n points with a zigzag edge, so that no
    point of it can be simplified away."""
    out = []
    for i in range(n):
        t, r = 2 * math.pi * (i + 0.3) / n, 1 + (ripple if i % 2 else -ripple)      # .3: the crossing is not on a corner
        out.append((r * math.cos(t), r * math.sin(2 * t if eight else t)))
    return out


def polygon(loop):
    return '<polygon points="{}"/>'.format(" ".join(f"{100 + 90 * x:.3f},{50 + 45 * y:.3f}" for x, y in loop))


checks["refused: a self-crossing outline of 2,400 points (past 1,500 it was not looked at)"] = "crosses itself" in why(polygon(zigzag(2400, 0.03, True)))
t0 = time.time()
big = ok(lambda: not M.crosses_itself(zigzag(5000, 0.02)) and M.crosses_itself(zigzag(5000, 0.02, True))
         and len(M.from_svg(svg(polygon(zigzag(4000, 0.02))))["shapes"][0]["o"]) > 7000)
checks["…an honest 4,000-point outline is searched in full and passes, in well under a second or two"] = big and time.time() - t0 < 4

# ── the paint layer, as reviewed: pattern fills, the fill rule, strokes, white parts, relief, clips, see-through parts ──
def mark(body, **kw):
    return M.from_svg(svg(body, **kw))


def tried(body, **kw):
    """The mark, or {} when the drawing is refused or anything else goes wrong — the checks that read it then fail."""
    try:
        return mark(body, **kw)
    except Exception:
        return {}


def holes(m):
    return [len(s["h"]) for s in m["shapes"]]


def fills(m):
    return [s.get("c") for s in m["shapes"]]


def sound(m):
    """What three.js needs of every shape: each hole wholly inside its outline, and no hole inside another hole."""
    for s in m["shapes"]:
        o, hs = pts(s["o"]), [pts(h) for h in s["h"]]
        if not all(M.inside(p, o) for h in hs for p in h) or any(M.inside(h[0], g) for h in hs for g in hs if g is not h):
            return False
    return True


# a picture wrapped in an SVG through a pattern fill (#6)
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
FIGMA = ('<rect {} fill="url(#pattern0_12_34)"/><defs><pattern id="pattern0_12_34" patternContentUnits="objectBoundingBox" width="1" height="1">'
         '<use xlink:href="#image0_12_34" transform="scale(0.005 0.01)"/></pattern><image id="image0_12_34" width="200" height="100" xlink:href="' + PNG + '"/></defs>')
XD = ('<defs><pattern id="pattern" preserveAspectRatio="none" width="100%" height="100%" viewBox="0 0 200 100"><image width="200" height="100" xlink:href="'
      + PNG + '"/></pattern></defs><rect width="200" height="100" fill="url(#pattern)"/>')
WORD = '<path fill="#1d4b2c" d="M110 20h20v40h-20z M140 20h50v40h-50z"/>'
checks["refused: a picture laid into a box through a pattern fill, as Figma exports a pasted image (it was extruded as a blank slab)"] = (
    "pattern" in why(FIGMA.format('width="200" height="100"')))
checks["…Adobe XD's form (the picture inside the pattern), one with a white frame behind it, and one beside real vector letters"] = (
    "pattern" in why(XD) and "pattern" in why('<rect width="200" height="100" fill="white"/>' + FIGMA.format('x="20" y="10" width="160" height="80"'))
    and "pattern" in why(FIGMA.format('width="100" height="100"') + WORD))
checks["…a pattern with no picture in it (hatching, dots) cannot be a solid either; a gradient takes nothing from a pattern its href names (none of it: no stops, no paint)"] = (
    "pattern" in why('<defs><pattern id="h" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="2" height="4"/></pattern></defs><circle cx="50" cy="50" r="40" fill="url(#h)"/>')
    and "no filled shape" in why('<defs><pattern id="h" width="4" height="4"><rect width="2" height="4"/></pattern><linearGradient id="g" xlink:href="#h"/></defs>'
                                 '<circle cx="50" cy="50" r="40" fill="url(#g)"/>'))
GRAD = '<defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/><stop offset="1" stop-color="#00f"/></linearGradient>{}</defs><circle cx="50" cy="50" r="40" fill="url(#g)"/>'
checks["…while a gradient fill is a solid shape, and a logo that only carries an unused or hidden <image> is read"] = ok(lambda: (
    holes(mark(GRAD.format(""))) == [0] and fills(mark(GRAD.format(""))) == ["#800080"]
    and alike(GRAD.format('<image id="tpl" width="9" height="9" xlink:href="x.png"/>') + WORD + '<image display="none" width="9" height="9" xlink:href="x.png"/>',
              GRAD.format("") + WORD)))
checks["a fill that points at nothing paints nothing, as in a browser — unless it names a colour to fall back on"] = ok(lambda: (
    alike('<rect width="50" height="50"/><circle cx="150" cy="50" r="40" fill="url(#gone)"/>', '<rect width="50" height="50"/>')
    and fills(mark('<rect width="50" height="50" fill="#123"/><circle cx="150" cy="50" r="40" fill="url(#gone) #c00"/>')) == ["#112233", "#cc0000"]))

# fill-rule (#7): nonzero is SVG's default — same-direction and overlapping subpaths are ink, not holes
H = '<path {} d="M0 0h20v100h-20z M60 0h20v100h-20z M10 40h60v20h-60z"/>'
SAME = '<path {} d="M0 0h100v100h-100z M30 30h40v40h-40z"/>'       # two loops wound the same way
OTHER = '<path {} d="M0 0h100v100h-100z M30 30v40h40v-40z"/>'     # the inner one wound the other way
checks["fill-rule: an H drawn as two stems and a crossbar running through them is three solid pieces (the bar was a hole in one stem)"] = ok(lambda: (
    holes(mark(H.format(""))) == [0, 0, 0] and alike(H.format(""), '<rect width="20" height="100"/><rect x="60" width="20" height="100"/><rect x="10" y="40" width="60" height="20"/>')))
checks["…a loop inside another wound the same way is ink on ink, not a hole; wound the other way it is the hole it draws"] = ok(lambda: (
    holes(mark(SAME.format(""))) == [0] and holes(mark(OTHER.format(""))) == [1] and alike(SAME.format(""), '<rect width="100" height="100"/>')))
checks["…fill-rule=\"evenodd\" is read from the attribute, a parent group, a style and a class, and then the inner loop is a hole either way round"] = ok(lambda: all(
    holes(mark(b)) == [1] for b in (SAME.format('fill-rule="evenodd"'), '<g fill-rule="evenodd">' + SAME.format("") + "</g>", SAME.format('style="fill-rule:evenodd"'),
                                    "<style>.eo{fill-rule:evenodd}</style>" + SAME.format('class="eo"'), OTHER.format('fill-rule="evenodd"'))))
checks["…a ring with an island, and a bar drawn across a counter: the ring keeps its hole and the bar is a solid of its own"] = ok(lambda: (
    holes(mark('<path d="M0 0h100v100h-100z M20 20v60h60v-60z M40 40h20v20h-20z"/>')) == [1, 0]
    and holes(mark('<path d="M0 0h100v100h-100z M20 20v60h60v-60z M10 45h80v10h-80z"/>')) == [1, 0]))
checks["…an outlined letter A whose crossbar overlaps its legs (how variable fonts and Create Outlines leave lettering) is the two pieces, whole"] = ok(lambda: (
    holes(mark('<path d="M0 100L40 0L60 0L100 100L80 100L50 25L20 100Z M25 60h50v15h-50z"/>')) == [0, 0]))
checks["…refused only where it cannot be done exactly: one outline biting a piece out of another, and an H under even-odd (its overlaps are holes)"] = (
    "cannot be extruded exactly" in why('<path d="M0 0h100v100h-100z M80 30v40h40v-40z"/>') and "even-odd" in why(H.format('fill-rule="evenodd"')))
checks["…outlines that only touch — squares set corner to corner, two boxes sharing an edge, holes that meet at a corner — are read, and proved"] = ok(lambda: (
    holes(mark('<path d="M0 0h20v20h-20z M20 20h20v20h-20z M40 0h20v20h-20z M60 20h20v20h-20z"/>')) == [0, 0, 0, 0]
    and holes(mark('<path d="M0 0h50v50h-50z M50 0h50v50h-50z"/>')) == [0, 0]
    and holes(mark('<path d="M0 0h100v100h-100z M10 10v30h30v-30z M40 40v30h30v-30z M70 70v20h20v-20z"/>')) == [3]
    and sound(mark('<path d="M0 0h100v100h-100z M10 10v30h30v-30z M40 40v30h30v-30z M70 70v20h20v-20z"/>'))))
EBARS = ("M10 10h15v80h-15z", "M10 10h50v15h-50z", "M10 75h50v15h-50z", "M10 42h40v15h-40z")       # a letter E built of four bars, flush at the edges
checks["…bars laid over one another flush at their edges (a letter built of boxes) are those boxes, whole: nothing runs through anything, and it is still read"] = ok(lambda: (
    alike('<path d="{}"/>'.format(" ".join(EBARS)), "".join(f'<path d="{d}"/>' for d in EBARS)) and holes(mark('<path d="M60 50h30v20h-30z M50 50h20v20h-20z"/>')) == [0, 0]))
checks["…refused: a notch cut by a box wound the other way that lies along the edge (walls on one line cannot be extruded), and the same two boxes under even-odd"] = (
    "lies along its edge" in why('<path d="M10 10h60v60h-60z M10 10v20h20v-20z"/>') and "cannot be extruded exactly" in why('<path fill-rule="evenodd" d="M60 50v20h30v-20z M50 50h20v20h-20z"/>'))
checks["…a hole in the overlap of two outlines that run through each other is cut out of both (it was cut from one, and the other filled it)"] = ok(lambda: (
    holes(mark('<path d="M0 0h60v60h-60z M20 20h60v60h-60z M30 30v20h20v-20z M32 32v16h16v-16z"/>')) == [1, 1]
    and holes(mark('<path d="M0 0h60v60h-60z M40 0h60v60h-60z M5 5v20h20v-20z"/>')) == [1, 0]
    and holes(mark('<path d="M0 0h60v60h-60z M20 20h60v60h-60z M30 30v20h20v-20z"/>')) == [0, 0]))
checks["…a box drawn twice, once each way round, beside another is nothing at all — not a hole hung outside the shape next to it"] = ok(lambda: (
    holes(mark('<path d="M40 50v20h10v-20z M10 30h20v30h-20z M30 50v10h30v-10z M30 50h30v10h-30z"/>')) == [0, 0]
    and alike('<path d="M40 50v20h10v-20z M10 30h20v30h-20z M30 50v10h30v-10z M30 50h30v10h-30z"/>', '<rect x="10" y="30" width="20" height="30"/><rect x="40" y="50" width="10" height="20"/>')))
checks["…the same path drawn twice in one element is that shape once, and a class beats a presentation attribute, as in a browser"] = ok(lambda: (
    alike('<path d="M0 0h100v100h-100z M30 30v40h40v-40z M0 0h100v100h-100z M30 30v40h40v-40z"/>', '<path d="M0 0h100v100h-100z M30 30v40h40v-40z"/>')
    and fills(mark('<style>.a{fill:#00f}</style><rect class="a" fill="#f00" width="50" height="50"/>')) == ["#0000ff"]
    and alike('<g fill="none"><rect fill="inherit" width="50" height="50"/></g><rect x="100" width="50" height="50"/>', '<rect x="100" width="50" height="50"/>')))
checks["visibility is handed down and a child may undo it: a visible shape in a hidden group is drawn, hidden text and pictures are not there"] = ok(lambda: (
    alike('<g visibility="hidden"><rect x="100" width="50" height="50" visibility="visible"/><circle cx="20" cy="80" r="10"/><text>Farm</text>'
          '<image width="5" height="5" xlink:href="a.png"/></g><rect width="50" height="50"/>', '<rect x="100" width="50" height="50"/><rect width="50" height="50"/>')
    and "live text" in why('<text visibility="hidden">Farm<tspan visibility="visible">s</tspan></text><rect width="50" height="50"/>')))
THREE = '<rect class="a" width="50" height="50"/><rect id="k" x="60" width="50" height="50"/><circle class="b" cx="150" cy="50" r="20"/>'
checks["the stylesheet: rules for a tag, a class and an id are read; a media query that paints is refused (a dark-mode reader's browser applies it)"] = ok(lambda: (
    fills(mark("<style>rect{fill:#0a0} #k{fill:#00f} circle.b{fill:#c00} *{stroke:none}</style>" + THREE)) == ["#00aa00", "#0000ff", "#cc0000"]
    and "some screens or settings (@media)" in why("<style>/* day */ .a{fill:#f00} @media (prefers-color-scheme:dark){.a{fill:#fff}.b{fill:#00f}}</style>" + THREE)
    and fills(mark("<style>.a{fill:#f00} @media print{.a{font-size:9px}} @keyframes k{to{fill:#fff}}</style>" + THREE)) == ["#ff0000", "#000000", "#000000"]))
checks["…and a selector this cannot apply (a descendant, a pseudo-class) is a refusal when it paints, hides or moves something — never ignored"] = (
    "selector" in why("<style>g .a{fill:#f00}</style>" + THREE) and "selector" in why("<style>rect:first-child{display:none}</style>" + THREE)
    and why("<style>g .a{font-family:Arial} text > tspan{letter-spacing:1px}</style>" + THREE) == "")

# strokes (#8): a painted stroke is never left out without a word
LETTERS4 = '<rect x="70" y="30" width="60" height="40" fill="#14532d"/>'
checks["refused: a ring drawn as a stroke round filled letters (the ring was left out and the letters called their logo)"] = (
    "as strokes" in why('<circle cx="100" cy="50" r="46" fill="none" stroke="#14532d" stroke-width="8"/>' + LETTERS4))
checks["…a rule styled by an Illustrator class, a line icon beside a filled wordmark, and a filled disc with a border in another colour"] = (
    "as strokes" in why('<style>.cls-1{fill:#1d3557;}.cls-4{fill:none;stroke:#e63946;stroke-miterlimit:10;stroke-width:6px;}</style>'
                        '<rect class="cls-1" x="20" y="20" width="60" height="60"/><line class="cls-4" x1="20" y1="95" x2="180" y2="95"/>')
    and "as strokes" in why('<path d="M10 60 L40 15 L70 60" stroke="#0A66C2" stroke-width="8"/>' + LETTERS4, attrs='viewBox="0 0 200 100" fill="none"')
    and "as strokes" in why('<circle cx="100" cy="50" r="40" fill="#ffffff" stroke="#7c2d12" stroke-width="10"/><rect x="90" y="30" width="20" height="40" fill="#7c2d12"/>'))
checks["…a stroke in the shape's own colour wide enough to fatten it is refused; a hairline of it is not worth a refusal"] = (
    "as strokes" in why('<rect x="20" y="20" width="60" height="60" fill="#135" stroke="#113355" stroke-width="8"/>')
    and ok(lambda: alike('<rect x="20" y="20" width="160" height="60" fill="#135" stroke="#113355" stroke-width=".5"/>', '<rect x="20" y="20" width="160" height="60" fill="#135"/>')))
checks["…and what paints no stroke is no reason to refuse: a bare <line>, stroke-width 0, stroke-opacity 0, a stroke on a hidden shape"] = ok(lambda: alike(
    LETTERS4 + '<line x1="0" y1="0" x2="9" y2="9"/><circle cx="30" cy="50" r="10" fill="none" stroke="#000" stroke-width="0"/>'
    '<circle cx="30" cy="50" r="10" fill="none" stroke="#000" stroke-opacity="0"/><circle cx="30" cy="50" r="10" fill="none" stroke="#000" display="none"/>', LETTERS4))

# white and pale parts (#9): never deleted, cut out exactly, refused where they overlap an edge
ICON = '<circle cx="50" cy="50" r="40" fill="#f59e0b"/>'
dark_header = tried(ICON + '<path fill="#ffffff" d="M110 30h30v40h-30z M150 30h30v40h-30z"/>')
checks["a white wordmark beside a coloured icon (a logo made for a dark header) is kept — it used to vanish and the icon alone was their logo"] = ok(lambda: (
    fills(dark_header) == ["#f59e0b", "#ffffff", "#ffffff"] and holes(dark_header) == [0, 0, 0] and dark_header["w"] == 10.0
    and abs(max(x for s in dark_header["shapes"] for x, _ in pts(s["o"])) - 5) < 0.02))
checks["…a pale grey or cream part beside the rest likewise, and a white word with one small red dot keeps the word"] = ok(lambda: (
    fills(mark(ICON + '<path fill="#f0f0f0" d="M110 30h70v40h-70z"/>')) == ["#f59e0b", "#f0f0f0"]
    and fills(mark(ICON + '<path fill="#fef3c7" d="M110 30h70v40h-70z"/>')) == ["#f59e0b", "#fef3c7"]
    and fills(mark('<path fill="#fff" d="M10 30h30v40h-30z M50 30h30v40h-30z M90 30h30v40h-30z"/><circle cx="140" cy="62" r="6" fill="#dc2626"/>')) == ["#ffffff"] * 3 + ["#dc2626"]))
BADGE = '<rect x="4" y="4" width="192" height="92" rx="20" fill="#b91c1c"/>'
BOB = 'd="M30 20h40v60h-40z M40 30{0}h20{1}z M90 20h40v60h-40z M100 30{2}h20{3}z M100 55{2}h20{3}z"'   # two letters, three counters
badge = tried(BADGE + '<path fill="#ffffff" fill-rule="evenodd" ' + BOB.format("v40", "v-40", "v15", "v-15") + "/>")
checks["white lettering on a badge: each letter is a hole in the badge and its counters stay, as islands in the badge's colour — never a hole inside a hole"] = ok(lambda: (
    holes(badge) == [2, 0, 0, 0] and fills(badge) == ["#b91c1c"] * 4 and sound(badge)))
checks["…the same lettering as one nonzero compound path (counters wound the other way) gives the same mark"] = ok(lambda: alike(
    BADGE + '<path fill="#ffffff" fill-rule="evenodd" ' + BOB.format("v40", "v-40", "v15", "v-15") + "/>",
    BADGE + '<path fill="#fff" ' + BOB.format("v40", "v-40", "v15", "v-15") + "/>"))
DISC = '<circle cx="100" cy="50" r="45" fill="#0a5"/>'
checks["refused: a white shape that overhangs the edge of the shape under it (the cut was not made at all), from either side"] = (
    "overlaps the edge" in why(DISC + '<rect x="40" y="42" width="120" height="16" fill="#fff" transform="rotate(-30 100 50)"/>')
    and "overlaps the edge" in why(DISC + '<path fill="#fff" d="M100 42H160V58H100Z"/>')
    and ok(lambda: holes(mark(DISC + '<rect x="70" y="42" width="60" height="16" fill="#fff"/>')) == [1]))
checks["…also where it crosses the edge exactly at its own corners (a white disc centred on a box's corner): no edge runs THROUGH another there, and it is still caught"] = (
    "overlaps the edge" in why('<rect x="60" y="40" width="80" height="40" fill="#123"/><circle cx="60" cy="40" r="20" fill="#fff"/>')
    and "overlaps the edge" in why('<rect x="60" y="40" width="80" height="40" fill="#123"/><path fill="#fff" d="M50 50L60 40L70 50L60 60Z"/>'))
checks["…and two white shapes that cross each other on it (their union is not worked out); one white on another white adds nothing"] = (
    "overlaps the edge" in why(DISC + '<rect x="80" y="45" width="40" height="10" fill="#fff"/><rect x="95" y="30" width="10" height="40" fill="#fff"/>')
    and ok(lambda: alike(DISC + '<rect x="80" y="40" width="40" height="20" fill="#fff"/><rect x="90" y="45" width="10" height="10" fill="#fff"/>',
                         DISC + '<rect x="80" y="40" width="40" height="20" fill="#fff"/>')))
checks["a white backing the plate test misses (a rounded card, a disc behind the emblem) is still not part of the logo"] = ok(lambda: (
    alike('<rect width="200" height="100" rx="16" fill="#fff"/><circle cx="50" cy="50" r="40" fill="#0f766e"/><path fill="#0f766e" d="M110 30h70v40h-70z"/>',
          '<circle cx="50" cy="50" r="40" fill="#0f766e"/><path fill="#0f766e" d="M110 30h70v40h-70z"/>')
    and alike('<circle cx="100" cy="50" r="48" fill="#fff"/><path fill="#b91c1c" d="M100 15l30 70h-60z"/>', '<path fill="#b91c1c" d="M100 15l30 70h-60z"/>')))
RIM = '<circle cx="100" cy="50" r="45" fill="#0a5"/><rect x="68.25" y="18.25" width="63.5" height="63.5" fill="#fff"/>'    # corners 0.1 from the edge
checks["a white shape that keeps clear of the edge under it by a hair (less than the outlines are simplified by) is still cut out, not refused"] = ok(lambda: (
    holes(mark(RIM)) == [1] and sound(mark(RIM))))
dots = tried(DISC + "".join(f'<circle cx="{72 + 8 * (i % 8)}" cy="{22 + 8 * (i // 8)}" r="2.5" fill="#fff"/>' for i in range(64)))
checks["a disc with 64 white dots on it (a halftone, a colander) is the disc with 64 holes"] = ok(lambda: holes(dots) == [64] and sound(dots))
gap = tried('<path fill="#1e3a8a" fill-rule="evenodd" d="M100 5a45 45 0 1 0 .01 0zM100 20a30 30 0 1 0 .01 0z"/><circle cx="100" cy="50" r="10" fill="#fff"/>')
checks["a white dot in a ring's gap is a dot of its own, not a second hole inside the first"] = ok(lambda: holes(gap) == [1, 0] and fills(gap) == ["#1e3a8a", "#ffffff"] and sound(gap))
checks["white is cut through everything under it (two stacked colours), and what a white shape covers whole is not drawn"] = ok(lambda: (
    holes(mark('<circle cx="100" cy="50" r="48" fill="#1e3a8a"/><circle cx="100" cy="50" r="30" fill="#facc15"/><rect x="92" y="42" width="16" height="16" fill="#fff"/>')) == [1, 1]
    and alike('<rect x="10" y="10" width="30" height="30" fill="#c00"/><rect x="5" y="5" width="50" height="50" fill="#fff"/><circle cx="140" cy="50" r="40" fill="#123"/>',
              '<circle cx="140" cy="50" r="40" fill="#123"/>')))

# one colour on another (#10): relief by what a shape sits on, and a stand-in that is not a blank silhouette
aba = tried('<circle cx="100" cy="50" r="48" fill="#1e3a8a"/><circle cx="100" cy="50" r="30" fill="#facc15"/><circle cx="100" cy="50" r="15" fill="#1e3a8a"/>')
checks["a colour painted on another on the first again (a painted counter): each stands on the one under it — the top one used to sink below"] = ok(lambda: (
    aba["shapes"][2]["d"] - aba["shapes"][1]["d"] >= 0.15 and aba["shapes"][1]["d"] - aba["shapes"][0]["d"] >= 0.15))
relief = tried('<circle cx="100" cy="50" r="48" fill="#1e3a8a"/><path fill="#facc15" d="M70 30h20v40h-20z M110 30h20v40h-20z"/>')
checks["lettering in one colour on a badge of another stands proud of it by a step that reads in one material (it was 0.012)"] = ok(lambda: (
    [round(s["d"] - relief["shapes"][0]["d"], 2) >= 0.15 for s in relief["shapes"]] == [False, True, True]))
checks["…and the flat stand-in draws it apart in steel, gold, glass and matte alike: never one blank silhouette"] = ok(lambda: all(
    len(set(re.findall(r'<path d="[^"]*"( fill="[^"]*")?', M.flat_svg(relief, mat, "#f1cf7d")))) == 2 for mat in M.MATERIALS)
    and len(set(re.findall(r'<path d="[^"]*"( fill="[^"]*")?', M.flat_svg(relief, "matte", "#111111")))) == 2)
checks["…shapes that do not overlap, and overlapping ones of one colour, stay on one level (a script wordmark does not stair-step)"] = ok(lambda: (
    max(s["d"] for s in mark('<rect width="60" height="60" fill="#111"/><rect x="100" width="60" height="60" fill="#c33"/>')["shapes"])
    - min(s["d"] for s in mark('<rect width="60" height="60" fill="#111"/><rect x="100" width="60" height="60" fill="#c33"/>')["shapes"]) < 0.02
    and len({s["d"] for s in mark('<rect width="100" height="60" fill="#111"/><rect x="50" y="20" width="100" height="60" fill="#111"/>')["shapes"]}) == 1))
deep = tried("".join(f'<circle cx="100" cy="50" r="{48 - 6 * i}" fill="{"#123456" if i % 2 else "#c9a227"}"/>' for i in range(8)))
checks["…a stack eight colours deep still rises level by level, within a relief the mark can carry"] = ok(lambda: (
    all(b["d"] > a["d"] for a, b in zip(deep["shapes"], deep["shapes"][1:])) and deep["shapes"][-1]["d"] - deep["shapes"][0]["d"] <= 1.0))
checks["…and the page's JSON still carries only o, h, d and c for each shape"] = ok(lambda: (
    all(set(s) <= {"o", "h", "d", "c"} for s in json.loads(M.to_json(relief))["shapes"])))

# clip-path, mask and the viewBox (#12)
ART = '<circle cx="40" cy="40" r="30" fill="#1F6FEB"/><path d="M100 20H190V60H100V20Z" fill="#0B1F3A"/>'
FRAME = '<g clip-path="url(#clip0_12_34)">{}</g><defs><clipPath id="clip0_12_34"><rect width="{}" height="{}" fill="white"/></clipPath></defs>'
checks["a clip that crops nothing changes nothing: Figma's frame wrapper round art that sits inside it, a clip larger than the art"] = ok(lambda: (
    alike(FRAME.format(ART, 200, 100), ART) and alike(FRAME.format(ART, 900, 900), ART)))
checks["refused: what a clip-path cuts through — a sun rising over a bar, art that overflows its frame (the whole circle was drawn)"] = (
    "clipping path" in why('<defs><clipPath id="c"><rect x="0" y="0" width="200" height="60"/></clipPath></defs>'
                           '<circle cx="100" cy="60" r="40" fill="#e0a020" clip-path="url(#c)"/><rect x="20" y="70" width="160" height="20" fill="#203050"/>')
    and "clipping path" in why(FRAME.format('<circle cx="60" cy="50" r="45" fill="#1F6FEB"/><path d="M100 20H190V60H100V20Z" fill="#0B1F3A"/>', 180, 80)))
checks["…Illustrator's two forms of it: a class that carries clip-path over a <use> of the clipping shape, and clip-path in a class on a group"] = (
    "clipping path" in why('<style>.st0{clip-path:url(#SVGID_2_);fill:#F7931E;}</style><g><defs><circle id="SVGID_1_" cx="100" cy="50" r="40"/></defs>'
                           '<clipPath id="SVGID_2_"><use xlink:href="#SVGID_1_" style="overflow:visible;"/></clipPath>'
                           '<rect x="0" y="20" class="st0" width="200" height="15"/><rect x="0" y="45" class="st0" width="200" height="15"/></g>')
    and "clipping path" in why('<defs><style>.cls-1{fill:none;}.cls-2{clip-path:url(#clip-path);}.cls-3{fill:#0f7b6c;}</style><clipPath id="clip-path">'
                               '<circle class="cls-1" cx="100" cy="50" r="40"/></clipPath></defs><g class="cls-2"><polygon class="cls-3" points="0 100 100 5 200 100 0 100"/></g>'))
checks["…a mask (a disc with its centre masked out was drawn solid), and a clip measured in the shape's own box"] = (
    "mask" in why('<defs><mask id="m"><rect width="200" height="100" fill="white"/><circle cx="100" cy="50" r="20" fill="black"/></mask></defs>'
                  '<circle cx="100" cy="50" r="45" fill="#205040" mask="url(#m)"/>')
    and "clipping path" in why('<defs><clipPath id="c" clipPathUnits="objectBoundingBox"><rect width=".5" height="1"/></clipPath></defs><circle cx="100" cy="50" r="45" clip-path="url(#c)"/>'))
CLIPC = '<defs><clipPath id="a2"><circle cx="100" cy="50" r="45"/></clipPath></defs>'
checks["what a clip does exactly is done: a filled box clipped to a shape IS that shape, a part wholly outside its clip is not drawn, a box is cut square"] = ok(lambda: (
    alike(CLIPC + '<g clip-path="url(#a2)"><rect width="200" height="100" fill="#004aad"/></g><rect x="90" y="30" width="20" height="40" fill="#ffffff"/>',
          '<circle cx="100" cy="50" r="45" fill="#004aad"/><rect x="90" y="30" width="20" height="40" fill="#ffffff"/>')
    and alike(CLIPC + ART.replace("<circle", '<circle clip-path="url(#a2)"', 1).replace('cx="40"', 'cx="-300"') + '<rect x="5" y="70" width="50" height="20"/>',
              '<path d="M100 20H190V60H100V20Z" fill="#0B1F3A"/><rect x="5" y="70" width="50" height="20"/>')
    and alike('<defs><clipPath id="c"><rect x="50" y="0" width="100" height="100"/></clipPath></defs><rect x="0" y="20" width="200" height="60" fill="#123" clip-path="url(#c)"/>' + ICON,
              '<rect x="50" y="20" width="100" height="60" fill="#123"/>' + ICON)))
checks["Figma's alpha-mask wrapper (one opaque box the size of the frame) hides nothing and is read through"] = ok(lambda: alike(
    '<mask id="mask0" style="mask-type:alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="200" height="100"><rect width="200" height="100" fill="#D9D9D9"/></mask>'
    '<g mask="url(#mask0)">' + ART + "</g>", ART))
checks["the viewBox is the artboard: a leftover parked off it is not drawn (it shrank the real logo into a corner)"] = ok(lambda: (
    alike('<rect x="10" y="10" width="80" height="80" fill="#203050"/><rect x="400" y="10" width="80" height="80" fill="#c02020"/>',
          '<rect x="10" y="10" width="80" height="80" fill="#203050"/>', attrs='viewBox="0 0 100 100" width="100" height="100"')
    and mark('<path d="M5 5 H25 V25 H5 Z" fill="#7a1f1f"/><path d="M30 5 H55 V25 H30 Z" fill="#7a1f1f"/><path d="M-80 -40 h30 v30 h-30 z" fill="#7a1f1f"/>',
             attrs='width="60mm" height="30mm" viewBox="0 0 60 30"')["w"] == 10.0
    and len(mark('<path d="M5 5 H25 V25 H5 Z" fill="#7a1f1f"/><path d="M30 5 H55 V25 H30 Z" fill="#7a1f1f"/><path d="M-80 -40 h30 v30 h-30 z" fill="#7a1f1f"/>',
                 attrs='width="60mm" height="30mm" viewBox="0 0 60 30"')["shapes"]) == 2))
checks["…a box that bleeds off the artboard is cut at its edge, exactly; any other shape that runs off it is a refusal, not a guess"] = (
    ok(lambda: alike('<rect x="-30" y="-30" width="130" height="160" fill="#123"/>' + '<circle cx="150" cy="50" r="40" fill="#c00"/>',
                     '<rect x="0" y="0" width="100" height="100" fill="#123"/>' + '<circle cx="150" cy="50" r="40" fill="#c00"/>'))
    and "artboard" in why('<circle cx="10" cy="50" r="40" fill="#123"/><circle cx="150" cy="50" r="40" fill="#c00"/>'))
checks["…what runs over the edge by less than a pixel of the mark (400 across) is whole; a pixel or more is cut as a browser cuts it, or refused"] = ok(lambda: (
    mark('<circle cx="100" cy="50" r="50.2" fill="#123"/>')["w"] == 6.4
    and "artboard" in why('<circle cx="100" cy="50" r="51" fill="#123"/>')
    # a 5:1 wordmark whose dot runs 7 units below an 80-unit artboard (2% of the long side used to let it through)
    and "artboard" in why('<rect x="0" y="10" width="150" height="60" fill="#1e293b"/><circle cx="250" cy="47" r="40" fill="#b91c1c"/>'
                          '<rect x="320" y="10" width="80" height="60" fill="#1e293b"/>', attrs='viewBox="0 0 400 80"')
    and "artboard" in why('<circle cx="100" cy="50" r="40" fill="#1a2b5c"/><circle cx="200" cy="50" r="3.5" fill="#c8102e"/>'
                          '<rect x="10" y="10" width="20" height="20" fill="#c8102e"/>')
    # an upright box is always cut exactly, however little runs over: a rule 3 units above the top is the 1 unit left of it
    and alike('<circle cx="100" cy="55" r="35" fill="#1a2b5c"/><rect x="20" y="-3" width="160" height="4" fill="#c8102e"/>',
              '<circle cx="100" cy="55" r="35" fill="#1a2b5c"/><rect x="20" y="0" width="160" height="1" fill="#c8102e"/>')))
checks["…and the artboard is what the file shows: with a width and height wider than the viewBox, the margins beside it are on show too"] = ok(lambda: (
    len(mark('<rect x="-100" y="20" width="60" height="60" fill="#123"/><circle cx="50" cy="50" r="40" fill="#c00"/>', attrs='width="400" height="100" viewBox="0 0 100 100"')["shapes"]) == 2
    and len(mark('<rect x="-100" y="20" width="60" height="60" fill="#123"/><circle cx="50" cy="50" r="40" fill="#c00"/>', attrs='viewBox="0 0 100 100"')["shapes"]) == 1))

# geometry, as the fourth check read it in Chromium: where a clip sits, what clips nothing, what paints nothing
USED = ('<defs><rect id="d" x="0" y="0" width="80" height="40" fill="#1a2b5c"/><clipPath id="c"><rect x="0" y="0" width="100" height="50"/></clipPath>'
        '<circle id="o" cx="0" cy="0" r="30" fill="#1a2b5c"/><clipPath id="q"><rect x="0" y="0" width="60" height="60"/></clipPath>'
        '<clipPath id="all"><rect x="0" y="0" width="200" height="100"/></clipPath></defs>')
RED = '<rect x="10" y="10" width="40" height="40" fill="#c8102e"/>'
checks["a clip-path or mask on a <use x y> moves with it, as its transform does (a clip that changes nothing hid the art, which was dropped)"] = ok(lambda: (
    alike(USED + '<use href="#d" x="100" y="50" clip-path="url(#c)"/>' + RED, USED + '<use href="#d" x="100" y="50"/>' + RED)
    and alike('<defs><rect id="d" x="-30" y="-30" width="60" height="60" fill="#1a2b5c"/><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="200" height="100">'
              '<rect width="60" height="60" fill="white"/></mask></defs><use href="#d" x="100" y="50" mask="url(#m)"/><circle cx="30" cy="70" r="15" fill="#c8102e"/>',
              '<rect x="100" y="50" width="30" height="30" fill="#1a2b5c"/><circle cx="30" cy="70" r="15" fill="#c8102e"/>')
    and "clipping path" in why(USED + '<use href="#o" x="100" y="50" clip-path="url(#all)"/>')            # (a quarter of the disc shows)
    and "clipping path" in why(USED + '<use href="#o" x="100" y="50" clip-path="url(#q)"/>' + RED)))
checks["a clip-path or mask on the outermost <svg> is refused: a browser applies it in the pixels of the size the file is shown at"] = (
    "outermost <svg>" in why('<clipPath id="c"><rect width="100" height="100"/></clipPath><circle cx="50" cy="50" r="30" fill="#1a2b5c"/>'
                             '<circle cx="150" cy="50" r="30" fill="#c8102e"/>', attrs='viewBox="0 0 200 100" clip-path="url(#c)"')
    and "outermost <svg>" in why('<mask id="m"><rect width="200" height="100" fill="#fff"/></mask>' + ICON, attrs='viewBox="0 0 200 100" style="mask:url(#m)"'))
DOT = '<circle cx="100" cy="50" r="40" fill="#1a2b5c"{}/>'
checks["a clip-path or mask that points at nothing a browser can clip with clips nothing, as there; so does a clip in the box of what it clips that holds all of it"] = ok(lambda: all(
    alike(DOT.format(a), DOT.format("")) for a in (' clip-path="url(#nope)"', ' mask="url(#nope)"', ' style="clip-path:url(#nope)"', ' style="-webkit-mask-image:url(#nope)"'))
    and alike('<rect id="r" width="50" height="50" fill="#c8102e"/>' + DOT.format(' clip-path="url(#r)"'), '<rect id="r" width="50" height="50" fill="#c8102e"/>' + DOT.format(""))
    and alike('<clipPath id="c" clipPathUnits="objectBoundingBox"><rect width="1" height="1"/></clipPath>' + DOT.format(' clip-path="url(#c)"'), DOT.format(""))
    and alike('<clipPath id="c" clipPathUnits="objectBoundingBox"><rect x="-1" y="-1" width="3" height="3"/></clipPath>' + DOT.format(' clip-path="url(#c)"'), DOT.format("")))
checks["a gradient takes its stops from another gradient its href names, never from a pattern: one with its own stops that points at a pattern is that gradient"] = ok(lambda: alike(
    '<defs><pattern id="p" width="10" height="10" patternUnits="userSpaceOnUse"><rect width="5" height="5" fill="#1a2b5c"/></pattern><linearGradient id="g" href="#p">'
    '<stop offset="0" stop-color="#1a2b5c"/><stop offset="1" stop-color="#c8102e"/></linearGradient></defs><rect x="10" y="10" width="180" height="80" fill="url(#g)"/>',
    '<defs><linearGradient id="g"><stop offset="0" stop-color="#1a2b5c"/><stop offset="1" stop-color="#c8102e"/></linearGradient></defs>'
    '<rect x="10" y="10" width="180" height="80" fill="url(#g)"/>'))
checks["an outline of no area paints nothing and takes no room: a leftover guide line drawn as a path no longer pushes the logo off-centre"] = ok(lambda: (
    alike('<rect x="0" y="20" width="100" height="60" fill="#1e293b"/><circle cx="160" cy="50" r="30" fill="#b91c1c"/><path d="M0 50L300 50L150 50"/>',
          '<rect x="0" y="20" width="100" height="60" fill="#1e293b"/><circle cx="160" cy="50" r="30" fill="#b91c1c"/>', attrs='viewBox="0 0 300 100"')
    and alike('<rect width="10" height="10" fill="#fff"/><path d="M0 5h10h5" fill="#0e7490"/>', '<rect width="10" height="10" fill="#fff"/>', attrs='viewBox="0 0 100 100"')
    and "strokes" in why('<rect width="100" height="60" fill="#1e293b"/><path d="M0 80L300 80L150 80" stroke="#c00" stroke-width="4"/>', attrs='viewBox="0 0 300 100"')))
checks["a speck is a speck by the ink it paints, not its net area: a loop whose two halves, wound opposite ways, cancel is refused, never dropped without a word"] = (
    "touches or runs back over itself" in why('<path fill="#b91c1c" d="M60 120L60 140L80 100L40 140L40 120L80 120Z"/><path fill="#1d4ed8" d="M140 140h80v80h-80z"/>',
                                              attrs='viewBox="0 0 240 240"'))
checks["a full-size box with everything on it in its own colour is no background plate: the mark is the one solid block a browser shows"] = ok(lambda: (
    lambda m: m["w"] == 6.4 and m["h"] == 6.4 and len({s["d"] for s in m["shapes"]}) == 1)(
        mark('<path fill="#7c2d12" d="M100 150L220 150L220 30L100 30Z"/><path fill="#7c2d12" d="M170 100L200 100L200 80L170 80Z"/>', attrs='viewBox="0 0 240 240"')))
STRIPES = "".join(f'<rect x="{10 + 15 * i}" y="40" width="15" height="120" fill="{c}"/>' for i, c in enumerate(
    ("#e11d48", "#f97316", "#f59e0b", "#eab308", "#84cc16", "#22c55e", "#10b981", "#14b8a6", "#06b6d4", "#3b82f6", "#6366f1", "#a855f7")))
TWO = '<path d="M100 10A90 90 0 0 0 100 190Z" fill="#dc2626"/><path d="M100 10A90 90 0 0 1 100 190Z" fill="#2563eb"/>'
toned = lambda m, mat: re.findall(r'<path d="[^"]*"( fill="[^"]*")?', M.flat_svg(m, mat, "#f1cf7d"))  # noqa: E731
checks["colours side by side (twelve touching stripes, a two-tone disc) never share a plane, and the flat stand-in tells each from the one it touches"] = ok(lambda: (
    len({s["d"] for s in mark(STRIPES, attrs='viewBox="0 0 200 200"')["shapes"]}) == 12
    and all(all(a != b for a, b in zip(toned(mark(STRIPES, attrs='viewBox="0 0 200 200"'), mat), toned(mark(STRIPES, attrs='viewBox="0 0 200 200"'), mat)[1:]))
            and len(set(toned(mark(TWO, attrs='viewBox="0 0 200 200"'), mat))) == 2 for mat in M.MATERIALS)
    and "lv" not in M.to_json(mark(STRIPES, attrs='viewBox="0 0 200 200"')) and '"tn"' not in M.to_json(mark(STRIPES, attrs='viewBox="0 0 200 200"'))))
checks["a white bar on a two-colour emblem that crosses only the inner colour's edge is refused in words that say so (not 'the edge of the shape under it')"] = (
    "overlaps the edge of a coloured part under it" in why('<circle cx="100" cy="100" r="90" fill="#15803d"/><circle cx="100" cy="100" r="50" fill="#facc15"/>'
                                                           '<rect x="30" y="92" width="140" height="16" fill="#fff"/>', attrs='viewBox="0 0 200 200"'))
_H, _R = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">', '<rect width="1000" height="1000"/></svg>'
HOSTILE = {   # small files built to make the reader work: each took 4 to 15 s, or crashed, before the work was charged
    "a gradient chain": _H + '<defs><linearGradient id="B" href="#B">' + "<a/>" * 20000 + "</linearGradient>"
    + "".join(f'<linearGradient id="g{i}" href="#B"/>' for i in range(800)) + "</defs>" + "".join(f'<path fill="url(#g{i})" d="M0 0h1v1z"/>' for i in range(800)) + _R,
    "a mask with 20,000 children": _H + '<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="10" height="10">' + "<desc/>" * 20000
    + '<rect width="10" height="10" fill="#fff"/></mask>' + '<g mask="url(#m)"/>' * 1000 + _R,
    "9,000 nested texts": _H + "<defs>" + "".join(f'<text id="t{i}">' for i in range(9000)) + "</text>" * 9000 + "</defs>"
    + "".join(f'<use href="#t{i}"/>' for i in range(9000)) + _R,
    "100 clips that meet": _H + "<defs>" + "".join(f'<clipPath id="c{i}"><path d="M0 0L{50 + i}.000 0L{i} 900Z"/></clipPath>' for i in range(100)) + "</defs>"
    + "".join(f'<rect clip-path="url(#c{i})" width="1000" height="1000"/>' for i in range(100)) + "</svg>",
    "100,000 open braces": _H + "<style>" + "{" * 100000 + "</style>" + _R,
    "a rule of 60,000 declarations": _H + "<style>rect{" + "fill:red;" * 60000 + "}</style>" + "<rect/>" * 300 + _R}


def _timed(body):
    t = time.time()
    try:
        M.from_bytes(body.encode(), "logo.svg")
    except M.MarkError:
        pass
    return time.time() - t
checks["the work a file makes is charged where it is done (a gradient's href chain, a mask's children, nested text, clips that meet, a stylesheet): each is read or refused in a second or two"] = ok(lambda: all(
    _timed(b) < 3 for b in HOSTILE.values()))
t0 = time.time()
checks["url( followed by 60,000 spaces is read in one pass, not backtracked over for seconds; one left open where a style ends is closed there, as a browser closes it"] = (
    "colour written in a form" in why('<rect width="10" height="10" fill="url(' + " " * 60000 + 'x"/>') and time.time() - t0 < 1
    and "colour written in a form" in why('<rect width="100" height="100" style="fill:url(     x"/><rect x="120" width="50" height="50"/>'))

# partial transparency (L10): a shadow or a tint is not a solid part
SHADOW = '<rect x="60" y="10" width="80" height="70" fill="#c00"/><ellipse cx="100" cy="88" rx="80" ry="8" fill="#000" {}/>'
checks["refused: a part that is partly see-through — a 12% drop shadow was extruded as a solid slab wider than the logo"] = (
    "see-through" in why(SHADOW.format('fill-opacity="0.12"')) and "see-through" in why(SHADOW.format('opacity="50%"'))
    and "see-through" in why(SHADOW.replace('fill="#000"', 'fill="rgba(0,0,0,.3)"').format("")) and "see-through" in why(SHADOW.replace('fill="#000"', 'fill="#0000004d"').format("")))
checks["…opacity multiplies down the tree (a child's opacity=\"1\" does not undo its group's), and a gradient that fades to nothing is see-through too"] = (
    "see-through" in why('<g opacity=".4"><rect width="50" height="50" opacity="1"/></g><rect x="100" width="50" height="50"/>')
    and "see-through" in why('<defs><linearGradient id="g"><stop offset="0" stop-color="#fff" stop-opacity=".6"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
                             '<rect width="100" height="100" fill="#123"/><rect width="100" height="50" fill="url(#g)"/>')
    and "see-through" in why('<defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
                             '<rect width="100" height="100" fill="#123"/><rect width="100" height="50" fill="url(#g)" opacity=".25"/>'))
checks["…what is wholly transparent is simply not there (rgba(0,0,0,0) was solid black), and 99% opaque is solid"] = ok(lambda: (
    alike(SHADOW.replace('fill="#000"', 'fill="rgba(0,0,0,0)"').format(""), '<rect x="60" y="10" width="80" height="70" fill="#c00"/>')
    and alike(SHADOW.replace('fill="#000"', 'fill="#00000000"').format(""), '<rect x="60" y="10" width="80" height="70" fill="#c00"/>')
    and alike('<g opacity="0">' + SHADOW.format('stroke="#000"') + "</g>" + ICON, ICON)
    and alike(SHADOW.format('opacity=".99"'), SHADOW.format(""))))


# …and the new reading refuses in its own words: nothing below reaches from_bytes' catch-all ("could not be read")
def own_words(body, attrs='viewBox="0 0 200 100"'):
    try:
        M._mark(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {attrs}>{body}</svg>'.encode(), "logo.svg")
    except M.MarkError:
        return True
    except Exception:
        return False
    return True


ODD = ['<rect width="9" height="9" stroke="#000" stroke-width="5%"/>', '<rect width="9" height="9" opacity="x"/>', '<rect width="9" height="9" fill="rgba(0,0,0,x)"/>',
       '<rect width="9" height="9" clip-path="url(#gone)"/>', '<rect width="9" height="9" clip-path="circle(40%)"/>', '<rect width="9" height="9" mask="url(#gone)"/>',
       '<defs><clipPath id="c"><g><rect width="5" height="5"/></g></clipPath></defs><rect width="9" height="9" clip-path="url(#c)"/>',
       '<defs><clipPath id="c"><text>Farm</text></clipPath></defs><rect width="9" height="9" clip-path="url(#c)"/>',
       '<defs><clipPath id="c"/></defs><rect width="9" height="9" clip-path="url(#c)"/><rect x="20" width="9" height="9"/>',
       '<defs><mask id="m" maskUnits="userSpaceOnUse" width="0" height="5"><rect width="9" height="9" fill="#fff"/></mask></defs><rect width="9" height="9" mask="url(#m)"/>',
       '<defs><linearGradient id="a" xlink:href="#b"/><linearGradient id="b" xlink:href="#a"/></defs><rect width="9" height="9" fill="url(#a)"/><rect x="20" width="9" height="9"/>',
       '<rect width="9" height="9" stroke="url(#gone) #c00" stroke-width="1e999"/>', '<path d="M0 0h9v9h-9z M0 0h9v9h-9z M0 0h9v9h-9z" fill-rule="evenodd"/>']
checks["the paint layer refuses in its own words — odd opacities, clips, masks and paints, and a viewBox no float can square, never reach the catch-all"] = (
    all(own_words(b) for b in ODD) and all(own_words(b, 'viewBox="0 0 1e200 1e200"') for b in ODD)
    and "clipping path" in why(ODD[4]) and "mask" in why(ODD[9]) and "opacity" in why(ODD[1]))

# ── what a file may say, as the third check read it in Chromium: the grammar, the cascade, paint this cannot name ──
def why_bytes(data):
    try:
        M.from_bytes(data, "logo.svg")
    except M.MarkError as e:
        return str(e)
    return ""


SQ ='<rect x="120" y="20" width="60" height="60" fill="#1d4ed8"/>'
checks["path data with a comma the grammar does not allow is refused — after Z, doubled, after a command letter, before the first command"] = (
    all("comma" in why(f'<path d="{d}"/>' + SQ) for d in ("M10 10h80v80h-80z,M110 10h80v80h-80z", "M10 10h80v80,,h-80z", "M10 10L,90 10L90 90z",
                                                          ",M10 10h80v80h-80z", "M,10 10h80v80h-80z"))
    and ok(lambda: alike('<path d="M10 10 , 90 10,90 90 L10 90,"/>' + SQ, '<path d="M10 10L90 10L90 90L10 90z"/>' + SQ)))
checks["…a number ending in a dot ('80.', '5.e1') and a space before a unit ('96 px') are no numbers to a browser: refused, never read as 80, 50, 96"] = (
    "no command" in why('<path d="M10 10H80.V90H10Z"/>' + SQ) and "length" in why('<rect width="60" height="80."/>' + SQ)
    and "length" in why('<rect width="5.e1" height="60"/>' + SQ) and "length" in why('<rect width="96 px" height="60"/>' + SQ)
    and "transform" in why('<rect width="60" height="60" transform="translate(10.)"/>' + SQ)
    and "in pairs" in why('<polygon points="0,0 10.,0 10,10"/>' + SQ) and "in pairs" in why('<polygon points="0,0 60,0 60,60,"/>' + SQ)
    and "transform" in why('<rect width="60" height="60" transform="translate(100,,50)"/>' + SQ))
checks["a viewBox a browser cannot read ('0 0 100', NaN, a doubled comma, a negative size) is ignored as there — the drawing is placed by its width and height"] = ok(lambda: all(
    alike('<rect width="60" height="30"/><circle cx="150" cy="50" r="40"/>', '<rect width="60" height="30"/><circle cx="150" cy="50" r="40"/>',
          attrs=f'viewBox="{vb}" width="200" height="100"') for vb in ("0 0 100", "0 0 NaN 100", "0,,0,200,100", "0 0 -200 100"))
    and alike('<rect width="60" height="30"/>', '<rect width="60" height="30"/>', attrs='viewBox="0 0 100" width="200" height="100"')
    and "no size" in why('<rect width="60" height="30"/>', attrs='viewBox="0 0 0 100" width="200" height="100"')
    and "0 or less" in why('<rect width="60" height="30"/>', attrs='viewBox="0 0 200 100" width="-10" height="0"'))
checks["geometry set in CSS (width, r, d in a style or a rule), which a browser uses over the attribute, is refused — never read off the attribute"] = (
    all("styles a part with" in why(b + SQ) for b in ('<style>#b{width:40px;height:40px}</style><rect id="b" width="100" height="100"/>',
                                                       '<circle cx="50" cy="50" r="10" style="r:40"/>', '<rect width="100" height="100" style="width:50px"/>',
                                                       '<path d="M0 0h9v9z" style="d:path(\'M0 0h90v90z\')"/>')))
(D / "bare.svg").write_text('<svg viewBox="0 0 200 100"><rect width="60" height="30"/></svg>')
checks["a file a browser shows nothing of is refused with that reason: no SVG namespace on its <svg>; and a part in another namespace is not drawn"] = (
    "no xmlns" in _why("bare.svg")
    and ok(lambda: alike('<f:rect xmlns:f="urn:x" width="200" height="100"/><rect x="10" width="60" height="30"/>', '<rect x="10" width="60" height="30"/>')))
CSQ = '<rect width="200" height="100" fill="#222"/><path {} d="M80 30h40v40h-40z"/>'
checks["the CSS cascade as a browser settles it: the rule written later wins over the class written later, specificity over order, !important over a style=\"\""] = ok(lambda: all(
    fills(mark(b)) == ["#ff0000"] for b in (                    # (red on the dark plate: as drawn, not a white hole in it)
        '<style>.b{fill:#fff}.a{fill:#f00}</style>' + CSQ.format('class="a b"'),
        '<style>path.a{fill:#f00}.b{fill:#fff}</style>' + CSQ.format('class="a b"'),
        '<style>.a{fill:#f00 !important}</style>' + CSQ.format('class="a" style="fill:#fff"'),
        '<style>#p{fill:#fff}.a.b{fill:#00f}</style><style>.a{fill:#fff !important} .b{fill:#f00 ! important}</style>' + CSQ.format('id="p" class="a b"'),
        '<style>.a{fill:#fff !important}</style>' + CSQ.format('class="a" style="fill:#f00 !important"'),
        '<style>path{fill:#fff;fill:#zzz}</style><style>RECT{fill:#fff}</style>' + CSQ.format('fill="#f00" style="fill:#f00"'))))
checks["…the fill rule and a painted stroke follow it too: the later of two equal rules holds (a ring was left out without a word, a hole flipped)"] = (
    "as strokes" in why('<style>.a{stroke:none} .b{stroke:#b91c1c;stroke-width:8}</style><circle class="b a" cx="50" cy="50" r="40" fill="none"/>' + SQ)
    and ok(lambda: holes(mark('<style>.a{fill-rule:evenodd} .b{fill-rule:nonzero}</style><path class="b a" d="M10 10h80v80h-80z M30 30h40v40h-40z"/>')) == [0]
           and holes(mark('<style>.a{fill-rule:evenodd !important}</style><path class="a" style="fill-rule:nonzero" d="M10 10h80v80h-80z M30 30h40v40h-40z"/>')) == [1]))
checks["…and a rule this cannot apply exactly is refused when it paints — an attribute or pseudo selector, :not(), @supports, @import, a nested rule, <style media>"] = (
    all("cannot be told exactly" in why(f"<style>{c}</style>" + THREE) for c in (
        "rect[width]{fill:#f00}", ".a:hover{fill:#f00}", "rect:not(.a){fill:#f00}", "@supports (display:grid){.a{fill:#f00}}",
        "@import url(x.css); .a{fill:#f00}", ".a{fill:#f00; .b{fill:#00f}}", "@layer x{.a{fill:#f00}}"))
    and "some screens" in why('<style media="(min-width:1px)">.a{fill:#f00}</style>' + THREE)
    and ok(lambda: fills(mark('<style media="print">.a{font-size:9px}</style><style>.a.b{fill:#f00}</style>' + THREE)) == ["#000000"] * 3)
    and ok(lambda: fills(mark('<style>.a.b{fill:#f00}</style>' + THREE.replace('class="a"', 'class="a b"'))) == ["#ff0000", "#000000", "#000000"]))
checks["a value a browser drops as invalid is as if never written: a negative stroke-width keeps the stroke (it is still refused), a bogus fill rule inherits"] = (
    "as strokes" in why('<g stroke-width="8"><circle cx="50" cy="50" r="40" fill="none" stroke="#b91c1c" stroke-width="-4"/></g>' + SQ)
    and "as strokes" in why('<circle cx="50" cy="50" r="40" fill="none" stroke="#b91c1c" style="stroke-width:-4px"/>' + SQ)
    and ok(lambda: all(holes(mark(f'<g fill-rule="evenodd"><path {a} d="M10 10h80v80h-80z M30 30h40v40h-40z"/></g>')) == [1]
                       for a in ('fill-rule="bogus"', 'style="fill-rule:unset"', 'style="fill-rule:inherit"', 'fill-rule="nonzero !important" style="fill-rule:x"')))
    and ok(lambda: all(holes(mark(f'<g fill-rule="evenodd"><path {a} d="M10 10h80v80h-80z M30 30h40v40h-40z"/></g>')) == [0]
                       for a in ('style="fill-rule:initial"', 'fill-rule="initial"'))))
PALE = '<ellipse cx="100" cy="92" rx="80" ry="6" {}/><rect x="60" y="10" width="80" height="70" fill="#dc2626"/>'
checks["paint this does not model is refused, never drawn as if it were not there: a filter (on the shape or a group round it), a blend mode, markers, an outline, a background"] = (
    all("styles a part with" in why(PALE.format(a)) for a in (
        'style="filter:opacity(12%)"', 'filter="url(#f)"', 'style="mix-blend-mode:multiply"', 'marker-end="url(#m)"',
        'style="outline:4px solid #00f"', 'style="color-scheme:dark"'))
    and "styles a part with filter" in why('<g filter="url(#f)">' + PALE.format('fill="#000"') + "</g>")
    and "styles a part with background" in why(SQ, attrs='viewBox="0 0 200 100" style="background:#00f"')
    and ok(lambda: alike(PALE.format('fill="#111" filter="none" mix-blend-mode="multiply" style="mix-blend-mode:normal;isolation:isolate;clip:rect(0,0,0,0)"'),
                         PALE.format('fill="#111"'))))
checks["…and so is a colour it cannot name or whose alpha it cannot read: oklch(), hwb(), color-mix(), a system colour, var(), and currentColor at 12%"] = (
    all("cannot be told exactly" in why(PALE.format(f'style="fill:{c}"')) for c in (
        "oklch(0 0 0 / .12)", "hwb(0 0% 100% / .12)", "color-mix(in srgb, black 12%, transparent)", "CanvasText", "#zzz", "context-fill"))
    and "value worked out by the browser" in why(PALE.format('style="--k:#000;fill:var(--k)"'))
    and "see-through" in why('<g style="color:rgba(0,0,0,.12)">' + PALE.format('fill="currentColor"') + "</g>"))
INK = ("fill:#c00;fill-opacity:1;fill-rule:nonzero;stroke:none;stroke-width:0.26;stroke-linecap:butt;stroke-linejoin:miter;stroke-opacity:1;"
       "font-variation-settings:normal;opacity:1;vector-effect:none;stop-color:#000;stop-opacity:1;-inkscape-stroke:none;paint-order:normal;"
       "marker:none;color:#000;overflow:visible;isolation:auto;mix-blend-mode:normal;solid-color:#000;shape-rendering:auto;display:inline;"
       "enable-background:accumulate;filter-blend-mode:normal;filter-gaussianBlur-deviation:0;visibility:visible;stroke-dasharray:none")
checks["…while what real exports write that changes nothing is read: Inkscape's long style=\"\", Illustrator's enable-background, fill=\"\" (the parent's)"] = ok(lambda: (
    fills(mark(f'<rect width="60" height="60" style="{INK}"/>' + SQ, attrs='viewBox="0 0 200 100" style="enable-background:new 0 0 200 100"'))
    == ["#cc0000", "#1d4ed8"] and fills(mark('<g fill="#00f"><rect width="60" height="60" fill=""/></g>' + SQ)) == ["#0000ff", "#1d4ed8"]))
checks["refused: an animated file (<animate>, <set>), and one that pulls in a stylesheet of its own (<?xml-stylesheet?>)"] = (
    "animated" in why('<rect width="60" height="60" fill="#c00"><set attributeName="fill" to="#00f"/></rect>')
    and "animated" in why('<rect width="60" height="60"/><animateTransform attributeName="transform" type="rotate" to="90"/>')
    and "stylesheet of its own" in why_bytes(b'<?xml-stylesheet type="text/css" href="x.css"?>' + LOGO_BYTES))
checks["currentColor is the color the part has (handed down, or black): it is that colour, so two stacked in two colours stand one on the other"] = ok(lambda: (
    fills(mark('<g style="color:#16a34a"><circle cx="50" cy="50" r="40" fill="currentColor"/></g>' + SQ)) == ["#16a34a", "#1d4ed8"]
    and fills(mark('<circle cx="50" cy="50" r="40" fill="currentColor"/>' + SQ)) == ["#000000", "#1d4ed8"]
    and fills(mark('<g color="#16a34a" fill="currentColor"><circle cx="50" cy="50" r="40" color="#ca8a04"/></g>' + SQ)) == ["#ca8a04", "#1d4ed8"]
    and [s.get("lv", 0) for s in mark('<g fill="currentColor"><circle color="#1e3a8a" cx="50" cy="50" r="45"/><circle color="#facc15" cx="50" cy="50" r="20"/></g>')["shapes"]] == [0, 1]))
GG = ('<defs><linearGradient id="a"><stop offset="0" stop-color="#1e3a8a"/><stop offset="1" stop-color="#3b82f6"/></linearGradient>'
      '<radialGradient id="b"><stop offset="0" stop-color="#f97316"/><stop offset="1" stop-color="currentColor" style="color:#ea580c"/></radialGradient></defs>'
      '<circle cx="50" cy="50" r="45" fill="url(#a)"/><circle cx="50" cy="50" r="20" fill="url(#b)"/>')
checks["two gradients are two paints: the one on the other stands on it, and with own colours each is drawn in its own mean colour — never the brand colour"] = ok(lambda: (
    [s.get("lv", 0) for s in mark(GG)["shapes"]] == [0, 1] and fills(mark(GG)) == ["#2c5ec0", "#f26611"]
    and 'fill="#2c5ec0"' in M.flat_svg(mark(GG), "matte", "#ff00ff", True) and "#ff00ff" not in M.flat_svg(mark(GG), "matte", "#ff00ff", True).split(">", 1)[1]))
checks["…and a stroke in another gradient round a gradient fill is a stroke in another colour (it was 'the same colour': both read as none)"] = (
    "as strokes" in why(GG.replace('fill="url(#b)"', 'fill="url(#b)" stroke="url(#a)" stroke-width=".1"'))
    and ok(lambda: alike(GG.replace('r="20" fill="url(#b)"', 'r="20" fill="url(#b)" stroke="url(#b)" stroke-width=".1"'), GG)))


# ── the flat stand-in and the JSON ────────────────────────────────────────────
for mat in M.MATERIALS:
    ET.fromstring(M.flat_svg(seal, mat, "#f1cf7d"))               # well-formed, or this raises
flat_own = M.flat_svg(lg, "matte", "#f1cf7d", True)
checks["flat_svg is well-formed for every material; metals get a gradient, matte/glass the brand colour"] = (
    "linearGradient" in M.flat_svg(seal, "gold", "#f1cf7d") and 'fill="#f1cf7d"' in M.flat_svg(seal, "matte", "#f1cf7d")
    and "fill-opacity" in M.flat_svg(seal, "glass", "#f1cf7d") and "linearGradient" not in M.flat_svg(seal, "matte", "#f1cf7d"))
checks["…with own colours each shape keeps its fill"] = flat_own.count('fill="#1b4d3e"') == 2
js = M.to_json(seal)
checks["to_json: compact, only what the runtime reads, and safe inside a <script>"] = (
    set(json.loads(js)) == {"w", "h", "bevel", "shapes"} and "</" not in js and len(js) < 9000)
checks["…and never '[[' or ']]' — the placeholder marks every check hunts for (a seal's holes are lists of lists)"] = (
    "[[" not in js and "]]" not in js and "[[" not in M.to_json(lg) and json.loads(M.to_json(lg))["shapes"][0]["h"])
bow = M.from_svg(svg('<rect width="100" height="60" fill="#111"/><rect x="50" y="20" width="100" height="60" fill="#c33"/>'))
checks["overlapping shapes of two colours: the later one stands on the earlier by a step the eye can read, so their faces never share a plane"] = (
    len(bow["shapes"]) == 2 and 0.15 <= bow["shapes"][1]["d"] - bow["shapes"][0]["d"] <= 0.3)
checks["refused: an outline that crosses itself (a figure-eight drawn as one loop)"] = refused(
    '<path d="M0 0 L100 60 L100 0 L0 60 Z"/>', "crosses itself")
checks["crosses_itself: a bow-tie does, a square and a C do not"] = (
    M.crosses_itself([(0, 0), (10, 6), (10, 0), (0, 6)]) and not M.crosses_itself([(0, 0), (10, 0), (10, 10), (0, 10)])
    and not M.crosses_itself([(0, 0), (10, 0), (10, 3), (3, 3), (3, 7), (10, 7), (10, 10), (0, 10)]))

# ── build_demo.py: the mark in every hero ─────────────────────────────────────
def jpg(path, w, h, salt=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + bytes(9)
    com = b"\xff\xfe" + struct.pack(">H", len(salt) + 2) + salt if salt else b""
    sof = b"\xff\xc0" + struct.pack(">HBHH", 17, 8, h, w) + bytes(12)
    path.write_bytes(b"\xff\xd8" + app0 + com + sof + b"\xff\xd9")


def folder(name, hero=(1600, 1000)):
    d = ROOT / "clients" / name
    if d.exists():
        shutil.rmtree(d)
    if hero:
        jpg(d / "img/hero.jpg", *hero, salt=f"{name}/hero".encode())
    for n in ("a", "b"):
        jpg(d / f"img/{n}.jpg", 1200, 900, salt=f"{name}/{n}".encode())
    for f in sorted((d / "img").glob("*.*")):
        PS.record(d / "img", f.name, f"{SITE}/uploads/{f.name}", SITE + "/gallery")
    return d


BASE = {
    "name": "Blue Oak Farm", "place": "Fairview, California", "website": SITE, "fonts": "fraunces-karla",
    "palette": {"dark": "#2b1d17", "accent": "#a4512b", "highlight": "#f1cf7d"},
    "hero": {"image": "img/hero.jpg", "alt": "The orchard at dusk", "lines": ["Apples since 1972."], "buttons": [{"label": "Visit", "href": "#visit"}]},
    "sections": [
        {"type": "story", "id": "story", "heading": "Three generations", "paragraphs": ["We planted in 1972 and have picked every autumn since."],
         "images": [{"src": "img/a.jpg", "alt": "Rows of trees"}, {"src": "img/b.jpg", "alt": "A crate of apples"}]},
        {"type": "visit", "id": "visit", "heading": "Come by", "address": "2100 Elm Road\nFairview, CA 95000", "phone": "(530) 555-0142"}]}
LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 150"><path fill="#2f6b3a" d="M75 10 C120 10 140 45 140 75 C140 110 110 140 75 140 '
        'C40 140 10 110 10 75 C10 45 30 10 75 10 Z M75 35 C55 35 35 52 35 75 C35 98 55 115 75 115 C95 115 115 98 115 75 C115 52 95 35 75 35 Z"/>'
        '<rect fill="#7a4a22" x="165" y="120" width="80" height="8" rx="4"/><path fill="#2f6b3a" d="M165 40 h18 l22 50 l22 -50 h18 v70 h-14 v-48 l-20 48 h-12 l-20 -48 v48 h-14 z"/></svg>')


def run(spec, name):
    d = ROOT / "clients" / name
    (d / "demo.json").write_text(json.dumps(spec))
    rc, sp, page = B.build(d / "demo.json")
    return rc, sp, page


def with_mark(mark, **over):
    s = copy.deepcopy(BASE)
    s.update(over)
    if mark is not None:
        s["hero"]["mark"] = mark
    return s


folder("full")
rc, sp, html = run(BASE, "full")
stage = re.search(r'<div class="mark3d".*?</div>', html, re.S).group(0) if rc == 0 else ""
checks["a photo hero carries the mark out of the flow, on a corner of the hero: the seal with their initials, gold for this type pair"] = (
    rc == 0 and bool(re.search(r'<header class="hero full has3d[^"]*">\s*<img[^>]*>\s*<div class="mark3d"', html))
    and 'data-kind="seal"' in stage and 'data-material="gold"' in stage and 'data-mark3d="3d/logo3d.js"' in stage
    and sp.plan["mark"] == {"kind": "seal", "material": "gold", "label": "BOF", "source": "", "page": "", "seen": "", "wants_logo": False})
checks["…flat at once (inline SVG), the canvas hidden until the 3D one draws, the shapes as JSON in the page"] = (
    stage.count("<svg") == 1 and "<canvas" in stage and " hidden></canvas>" in stage
    and json.loads(re.search(r'<script type="application/json">(.*?)</script>', stage, re.S).group(1))["w"] == 8.6)
checks["…the canvas is no tab stop and has no name until the 3D mark is live; the loader, a module that imports the staged script, gives it both"] = (
    'data-label="The Blue Oak Farm seal in 3D. Drag it, or use the arrow keys, to turn it."' in stage and "tabindex" not in stage
    and "aria-label" not in stage.split("<canvas")[1] and "canvas.tabIndex=0" in html and "stage.dataset.label" in html
    and '<script type="module">' in html and "import('./'+stage.dataset.mark3d)" in html)
checks["…and the loader waits for WebGL 2, the page load and the hero, and skips Save-Data and 2G"] = (
    "getContext('webgl2'" in html and "net.saveData" in html and "2g" in html and "IntersectionObserver" in html and "readyState==='complete'" in html)
checks["no three.js in the page itself, and no request for it in the markup (it is fetched by the loader only)"] = (
    "three.module" not in html and len(html) < 60_000)
folder("type", hero=None)
ty = with_mark(None); ty["hero"].pop("image"); ty["hero"].pop("alt")
rc, sp, html = run(ty, "type")
checks["a type-led hero gets the mark large, beside the type (after the copy in the markup)"] = (
    rc == 0 and 'class="hero type has3d"' in html and html.index('class="copy"') < html.index('class="mark3d"'))
folder("framed", hero=(800, 600))
rc, sp, html = run(with_mark(None, fonts="oswald-inter"), "framed")
checks["a framed hero carries it stamped on the photo's corner (inside the figure); the trades' type pair defaults to steel, in its own display face"] = (
    rc == 0 and 'class="hero framed has3d"' in html and 'data-material="steel"' in html and sp.plan["mark"]["material"] == "steel"
    and bool(re.search(r'<figure[^>]*>\s*<img[^>]*>\s*<div class="mark3d"', html)))
folder("off")
rc, sp, html = run(with_mark(False), "off")
checks["hero.mark: false leaves it out — no stage, no loader, the old hero class"] = (
    rc == 0 and "data-mark3d" not in html and '<script type="module">' not in html and 'class="hero full"' in html and sp.plan["mark"] is None)
rc, sp, html = run(with_mark({"off": True}), "off")
checks["…and so does {\"off\": true}"] = rc == 0 and "data-mark3d" not in html
_on = B.mark3d_on
B.mark3d_on = lambda: False
rc, sp, html = run(BASE, "off")
B.mark3d_on = _on
checks["config demo_build.mark3d: false takes the mark off every new build"] = rc == 0 and "data-mark3d" not in html and B.mark3d_on() is True
import yaml as _yaml
_cfg = (_yaml.safe_load((pathlib.Path(B.__file__).parent / "config.yaml").read_text()).get("demo_build") or {}).get("mark3d", True)
checks["…and the switch reads config.yaml as it stands (a bool; missing means on)"] = _REAL_SWITCH() is bool(_cfg)
folder("opts")
rc, sp, html = run(with_mark({"material": "glass", "initials": "bo", "color": "#3aa"}), "opts")
checks["material, initials and colour can be set: glass, BO, #33aaaa"] = (
    rc == 0 and 'data-material="glass"' in html and 'data-color="#33aaaa"' in html and sp.plan["mark"]["label"] == "BO")
rc, sp, html = run(with_mark({"material": "chrome"}), "opts")
checks["an unknown material is refused, naming the four"] = rc == 2 and any("steel, gold, glass, matte" in e for e in sp.errors)
rc, sp, html = run(with_mark({"colour": "#fff"}), "opts")
checks["a typo in hero.mark warns like any unknown key"] = rc == 0 and any("hero.mark: unknown key 'colour'" in w for w in sp.warnings)

# their own logo: only a vector file of theirs, with its source record
d = folder("logo")
(d / "notes").mkdir(); (d / "notes/logo.svg").write_text(LOGO)
rc, sp, html = run(with_mark({"logo": "notes/logo.svg", "material": "steel"}), "logo")
checks["a logo with no source record is never the mark: a warning and the seal (the ornament never holds the page up)"] = (
    rc == 0 and 'data-kind="seal"' in html and not sp.errors
    and any("hero.mark.logo" in w and "no source record" in w and "seal with their initials is used instead" in w for w in sp.warnings))
PS.record(d / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
rc, sp, html = run(with_mark({"logo": "notes/logo.svg", "material": "steel"}), "logo")
checks["their vector logo, downloaded from their own site: it is the mark, called their logo"] = (
    rc == 0 and 'data-kind="logo"' in html and 'data-label="The Blue Oak Farm logo in 3D.' in html
    and sp.plan["mark"] == {"kind": "logo", "material": "steel", "label": "logo.svg", "source": "notes/logo.svg", "page": SITE + "/",
                            "seen": "header", "wants_logo": True})
rc, sp, html = run(with_mark({"logo": "notes/logo.svg", "material": "matte", "colors": "own"}), "logo")
checks["colors: own — matte in the logo's own colours (data-own, each flat shape its fill)"] = (
    rc == 0 and 'data-own="1"' in html and 'fill="#2f6b3a"' in html and 'fill="#7a4a22"' in html)
rc, sp, html = run(with_mark({"logo": "notes/logo.svg", "material": "gold", "colors": "own"}), "logo")
checks["…a metal keeps its own colour whatever the logo's"] = rc == 0 and "data-own" not in html
(d / "notes/logo.svg").write_text(LOGO.replace("</svg>", "<!-- edited --></svg>"))
rc, sp, html = run(with_mark({"logo": "notes/logo.svg"}), "logo")
checks["a logo file changed since it was downloaded is never the mark: a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and any("changed since it was downloaded" in w and "seal with their initials" in w for w in sp.warnings))
(d / "notes/logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="20">Blue Oak</text></svg>')
PS.record(d / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
rc, sp, html = run(with_mark({"logo": "notes/logo.svg"}), "logo")
checks["a logo that cannot be extruded (live text) is a warning and the seal — the page is not held up"] = (
    rc == 0 and 'data-kind="seal"' in html and any("live text" in w and "seal with their initials is used" in w for w in sp.warnings))
PS.record(d / "img", "a.jpg", SITE + "/uploads/a.jpg", SITE + "/gallery")
(d / "notes/a.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
(d / "img/logo.svg").write_text(LOGO); PS.record(d / "img", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
_in_notes = "must be a file in the client folder's notes/"
for bad, needle in (("notes/a.png", "is not an .svg"), ("https://blueoakfarm.com/logo.svg", _in_notes), ("img/logo.svg", _in_notes),
                    ("../logo/notes/logo.svg", _in_notes), ("notes/none.svg", "does not exist"),
                    ("notes/" + "a" * 300 + ".svg", "does not exist")):
    rc, sp, html = run(with_mark({"logo": bad}), "logo")
    checks[f"hero.mark.logo {bad[:40]}: refused ({needle})"] = rc == 2 and any(needle in e for e in sp.errors)
d2 = folder("stock")
(d2 / "notes").mkdir(); (d2 / "notes/logo.svg").write_text(LOGO.replace("</svg>", "<!-- stock --></svg>"))
PS.record(d2 / "notes", "logo.svg", "https://www.shutterstock.com/image-vector/x.svg", "https://www.shutterstock.com/x")
rc, sp, html = run(with_mark({"logo": "notes/logo.svg"}), "stock")
checks["a logo from a stock site is never theirs: a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and any("hero.mark.logo" in w and "never theirs" in w for w in sp.warnings))

# the plan line the mission reads
def cli(*argv):
    out = io.StringIO()
    sys.argv = ["build_demo.py", *argv]
    with contextlib.redirect_stdout(out):
        rc = B.main()
    return rc, out.getvalue()
folder("cli")
(ROOT / "clients/cli/demo.json").write_text(json.dumps(BASE))
rc, out = cli(str(ROOT / "clients/cli/demo.json"))
checks["the build says which mark it made: MARK 3D seal BOF in gold — never called their logo"] = (
    rc == 0 and "MARK 3D seal BOF in gold — our design element, never called their logo" in out and "fetch_images.py --logo" in out)
_lg_on = B.mark3d_logo_on
B.mark3d_logo_on = lambda: False
rc, out = cli(str(ROOT / "clients/cli/demo.json"))
B.mark3d_logo_on = _lg_on
checks["…and it does not send anyone after a vector logo while their own logo in 3D is switched off"] = (
    rc == 0 and "MARK 3D seal BOF in gold" in out and "fetch_images.py --logo" not in out)
PS.record(d / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
(d / "notes/logo.svg").write_text(LOGO); PS.record(d / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
(d / "demo.json").write_text(json.dumps(with_mark({"logo": "notes/logo.svg"})))
rc, out = cli(str(d / "demo.json"))
checks["…and when it is theirs: MARK 3D their logo (notes/logo.svg) — the email may say \"your logo\""] = (
    rc == 0 and 'MARK 3D their logo (notes/logo.svg, from the header of ' + SITE + '/ [own-site]) in gold — the email may say "your logo"' in out)

# ── fetch_images.py --logo ────────────────────────────────────────────────────
_real_place = FI.logo_place
FI.logo_place = lambda url, final, page: ("header", "")     # these checks are about the file; where it sits on the page has its own below
_real_logo_switch = FI.logo_switch_on
FI.logo_switch_on = lambda: True                            # …and about what --logo says while their own logo may be the mark
def fetch(data, ctype="image/svg+xml", final=None):
    FI.safe_get = lambda url, **kw: (final or url, data, ctype)
    cdir = ROOT / "clients" / "fetch"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            rc = FI.fetch_logo(SITE + "/logo.svg", cdir, SITE + "/")
        except Exception as e:            # a traceback out of --logo is a failed check, not the end of the suite
            rc = type(e).__name__
    return rc, out.getvalue(), cdir
_real_get = FI.safe_get
rc, out, cdir = fetch(LOGO.encode())
rec = PS.load(cdir / "notes").get("logo.svg") or {}
checks["--logo saves their SVG in notes/ (never published) with its source record, and says MARK_OK with the spec line"] = (
    rc == 0 and (cdir / "notes/logo.svg").read_text() == LOGO and rec.get("page") == SITE + "/" and rec.get("url") == SITE + "/logo.svg"
    and "MARK_OK notes/logo.svg" in out and '"hero": {"mark": {"logo": "notes/logo.svg"}}' in out and not (cdir / "img").exists())
rc, out, cdir = fetch(b"\x89PNG\r\n\x1a\n" + b"0" * 2000, "image/png")
checks["--logo refuses a picture (never traced by eye) and saves nothing"] = rc == 2 and "is a picture (.png)" in out and not (cdir / "notes").exists()
rc, out, cdir = fetch(b"<html><body>Not found</body></html>", "text/html")
checks["--logo refuses a page that is not an SVG"] = rc == 2 and "is not an SVG" in out and not (cdir / "notes").exists()
rc, out, cdir = fetch(LOGO.encode(), final="https://www.shutterstock.com/x.svg")
checks["--logo refuses a redirect to a stock source"] = rc == 2 and "never theirs" in out and not (cdir / "notes").exists()
rc, out, cdir = fetch(b'<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">Farm</text></svg>')
checks["--logo keeps a real SVG that cannot be extruded, with its record, and says the seal will be used"] = (
    rc == 2 and "MARK_REFUSED" in out and "live text" in out and "the builder will use the seal" in out and (cdir / "notes/logo.svg").is_file())
rc, out, cdir = fetch(('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100" viewBox="0 0 200 100" fill="none">'
                       + FIGMA.format('width="200" height="100"') + "</svg>").encode())
checks["--logo: a picture pasted into Figma and exported as .svg is MARK_REFUSED (it was MARK_OK, 1 shape: a blank slab called their logo)"] = (
    rc == 2 and "MARK_REFUSED" in out and "pattern" in out and "MARK_OK" not in out)
rc, out, cdir = fetch(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><circle cx="100" cy="50" r="48" fill="#1e3a8a"/>'
                      b'<path fill="#facc15" d="M70 30h20v40h-20z M110 30h20v40h-20z"/></svg>')
checks["--logo: MARK_OK says when colours are stacked on each other, and how the spec keeps the contrast"] = (
    rc == 0 and "MARK_OK notes/logo.svg" in out and "stacked" in out and '"colors": "own"' in out)


# it is checked BEFORE anything is saved (review L12): a good logo is never replaced by a file that cannot be used
def refetch(data, ctype="image/svg+xml", url=SITE + "/logo-2.svg"):
    FI.safe_get = lambda u, **kw: (u, data, ctype)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            rc = FI.fetch_logo(url, cdir, SITE + "/")
        except Exception as e:
            rc = type(e).__name__
    return rc, out.getvalue()
rc, out, cdir = fetch(LOGO.encode())
rc2, out2 = refetch(b'<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">Farm</text></svg>')
rec = PS.load(cdir / "notes").get("logo.svg") or {}
checks["--logo: a second download that cannot be extruded does not replace the good logo or its record, and says so"] = (
    rc == 0 and rc2 == 2 and (cdir / "notes/logo.svg").read_text() == LOGO and rec.get("url") == SITE + "/logo.svg"
    and "MARK_REFUSED" in out2 and "live text" in out2 and "is kept" in out2)
rc3, out3 = refetch(LOGO.replace("#7a4a22", "#123456").encode())
checks["…a second one that can be is the logo from then on, with its own record"] = (
    rc3 == 0 and "#123456" in (cdir / "notes/logo.svg").read_text() and (PS.load(cdir / "notes").get("logo.svg") or {}).get("url") == SITE + "/logo-2.svg")
rc, out, cdir = fetch(b'<html><body><h1>Our brand</h1><svg viewBox="0 0 9 9"><rect width="9" height="9"/></svg><br></body></html>', "text/plain")
checks["--logo: a web page with an <svg> somewhere in it is not their logo file — nothing is saved"] = (
    rc == 2 and "MARK_REFUSED" in out and "is not an SVG" in out and not (cdir / "notes").exists())
rc, out, cdir = fetch(('<?xml version="1.0" encoding="UTF-16"?>' + LOGO).encode("utf-16"))
checks["--logo: an SVG saved as UTF-16 is an SVG all the same"] = rc == 0 and "MARK_OK" in out and (cdir / "notes/logo.svg").is_file()
rc, out, cdir = fetch(b'<svg xmlns="http://www.w3.org/2000/svg"><defs><rect id="b" width="9" height="9"/></defs><use href="#b" x="" y="abc"/></svg>')
checks["--logo: a malformed SVG is MARK_REFUSED like any other, never a traceback with the file half saved"] = rc == 2 and "MARK_REFUSED" in out

# main(): --logo is its own call (L11), and the file is held to <client>/notes/ (L13)
_here, FI.HERE = FI.HERE, ROOT / "agents"
asked = []
FI.safe_get = lambda u, **kw: (asked.append(u) or u, LOGO.encode(), "image/svg+xml")
def fi(*argv):
    out = io.StringIO()
    sys.argv = ["fetch_images.py", *argv]
    asked.clear()
    with contextlib.redirect_stdout(out):
        rc = FI.main()
    return rc, out.getvalue(), list(asked)
VAULT = ROOT / "03 - CLIENTS"
files = lambda slug: sorted(str(f.relative_to(VAULT / slug)) for f in (VAULT / slug).rglob("*") if f.is_file())  # noqa: E731
rc, out, urls = fi("--logo", SITE + "/logo.svg", "--page", SITE + "/", "--dest", "03 - CLIENTS/one/img", SITE + "/a.jpg", SITE + "/b.jpg")
checks["--logo together with photo URLs is refused (the photos were skipped without a word): nothing is fetched"] = (
    rc == 3 and "REFUSED" in out and "its own call" in out and urls == [] and not (VAULT / "one").exists())
(ROOT / "urls.txt").write_text(SITE + "/a.jpg\n")
rc, out, urls = fi("--logo", SITE + "/logo.svg", "--page", SITE + "/", "--dest", "03 - CLIENTS/one", "--manifest", str(ROOT / "urls.txt"))
checks["…and so is --logo with --manifest"] = rc == 3 and "its own call" in out and urls == [] and not (VAULT / "one").exists()
rc, out, urls = fi("--logo", SITE + "/logo.svg", "--page", SITE + "/", "--dest", "03 - CLIENTS/three/assets")
checks["--logo --dest <client>/assets is refused: the file would land in a published folder under the wrong spec path"] = (
    rc == 3 and "REFUSED" in out and urls == [] and not (VAULT / "three").exists())
rc, out, urls = fi("--logo", SITE + "/logo.svg", "--page", SITE + "/", "--dest", "03 - CLIENTS/three/img/deep")
checks["…as is any folder deeper than the client's own"] = rc == 3 and urls == [] and not (VAULT / "three").exists()
ok_dests = {}
for slug, dest in (("d1", "03 - CLIENTS/d1"), ("d2", "03 - CLIENTS/d2/img"), ("d3", "03 - CLIENTS/d3/notes"), ("d4", "03 - CLIENTS/d4/")):
    rc, out, urls = fi("--logo", SITE + "/logo.svg", "--page", SITE + "/", "--dest", dest)
    ok_dests[dest] = rc == 0 and "MARK_OK notes/logo.svg" in out and files(slug) == ["notes/SOURCES.json", "notes/logo.svg"]
checks["--logo --dest <client>, <client>/img or <client>/notes all land it in <client>/notes/logo.svg"] = all(ok_dests.values())
FI.HERE = _here

# where the file sits on their page (review #19): only the logo in the header of the page it was taken from is theirs
FI.logo_place = _real_place
def fetch_from(page_html, logo_url=SITE + "/wp-content/uploads/logo.svg", page=SITE + "/visit/", page_error=None):
    def get(url, **kw):
        if url == page:
            if page_error:
                raise page_error
            return (url, page_html.encode(), "text/html")
        return (url, LOGO.encode(), "image/svg+xml")
    FI.safe_get = get
    cdir = ROOT / "clients" / "place"
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = FI.fetch_logo(logo_url, cdir, page)
    return rc, out.getvalue(), cdir
rc, out, cdir = fetch_from('<header><a href="/"><img src="/wp-content/uploads/logo.svg?ver=3" alt="Blue Oak Farm"></a></header><main>…</main>')
checks["--logo: the file in the header of their page is saved, and its record says where it was (seen: header)"] = (
    rc == 0 and "MARK_OK" in out and (PS.load(cdir / "notes").get("logo.svg") or {}).get("seen") == "header")
rc, out, cdir = fetch_from('<nav><a href="/"><img data-src="//www.blueoakfarm.com/wp-content/uploads/logo.svg"></a></nav>')
checks["…lazy-loaded in the navigation counts too (seen: nav)"] = rc == 0 and (PS.load(cdir / "notes").get("logo.svg") or {}).get("seen") == "nav"
rc, out, cdir = fetch_from('<header><img src="/other.svg"></header><footer><img src="/wp-content/uploads/logo.svg" alt="Member of the Farm Bureau"></footer>')
checks["--logo: a file that is on their page but not in its header (a footer badge) is MARK_REFUSED and nothing is saved"] = (
    rc == 2 and "MARK_REFUSED" in out and "but not as the site's own mark" in out and "not their logo" in out and not (cdir / "notes").exists())
rc, out, cdir = fetch_from('<header><img src="/logo.png"></header>')
checks["--logo: a file that is not on the page named at all is MARK_REFUSED and nothing is saved"] = (
    rc == 2 and "is not used on" in out and not (cdir / "notes").exists())
rc, out, cdir = fetch_from("", page_error=TimeoutError("slow"))
checks["--logo: a page that cannot be read proves nothing — MARK_REFUSED, nothing saved, never a traceback"] = (
    rc == 2 and "could not be read (TimeoutError)" in out and not (cdir / "notes").exists())
# the third check (#19, P9, P34): the page must still be theirs once loaded, the file on their own host, and in the
# header it has to be the link home or the first picture — a badge beside the logo is on the page too
def place(html_, logo_url=SITE + "/wp-content/uploads/logo.svg", page=SITE + "/", lands=None):
    def get(url, **kw):
        if url == page:
            return (lands or url, html_.encode(), "text/html")
        return (url, LOGO.encode(), "image/svg+xml")
    FI.safe_get = get
    return FI.logo_place(logo_url, logo_url, page)
_hdr = '<header><a href="/"><img src="/wp-content/uploads/logo.svg"></a>{}</header>'
checks["logo_place: a page that now forwards to another site (a parked domain, their Yelp page) proves nothing"] = (
    place(_hdr.format(""), lands="https://parkco.example/lander")[0] == "" and "now forwards to parkco.example" in place(_hdr.format(""), lands="https://parkco.example/lander")[1]
    and place(_hdr.format(""), lands="https://www.yelp.com/biz/blue-oak")[0] == ""
    and place(_hdr.format(""), lands=SITE.replace("https://", "https://www.") + "/")[0] == "header")
_bbb = "https://www.bbb.org/badges/accredited.svg"
checks["logo_place: a file on somebody else's host is not their logo, wherever it sits (a BBB badge in the header, a vector library's file)"] = (
    place(_hdr.format(f'<img src="{_bbb}">'), logo_url=_bbb)[0] == "" and "is served from bbb.org" in place(_hdr.format(f'<img src="{_bbb}">'), logo_url=_bbb)[1]
    and place('<header><img src="https://cdn.worldvectorlogo.com/logos/x.svg"></header>', logo_url="https://cdn.worldvectorlogo.com/logos/x.svg")[0] == ""
    and place('<header><img src="https://assets.squarespace.com/universal/images-v6/logo.svg"></header>', logo_url="https://assets.squarespace.com/universal/images-v6/logo.svg")[0] == "")
_sq = "https://images.squarespace-cdn.com/content/v1/5f0a/1a2b/logo.svg?format=1500w"
_sq2 = "https://images.squarespace-cdn.com/content/v1/5f0a/9z9z/hero.jpg"
checks["…while their site builder's upload store counts as their own host when the page's other pictures come from the same customer's store"] = (
    place(f'<header><a href="/"><img src="{_sq}"></a></header><img src="{_sq2}">', logo_url=_sq)[0] == "header"
    and PS.on_their_host("https://cdn.shopify.com/s/files/1/0123/4567/files/logo.svg", SITE)
    and PS.on_their_host("https://static.wixstatic.com/media/a1b2c3_9f8e7d.svg", SITE)
    and PS.on_their_host("https://shop.blueoakfarm.com/logo.svg", SITE) and not PS.on_their_host("https://notblueoakfarm.com/logo.svg", SITE))
_other = "https://cdn.shopify.com/s/files/1/0999/8888/files/coop-logo.svg"
checks["…and never when it is the only thing on the page from that store (another shop's file pasted in), a proxy of another site's file, or the builder's stock art"] = (
    "nothing else on" in place(f'<header><a href="/"><img src="{_other}"></a></header><img src="/a.jpg">', logo_url=_other)[1]
    and place(f'<header><a href="/"><img src="{_other}"></a></header><img src="https://cdn.shopify.com/s/files/1/0999/8888/files/a.jpg">', logo_url=_other)[0] == "header"
    and not PS.on_their_host("https://i0.wp.com/othercoop.com/wp-content/uploads/logo.svg", SITE)
    and PS.on_their_host("https://i0.wp.com/blueoakfarm.com/wp-content/uploads/logo.svg", SITE)
    and not PS.on_their_host("https://img1.wsimg.com/parking/godaddy-logo.svg", SITE)
    and not PS.on_their_host("https://static.wixstatic.com/media/11062b_stock.svg", SITE)
    and not PS.uploads_shared(f'<header><img src="{_other}" srcset="//cdn.shopify.com/s/files/1/0999/8888/files/coop-logo_600x.svg 2x"></header>', _other, SITE)
    and not PS.uploads_shared(f'<header><img src="{_other}"></header><script>var p = {{"img": "https:\\/\\/cdn.shopify.com\\/s\\/files\\/1\\/0999\\/8888\\/products\\/tee.jpg"}}</script>', _other, SITE)
    and not PS.uploads_shared(f'<header><img src="{_other}"></header><!-- old banner https://cdn.shopify.com/s/files/1/0999/8888/files/banner.jpg -->', _other, SITE)
    and not PS.uploads_shared(f'<header><img src="{_other}" srcset="//cdn.shopify.com/s/files/1/0999/8888/files/coop-logo_x80.svg 80w"></header>', _other, SITE)
    and PS.uploads_shared(f'<meta property="og:image" content="https://cdn.shopify.com/s/files/1/0999/8888/files/share.jpg"><header><img src="{_other}"></header>', _other, SITE)
    and PS.upload_account("https://cdn.shopify.com/s/files/1/0262/4071/2726/files/a.svg") != PS.upload_account("https://cdn.shopify.com/s/files/1/0262/4071/9999/files/a.svg")
    and PS.uploads_shared(f'<link rel="icon" href="//cdn.shopify.com/s/files/1/0999/8888/files/favicon_32x32.png"><header><img src="{_other}"></header>', _other, SITE)
    and PS.upload_account("https://res.cloudinary.com/blueoak/image/upload/logo.svg") == "res.cloudinary.com/blueoak/"
    and PS.upload_account(SITE + "/logo.svg") == "")
W = lambda body, f="/logo.svg", page=SITE + "/": PS.where_on_page(body, [SITE + f], page)
_home = '<a href="/"><img src="/logo.svg"></a>'
# One rule (after three rounds of cleverer ones, each talked round by a badge): the logo is the ONE picture that links
# home from the top of their site.
checks["where_on_page: the one picture in the link home of the site's header is the mark — in a <header>, a block the page names its header, a navigation, or a bare link on a page with neither"] = (
    W(f'<header>{_home}</header>') == "header" and W(f'<nav>{_home}</nav>') == "nav"
    and all(W(f'<div class="{c}">{_home}</div>') == "header" for c in ("site-header", "header", "masthead", "header__logo", "site-branding", "navbar-brand", "header-announcement-bar-wrapper", "dmHeader"))
    and W(f'<div id="SITE_HEADER">{_home}</div>') == "header"
    and W(f'<div data-elementor-type="header"><div class="elementor-widget elementor-widget-image">{_home}</div></div>') == "header"
    and W('<table><tr><td><a href="index.html"><img src="/logo.svg"></a></td></tr></table><p>…</p><a href="/"><img src="/x.svg"></a>') == "home-link"
    and PS.where_on_page('<header><a href="/"><img src="/img/top.svg"></a></header>', [SITE + "/img/top.svg"], SITE + "/") == "header"
    and W('<header><img src="/icon.svg"><a href="/"><img src="/logo.svg"></a></header>') == "header"
    and W('<header><a href="/"><picture><source srcset="/logo.svg" type="image/svg+xml"><img src="/logo.png"></picture></a></header>') == "header"
    and W('<header><a href="/"><img data-src="/logo.svg"><noscript><img src="/logo.svg"></noscript></a></header>') == "header")
checks["where_on_page: a class that merely holds the word is not the header (entry-header, card-header, widget-header, page-header, footer-header-badges, brand-logos)"] = (
    all(W(f'<div class="{c}">{_home}</div><header><a href="/">Blue Oak Farm</a></header>') == "elsewhere"
        for c in ("entry-header", "card-header", "widget-header", "page-header", "footer-header-badges", "brand-logos", "top-bar")))
checks["where_on_page: a footer, an aside, an article or a strip of other people's marks is never the header, whatever is inside it"] = (
    W(f'<footer><div class="site-header">{_home}</div></footer>') == "elsewhere"
    and W(f'<footer>{_home}</footer>') == "elsewhere"
    and W(f'<header>Farm<footer>{_home}</footer>') == "elsewhere"
    and W(f'<article><header>{_home}</header></article>') == "elsewhere"
    and W(f'<header><a href="/"><img src="/main.svg"></a><div class="sponsors">{_home}</div></header>') == "elsewhere"
    and W(f'<div class="footer__brand">{_home}</div>') == "elsewhere")
B_ = lambda body: PS.where_on_page(body, [SITE + "/wp-content/uploads/member-2024.svg"], SITE + "/")
_badge = '<img src="/wp-content/uploads/member-2024.svg" alt="Member 2024">'
_b2 = '<img src="/wp-content/uploads/member-2024.svg" alt="Blue Oak Farm">'
checks["where_on_page: a badge on their OWN site is never their logo — first in the header, beside the logo in the link home, before it, hidden, in a header further down, even with the business's name as its alt text"] = (
    B_(f'<header>{_badge}<a href="/"><img src="/logo.svg"></a></header>') == "elsewhere"
    and B_(f'<header><a href="/"><img src="/logo.svg">{_badge}</a></header>') == "elsewhere"
    and B_(f'<header><a href="/">{_badge}<img src="/logo.svg"></a></header>') == "elsewhere"
    and B_(f'<header>{_badge}</header>') == "elsewhere" and B_(f'<header><a href="/">Blue Oak Farm</a>{_b2}</header>') == "elsewhere"
    and B_(f'<header><a href="/"><img src="/logo.svg">{_b2}</a></header>') == "elsewhere"
    and B_(f'<header><a href="/">{_b2}</a></header>') == "elsewhere"
    and B_(f'<header><a href="/"><img src="/logo.svg"></a></header><main>…</main><div class="site-header"><a href="/">{_badge}</a></div>') == "elsewhere"
    and B_(f'<header><a href="/"><img src="/logo.svg"></a></header><main>…</main><header><a href="/">{_badge}</a></header>') == "elsewhere"
    and B_(f'<template><header><a href="/">{_badge}</a></header></template><header><a href="/"><img src="/logo.svg"></a></header>') == ""
    and B_(f'<header><a href="/"><img src="/logo.svg"></a><main>…</main><a href="/">{_badge}</a>') == "elsewhere"
    and W('<header><a href="/"><img src="/main.svg"><img src="/logo.svg" hidden></a></header>') == "elsewhere"
    and W('<header><a href="/"><img src="/main.svg"><img src="/logo.svg" style="display: none"></a></header>') == "elsewhere")
checks["where_on_page: a picture that links nowhere, one beside the link, and either of two in the link (a light and a dark logo, a logo and a partner's 'dark logo') are not taken — nobody can say from the markup which is theirs"] = (
    W('<header><img src="/logo.svg"></header>') == "elsewhere"
    and W('<header><div class="header-logos"><img src="/logo.svg"></div><a href="/">Blue Oak Farm</a></header>') == "elsewhere"
    and W('<header><a href="/"><img class="logo-light" src="/logo.svg"><img class="logo-dark" src="/coop.svg"></a></header>') == "elsewhere"
    and W('<header><a href="/"><img class="logo-light" src="/logo.svg"><img class="logo-dark" src="/coop.svg"></a></header>', "/coop.svg") == "elsewhere"
    and W('<nav><a href="https://partner.example/"><img src="/logo.svg"></a></nav>') == "elsewhere"
    and PS.where_on_page('<header><a href="/"><svg><use href="/sprite.svg#logo"></use></svg></a></header>', [SITE + "/sprite.svg"], SITE + "/") == "")
checks["where_on_page: the site's header is the first block that links home — a language switcher above it does not take its place, and a navbar further down is not it when the real header's logo is no picture"] = (
    W(f'<nav class="wpml-ls"><img src="/wp-content/plugins/x/flags/es.svg"></nav><header class="site-header">{_home}</header>') == "header"
    and PS.where_on_page('<header class="site-header"><a href="/" class="logo" style="background-image:url(/logo.png)"></a></header><div class="hero">…</div>'
                         '<div class="navbar navbar-light"><a href="/"><img src="/img/harvest-logo.svg"></a></div>', [SITE + "/img/harvest-logo.svg"], SITE + "/") == "elsewhere")
checks["where_on_page: a file or an alt text that names somebody else (visa, bbb, a membership, a theme's stock logo) is not their logo — whole words, so Angie's Diner and Pinstripe Barbers keep theirs"] = (
    W('<header><a href="/"><img src="/visa-logo.svg"></a></header>', "/visa-logo.svg") == "elsewhere"
    and W('<header><a href="/"><img src="/logo.svg" alt="BBB Accredited Business"></a></header>') == "elsewhere"
    and W('<header><a href="/"><img src="/logo.svg" alt="Proud member: Blue Oak Farm"></a></header>') == "elsewhere"
    and W('<header><a href="/"><img src="/wp-content/themes/astra/assets/images/astra-logo.svg"></a></header>', "/wp-content/themes/astra/assets/images/astra-logo.svg") == "elsewhere"
    and W('<header><a href="/"><img src="/logo.svg" alt="Angie\'s Diner"></a></header>') == "header"
    and W('<header><a href="/"><img src="/logo.svg" alt="Pinstripe Barbers"></a></header>') == "header")
checks["where_on_page: /img.php?f=logo.svg and /img.php?f=partner.svg are two files; logo.svg?v=3 and logo.svg are one"] = (
    PS.where_on_page('<header><a href="/"><img src="/img.php?f=logo.svg"></a></header><div><img src="/img.php?f=partner.svg"></div>',
                     [SITE + "/img.php?f=partner.svg"], SITE + "/") == "elsewhere"
    and W('<header><a href="/"><img src="/logo.svg?v=3"></a></header>') == "header")
checks["where_on_page: <base href> and data-lazy-srcset are read as a browser reads them"] = (
    PS.where_on_page('<base href="https://cdn.blueoakfarm.com/site/"><header><a href="https://blueoakfarm.com/"><img src="img/logo.svg"></a></header>', ["https://cdn.blueoakfarm.com/site/img/logo.svg"], SITE + "/") == "header"
    and W('<header><a href="/"><img data-lazy-srcset="/logo.svg 1x, /logo@2x.svg 2x"></a></header>') == "header")
checks["spec.website: a bare suffix or a builder's own domain is nobody's site; a tracking query on the front page is still the front page; a listing is not"] = (
    not PS.is_front_door("https://com") and not PS.on_their_host("https://anyone.com/logo.svg", "https://com")
    and not PS.is_front_door("https://www.com") and not PS.is_front_door("https://wixsite.com")
    and PS.is_front_door("https://blueoakfarm.com/?utm_source=google&utm_medium=organic") and PS.is_front_door("blueoakfarm.com")
    and not PS.is_front_door("https://blueoakfarm.com/?page_id=7") and not PS.is_front_door("https://visitplacerville.com/listing/blue-oak"))
checks["logo_place: a page that forwards to www. or to a subdomain of theirs is still their site"] = (
    place(_hdr.format(""), logo_url="https://shop.blueoakfarm.com/wp-content/uploads/logo.svg", lands="https://shop.blueoakfarm.com/")[0] == "header"
    and place(_hdr.format(""), lands="https://www.blueoakfarm.com/")[0] == "header"
    and "now forwards to blueoakfarm.net" in place(_hdr.format(""), page="https://blueoakfarm.com/", lands="https://blueoakfarm.net/")[1])
cd_dir = ROOT / "clients" / "dirpage"
if cd_dir.exists():
    shutil.rmtree(cd_dir)
cd_dir.mkdir(parents=True)
(cd_dir / "demo.json").write_text(json.dumps({"website": "https://visitplacerville.com/listing/blue-oak-farm"}))
checks["--logo: with the spec already written, a page that is not their own website (or a website that is a listing inside somebody's site) is refused before anything is saved"] = (
    "not a site of their own" in FI.theirs_to_take(cd_dir, "https://visitplacerville.com/listing/blue-oak-farm")
    and "is not on their own website" in FI.theirs_to_take(cd_dir, "https://www.yelp.com/biz/blue-oak")
    and (cd_dir / "demo.json").write_text(json.dumps({"website": SITE})) and FI.theirs_to_take(cd_dir, SITE + "/visit/") == ""
    and FI.theirs_to_take(ROOT / "clients" / "no-such", SITE + "/") == "")
FI.logo_place = lambda url, final, page: ("header", "")
FI.logo_switch_on = lambda: False
rc, out, cdir = fetch(LOGO.encode())
checks["--logo while their own logo in 3D is switched off: the file is kept (MARK_KEPT), and MARK_OK — what lets an email say \"your logo\" — is never printed"] = (
    rc == 0 and "MARK_KEPT notes/logo.svg" in out and "MARK_OK" not in out and "say nothing about their logo in 3D" in out and (cdir / "notes/logo.svg").is_file())
FI.logo_place, FI.logo_switch_on = _real_place, _real_logo_switch
FI.safe_get = _real_get

# ── check_demo.py: the 3D script must be served ───────────────────────────────
folder("live")
rc, sp, html = run(BASE, "live")
def live(serve_3d, ctype="application/javascript"):
    def get(url, max_bytes, prefixes=None, wall=15):
        if url.endswith("/"):
            return 200, "text/html", html.encode(), ""
        if "/3d/" in url:
            return (200, ctype, b"//js", "") if serve_3d else (404, "", None, "HTTP 404")
        if "/img/" in url:
            return 200, "image/jpeg", b"x", ""
        return 200, "text/css", b"", ""
    CD._get = get
    return CD.check("https://blue-oak.preview.youragency.com/", str(ROOT / "clients/live/demo.json"))
_real = CD._get
v = live(True)
if not v["ok"]:
    print("  live problems:", v["problems"])
checks["a live page with its 3D scripts served passes — the mark's JSON is data, never read as placeholder text"] = v["ok"]
checks["…the built page carries no '[[' anywhere"] = "[[" not in html and "]]" not in html
v = live(False)
checks["a live page whose 3D scripts are missing is BROKEN: both files named, with the redeploy"] = (
    not v["ok"] and sum("the 3D mark's script" in p for p in v["problems"]) == 2
    and any("3d/logo3d.js" in p for p in v["problems"]) and any("3d/three.module.min.js" in p and "deploy_demo.sh" in p for p in v["problems"]))
v = live(True, ctype="text/html; charset=utf-8")
checks["…and a 200 that is really an HTML error page does not count as the script"] = not v["ok"]
CD._get = _real
_pg = CD._Page()
_pg.feed('<html><body><section id="a"><p>Forty characters of real words about the orchard here.</p></section>'
         '<section id="b"><script type="application/json">{"h":[[1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20]]}</script>'
         '<style>.x{color:red;background:blue;border:1px solid green;padding:10px}</style></section></body></html>')
checks["check_demo reads a script's data and a stylesheet as code, never as the page's words"] = (
    "[[" not in " ".join(_pg.text) and "color:red" not in " ".join(_pg.text) and _pg.sections[0]["chars"] >= 40)
checks["…so a section holding only a script is still the blank spot it is"] = _pg.sections[1]["chars"] == 0

# ── the deploys stage the runtime once, from agents/logo3d ────────────────────
checks["the runtime is in the repo once: logo3d.js, three.js r170 with its licence, the glyphs with theirs"] = (
    all((M.LOGO3D / f).is_file() for f in M.RUNTIME + ("glyphs.json", "THREE-LICENSE.txt", "FONTS-OFL.md"))
    and b'const t="170"' in (M.LOGO3D / "three.module.min.js").read_bytes()[:400]
    and "from './three.module.min.js'" in (M.LOGO3D / "logo3d.js").read_text())
import launch_site as L
L.client_dir = lambda slug: ROOT / "clients" / slug
(ROOT / "clients/live/notes").mkdir(exist_ok=True); (ROOT / "clients/live/notes/logo.svg").write_text(LOGO)
(ROOT / "clients/live/img/notes").mkdir(parents=True, exist_ok=True); (ROOT / "clients/live/img/notes/logo.svg").write_text(LOGO)
if not (ROOT / "clients/live/img/logo-link.svg").is_symlink():
    (ROOT / "clients/live/img/logo-link.svg").symlink_to("../notes/logo.svg")
checks["what is published: never a notes folder at any depth or in any letter case, and never a link (it can point into notes/)"] = (
    not L.deployable(pathlib.Path("notes/logo.svg")) and not L.deployable(pathlib.Path("img/notes/logo.svg"))
    and not L.deployable(pathlib.Path("Notes/logo.svg")) and not L.deployable(pathlib.Path("img/NOTES/a.svg"))
    and L.deployable(pathlib.Path("img/a.jpg")) and L.deployable(pathlib.Path("notes.html"))
    and not any("logo-link" in str(p) or "notes" in str(p.relative_to(L.stage_site("live")[0].parent)).lower().split("/")[1:-1]
                for p in L.stage_site("live")[0].rglob("*") if p.is_file()))
dst, n = L.stage_site("live")
staged = sorted(str(p.relative_to(dst)) for p in dst.rglob("*") if p.is_file())
checks["launch_site stages 3d/logo3d.js + 3d/three.module.min.js for a page with a mark — and never notes/"] = (
    "3d/logo3d.js" in staged and "3d/three.module.min.js" in staged and not any(s.startswith("notes") for s in staged)
    and (dst / "3d/logo3d.js").read_bytes() == (M.LOGO3D / "logo3d.js").read_bytes())
shutil.rmtree(dst, ignore_errors=True)
dst, n = L.stage_site("off")
checks["…and nothing for a page without one"] = not (dst / "3d").exists()
shutil.rmtree(dst, ignore_errors=True)

ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(0 if ok else 1)
