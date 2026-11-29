"""One-off: how Fatal attack/control/defence relate to the face stats (to add hand-made cards)."""
import json, sys
sys.path.insert(0, "scripts")
from update_data import fetch, conv
import numpy as np
realm = fetch("https://madfutdata.com/27/json/realm27.json")
pl = [conv(v) for v in realm["fields"]["players"]["arrayValue"]["values"]]
F = ["PAC", "SHO", "PAS", "DRI", "DEF", "PHY"]
rows = [p for p in pl if all(isinstance(p.get(f), (int, float)) for f in F + ["attack", "control", "defense", "rating"])]
print("players", len(pl), "with stats", len(rows), "example", json.dumps(rows[0], ensure_ascii=False)[:500])
gk = [p for p in rows if p.get("position") == "GK"]; of = [p for p in rows if p.get("position") != "GK"]
print("GK example", json.dumps(gk[0], ensure_ascii=False)[:500] if gk else None)
for lab, rs in (("outfield", of), ("GK", gk)):
    if len(rs) < 20: continue
    X = np.array([[p[f] for f in F] + [p["rating"], 1] for p in rs], float)
    for t in ("attack", "control", "defense"):
        y = np.array([p[t] for p in rs], float)
        c, *_ = np.linalg.lstsq(X, y, rcond=None)
        r = y - X @ c
        print(lab, t, "coef", [round(v, 4) for v in c], "max err", round(float(abs(r).max()), 2), "mean err", round(float(abs(r).mean()), 3),
              "exact after round", round(float(np.mean(np.round(X @ c) == y)), 3))
    # try simple formulas
    for name, fn in [("att=(SHO+DRI+PAC)/3", lambda p: (p["SHO"] + p["DRI"] + p["PAC"]) / 3),
                     ("ctl=(PAS+DRI)/2", lambda p: (p["PAS"] + p["DRI"]) / 2),
                     ("def=(DEF+PHY)/2", lambda p: (p["DEF"] + p["PHY"]) / 2)]:
        t = name[:3].replace("att", "attack").replace("ctl", "control").replace("def", "defense")
        e = [abs(fn(p) - p[t]) for p in rs]
        print(" ", lab, name, "mean err", round(sum(e) / len(e), 2))
# the 9 draft cards' players: their other cards (ids, nation, league, club)
for nm in ["Pierce Charles", "Vanaken", "Huddlestone", "Bowen", "Rodrigo Mora", "Seys", "Scirea", "McTominay", "Van Himst", "Himst"]:
    m = [p for p in pl if nm.lower() in str(p.get("name", "")).lower()]
    print("CARD", nm, [(p.get("id"), p.get("name"), p.get("rating"), p.get("color"), p.get("nationId"), p.get("leagueId"), p.get("clubId"), p.get("baseId")) for p in m][:6])
