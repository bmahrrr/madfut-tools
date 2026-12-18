import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from fatal.core import load_cards
RES = os.path.join(ROOT, os.environ.get('RES_DIR') or os.path.join('docs', 'results'))
os.makedirs(RES, exist_ok=True)

def week():
    return json.load(open(os.path.join(ROOT, os.environ.get('WEEK_FILE') or os.path.join('config', 'week.json'))))

def resolve_team(spec, by_id, cards):
    out = []
    for s in spec:
        if s in by_id:
            out.append(by_id[s])
            continue
        if str(s).startswith('evx_'):
            from fatal.core import load_evos_all
            ev = next((c for c in load_evos_all() if c['id'] == s), None)
            if ev:
                out.append(ev)
                continue
        name, _, r = str(s).partition('@')
        m = [c for c in cards if c['name'].lower() == name.strip().lower() and (not r or c['rating'] == int(r))]
        if not m:
            raise SystemExit(f"Could not find card '{s}'")
        out.append(max(m, key=lambda c: c['rating']))
    return out

def variants():
    try:
        return json.load(open(os.path.join(ROOT, 'config', 'variants.json')))
    except FileNotFoundError:
        return {}

def variant_keys(mode, keys):
    v = variants().get(mode, {})
    return [f"{k}--{x['id']}" for k in keys for x in v.get('*', []) + v.get(k, [])]

def new_variant(f):
    return '--' in f and (f.startswith('sim_') or '--allevo' in f)

def evos_seen():
    try:
        return sorted((e['name'] for e in json.load(open(os.path.join(ROOT, 'data', 'evos_all.json'))).get('evos', [])))
    except Exception:
        return []

def uses_extra_evo(players):
    return any((str(p.get('id', '')).startswith('evx_') for p in players))

def variant_of(base, vid, mode='myclub'):
    v = variants().get(mode, {})
    return next((x for x in v.get('*', []) + v.get(base, []) if x['id'] == vid))

def apply_variant(variant, owned, allc, by_id):
    from fatal.core import load_evos_all
    if variant.get('include') == 'evos_all':
        mine = {(c.get('baseId'), tuple(c['evos'])) for c in owned if c.get('evos')}
        ext = [c for c in load_evos_all() if (c.get('baseId'), tuple(c['evos'])) not in mine]
        print('Version', variant['label'], 'with', len(ext), 'possible Evo cards')
        owned, allc = (owned + ext, allc + ext)
        by_id.update({c['id']: c for c in ext})
    rules = variant.get('exclude') or []
    same = lambda c, f, val: val.lower() in str(c.get(f[:-4]) or '').lower() if f.endswith('_has') else c.get(f) == val
    hit = lambda c: any((all((same(c, f, val) for f, val in rule.items())) for rule in rules))
    gone = [c for c in owned if hit(c)]
    return ([c for c in owned if not hit(c)], allc, hit, gone)

def not_owned():
    return {x for x in os.environ.get('NOT_OWNED', '').split(',') if x}

def team_sig(d):
    t = d.get('team') or (d.get('teams') or [None])[0]
    return (t.get('formation'), sorted((p['id'] for p in t['players']))) if t and t.get('players') else None

def save(name, data):
    data['built'] = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())
    data['week'] = week().get('week')
    try:
        prev = json.load(open(os.path.join(RES, name)))
    except Exception:
        prev = None
    same = prev and prev.get('week') == data['week'] and (team_sig(prev) == team_sig(data))
    data['changed'] = prev.get('changed') or prev.get('built') if same else data['built']
    if not_owned():
        data['not_owned_ids'] = sorted(not_owned())
    if os.environ.get('REQ_CREATED'):
        data['request_created'] = os.environ['REQ_CREATED']
    json.dump(data, open(os.path.join(RES, name), 'w'), ensure_ascii=False, indent=1)
    print('saved', name)

def patched_candidates(prev, s, owned, per_slot=5, limit=12):
    from fatal.core import effective, pid
    have = {c['id']: c for c in owned}
    team = [(p['slot'], have.get(p['id'])) for p in prev['team']['players']]
    gaps = [i for i, (sl, c) in enumerate(team) if c is None]
    if not gaps or len(gaps) > 4:
        return []
    fits = lambda c, sl: sl == c.get('position') or sl in str(c.get('altPositions') or '').split(',')
    teams = [[c for _, c in team]]
    for i in gaps:
        sl, nxt = (team[i][0], [])
        for t in teams:
            used = {pid(c) for c in t if c}
            opts = []
            for c in owned:
                if not fits(c, sl) or pid(c) in used:
                    continue
                tt = t[:i] + [c] + t[i + 1:]
                if any((x is None for x in tt)):
                    opts.append((c['attack'] + c['control'] + c['defense'], tt))
                    continue
                E, ch = effective(tt, s)
                opts.append((sum(ch) * 6 + sum((e[0] + e[1] + e[2] for e in E)), tt))
            nxt += [tt for _, tt in sorted(opts, key=lambda z: -z[0])[:per_slot]]
        teams = nxt[:limit * 3]
    out = []
    for t in teams:
        if all(t):
            E, ch = effective(t, s)
            out.append((sum(ch) * 6 + sum((e[0] + e[1] + e[2] for e in E)), t))
    out.sort(key=lambda z: -z[0])
    print('patched candidates:', len(out[:limit]))
    return [(f'Best Team, Swapped {n + 1}', t) for n, (_, t) in enumerate(out[:limit])]

def attach_refs(out, tm, refs, me, field, s):
    from fatal.game import play
    from fatal.core import describe
    t = out['team']
    have = [n for n in t.get('results', {}) if n.startswith('reference')]
    if not refs or len(have) == len(refs):
        return False
    E, lab = (me.eff(tm), {1: 'WIN', 0: 'DRAW', -1: 'LOSS'})
    res = {f'reference {i + 1}': {'you_lead_first': lab[play(E, field.eff(r), 0)[0]], 'they_lead_first': lab[play(E, field.eff(r), 1)[0]]} for i, r in enumerate(refs)}
    t['results'] = {**res, **{n: v for n, v in t.get('results', {}).items() if not n.startswith('reference')}}
    ot = {f'reference {i + 1}': describe(r, s) for i, r in enumerate(refs)}
    t['opponent_teams'] = {**ot, **{n: v for n, v in (t.get('opponent_teams') or {}).items() if not n.startswith('reference')}}
    print('Reddit results added:', res)
    return True

def mc_pick(key, owned, allc, by_id, no_names):
    import glob as _g, random
    from fatal.myclub import Pool, Unbeat, set_icon_limit, fits, pscore, optimize, _key, upgrade_dominated
    from fatal.core import describe
    from fatal.par import pmap
    s = next((x for x in week()['myclub'] if x['key'] == key))
    set_icon_limit(s)
    me, field = (Pool(s, owned), Pool(s, allc))
    mine, fid = ({c['id']: c for c in me.cards}, {c['id']: c for c in field.cards})
    raws = []
    for f in sorted(_g.glob(os.path.join(RES, f'myclub_{key}.*.raw'))):
        try:
            raws.append((f.rsplit('.', 2)[1], json.load(open(f))))
        except Exception as e:
            print('search not read:', f, e)
    cands = []
    for t, r in raws:
        tm = [mine.get(p['id']) for p in r['team']['players']]
        if all(tm) and fits(tm) and (_key(tm) not in {_key(c[1]) for c in cands}):
            cands.append((f'search {t}', tm, r))
    prev = None
    try:
        prev = json.load(open(os.path.join(RES, f'myclub_{key}.json')))
        if prev.get('week') != week().get('week'):
            prev = None
    except Exception:
        prev = None
    if prev:
        tm = [mine.get(p['id']) for p in prev['team']['players']]
        if all(tm) and fits(tm):
            cands = [c for c in cands if _key(c[1]) != _key(tm)] + [('Previous Best', tm, prev)]
    if not cands:
        print('no searches finished: the published team stays')
        return
    print('My Club pick', key, [c[0] for c in cands])
    refs = [[fid[c['id']] for c in resolve_team(t, by_id, allc) if c['id'] in fid] for t in s.get('opponents', [])]
    refs = [r for r in refs if len(r) == 11]
    F, seen = ([], set())

    def add(tm, force=False):
        k = _key(tm)
        if k in seen and (not force):
            return
        seen.add(k)
        F.append((k, tm))
    for r in refs:
        add(r, True)
    for _, r in raws:
        for d in (r['team'].get('opponent_teams') or {}).values():
            tm = [fid.get(p['id']) for p in d.get('players', [])]
            if len(tm) == 11 and all(tm):
                add(tm)
    for _, tm, _ in cands:
        add([fid[c['id']] for c in tm])
    starts = refs + [[fid[c['id']] for c in tm] for _, tm, _ in cands]
    jobs = [(i, k) for i in range(len(cands)) for k in range(2)]

    def counter(j):
        i, k = jobs[j]
        rng = random.Random(int(time.time() // 86400) * 31 + j)
        return optimize(field, list(rng.choice(starts)), [me.eff(cands[i][1])], [1], 150, rng, None, f'pick{j}')[1]
    for tm in pmap(counter, len(jobs)):
        add(tm)
    ub = Unbeat(field, s)
    ub.n_ref = len(refs)
    Es = [field.eff(tm) for _, tm in F]

    def score(i):
        k0, E = (_key(cands[i][1]), me.eff(cands[i][1]))
        per = [pscore(E, O) for j, ((k, _), O) in enumerate(zip(F, Es)) if j < len(refs) or k != k0]
        return ub.full_key(E, per)
    keys = pmap(score, len(cands))
    print('field of', len(F), 'teams')
    best = None
    for (lab, tm, r), k in zip(cands, keys):
        print(f'  {lab}: {k[:5]}')
        if best is None or k > best[0] or (lab == 'Previous Best' and k[:5] >= best[0][:5]):
            best = (k, lab, r)
    k, lab, out = best
    print('picked:', lab)
    for f in _g.glob(os.path.join(RES, f'myclub_{key}.*.raw')):
        os.remove(f)
    tm = [mine.get(p['id']) for p in out['team']['players']]
    up = upgrade_dominated(me, tm, log=print) if all(tm) else tm
    if [c['id'] for c in up] != [c['id'] for c in tm]:
        out['team'].update({x: v for x, v in describe(up, s).items() if x in ('formation', 'players', 'chem')})
    elif lab == 'Previous Best':
        if attach_refs(out, up, refs, me, field, s):
            out['not_owned'] = no_names
            save(f'myclub_{key}.json', out)
        return
    if prev and sorted((p['id'] for p in prev['team']['players'])) == sorted((p['id'] for p in out['team']['players'])):
        out['team'].update({x: prev['team'][x] for x in ('formation', 'players', 'chem') if x in prev['team']})
    out['not_owned'] = no_names
    save(f'myclub_{key}.json', out)

def main():
    global RES
    mode = sys.argv[1]
    if mode == 'list':
        w = week()
        out = {m: [s['key'] for s in w.get(m, [])] for m in ('sim', 'myclub')}
        try:
            EV = json.load(open(os.path.join(ROOT, 'data', 'evos_all.json')))
            ev_names = {e['name'] for e in EV.get('evos', [])}
            ev_cards = [dict(zip(EV['fields'], r)) for r in EV['cards']]
        except Exception:
            ev_names, ev_cards = (set(), [])
        caps = {(m, x['key']): x.get('cap') or (int(x['key']) if str(x['key']).isdigit() else 99) for m in ('sim', 'myclub') for x in w.get(m, [])}

        def built(m, k):
            try:
                d = json.load(open(os.path.join(RES, f'{m}_{k}.json')))
            except Exception:
                return False
            if d.get('week') != w.get('week'):
                return False
            if k.endswith('--allevo') and d.get('evos_seen') is not None:
                new = ev_names - set(d['evos_seen'])
                cap = caps.get((m, k.split('--')[0]), 99)
                if new and any((c['rating'] <= cap and set(c.get('evos') or []) & new for c in ev_cards)):
                    print(f'{m} {k}: new Evo {sorted(new)} can play here, rebuilding', file=sys.stderr)
                    return False
            return True
        named = {x.strip().lower().replace(':', '|') for x in (sys.argv[2] if len(sys.argv) > 2 else '').split(',') if '--' in x}
        out['variants'] = [f'{m}|{k}' for m in ('myclub', 'sim') for k in variant_keys(m, out[m]) if f'{m}|{k}'.lower() in named or not built(m, k)]
        only = (sys.argv[2] if len(sys.argv) > 2 else 'all').strip().lower()
        if only in ('sim', 'myclub'):
            out = {m: [x for x in v if (x.split('|')[0] if m == 'variants' else m) == only] for m, v in out.items()}
        elif ':' in only or only == '':
            want = {(m.strip(), k.strip().lower()) for m, _, k in (x.partition(':') for x in only.split(',') if x.strip())}
            mk = lambda mm, x: tuple(x.lower().split('|')) if mm == 'variants' else (mm, x.lower())
            if any(('--' in k for _, k in want)):
                out = {mm: [x for x in v if mk(mm, x) in want] for mm, v in out.items()}
            else:
                out = {mm: [x for x in v if (mk(mm, x)[0], mk(mm, x)[1].split('--')[0]) in want] for mm, v in out.items()}
        print(json.dumps(out))
        return
    if mode == 'archive':
        import shutil
        try:
            old = json.load(open(os.path.join(RES, 'week.json'))).get('week')
        except Exception:
            old = None
        if not old or old == week().get('week'):
            print('same week, nothing to archive')
            return
        dest = os.path.join(ROOT, 'docs', 'vault', old)
        os.makedirs(dest, exist_ok=True)
        kept = [f for f in os.listdir(RES) if f.startswith(('myclub_', 'sim_')) or f == 'week.json']
        for f in kept:
            shutil.copy(os.path.join(RES, f), dest)
        vi = os.path.join(ROOT, 'docs', 'vault', 'index.json')
        try:
            v = json.load(open(vi))
        except Exception:
            v = {'weeks': []}
        allf = sorted((f for f in kept if f != 'week.json'))
        v['weeks'] = [x for x in v['weeks'] if x['week'] != old] + [{'week': old, 'files': [f for f in allf if not new_variant(f)], 'all': allf}]
        v['weeks'].sort(key=lambda x: x['week'], reverse=True)
        json.dump(v, open(vi, 'w'), indent=1)
        for f in kept:
            if f != 'week.json':
                os.remove(os.path.join(RES, f))
        mine = os.path.join(RES, 'mine')
        if os.path.isdir(mine):
            shutil.rmtree(mine)
        print('archived', old, len(kept), 'files')
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import season_cards
            season_cards.save(old)
        except Exception as e:
            print('season card list not saved:', e)
        return
    if mode == 'objplan':
        w = week()
        out = []
        objs = json.load(open(os.path.join(ROOT, 'docs', 'objectives.json'))).get('objectives', [])
        force = len(sys.argv) > 2 and sys.argv[2] == 'all'
        for o in objs:
            for s in w.get('myclub', []):
                if not 70 <= (s.get('cap') or 99) <= 90:
                    continue
                try:
                    pub = json.load(open(os.path.join(RES, f"myclub_{s['key']}.json")))
                except FileNotFoundError:
                    continue
                if pub.get('week') != w.get('week'):
                    continue
                ids = [p['id'] for p in pub['team']['players']]
                try:
                    cur = json.load(open(os.path.join(RES, f"objective_{o['id']}_{s['key']}.json")))
                    if not force and cur.get('week') == w.get('week') and (cur.get('base_ids') == ids) and (cur.get('objective') == o):
                        continue
                except FileNotFoundError:
                    pass
                out.append({'id': o['id'], 'key': s['key']})
        print(json.dumps(out))
        return
    if mode == 'index':
        w = week()
        keys = {'myclub_' + s['key'] for s in w.get('myclub', [])} | {'sim_' + s['key'] for s in w.get('sim', [])}
        for m in ('myclub', 'sim'):
            keys |= {f'{m}_{k}' for k in variant_keys(m, [s['key'] for s in w.get(m, [])])}
        try:
            objs = json.load(open(os.path.join(ROOT, 'docs', 'objectives.json')))['objectives']
        except FileNotFoundError:
            objs = []
        keys |= {f"objective_{o['id']}_{s['key']}" for o in objs for s in w.get('myclub', [])}
        files = sorted((f for f in os.listdir(RES) if f.endswith('.json') and f not in ('index.json', 'week.json', 'extras.json') and (not f.startswith(('myclub_', 'sim_', 'objective_')) or f[:-5] in keys)))
        json.dump({'week': w.get('week'), 'files': [f for f in files if not new_variant(f)], 'all': files, 'series': {'sim': w.get('sim', []), 'myclub': [{k: v for k, v in s.items() if k != 'opponents'} for s in w.get('myclub', [])]}}, open(os.path.join(RES, 'index.json'), 'w'), indent=1)
        json.dump(w, open(os.path.join(RES, 'week.json'), 'w'), indent=1, ensure_ascii=False)
        ex = json.load(open(os.path.join(ROOT, 'config', 'extras.json')))
        wk = w.get('week') or ''
        json.dump({'cards': [c for c in ex.get('cards', []) if not (c.get('until_week') and wk and (c['until_week'] <= wk))]}, open(os.path.join(RES, 'extras.json'), 'w'), indent=1, ensure_ascii=False)
        return
    allc = load_cards()
    NO = not_owned()
    ltm = {c['name'] for c in allc if c['id'] in NO and c.get('color') == 'ltm'}
    NO = NO | {c['id'] for c in allc if c.get('color') == 'ltm' and c['name'] in ltm}
    owned = [c for c in allc if c.get('owned', True) and c['id'] not in NO]
    no_names = sorted({c['name'] + (' (every level)' if c.get('color') == 'ltm' else f" {c['rating']}") for c in allc if c['id'] in NO})
    by_id = {c['id']: c for c in allc}
    if mode in ('sim', 'simpick'):
        from fatal.sim import build_sim, best_of
        key = sys.argv[2]
        tag = sys.argv[3] if mode == 'sim' and len(sys.argv) > 3 else None
        if tag == 'b':
            os.environ['SIM_SEARCH'] = '1'
        base, _, vid = key.partition('--')
        s = next((x for x in week()['sim'] if x['key'] == base))
        print('Sim', key)
        variant = None
        if vid:
            variant = variant_of(base, vid, 'sim')
            owned, allc, hit, gone = apply_variant(variant, owned, allc, by_id)
            no_names = sorted({c['name'] + (' (every level)' if c.get('color') == 'ltm' else ' Evo' if c.get('color') == 'evo' else f" {c['rating']}") for c in gone})
            try:
                full = json.load(open(os.path.join(RES, f'sim_{base}.json')))
                if full.get('week') == week().get('week') and full.get('teams'):
                    ft = [by_id[p['id']] for p in full['teams'][0]['players'] if p['id'] in by_id]
                    if variant.get('exclude') and (not any((hit(c) for c in ft))):
                        full.update({'variant': {'id': vid, 'label': variant['label'], 'exclude': variant['exclude'], 'include': None}, 'not_owned': no_names, 'same_as_full': True})
                        full.pop('built', None)
                        print('the main team has no such cards: reused')
                        save(f'sim_{key}.json', full)
                        return
            except FileNotFoundError:
                full = None
        refs = [resolve_team(t, by_id, allc) for t in s.get('opponents', []) + s.get('beat', [])]
        n_reddit = len(refs)
        if variant and variant.get('include'):
            try:
                if len(ft) == 11:
                    refs.append(ft)
            except Exception:
                pass
        try:
            prev = json.load(open(os.path.join(RES, f'sim_{key}.json')))
            if prev.get('week') == week().get('week') and prev.get('teams'):
                sq = [by_id[p['id']] for p in prev['teams'][0]['players'] if p['id'] in by_id]
                if len(sq) == 11 and all((c['id'] not in NO for c in sq)):
                    refs.append(sq)
        except Exception as e:
            print('no previous sim team to start from:', e)
        if mode == 'sim':
            teams = build_sim(s, owned, refs=refs, n_reddit=n_reddit)
            if tag:
                json.dump({'teams': teams}, open(os.path.join(RES, f'sim_{key}.{tag}.raw'), 'w'), ensure_ascii=False)
                print('search', tag, 'saved')
                return
        else:
            import glob as _g
            raws = [json.load(open(f))['teams'] for f in sorted(_g.glob(os.path.join(RES, f'sim_{key}.*.raw')))]
            raws = [r for r in raws if r]
            if not raws:
                print('no searches finished for', key)
                return
            from fatal.sim import set_reddit
            set_reddit(refs[:n_reddit], s)
            cand = [tm for r in raws for tm in r]
            try:
                prev = json.load(open(os.path.join(RES, f'sim_{key}.json')))
                if prev.get('week') == week().get('week') and prev.get('teams'):
                    pt = prev['teams'][0]
                    if all((p['id'] in by_id and p['id'] not in NO for p in pt['players'])):
                        cand.append(dict(pt, source='Previous Best', metrics=dict(pt.get('metrics') or {}, field=(cand[0].get('metrics') or {}).get('field'))))
            except FileNotFoundError:
                pass
            pick = best_of(s, owned, cand)
            if pick.get('source') == 'Previous Best':
                print('previous team is still the best')
            seen = {(pick['formation'], tuple((p['id'] for p in pick['players'])))}
            teams = [pick]
            for r in raws:
                for tm in r:
                    sg = (tm['formation'], tuple((p['id'] for p in tm['players'])))
                    if sg not in seen and len(teams) < 3:
                        seen.add(sg)
                        teams.append(tm)

        def _clash(t):
            ev = [e for p in t.get('players', []) for e in p.get('evos') or ()]
            return len(ev) != len(set(ev))
        if any((_clash(t) for t in teams)):
            print('dropped', sum((_clash(t) for t in teams)), 'team(s) using an Evo twice')
            teams = [t for t in teams if not _clash(t)]
            if not teams:
                print('no valid team for', key)
                return
        out = {'mode': 'sim', 'series': s, 'teams': teams, 'not_owned': no_names}
        if variant:
            out['variant'] = {'id': vid, 'label': variant['label'], 'exclude': variant.get('exclude', []), 'include': variant.get('include')}
        if variant and variant.get('include'):
            out['evos_seen'] = evos_seen()
        if variant and variant.get('include') and teams and (not uses_extra_evo(teams[0]['players'])):
            try:
                full = json.load(open(os.path.join(RES, f'sim_{base}.json')))
                if full.get('week') == week().get('week') and full.get('teams'):
                    out['teams'], out['same_as_full'] = (full['teams'], True)
                    print('no extra Evo used: the main team is shown')
            except FileNotFoundError:
                pass
        save(f'sim_{key}.json', out)
        if mode == 'simpick':
            import glob as _g
            for f in _g.glob(os.path.join(RES, f'sim_{key}.*.raw')):
                os.remove(f)
    elif mode == 'request' and json.load(open(sys.argv[2])).get('mode') == 'rebuild':
        req = json.load(open(sys.argv[2]))
        kind, key = (req.get('kind', 'myclub'), str(req['series']))
        os.environ['NOT_OWNED'] = ','.join(req.get('not_owned', []))
        os.environ['REQ_CREATED'] = req.get('created', '')
        RES = os.path.join(ROOT, 'docs', 'results', 'mine')
        os.makedirs(RES, exist_ok=True)
        print('Personal rebuild', kind, key, 'without', req.get('not_owned'))
        os.environ['QUICK_PATCH'] = '1'
        sys.argv = [sys.argv[0], kind, key] + (['20'] if kind == 'myclub' else [])
        return main()
    elif mode == 'request':
        from fatal.myclub import build_myclub
        path = sys.argv[2]
        req = json.load(open(path))
        stem = os.path.splitext(os.path.basename(path))[0]
        s = next((x for x in week()['myclub'] if x['key'] == str(req['series'])))
        kind = req.get('mode', 'robust')
        minutes = float(req.get('minutes', 60 if kind == 'robust' else 30))
        opps = [resolve_team(t, by_id, allc) for t in req.get('opponents') or []]
        if kind == 'robust':
            opps += [resolve_team(t, by_id, allc) for t in s.get('opponents', [])]
        print('Custom', kind, 'series', s['key'], 'opponents:', len(opps), 'minutes:', minutes)
        team = build_myclub(s, owned, allc, opponents=opps, minutes=minutes, mode=kind, verify=3 if kind == 'robust' else 0)
        save(f'custom_{stem}.json', {'mode': 'custom', 'request': req, 'series': {k: v for k, v in s.items() if k != 'opponents'}, 'opponents': [[c['name'] for c in o] for o in opps], 'team': team})
    elif mode == 'objective':
        from fatal.objective import build_objective
        from fatal.core import describe
        oid, key = (sys.argv[2], sys.argv[3])
        secs = float(sys.argv[4]) if len(sys.argv) > 4 else 60
        obj = next((o for o in json.load(open(os.path.join(ROOT, 'docs', 'objectives.json')))['objectives'] if o['id'] == oid))
        s = next((x for x in week()['myclub'] if x['key'] == key))
        pub = json.load(open(os.path.join(RES, f'myclub_{key}.json')))
        t = pub['team']
        refs = [[by_id[p['id']] for p in v['players'] if p['id'] in by_id] for n, v in t.get('opponent_teams', {}).items() if n.startswith('reference')]
        refs = [r for r in refs if len(r) == 11]
        base_ids = [p['id'] for p in t['players']]
        print('Objective', oid, 'series', key, 'reddit teams:', len(refs))
        r = build_objective(obj, s, owned, base_ids, refs, seconds=secs, seed=int(time.time() // 86400))
        if 'team_ids' in r:
            r['team'] = describe([by_id[i] for i in r.pop('team_ids')], s)
        r.update({'mode': 'objective', 'objective': obj, 'series': {k: v for k, v in s.items() if k != 'opponents'}, 'base_ids': base_ids})
        save(f'objective_{oid}_{key}.json', r)
    elif mode == 'mcpick':
        mc_pick(sys.argv[2], owned, allc, by_id, no_names)
    elif mode == 'mcref':
        from fatal.myclub import Pool, set_icon_limit
        key = sys.argv[2]
        sx = next((x for x in week()['myclub'] if x['key'] == key))
        set_icon_limit(sx)
        me, field = (Pool(sx, owned), Pool(sx, allc))
        mine, fid = ({c['id']: c for c in me.cards}, {c['id']: c for c in field.cards})
        out = json.load(open(os.path.join(RES, f'myclub_{key}.json')))
        refs = [[fid[c['id']] for c in resolve_team(t, by_id, allc) if c['id'] in fid] for t in sx.get('opponents', [])]
        tm = [mine.get(p['id']) for p in out['team']['players']]
        if all(tm) and attach_refs(out, tm, [r for r in refs if len(r) == 11], me, field, sx):
            save(f'myclub_{key}.json', out)
    elif mode == 'myclub':
        from fatal.myclub import build_myclub
        key = sys.argv[2]
        base, _, vid = key.partition('--')
        s = next((x for x in week()['myclub'] if x['key'] == base))
        minutes = float(sys.argv[3]) if len(sys.argv) > 3 else s.get('minutes', 30)
        tag = sys.argv[4] if len(sys.argv) > 4 else None
        variant = None
        if vid:
            variant = variant_of(base, vid)
            owned, allc, hit, gone = apply_variant(variant, owned, allc, by_id)
            no_names = sorted({c['name'] + (' (every level)' if c.get('color') == 'ltm' else ' Evo' if c.get('color') == 'evo' else f" {c['rating']}") for c in gone})
            if gone:
                print('Variant', variant['label'], 'without', len(gone), 'cards')
            try:
                full = json.load(open(os.path.join(RES, f'myclub_{base}.json')))
                if variant.get('exclude') and full.get('week') == week().get('week') and (not any((hit(by_id[p['id']]) for p in full['team']['players'] if p['id'] in by_id))):
                    full.update({'variant': {'id': vid, 'label': variant['label'], 'exclude': variant.get('exclude', []), 'include': variant.get('include')}, 'not_owned': no_names, 'same_as_full': True})
                    full.pop('built', None)
                    print('the all-cards team has no such cards: reused')
                    save(f'myclub_{key}.json', full)
                    return
            except FileNotFoundError:
                pass
        opps = [resolve_team(t, by_id, allc) for t in s.get('opponents', [])]
        print('My Club', key, 'opponents:', len(opps))
        kind = s.get('mode', 'robust')
        cands = [(f'Reddit Reference Team {i + 1}', o) for i, o in enumerate(opps)]
        if variant and variant.get('include'):
            try:
                full = json.load(open(os.path.join(RES, f'myclub_{base}.json')))
                if full.get('week') == week().get('week'):
                    ft = [by_id[p['id']] for p in full['team']['players'] if p['id'] in by_id]
                    if len(ft) == 11:
                        cands.append(('Recommended Evos Team', ft))
            except Exception:
                pass
        try:
            mt = json.load(open(os.path.join(ROOT, 'docs', 'myteams.json')))
            if not variant and mt.get('week') == week().get('week') and (key in mt.get('teams', {})):
                cands.append(('Hand-Built Team', resolve_team(mt['teams'][key]['ids'], by_id, allc)))
        except Exception as e:
            print('no hand-built team:', e)
        try:
            SHARED = os.path.join(ROOT, os.environ.get('RES_DIR') or os.path.join('docs', 'results'))
            prev = json.load(open(os.path.join(SHARED, f'myclub_{key}.json')))
            if json.load(open(os.path.join(SHARED, 'week.json'))).get('week') == week().get('week'):
                cands.append(('Previous Best', [by_id[p['id']] for p in prev['team']['players'] if p['id'] in by_id]))
        except Exception as e:
            print('no previous team:', e)
            prev = None
        if os.environ.get('QUICK_PATCH') and prev:
            cands = [c for c in cands if c[0] != 'Previous Best'] + patched_candidates(prev, s, owned)
        import signal

        def _late(*_):
            raise TimeoutError
        signal.signal(signal.SIGALRM, _late)
        signal.alarm(int(minutes * 60 * 1.25 + 900 + 2700))
        try:
            day = int(time.time() // 86400)
            team = build_myclub(s, owned, allc, opponents=opps, minutes=minutes, mode=kind, seed=day + 100000 * 'abc'.find(tag or 'a'), verify=3 if kind == 'robust' else 0, candidates=cands)
        except TimeoutError:
            print('time limit reached: the current team stays')
            return
        finally:
            signal.alarm(0)
        try:
            if prev and sorted((p['id'] for p in prev['team']['players'])) == sorted((p['id'] for p in team['players'])):
                team.update({k: prev['team'][k] for k in ('formation', 'players', 'chem') if k in prev['team']})
        except Exception as e:
            print('could not keep the slots:', e)
        out = {'mode': 'myclub', 'series': {k: v for k, v in s.items() if k != 'opponents'}, 'opponents': [[c['name'] for c in o] for o in opps], 'team': team, 'not_owned': no_names}
        if variant:
            out['variant'] = {'id': vid, 'label': variant['label'], 'exclude': variant.get('exclude', []), 'include': variant.get('include')}
        if tag:
            json.dump(out, open(os.path.join(RES, f'myclub_{key}.{tag}.raw'), 'w'), ensure_ascii=False)
            print('search', tag, 'saved')
            return
        if variant and variant.get('include'):
            out['evos_seen'] = evos_seen()
        if variant and variant.get('include') and (not uses_extra_evo(team['players'])):
            try:
                full = json.load(open(os.path.join(RES, f'myclub_{base}.json')))
                if full.get('week') == week().get('week') and full.get('team'):
                    out['team'], out['same_as_full'] = (full['team'], True)
                    print('no extra Evo used: the main team is shown')
            except FileNotFoundError:
                pass
        save(f'myclub_{key}.json', out)
if __name__ == '__main__':
    main()
