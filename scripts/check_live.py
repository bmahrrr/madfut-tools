import json, re, sys
from pathlib import Path
D = Path(__file__).resolve().parent.parent / 'docs'
bad = []

def read(p):
    return (D / p).read_text(encoding='utf-8')
html, app = (read('index.html'), read('app.js'))
for m in re.finditer('(?:src|href)="(test/[^"]*)"', html):
    bad.append(f'docs/index.html loads a test file: {m.group(1)}')
if '<!--beta-->' in html:
    bad.append('docs/index.html has the test-only head line (<!--beta-->)')
if '(Test)' in html.split('</title>')[0]:
    bad.append('docs/index.html title says (Test)')
for name, text in (('index.html', html), ('app.js', app)):
    n = len(re.findall('(?i)embed', text))
    if n:
        bad.append(f"docs/{name} has embed code ({n} mention{('s' if n > 1 else '')})")
if '/test/' in read('sbcworker.js').split('\n')[1]:
    bad.append('docs/sbcworker.js points at /test/ (should be /beta/)')

def versions(prefix):
    h, a = (read(prefix + 'index.html'), read(prefix + 'app.js'))
    v = {'version.json': json.loads(read(prefix + 'version.json'))['v']}
    m = re.search('name="app-version" content="([^"]+)"', h)
    v['app-version'] = m and m.group(1)
    m = re.search('const APP_V = "([^"]+)"', a)
    v['APP_V'] = m and m.group(1)
    for s in set(re.findall('\\?v=([0-9a-z]+)"', h)):
        v.setdefault('?v=', set()).add(s)
    for f in ('worker.js', 'sbcworker.js'):
        for s in set(re.findall('\\b(20\\d{6}[a-z]?)\\b', read(prefix + f))):
            v.setdefault(f, set()).add(s)
    flat = {k: sorted(x) if isinstance(x, set) else x for k, x in v.items()}
    allv = {x for val in v.values() for x in (val if isinstance(val, set) else [val])}
    if len(allv) != 1:
        bad.append(f"docs/{prefix or ''} versions disagree: {flat}")
versions('')
versions('test/')
if bad:
    print('PROBLEMS:\n' + '\n'.join(('- ' + b for b in bad)))
    sys.exit(1)
print('ok: live has no test files or embed code; live and test are each on one version')
