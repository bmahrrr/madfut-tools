import json, subprocess, sys

def load(ref):
    try:
        return json.loads(subprocess.check_output(['git', 'show', f'{ref}:config/week.json'], text=True, stderr=subprocess.DEVNULL))
    except Exception:
        return None
old, new = (load(sys.argv[1]) if len(sys.argv) > 1 else None, json.load(open('config/week.json')))
try:
    built = json.load(open('docs/results/week.json')).get('week')
except Exception:
    built = None
if not old or old.get('week') != new.get('week') or built != new.get('week'):
    print('all')
    sys.exit()
out = []
for mode in ('myclub', 'sim'):
    before = {s['key']: s for s in old.get(mode, [])}
    for s in new.get(mode, []):
        if before.get(s['key']) != s:
            out.append(f"{mode}:{s['key']}")
print(','.join(out))
