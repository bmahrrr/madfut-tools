"""One-off: look for cards by name in every madfutdata / Firestore source, and the raw fields of a few cards."""
import json, sys, urllib.request
sys.path.insert(0, "scripts")
from update_data import fetch, conv
NAMES = ["vanaken", "huddlestone", "himst", "scirea", "seys", "pierce", "mctominay", "bowen", "rodrigo mora", "orban", "fröling", "froling"]
BASE = "https://firestore.googleapis.com/v1/projects/trivela-madfut/databases/%28default%29/documents"
def scan(obj, path, out, depth=0):
    if depth > 12: return
    if isinstance(obj, dict):
        nm = str(obj.get("name") or obj.get("lastName") or obj.get("commonName") or "")
        if any(n in nm.lower() for n in NAMES) and ("rating" in obj or "overall" in obj or "position" in obj):
            out.append((path, {k: v for k, v in obj.items() if not isinstance(v, (dict, list))}))
        for k, v in obj.items(): scan(v, path + "/" + str(k), out, depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj): scan(v, path + f"[{i}]", out, depth + 1)
realm = fetch("https://madfutdata.com/27/json/realm27.json")
print("realm type", type(realm).__name__, list(realm.keys())[:20] if isinstance(realm, dict) else len(realm))
out = []; scan(realm, "realm", out)
for p, d in out[:60]: print("REALM", p[:80], json.dumps(d, ensure_ascii=False)[:600])
# collections
try:
    req = urllib.request.Request(BASE + ":listCollectionIds", data=b'{"pageSize":300}', headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    cols = json.loads(urllib.request.urlopen(req, timeout=60).read()).get("collectionIds", [])
except Exception as e:
    print("listCollectionIds failed", e); cols = ["draftLeague", "draftLeagues", "draftLeagueCards", "leagues", "draft", "draftCups", "updates", "objectives", "sbcGroups", "evosElite", "packs", "promos"]
print("collections", cols)
for c in cols:
    try:
        d = fetch(f"{BASE}/{c}?pageSize=300")
    except Exception as e:
        print("  ", c, "failed", e); continue
    docs = d.get("documents", [])
    f = [{k: conv(v) for k, v in x.get("fields", {}).items()} for x in docs]
    o = []; scan(f, c, o)
    print("  ", c, "docs", len(docs), "hits", len(o), "names", [x.get("name", "").split("/")[-1] for x in docs][-8:])
    for p, dd in o[:25]: print("    HIT", p[:100], json.dumps(dd, ensure_ascii=False)[:500])
