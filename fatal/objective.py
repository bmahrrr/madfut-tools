import random, time
from .myclub import Pool, fits, set_icon_limit, stat_strength as secondary
from .game import play
KEY = {'club': 'clubId', 'nation': 'nationId', 'league': 'leagueId'}
GAP = 2
MAX_DROP = {'duels': 0.005, 'matches': 0.03}

def build_objective(obj, series, owned_cards, base_ids, refs, seconds=60, seed=1, log=print):
    set_icon_limit(series)
    rng = random.Random(seed)
    me = Pool(series, owned_cards)
    by = {c['id']: c for c in me.cards}
    inGroup = (lambda c: c['position'] == obj['gid']) if obj['on'] == 'position' else lambda c: c[KEY[obj['on']]] == obj['gid']
    G = sorted((c for c in me.cards if inGroup(c)), key=lambda c: -c['T3'])
    base = [by[i] for i in base_ids if i in by]
    while G and 5 <= len(base) < 11:
        opts = {c['id']: c for p in me.pos_top for c in me.pos_top[p]}
        used = {c['pid'] for c in base}
        best = None
        for c in opts.values():
            if c['pid'] in used:
                continue
            t = base + [c]
            if len(t) == 11 and (not fits(t)):
                continue
            v = secondary(me.eff(t)) if len(t) == 11 else c['T3']
            if best is None or v > best[0]:
                best = (v, c)
        if best is None:
            break
        base.append(best[1])
    if len(base) != 11 or not G:
        return {'skip': 'no cards' if not G else 'no best team', 'group_cards': len(G)}
    R = [me.eff(r) for r in refs]
    res = lambda E: [play(E, O, 0)[0] + play(E, O, 1)[0] for O in R]
    E0 = me.eff(base)
    s0 = secondary(E0)
    floor = s0 * (1 - MAX_DROP[obj['kind']])
    best_stat = [max(e[:3]) for e in E0]
    gk = [b for c, b in zip(base, best_stat) if c['position'] == 'GK']
    out = sorted((b for c, b in zip(base, best_stat) if c['position'] != 'GK'))
    thr_out = out[len(out) // 2] - GAP if out else 0
    thr_gk = (gk[0] if gk else thr_out + GAP) - GAP
    thr = lambda c: thr_gk if c['position'] == 'GK' else thr_out
    if obj['kind'] == 'duels':
        capable = lambda c: max(c['bA'], c['bC'], c['bD']) + 2 >= thr(c)
        inG = lambda c: inGroup(c) and capable(c)
        G = [c for c in G if capable(c)]
        if not G:
            return {'skip': 'too weak', 'group_cards': 0}
    else:
        inG = inGroup
    cnt = lambda t: sum((1 for c in t if inG(c)))
    target = 11 if obj['kind'] == 'duels' else obj['min']

    def safe(t):
        if not fits(t):
            return None
        E = me.eff(t)
        s = secondary(E)
        if s < floor:
            return None
        return s
    sw = {c['id']: c for c in G[:40]}
    for p in {q for c in G for q in c['P']}:
        for c in [c for c in G if p in c['P']][:3]:
            sw[c['id']] = c
    SW = list(sw.values())
    fill = {}
    for x in base + G[:20]:
        for k in ('nationId', 'leagueId', 'clubId'):
            for c in me.by[k][x[k]][:15]:
                fill[c['id']] = c
    for c in me.auto[:30]:
        fill[c['id']] = c
    for p in {q for x in base for q in x['P']}:
        for c in me.pos_top.get(p, []):
            fill[c['id']] = c
    FL = list(fill.values())
    cur, cs = (base[:], s0)
    t0 = time.time()
    while cnt(cur) < target and time.time() - t0 < seconds:
        used = {c['pid'] for c in cur}
        singles = []
        for i in range(11):
            if inG(cur[i]):
                continue
            for c in SW:
                if c['pid'] in used:
                    continue
                t = cur[:i] + [c] + cur[i + 1:]
                if not fits(t):
                    continue
                singles.append((secondary(me.eff(t)), i, t))
        singles.sort(key=lambda z: -z[0])
        best = None
        for s, i, t in singles:
            if s < floor:
                break
            if safe(t) is not None:
                best = (s, t)
                break
        if best is None:
            for s, i, t in singles[:6]:
                if time.time() - t0 > seconds:
                    break
                new = t[i]
                u2 = {c['pid'] for c in t}
                link = {c['id']: c for k in ('nationId', 'leagueId', 'clubId') for c in me.by[k][new[k]][:15]}
                for c in me.auto[:15]:
                    link[c['id']] = c
                for j in range(11):
                    if j == i or inG(t[j]):
                        continue
                    for c in link.values():
                        if c['pid'] in u2:
                            continue
                        v = safe(t[:j] + [c] + t[j + 1:])
                        if v is not None and (best is None or v > best[0]):
                            best = (v, t[:j] + [c] + t[j + 1:])
                if best:
                    break
        if best is None:
            break
        cs, cur = best
        log(f"  {cnt(cur)} objective cards, strength {cs:.0f} / {s0:.0f}: {[c['name'] for c in cur]}")
    g = cnt(cur)
    if g == 0 or (obj['kind'] == 'matches' and g < obj['min']):
        return {'skip': 'not safe', 'group_cards': len(G), 'most': g}
    end = time.time() + seconds / 3
    while time.time() < end:
        i = rng.randrange(11)
        if inG(cur[i]) and cnt(cur) <= g:
            continue
        c = rng.choice(FL)
        if any((z['pid'] == c['pid'] for k, z in enumerate(cur) if k != i)):
            continue
        t = cur[:i] + [c] + cur[i + 1:]
        if cnt(t) < g:
            continue
        v = safe(t)
        if v is not None and v > cs:
            cs, cur = (v, t)
    E = me.eff(cur)
    lab = {1: 'WIN', 0: 'DRAW', -1: 'LOSS'}
    ok = [c['id'] for c, e in zip(cur, E) if inG(c) and (obj['kind'] != 'duels' or max(e[:3]) >= thr(c))]
    if not ok:
        return {'skip': 'too weak', 'group_cards': len(G)}
    return {'g': len(ok), 'team_ids': [c['id'] for c in cur], 'obj_ids': ok, 'strength': round(cs / s0 * 100, 1), 'group_cards': len(G), 'reddit': [{'you_lead_first': lab[play(E, O, 0)[0]], 'they_lead_first': lab[play(E, O, 1)[0]]} for O in R]}
