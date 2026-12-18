import argparse, json, os, sys, time, urllib.parse, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIELDS = ['id', 'name', 'rating', 'color', 'position', 'altPositions', 'attack', 'control', 'defense', 'nationId', 'leagueId', 'clubId', 'specialChem', 'baseId', 'date']

def day(v):
    import datetime, re
    if v is None or v == '':
        return None
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v)
    if isinstance(v, (int, float)):
        if v < 100000:
            return int(v) or None
        t = v / 1000 if v > 100000000000.0 else v
        try:
            return datetime.datetime.utcfromtimestamp(t).strftime('%Y-%m-%d')
        except Exception:
            return None
    m = re.match('(\\d{4})-(\\d{2})-(\\d{2})', str(v))
    return '-'.join(m.groups()) if m else None

def conv(v):
    if not isinstance(v, dict):
        return v
    if 'stringValue' in v:
        return v['stringValue']
    if 'integerValue' in v:
        return int(v['integerValue'])
    if 'doubleValue' in v:
        return v['doubleValue']
    if 'booleanValue' in v:
        return v['booleanValue']
    if 'nullValue' in v:
        return None
    if 'arrayValue' in v:
        return [conv(x) for x in v['arrayValue'].get('values', [])]
    if 'mapValue' in v:
        return {k: conv(x) for k, x in v['mapValue'].get('fields', {}).items()}
    if 'timestampValue' in v:
        return v['timestampValue']
    return v

def doc_players(f, kind):
    pl = f.get('players', [])
    if isinstance(pl, dict):
        pl = list(pl.values())
    if kind == 'draftCups' and isinstance(f.get('rewardPlayer'), dict):
        pl = [f['rewardPlayer']]
    evos = f.get('evos')
    if isinstance(evos, list) and evos:
        top = max(evos, key=lambda e: int((e or {}).get('id') or 0))
        pl = list((top or {}).get('players') or [])[1:]
    return [p for p in pl if isinstance(p, dict)]

def collection_players(obj, prefix, kind):
    out = []
    for doc in (obj or {}).get('documents', []):
        name = doc.get('name', '').split('/')[-1]
        if not name.startswith(prefix + '_'):
            continue
        f = {k: conv(v) for k, v in doc.get('fields', {}).items()}
        for i, p in enumerate(doc_players(f, kind)):
            p = dict(p)
            if not p.get('id') or p.get('id') in ('id001', 'id002', 'id003'):
                p['id'] = f'{kind}_{name}_{i}'
            p['_src'] = kind
            out.append(p)
    return out

def players_from(obj, prefix='27'):
    if isinstance(obj, dict) and 'players' in obj and isinstance(obj['players'], list):
        return obj['players']
    if isinstance(obj, dict) and 'fields' in obj:
        f = {k: conv(v) for k, v in obj['fields'].items()}
        return f.get('players', [])
    if isinstance(obj, dict) and 'documents' in obj:
        out = []
        for doc in obj['documents']:
            name = doc.get('name', '').split('/')[-1]
            if not name.startswith(prefix + '_'):
                continue
            f = {k: conv(v) for k, v in doc.get('fields', {}).items()}
            pl = f.get('players', [])
            if isinstance(pl, dict):
                pl = list(pl.values())
            out.extend(pl)
        return out
    if isinstance(obj, list):
        return obj
    return []

def build_names(cards, loc, year):
    import re

    def grab(pats):
        out = {}
        for pat in pats:
            rx = re.compile(pat)
            for k, v in loc.items():
                m = rx.fullmatch(k)
                if m and int(m.group(1)) not in out:
                    out[int(m.group(1))] = v
        return out
    clubs = grab([f'global\\.teamabbr15\\.{year}\\.team(\\d+)', f'global\\.teamabbr10\\.{year}\\.team(\\d+)', 'clubAbbrvByID_(\\d+)'])
    nations = grab(['search\\.nationName\\.nation(\\d+)', 'nationAbbrvByID_(\\d+)'])
    leagues = grab([f'global\\.leagueFull\\.{year}\\.league(\\d+)', f'global\\.leagueabbr15\\.{year}\\.league(\\d+)'])
    ci, ni, li = (FIELDS.index('clubId'), FIELDS.index('nationId'), FIELDS.index('leagueId'))
    used = lambda i: {c[i] for c in cards if isinstance(c[i], int)}
    pick = lambda M, ids: {str(k): M[k] for k in sorted(ids) if k in M}
    return {'clubs': pick(clubs, used(ci)), 'nations': pick(nations, used(ni)), 'leagues': pick(leagues, used(li))}

def update_names(cards, src, loc_file=None):
    path = os.path.join(ROOT, 'docs', 'names.json')
    try:
        loc = json.load(open(loc_file)) if loc_file else fetch(src['names_url'])
    except Exception as e:
        print('names: could not download, keeping the old file', e)
        return
    names = build_names(cards, loc, src.get('names_year', '20' + src.get('game_prefix', '27')))
    if not names['clubs']:
        print('names: nothing found, keeping the old file')
        return
    json.dump(names, open(path, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('names:', {k: len(v) for k, v in names.items()})

def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (madfut-tools updater)'})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode('utf-8'))
    while isinstance(data, dict) and data.get('nextPageToken') and ('firestore.googleapis.com' in url):
        sep = '&' if '?' in url else '?'
        more = fetch(url + sep + 'pageToken=' + urllib.parse.quote(data.pop('nextPageToken')))
        data.setdefault('documents', []).extend(more.get('documents', []))
        data['nextPageToken'] = more.get('nextPageToken')
    return data

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--realm')
    ap.add_argument('--updates')
    ap.add_argument('--loc', help="local copy of EA's web-app text file (for club / nation / league names)")
    a = ap.parse_args()
    src = json.load(open(os.path.join(ROOT, 'config', 'sources.json')))
    prefix = src.get('game_prefix', '27')
    if a.realm:
        realm = json.load(open(a.realm))
    else:
        realm = None
        for url in src['realm_urls']:
            try:
                realm = fetch(url)
                print('downloaded', url)
                break
            except Exception as e:
                print('failed', url, e)
        if realm is None:
            sys.exit('Could not download the main card file. Check config/sources.json.')
    base = players_from(realm, prefix)
    print('base cards:', len(base))
    upd = []
    if a.updates:
        upd = players_from(json.load(open(a.updates)), prefix)
    elif not a.realm:
        got = False
        for url in src.get('update_urls', []):
            try:
                upd = players_from(fetch(url), prefix)
                print('downloaded', url, len(upd))
                got = True
                break
            except Exception as e:
                print('failed', url, e)
        if src.get('update_urls') and (not got):
            sys.exit('Could not download the new-release cards; keeping the existing card data.')
    by_id = {p['id']: p for p in base if 'id' in p}
    for p in upd:
        if 'id' in p:
            by_id[p['id']] = p
    if not a.realm:
        fs = src.get('firestore_base')
        for kind in src.get('extra_collections', []):
            try:
                got = collection_players(fetch(f'{fs}/{kind}?pageSize=300'), prefix, kind)
            except Exception as e:
                print('failed', kind, e)
                got = []
            if kind == 'sbcGroups':
                for n in range(1, 41):
                    try:
                        loc = collection_players({'documents': [dict(d, name=f'x/{prefix}_{n}') for d in (lambda j: j if isinstance(j, list) else j.get('documents', [j]))(fetch(src['sbc_local'].format(n=n))) if d.get('fields')]}, prefix, kind)
                    except Exception:
                        continue
                    got = [p for p in got if not p['id'].startswith(f'sbcGroups_{prefix}_{n}_')] + loc
                    print('local sbc file', n, len(loc))
            new = 0
            for p in got:
                if p.get('rating') is None:
                    continue
                if p['id'] not in by_id:
                    by_id[p['id']] = p
                    new += 1
            print(kind, 'cards:', len(got), 'new:', new)
    COLOR_ALIAS = {'evo_elite': 'elite_evo'}
    HEROES_CLUB = 114605
    for p in by_id.values():
        if p.get('color') in COLOR_ALIAS:
            p['color'] = COLOR_ALIAS[p['color']]
        if p.get('clubId') == HEROES_CLUB and p.get('color') not in ('hero', 'hall_of_fut', 'icon', 'debut_icon') and (not p.get('specialChem')):
            p['specialChem'] = 'auto'
        if 'draft' in str(p.get('color') or '').lower() and (not p.get('specialChem')):
            p['specialChem'] = 'club2,league2,nation2'
    try:
        hand = {(x['name'], x['rating'], x['color']) for x in json.load(open(os.path.join(ROOT, 'config', 'extras.json')))['cards']}
    except Exception:
        hand = set()
    for p in by_id.values():
        p['date'] = day(p.get('date'))
    cards = [[p.get(k, '' if k in ('altPositions', 'specialChem') else None) for k in FIELDS] for p in by_id.values() if p.get('rating') is not None and p.get('attack') is not None and ((p.get('name'), p.get('rating'), p.get('color')) not in hand)]
    cards.sort(key=lambda c: (-c[2], c[1]))
    if src.get('names_url') or a.loc:
        update_names(cards, src, a.loc)
    FACE = ['PAC', 'SHO', 'PAS', 'DRI', 'DEF', 'PHY']
    keep = {c[0] for c in cards}
    faces = {p['id']: [int(p[k]) for k in FACE] for p in by_id.values() if p.get('id') in keep and p.get('man') is not False and all((isinstance(p.get(k), (int, float)) for k in FACE))}
    fpath = os.path.join(ROOT, 'docs', 'faces.json')
    try:
        fprev = json.load(open(fpath)).get('cards')
    except Exception:
        fprev = None
    try:
        ex = [x for x in json.load(open(os.path.join(ROOT, 'config', 'extras.json')))['cards'] if x.get('color') not in ('ltm', 'evo')]
        src_by = {}
        for p in by_id.values():
            if all((isinstance(p.get(k), (int, float)) for k in FACE)):
                src_by.setdefault((str(p.get('name', '')).lower(), p.get('rating')), []).append(p)
        for x in ex:
            got = src_by.get((x['name'].lower(), x['rating']), [])
            got = [p for p in got if p.get('color') == x['color']] or [p for p in got if p.get('id') not in keep] or got
            if all((isinstance(x.get(k), (int, float)) for k in FACE)):
                faces[x['id']] = [int(x[k]) for k in FACE]
                got = [x]
            elif got:
                faces[x['id']] = [int(got[0][k]) for k in FACE]
            print('face stats for', x['id'], 'found' if got else 'missing')
    except Exception as e:
        print('hand-added face stats skipped:', e)
    if not a.realm:
        try:
            art = {}
            srcs = []
            try:
                srcs += fetch('https://madfutdata.com/27/json/color.json').get('documents', [])
            except Exception as e:
                print('color.json failed', e)
            try:
                srcs += [d for d in fetch(src['firestore_base'] + '/images?pageSize=300').get('documents', []) if d.get('name', '').split('/')[-1].startswith(prefix + '_')]
            except Exception as e:
                print('images collection failed', e)
            for doc in srcs:
                items = doc.get('fields', {}).get('images', {}).get('arrayValue', {}).get('values') or ([doc] if doc.get('mapValue') else [])
                for it in items:
                    f = {k: conv(v) for k, v in it.get('mapValue', {}).get('fields', {}).items()}
                    k = str(f.get('id') or f.get('name') or '').strip().lower()
                    if k:
                        art[k] = [f.get('url_small'), f.get('url_big'), f.get('top_text_color'), f.get('middle_text_color'), f.get('bottom_text_color'), f.get('alt_pos_background'), f.get('alt_pos_text'), f.get('alt_pos_outline')]
            apath = os.path.join(ROOT, 'docs', 'cardart.json')
            try:
                aprev = json.load(open(apath))
            except Exception:
                aprev = None
            art = {**(aprev or {}), **art}
            if art and art != aprev:
                json.dump(art, open(apath, 'w'), separators=(',', ':'), ensure_ascii=False)
            print('card designs:', len(art))
        except Exception as e:
            print('card designs skipped:', e)
    if faces and fprev != faces:
        json.dump({'fields': FACE, 'count': len(faces), 'cards': faces}, open(fpath, 'w'), separators=(',', ':'))
        print('wrote face stats for', len(faces), 'cards')
    out = {'fields': FIELDS, 'updated': time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime()), 'count': len(cards), 'cards': cards}
    path = os.path.join(ROOT, 'data', 'cards.json')
    old = None
    if os.path.exists(path):
        try:
            old = json.load(open(path)).get('cards')
        except Exception:
            pass
    if not a.realm:
        try:
            import evos as EV
            docs, tok = ([], '')
            while True:
                d = fetch(src['firestore_base'] + '/evosStandard?pageSize=300' + ('&pageToken=' + urllib.parse.quote(tok) if tok else ''))
                docs += d.get('documents', [])
                tok = d.get('nextPageToken', '')
                if not tok:
                    break
            ev = EV.read_evos(docs, prefix)
            keep = {c[0] for c in cards}
            rows = EV.build([p for p in by_id.values() if p.get('id') in keep], ev, FIELDS)
            epath = os.path.join(ROOT, 'data', 'evos_all.json')
            prev = json.load(open(epath)) if os.path.exists(epath) else None
            data = {'fields': FIELDS + ['evos', 'base'], 'evos': ev, 'count': len(rows), 'cards': [[r.get(k, '' if k in ('altPositions', 'specialChem') else None) for k in FIELDS + ['evos', 'base']] for r in sorted(rows, key=lambda r: (-r['rating'], r['name'], r['id']))]}
            if not prev or prev.get('cards') != data['cards'] or prev.get('evos') != ev:
                for f in (epath, os.path.join(ROOT, 'docs', 'evos_all.json')):
                    json.dump(data, open(f, 'w'), separators=(',', ':'), ensure_ascii=False)
                print('wrote', len(rows), 'evo cards from', len(ev), 'evos')
            else:
                print('no change in evo cards')
        except Exception as e:
            print('evo cards skipped:', e)
    if old == cards:
        print('no change in card data')
        return
    json.dump(out, open(path, 'w'), separators=(',', ':'), ensure_ascii=False)
    json.dump(out, open(os.path.join(ROOT, 'docs', 'cards.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    print('wrote', len(cards), 'cards')
if __name__ == '__main__':
    main()
