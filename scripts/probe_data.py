"""One-off: what the card source says about promos / release order."""
import json, sys
sys.path.insert(0, "scripts")
from update_data import fetch, conv
src = json.load(open("config/sources.json")); realm = None
for u in src["realm_urls"]:
    try: realm = fetch(u); print("got", u); break
    except Exception as e: print("fail", u, e)
f = realm.get("fields", realm)
print("TOP", list(f.keys()))
for k, v in f.items():
    s = json.dumps(v, ensure_ascii=False)
    if k == "players": continue
    print("KEY", k, len(s), s[:1500])
pl = [conv(v) for v in f["players"]["arrayValue"]["values"]]
print("PLAYER KEYS", sorted({k for p in pl[:3000] for k in p}))
# order of colors by first appearance in the players array and by id number
seen = {}
for i, p in enumerate(pl):
    c = p.get("color");
    if c not in seen: seen[c] = i
print("FIRST INDEX", sorted(seen.items(), key=lambda x: x[1]))
