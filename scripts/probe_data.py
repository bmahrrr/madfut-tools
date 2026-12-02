import json, sys
from collections import Counter
sys.path.insert(0, "scripts")
from update_data import fetch, conv
src = json.load(open("config/sources.json")); realm = None
for u in src["realm_urls"]:
    try: realm = fetch(u); break
    except Exception as e: print("fail", u, e)
pl = [conv(v) for v in realm["fields"]["players"]["arrayValue"]["values"]]
raw = realm["fields"]["players"]["arrayValue"]["values"][:3]
print("RAW", json.dumps(raw[0])[:800])
d = Counter((p.get("color"), repr(p.get("date"))[:40]) for p in pl)
for (c, v), n in sorted(d.items(), key=lambda x: str(x[0][1]))[:200]:
    if "gold" in str(c) or "silver" in str(c) or "bronze" in str(c): continue
    print("DATE", c, v, n)
print("GOLD", Counter(repr(p.get("date"))[:40] for p in pl if p.get("color") == "rare_gold").most_common(5))
