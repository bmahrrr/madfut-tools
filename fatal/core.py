"""Shared MadFut 27 logic: card loading, positions, chemistry, boosts and effective stats.

Chemistry rules (as used in SBCs and both Fatal modes):
  * league 3/5/8 players -> +1/+2/+3, nation 2/5/8 -> +1/+2/+3, club 2/4/7 -> +1/+2/+3, max 3 per card
  * Icons / Debut Icons, Heroes and Hall of FUT are always on full chem
  * Icons count towards their nation and add +1 to EVERY league count
  * Heroes / Hall of FUT count towards their nation and their league
  * Squad Foundations (specialChem "league2") count +2 towards their league; World POTM ("club2,nation2") +2 to club and nation
  * Women's and men's teams of the same club share club chem but are different leagues
  * Chem changes every stat: 0 chem -3, 1 chem +0, 2 chem +1, 3 chem +2
"""
import collections, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class _IconTypes(frozenset):
    """Every kind of Icon (Icon, Debut Icon, Thunderstruck Icon, and any new "..._icon" type the game adds) has base
    Icon chem (owner). `color in AUTO` / `color in ICON` also match those."""
    def __contains__(self, c):
        return frozenset.__contains__(self, c) or (isinstance(c, str) and c.endswith("_icon"))


class _AutoTypes(frozenset):     # every Icon and Hero promo ("..._icon", "..._hero") is full chem
    def __contains__(self, c):
        return frozenset.__contains__(self, c) or (isinstance(c, str) and (c.endswith("_icon") or c.endswith("_hero")))


AUTO = _AutoTypes({"icon", "debut_icon", "thunderstruck_icon", "hero", "hall_of_fut", "hall_of_fut_upgraded"})   # HoF Upgraded: full chem, +1 nation, +1 league
ICON = _IconTypes({"icon", "debut_icon", "thunderstruck_icon"})
# boost groups: "icons" = every Icon card (Icon, Debut Icon, Thunderstruck Icon...), "heroes" = every Hero card;
# "icon" / "hero" alone = the regular card only (owner, from the game). Same as docs/engine.js
BOOST_GROUP = {"icons": lambda c: str(c["color"]) == "icon" or str(c["color"]).endswith("_icon"),
               "heroes": lambda c: str(c["color"]) == "hero" or str(c["color"]).endswith("_hero")}
CHEM_BONUS = {0: -3, 1: 0, 2: 1, 3: 2}
FORMATIONS = json.load(open(os.path.join(ROOT, "fatal", "formations.json")))
SIM_FORMATIONS = ["3-1-4-2", "3-4-1-2", "3-5-2", "5-2-1-2", "5-3-2", "5-4-1"]
CTRL = {"LM", "LW", "RM", "RW", "CAM", "CM", "CDM", "LB", "RB"}
ATT = {"ST", "CAM", "LW", "LM", "RW", "RM", "CF"}
DEF = {"LB", "RB", "CDM", "CB", "GK"}


def build_week():
    """The week being built (config/week.json, or WEEK_FILE for a vault week)."""
    try:
        return json.load(open(os.path.join(ROOT, os.environ.get("WEEK_FILE") or os.path.join("config", "week.json")))).get("week") or ""
    except Exception:
        return ""


def season_ids(week):
    """Game cards that existed in that season (data/seasons/<week>.json, saved when the season ends), or None
    for the current season (every card)."""
    f = os.path.join(ROOT, "data", "seasons", f"{week}.json")
    return set(json.load(open(f))["ids"]) if week and os.path.exists(f) else None


def load_evos_all():
    """Every possible standard Evo card of the game year (data/evos_all.json, built by the daily card update): used only
    by the "All Evos" teams. Each card keeps its card type and chem rules and lists the Evos it used ("evos")."""
    try:
        raw = json.load(open(os.path.join(ROOT, "data", "evos_all.json")))
    except FileNotFoundError:
        return []
    out = []
    for row in raw["cards"]:
        c = dict(zip(raw["fields"], row))
        c["owned"] = True
        c.setdefault("specialChem", ""); c["altPositions"] = c.get("altPositions") or ""
        c["P"] = frozenset([c["position"]] + [p for p in c["altPositions"].split(",") if p])
        out.append(c)
    return out


def load_cards(owned_only=False):
    """Return a list of card dicts (database + config/extras.json), as available in the week being built:
    a past season only gets the game cards that existed then; hand-added cards with "from_week" (regular Evos)
    only from that week on. Every other hand-added card (LTM, Elite Evo, ...) counts in every season."""
    raw = json.load(open(os.path.join(ROOT, "data", "cards.json")))
    F = raw["fields"]
    cards = [dict(zip(F, row)) for row in raw["cards"]]
    wk = build_week()
    keep = season_ids(wk)
    if keep is not None:
        try:                    # cards the database added late but that were already in the game
            early = json.load(open(os.path.join(ROOT, "config", "card_seasons.json")))["cards"]
            keep |= {i for i, w in early.items() if w <= wk}
        except FileNotFoundError:
            pass
        cards = [c for c in cards if c["id"] in keep]
    for c in cards:
        c["owned"] = True
    ex = json.load(open(os.path.join(ROOT, "config", "extras.json")))["cards"]
    for e in ex:
        if e.get("from_week") and wk and e["from_week"] > wk:
            continue
        if e.get("until_week") and wk and e["until_week"] <= wk:      # used up (its Evo went to another card)
            continue
        if e.get("estimated"):      # Fatal stats estimated from the card's face stats: on the site, not in builds yet
            continue
        e = dict(e)
        e.setdefault("specialChem", "")
        e.setdefault("altPositions", "")
        cards.append(e)
    if owned_only:
        cards = [c for c in cards if c.get("owned", True)]
    for c in cards:
        c["P"] = frozenset([c["position"]] + [p for p in str(c.get("altPositions") or "").split(",") if p])
    return cards


_BASE = {}


def pid(c):
    """Same real player -> same id (you can't field two versions of one player)."""
    if not _BASE:
        for x in load_cards():
            if isinstance(x.get("baseId"), int) and x["baseId"] > 0:
                _BASE.setdefault((x["name"], x["nationId"]), x["baseId"])
    b = c.get("baseId")
    if isinstance(b, int) and b > 0:
        return b
    return _BASE.get((c["name"], c["nationId"]), c["name"])


def card_type(c):
    """The card's type for card-type rules and boosts. An evolved card counts as an Evo card in the game, whatever it was
    before (owner, checked in game); its chem still follows its original type (an evolved Icon is still an Icon)."""
    return "evo" if c.get("evos") else str(c["color"]).replace("rare_", "")


def is_special(c):
    """A special card: anything that isn't a plain gold, silver or bronze (Icons, Heroes, TOTW, Evos, promos...)."""
    return card_type(c) not in ("gold", "silver", "bronze")


def solo(x):
    """Full-chem Evos (e.g. Jerdea, Kanté): always on full chem, and still count for their nation, league and club like a
    normal card (owner, from the game: a Reddit team with Jerdea shows 33 chem)."""
    return x.get("specialChem") == "solo"


def full_chem(x):
    # "auto": a card in the Heroes club that isn't a Hero (e.g. SBC Premium Sara): full chem, +1 nation, +1 league
    return x["color"] in AUTO or solo(x) or x.get("specialChem") == "auto"


def w2(x, k):
    """+2 instead of +1 towards a group: "league2" (Squad Foundations), "club2,nation2" (World POTM), "club2,league2,nation2" (Draft League)."""
    return 2 if k + "2" in str(x.get("specialChem") or "").split(",") else 1


def chem(team):
    """Chemistry (0-3) for each card of an 11-card team."""
    nat, club, lg = collections.Counter(), collections.Counter(), collections.Counter()
    for x in team:
        nat[x["nationId"]] += w2(x, "nation")
        if not full_chem(x) or solo(x): club[x["clubId"]] += w2(x, "club")
    icons = sum(1 for x in team if x["color"] in ICON)
    for x in team:
        if x["color"] in ICON:
            continue
        lg[x["leagueId"]] += w2(x, "league")
    out = []
    for x in team:
        if full_chem(x):
            out.append(3); continue
        n, l, k = nat[x["nationId"]], lg[x["leagueId"]] + icons, club[x["clubId"]]
        pts = (3 if n >= 8 else 2 if n >= 5 else 1 if n >= 2 else 0) + \
              (3 if l >= 8 else 2 if l >= 5 else 1 if l >= 3 else 0) + \
              (3 if k >= 7 else 2 if k >= 4 else 1 if k >= 2 else 0)
        out.append(min(3, pts))
    return out


KEYMAP = {"nation": "nationId", "league": "leagueId", "club": "clubId", "color": "color", "type": "color"}


def boosted(c, boosts):
    """Card stats after the series boosts (no chem). boosts: list of dicts
    {"on": "nation"|"league"|"club"|"color", "id": <id or colour>, "att": n, "ctl": n, "def": n}"""
    a, k, d = c["attack"], c["control"], c["defense"]
    for b in boosts:
        key = KEYMAP[b["on"]]
        val = c.get(key)
        if key == "color":
            g = BOOST_GROUP.get(str(b["id"]))
            match = g(c) if g else card_type(c) == str(b["id"]).replace("rare_", "")     # an evolved card is an Evo card here too
        else:
            match = val == b["id"]
        if match:
            a += b.get("att", 0); k += b.get("ctl", 0); d += b.get("def", 0)
    return a, k, d


def bonus_met(b, n):
    if b.get("min") is not None and n < b["min"]: return False
    if b.get("max") is not None and n > b["max"]: return False
    return b.get("min") is not None or b.get("max") is not None


SAME_KEY = {"same_nation": "nationId", "same_league": "leagueId", "same_club": "clubId"}


def bonus_build_kwargs(series):
    """Extra build() arguments that force a team to earn each squad bonus, e.g. Max 2 from same nation."""
    out = []
    for b in (series or {}).get("bonuses") or []:
        k, mx, mn = b["kind"], b.get("max"), b.get("min")
        if k in SAME_KEY and mx is not None: out.append({"max_same": {k[5:]: mx}})
        elif k in ("nations", "clubs", "leagues"):
            out.append({"distinct": {k[:-1]: (mn, mx)}})
    return out


def squad_bonus(team, bonuses):
    """Squad-wide bonuses, e.g. {"kind": "nations", "min": 8, "att": 2} or kind clubs/leagues/types/specials.
    "max" instead of "min" = at most that many, e.g. {"kind": "clubs", "max": 3, "ctl": 2} (Max 3 clubs)."""
    out = [0, 0, 0]
    for b in bonuses or []:
        if b["kind"] == "nations": n = len({x["nationId"] for x in team})
        elif b["kind"] == "clubs": n = len({x["clubId"] for x in team})
        elif b["kind"] == "leagues": n = len({x["leagueId"] for x in team})
        elif b["kind"] == "types": n = len({card_type(x) for x in team})
        elif b["kind"] == "specials": n = sum(1 for x in team if is_special(x))
        elif b["kind"] in SAME_KEY:          # "Max 2 from same nation": the most cards sharing one nation
            n = max(collections.Counter(x[SAME_KEY[b["kind"]]] for x in team).values())
        else: continue
        if bonus_met(b, n):
            out[0] += b.get("att", 0); out[1] += b.get("ctl", 0); out[2] += b.get("def", 0)
    return out


def effective(team, series, force_full_chem=False):
    """In-game (attack, control, defence, tiebreak_total) for each card.
    Tiebreak total = printed card total + chem bonus on each stat (no boosts)."""
    ch = [3] * len(team) if force_full_chem else chem(team)
    sb = squad_bonus(team, series.get("bonuses"))
    out = []
    for x, c in zip(team, ch):
        a, k, d = boosted(x, series.get("boosts", []))
        b = CHEM_BONUS[c]
        tot = x["attack"] + x["control"] + x["defense"] + 3 * b
        out.append((a + b + sb[0], k + b + sb[1], d + b + sb[2], tot))
    return out, ch


def formation_fit(team, formations=None):
    """Return (formation_name, [(slot, card_index)]) if the 11 cards fit a formation, else None."""
    formations = formations or list(FORMATIONS)
    P = [x["P"] for x in team]
    for name in formations:
        slots = FORMATIONS.get(name)
        if not slots:
            continue
        match = [-1] * 11

        def tr(i, seen):
            for j, s in enumerate(slots):
                if s in P[i] and not seen[j]:
                    seen[j] = True
                    if match[j] < 0 or tr(match[j], seen):
                        match[j] = i
                        return True
            return False
        if all(tr(i, [False] * 11) for i in range(11)):
            return name, [(slots[j], match[j]) for j in range(11)]
    return None


def team_rating(ratings):
    """EA squad rating formula."""
    tot = sum(ratings)
    avg = tot / len(ratings)
    excess = sum(r - avg for r in ratings if r > avg)
    return int((tot + excess) / len(ratings) + 1e-9)


def describe(team, series=None, force_full_chem=False):
    series = series or {"boosts": []}
    E, ch = effective(team, series, force_full_chem)
    fit = formation_fit(team)
    rows = []
    order = fit[1] if fit else [("?", i) for i in range(11)]
    for slot, i in order:
        x = team[i]
        rows.append({"slot": slot, "id": x["id"], "name": x["name"], "rating": x["rating"], "color": x["color"],
                     "position": x["position"], "nationId": x["nationId"], "leagueId": x["leagueId"], "clubId": x["clubId"],
                     "card": [x["attack"], x["control"], x["defense"]], "chem": ch[i],
                     "eff": list(E[i][:3]), "tiebreak": E[i][3], **({"evos": list(x["evos"])} if x.get("evos") else {})})
    return {"formation": fit[0] if fit else None, "chem": sum(ch), "players": rows}
