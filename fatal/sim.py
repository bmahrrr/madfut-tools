import time
from .core import CTRL, ATT, DEF, AUTO, full_chem, FORMATIONS, SIM_FORMATIONS, boosted, effective, describe, pid, is_special
from .milp import build
from .par import pmap
import itertools
FILL = [{'ST', 'CF'}, {'LW', 'RW'}, {'CAM'}, {'LM', 'RM'}, {'CM'}, {'CDM'}, {'LB', 'RB'}, {'CB'}, {'GK'}]
RULES2 = __import__('os').environ.get('SIM_RULES', '2') == '2'

def _weights_without(slots, mainpos, out):
    n = len(slots)
    w = [0.0] * n
    avail = [i for i, s in enumerate(slots) if s in ATT and i != out]
    if len(avail) >= 3:
        for i in avail:
            w[i] = 1 / len(avail)
        return w
    for i in avail:
        w[i] = 1 / 3
    need = 3 - len(avail)
    rest = [i for i in range(n) if i != out and i not in avail]
    for lvl in FILL:
        if need <= 0:
            break
        g = [i for i in rest if mainpos[i] in lvl]
        if not g:
            continue
        share = min(need, len(g)) / len(g)
        for i in g:
            w[i] = share / 3
        need -= min(need, len(g))
    return w

def attack_weights(slots, mainpos):
    n = len(slots)
    N = [i for i, s in enumerate(slots) if s in ATT]
    C = [i for i, s in enumerate(slots) if s in CTRL]
    if RULES2:
        ws = [_weights_without(slots, mainpos, i) for i in C or [None]]
        return [sum(v) / len(ws) for v in zip(*ws)]
    picks = list(itertools.combinations(C, 3)) if len(C) >= 3 else [tuple(C)]
    w = [0.0] * n
    for P in picks:
        avail = [i for i in N if i not in P]
        if len(avail) >= 3:
            for i in avail:
                w[i] += 1 / len(avail)
            continue
        for i in avail:
            w[i] += 1 / 3
        need = 3 - len(avail)
        rest = [i for i in range(n) if i not in P and i not in avail]
        for lvl in FILL:
            if need <= 0:
                break
            g = [i for i in rest if mainpos[i] in lvl]
            if not g:
                continue
            share = min(need, len(g)) / len(g)
            for i in g:
                w[i] += share / 3
            need -= min(need, len(g))
    return [x / len(picks) for x in w]

def _pool(series, cards):
    pool = []
    for c in cards:
        if c['rating'] > series['cap']:
            continue
        a, k, d = boosted(c, series.get('boosts', []))
        c = dict(c)
        c['A'], c['C'], c['D'] = (a, k, d)
        c['_i'] = len(pool)
        pool.append(c)
    return pool

def _max_attack(pool, series):
    return max((x['A'] for x in pool if x['P'] & ATT)) + 2 + sum((b.get('att', 0) for b in series.get('bonuses', [])))
OPP = None
MAXA = None
FIELD = None
MATCH_TB = __import__('os').environ.get('SIM_TB') == 'match'
CARD_DUEL = False
REDDIT = []

def _cw(x, y):
    if x[1] != y[1]:
        return (1.0, 0.0) if x[1] > y[1] else (0.0, 0.0)
    w = o = 0
    for u, v in ((x[0], y[0]), (x[2], y[2]), (x[0] + x[1] + x[2], y[0] + y[1] + y[2])):
        if u > v:
            w += 1
        elif u == v:
            o += 1
    return (w / 3, o / 3)

def _aw(x, y):
    if x[0] != y[2]:
        return 1.0 if x[0] > y[2] else 0.0
    return ((1 if x[1] > y[1] else 0) + (1 if x[0] + x[1] + x[2] > y[0] + y[1] + y[2] else 0)) / 2

def _match2(A, B):
    if not A['WX'] or not B['WX']:
        return (0.5, 0, 0)
    n = len(A['WX']) * len(B['WX'])
    wa = {i: 0.0 for i in A['WX']}
    wb = {i: 0.0 for i in B['WX']}
    for i in wa:
        for j in wb:
            w, o = _cw(A['E'][i], B['E'][j])
            wa[i] += w
            wb[j] += 1 - w - o

    def goals(T, O, won):
        D = [O['E'][k] for k, s in enumerate(O['slots']) if s in DEF]
        g = [sum((_aw(x, y) for y in D)) / len(D) if u else 0.0 for x, u in zip(T['E'], T['W'])]
        return sum((v * sum((a * b for a, b in zip(T['WX'][i], g))) for i, v in won.items() if v)) / n
    return (sum(wa.values()) / n, goals(A, B, wa), goals(B, A, wb))

def _match(A, B):
    if RULES2:
        return _match2(A, B)
    C1 = [A['E'][i] for i, s in enumerate(A['slots']) if s in CTRL]
    C2 = [B['E'][i] for i, s in enumerate(B['slots']) if s in CTRL]
    D1 = [A['E'][i] for i, s in enumerate(A['slots']) if s in DEF]
    D2 = [B['E'][i] for i, s in enumerate(B['slots']) if s in DEF]
    if not C1 or not C2:
        return (0.5, 0, 0)
    pc = po = 0.0
    for x in C1:
        for y in C2:
            w, o = _cw(x, y)
            pc += w
            po += o
    n = len(C1) * len(C2)
    pc /= n
    po /= n

    def pa(T, D):
        s = 0.0
        for i, w in enumerate(T['W']):
            if not w or not D:
                continue
            x = T['E'][i]
            s += w * sum((_aw(x, y) for y in D)) / len(D)
        return s
    return (pc, pc * pa(A, D2), (1 - pc - po) * pa(B, D1))

def match_odds(p, q):
    from math import comb

    def one(n):
        W = D = L = 0.0
        for a in range(n + 1):
            for b in range(n - a + 1):
                pr = comb(n, a) * comb(n - a, b) * p ** a * q ** b * (1 - p - q) ** (n - a - b)
                if a > b:
                    W += pr
                elif a == b:
                    D += pr
                else:
                    L += pr
        return (W, D, L)
    return one(6)

def points(A, B):
    _, x, y = _match(A, B)
    w, d, _ = match_odds(x, y)
    return 3 * w + d

def _side(sq, slots, series, E=None):
    if E is None:
        E, _ = effective(sq, series)
    pos = [x['position'] for x in sq]
    S = {'slots': slots, 'E': [tuple(e[:3]) for e in E], 'W': attack_weights(slots, pos)}
    if RULES2:
        S['WX'] = {i: _weights_without(slots, pos, i) for i, s in enumerate(slots) if s in CTRL}
    return S

def set_reddit(refs, series):
    global REDDIT
    REDDIT = []
    for ref in refs or []:
        groups = []
        E, _ = effective(ref, series)
        for f in SIM_FORMATIONS:
            slots = FORMATIONS[f]
            used = set()
            order = []
            for sl in slots:
                i = next((j for j, c in enumerate(ref) if j not in used and sl in c['P']), None)
                if i is None:
                    order = None
                    break
                used.add(i)
                order.append(i)
            if order:
                groups.append(_side([ref[i] for i in order], slots, series, [E[i] for i in order]))
        if groups:
            REDDIT.append(groups)

def vs_reddit(sq, slots, series, E=None):
    if not REDDIT:
        return None
    me = _side(sq, slots, series, E)
    worst = None
    for groups in REDDIT:
        m = min((a - b for _, a, b in (_match(me, g) for g in groups)))
        worst = m if worst is None else min(worst, m)
    return round(worst, 4)

def _beat(x, ys, tie=0.5):
    return sum((w * (1 if x > y else tie if x == y else 0) for y, w in ys))
_GC = {}

def _gA(prof, c, off):
    k = ('A', id(prof), c['_i'], off)
    if k not in _GC:
        x = (c['A'] + off, c['C'] + off, c['D'] + off)
        _GC[k] = 100 * sum((w * _aw(x, y) for y, w in prof['DF']))
    return _GC[k]

def _gD(prof, c, off):
    k = ('D', id(prof), c['_i'], off)
    if k not in _GC:
        x = (c['A'] + off, c['C'] + off, c['D'] + off)
        _GC[k] = 100 * sum((w * (1 - _aw(y, x)) for y, w in prof['AF']))
    return _GC[k]

def _gC(prof, c, off):
    k = ('C', id(prof), c['_i'], off)
    if k not in _GC:
        x = (c['A'] + off, c['C'] + off, c['D'] + off)
        _GC[k] = 100 * sum((w * _cw(x, y)[0] for y, w in prof['CF']))
    return _GC[k]
TIE_ATT = 0.85

def opp_profile(teams):
    C, A, D, CF, AF, DF = ([], [], [], [], [], [])
    n = len(teams)
    for team, slots, series in teams:
        E, _ = effective(team, series)
        W = attack_weights(slots, [x['position'] for x in team])
        ci = [i for i, s in enumerate(slots) if s in CTRL]
        di = [i for i, s in enumerate(slots) if s in DEF]
        C += [(E[i][1], 1 / (n * len(ci))) for i in ci]
        CF += [(tuple(E[i][:3]), 1 / (n * len(ci))) for i in ci]
        D += [(E[i][2], 1 / (n * len(di))) for i in di]
        A += [(E[i][0], W[i] / n) for i in range(len(slots)) if W[i] > 0]
        DF += [(tuple(E[i][:3]), 1 / (n * len(di))) for i in di]
        AF += [(tuple(E[i][:3]), W[i] / n) for i in range(len(slots)) if W[i] > 0]
    return {'C': C, 'A': A, 'D': D, 'CF': CF, 'AF': AF, 'DF': DF}

def evaluate(team, slots, series):
    E, ch = effective(team, series)
    C = [E[i][1] for i, s in enumerate(slots) if s in CTRL]
    CT = sum((E[i][0] + E[i][1] + E[i][2] for i, s in enumerate(slots) if s in CTRL))
    W = attack_weights(slots, [x['position'] for x in team])
    A = [E[i][0] for i in range(len(slots)) if W[i] > 0]
    D = [E[i][2] for i, s in enumerate(slots) if s in DEF]
    att_exp = sum((W[i] * E[i][0] for i in range(len(slots))))
    AT = sum((W[i] * (E[i][0] + E[i][1] + E[i][2]) for i in range(len(slots))))
    DT = sum((E[i][0] + E[i][1] + E[i][2] for i, s in enumerate(slots) if s in DEF))
    bad = sum((1 for i, s in enumerate(slots) if s in CTRL and ch[i] < 3))
    seen_evo = set()
    for x in team:
        for e in x.get('evos') or ():
            if e in seen_evo:
                bad += 99
            seen_evo.add(e)
    floor = series.get('attack_floor', 0 if str(series.get('key')) == 'X' else series.get('cap', 0) - 1)
    weak = [team[i]['name'] for i in range(len(slots)) if W[i] >= 0.05 and E[i][0] < floor]
    short = round(sum((W[i] * (floor - E[i][0]) for i in range(len(slots)) if W[i] >= 0.05 and E[i][0] < floor)), 3)
    m = lambda v: sum(v) / len(v) if v else 0
    net = None
    p_att = p_def = None
    ctrl_win = None
    if OPP:
        di = [i for i, s in enumerate(slots) if s in DEF]
        h = m([_beat(c, OPP['C']) for c in C])
        ctrl_win = round(m([sum((w * _cw(tuple(E[i][:3]), y)[0] for y, w in OPP['CF'])) for i, s in enumerate(slots) if s in CTRL]), 4)
        f = sum((W[i] * sum((w * _aw(tuple(E[i][:3]), y) for y, w in OPP['DF'])) for i in range(len(slots)) if W[i] > 0))
        g = m([sum((w * _aw(y, tuple(E[i][:3])) for y, w in OPP['AF'])) for i in di])
        net = round(h * f - (1 - h) * g, 4)
        p_att, p_def = (round(f, 4), round(1 - g, 4))
    vr = vs_reddit(team, slots, series, E)
    h2h = None
    if FIELD:
        me = _side(team, slots, series, E)
        h2h = round(sum((a - b for _, a, b in (_match(me, f) for f in FIELD))) / len(FIELD), 5)
    return {'h2h': h2h, 'ctrl_win': ctrl_win, 'control': round(m(C), 2), 'attack': round(att_exp, 2), 'defence': round(m(D), 2), 'net': net, 'vs_reddit': vr, 'control_cards': sorted(C, reverse=True), 'attack_cards': sorted(A, reverse=True), 'defence_cards': sorted(D, reverse=True), 'p_att': p_att, 'p_def': p_def, 'chem': sum(ch), 'ctrl_not_full': bad, 'def_unbeatable': bool(MAXA) and all((E[i][2] > MAXA for i, s in enumerate(slots) if s in DEF)), 'weak_attackers': weak, 'attack_short': short, 'ctrl_total': round(CT / len(C), 2) if C else 0, 'att_total': round(AT, 2), 'def_total': round(DT / len(D), 2) if D else 0}

def rank_key(ev):
    a, d = (ev['attack'], ev['defence'])
    if CARD_DUEL and ev.get('ctrl_win') is not None:
        ev = dict(ev, control=round(100 * ev['ctrl_win'], 2))
    if MATCH_TB and ev.get('h2h') is not None:
        return (round(ev['control'], 2), ev['h2h'], round(a + d / 3, 2), round(a, 2), round(ev.get('att_total', 0), 2), round(d, 2), round(ev.get('def_total', 0), 2), ev['chem'])
    pa, pd = (ev.get('p_att'), ev.get('p_def'))
    if pa is not None:
        return (round(ev['control'], 2), round(pa + pd / 3, 4), round(pa, 4), round(a + d / 3, 2), round(a, 2), round(ev.get('att_total', 0), 2), round(d, 2), round(ev.get('def_total', 0), 2), ev.get('ctrl_win') or 0, round(ev.get('ctrl_total', 0), 2), ev.get('net') if ev.get('net') is not None else -9, ev['chem'])
    return (round(ev['control'], 2), round(a + d / 3, 2), round(a, 2), round(ev.get('att_total', 0), 2), round(d, 2), round(ev.get('def_total', 0), 2), round(ev.get('ctrl_total', 0), 2), ev.get('net') if ev.get('net') is not None else -9, ev['chem'])

def sim_key(ev):
    vr = ev.get('vs_reddit')
    return (ev['ctrl_not_full'] == 0, ev.get('def_unbeatable', False), -ev.get('attack_short', 0), min(vr, 0) if vr is not None else 0, rank_key(ev))

def polish_chain(team, slots, series, pool, seconds=300, per=25, beam=3, key=None, stats=None):
    key = key or (lambda t: sim_key(evaluate(t, slots, series)))
    t0 = time.time()
    role = lambda s: 1 if s in CTRL else 0 if s in ATT else 2
    B = series.get('boosts', [])
    team = list(team)
    best = key(team)

    def cands(tm, j, n):
        E, _ = effective(tm, series)
        r = role(slots[j])
        used = {pid(x) for k, x in enumerate(tm) if k != j}
        keys = {(f, x.get(f)) for x in tm for f in ('nationId', 'leagueId', 'clubId')}
        out = [c for c in pool if slots[j] in c['P'] and c['id'] != tm[j]['id'] and (pid(c) not in used) and (boosted(c, B)[r] + 2 >= E[j][r] - 1 or any(((f, c.get(f)) in keys for f in ('nationId', 'leagueId', 'clubId'))))]
        out.sort(key=lambda c: -(boosted(c, B)[r] * 10 + sum(boosted(c, B)) / 10))
        return out[:n]

    def step(tm, skip):
        found = []
        for j in range(len(slots)):
            if j in skip:
                continue
            for d in cands(tm, j, per):
                t2 = tm[:j] + [d] + tm[j + 1:]
                if _evo_clash(t2):
                    continue
                found.append((key(t2), j, t2))
        found.sort(key=lambda r: r[0], reverse=True)
        return found[:beam]

    def scan(i, tm=tuple(team)):
        tm = list(tm)
        top = None
        for c in cands(tm, i, per):
            if time.time() - t0 > seconds:
                break
            t1 = tm[:i] + [c] + tm[i + 1:]
            if _evo_clash(t1):
                continue
            for k2, j, t2 in step(t1, {i}):
                for k3, _, t3 in step(t2, {i, j}):
                    if k3 > best and (top is None or k3 > top[0]):
                        top = (k3, t3)
        return top
    found = [r for r in pmap(scan, len(slots)) if r]
    if stats is not None:
        stats['chains'] = stats.get('chains', 0) + 1
    if found:
        k, t3 = max(found, key=lambda r: r[0])
        if k > best:
            return t3
    return team

def _evo_clash(team):
    seen = set()
    for x in team:
        for e in x.get('evos') or ():
            if e in seen:
                return True
            seen.add(e)
    return False

def tie_cleanup(team, slots, series, pool, log=None):
    team = list(team)
    role = lambda s: 1 if s in CTRL else 0 if s in ATT else 2
    changed = True
    while changed:
        changed = False
        E, _ = effective(team, series)
        for i, sl in enumerate(slots):
            r = role(sl)
            used = {pid(x) for k, x in enumerate(team) if k != i}
            cur = (E[i][0] + E[i][1] + E[i][2], E[i][1])
            short0 = evaluate(team, slots, series)['attack_short']
            best = None
            for c in pool:
                if sl not in c['P'] or c['id'] == team[i]['id'] or pid(c) in used:
                    continue
                trial = team[:i] + [c] + team[i + 1:]
                if _evo_clash(trial):
                    continue
                E2, _ = effective(trial, series)
                if E2[i][r] != E[i][r] or any((E2[k][:3] != E[k][:3] for k in range(len(team)) if k != i)):
                    continue
                v = (E2[i][0] + E2[i][1] + E2[i][2], E2[i][1])
                if v > cur and (best is None or v > best[0]):
                    if evaluate(trial, slots, series)['attack_short'] > short0:
                        continue
                    best = (v, c)
            if best:
                if log:
                    log(f"  tie rule: {team[i]['name']} -> {best[1]['name']} at {sl} (same {['attack', 'control', 'defence'][r]}, higher total)")
                team[i] = best[1]
                changed = True
                E, _ = effective(team, series)
    return team

def exact_line(team, slots, series, pool, grp, per_slot=20, seconds=150, links=0):
    t0 = time.time()
    idx = [i for i, sl in enumerate(slots) if sl in grp]
    if not idx:
        return None
    att = bool(set((slots[i] for i in idx)) & ATT)
    st = (lambda x: x['A']) if att else lambda x: x['D']
    rest = [team[i] for i in range(len(slots)) if i not in idx]
    keys = {c['clubId'] for c in team} | {(c['nationId'], c['leagueId']) for c in team}
    used = {pid(c) for c in rest}
    pools = {}
    for sl in {slots[i] for i in idx}:
        el = [x for x in pool if sl in x['P'] and pid(x) not in used]
        pick = {x['id']: x for x in sorted(el, key=lambda x: -st(x))[:per_slot // 3]}
        clubs = {c['clubId'] for c in team}
        nl = {(c['nationId'], c['leagueId']) for c in team}
        by = {}
        for x in el:
            for k in (x['clubId'], (x['nationId'], x['leagueId'])):
                if k in keys:
                    by.setdefault(k, []).append(x)
        extra = sorted({x['id']: x for L in by.values() for x in sorted(L, key=lambda x: -st(x))[:3]}.values(), key=lambda x: (-(x['clubId'] in clubs), -((x['nationId'], x['leagueId']) in nl), -st(x)))
        for x in extra:
            if len(pick) >= per_slot:
                break
            pick[x['id']] = x
        if links:
            score = lambda x: sum((2 * (x['clubId'] == c['clubId']) + (x['nationId'] == c['nationId']) + (x['leagueId'] == c['leagueId']) for c in rest))
            for x in sorted(el, key=lambda x: (-score(x), -st(x)))[:links]:
                pick[x['id']] = x
        for i in idx:
            if slots[i] == sl:
                pick[team[i]['id']] = team[i]
        pools[sl] = list(pick.values())
    order = sorted(set((slots[i] for i in idx)))
    n_of = {sl: sum((1 for i in idx if slots[i] == sl)) for sl in order}
    best = sim_key(evaluate(team, slots, series))
    best_team = None

    def combos(k, chosen, usedp):
        if k == len(order):
            yield chosen
            return
        sl = order[k]
        for comb in itertools.combinations(pools[sl], n_of[sl]):
            ps = [pid(x) for x in comb]
            if len(set(ps)) < len(ps) or any((p in usedp for p in ps)):
                continue
            yield from combos(k + 1, chosen + [(sl, comb)], usedp | set(ps))
    for ch in combos(0, [], set()):
        if time.time() - t0 > seconds:
            break
        it = {sl: list(comb) for sl, comb in ch}
        trial = [it[slots[i]].pop(0) if i in idx else team[i] for i in range(len(slots))]
        k = sim_key(evaluate(trial, slots, series))
        if k > best:
            best, best_team = (k, trial)
    return (slots, best_team) if best_team else None

def resolve_line(form, sq, idx, series, pool, excl=(), time_limit=60):
    bA = lambda c, off: _gA(OPP, c, off)
    bD = lambda c, off: _gD(OPP, c, off)
    slots = FORMATIONS[form]
    fixed = {sq[i]['_i']: slots[i] for i in range(len(slots)) if i not in idx}
    gs = {slots[i] for i in idx}
    keys = {c['clubId'] for c in sq} | {(c['nationId'], c['leagueId']) for c in sq}
    cand = {}
    for sl in gs:
        el = [x for x in pool if sl in x['P'] and x['_i'] not in fixed]
        st = (lambda x: x['A']) if sl in ATT else lambda x: x['D']
        for x in sorted(el, key=lambda x: -st(x))[:150]:
            cand[x['_i']] = x
        by = {}
        for x in el:
            for k in (x['clubId'], (x['nationId'], x['leagueId'])):
                if k in keys:
                    by.setdefault(k, []).append(x)
        for L in by.values():
            for x in sorted(L, key=lambda x: -st(x))[:6]:
                cand[x['_i']] = x
    cards = [pool[i] for i in fixed] + list(cand.values())
    nD = max(1, sum((1 for x in slots if x in DEF)))
    wD = 100 / (3 * nD)
    sw = attack_weights(slots, list(slots))
    slot_w = {}
    for k2, sl in enumerate(slots):
        slot_w[sl] = max(slot_w.get(sl, 0), sw[k2])

    def value(c, s):
        if c['_i'] in fixed:
            return 10000000.0 if fixed[c['_i']] == s else None
        if s not in gs:
            return None
        T = c['A'] + c['C'] + c['D']
        return 100 * slot_w.get(s, 0.2) * (bA(c, -3) + T / 400) if s in ATT else wD * (bD(c, -3) + T / 400)

    def chem_w(c, s):
        if s in gs:
            return 100 * slot_w.get(s, 0.2) * (bA(c, 2) - bA(c, -3)) / 3 if s in ATT else wD * (bD(c, 2) - bD(c, -3)) / 3
        return 0.01 + (100 * slot_w.get(s, 0.2) * (bA(c, 2) - bA(c, -3)) / 3 if s in ATT else 0) + (wD * (bD(c, 2) - bD(c, -3)) / 3 if s in DEF else 0)
    nsq = build(cards, slots, value, chem_weight=chem_w, force_full=lambda c, s: s in CTRL and (not full_chem(c)), time_limit=time_limit, exclude_pids=excl)
    return (evaluate(nsq, slots, series), form, nsq) if nsq else None

def control_variants(results, series, pool, n_teams=4, per_slot=5):
    seen, base = (set(), [])
    for ev, form, sq in results:
        sg = (form, frozenset((c['id'] for c in sq)))
        if sg in seen:
            continue
        seen.add(sg)
        base.append((form, sq))
        if len(base) == n_teams:
            break
    out, vs = ([], set())
    for form, sq in base:
        slots = FORMATIONS[form]
        E, _ = effective(sq, series)
        for i, sl in enumerate(slots):
            if sl not in CTRL:
                continue
            used = {pid(x) for k, x in enumerate(sq) if k != i}
            el = [c for c in pool if sl in c['P'] and c['id'] != sq[i]['id'] and (pid(c) not in used) and (c['C'] + 2 >= E[i][1])]
            for c in sorted(el, key=lambda c: -(c['A'] + c['C'] + c['D']))[:per_slot]:
                v = sq[:i] + [c] + sq[i + 1:]
                sg = (form, frozenset((x['id'] for x in v)))
                if sg not in vs:
                    vs.add(sg)
                    out.append((form, v))
    return out

def variant_line(form, sq, series, pool, seconds=40):
    slots = FORMATIONS[form]
    r = resolve_line(form, sq, [i for i, sl in enumerate(slots) if sl in ('GK', 'CB', 'ST', 'CF')], series, pool)
    if r:
        sq = r[2]
    for grp in ({'GK', 'CB'}, {'ST', 'CF'}):
        r = exact_line(sq, slots, series, pool, grp, per_slot=12, seconds=seconds / 2, links=8)
        if r:
            sq = r[1]
    return (evaluate(sq, slots, series), form, sq)

def polish(team, slots, series, pool, seconds=60, stats=None):
    t0 = time.time()
    cand = {s: [c for c in pool if s in c['P']] for s in set(slots)}
    team = list(team)
    best = sim_key(evaluate(team, slots, series))
    improved = True
    while improved and time.time() - t0 < seconds:
        improved = False
        for i in range(len(slots)):
            used = {pid(x) for k, x in enumerate(team) if k != i}
            for c in cand[slots[i]]:
                if c['id'] == team[i]['id'] or pid(c) in used:
                    continue
                trial = team[:i] + [c] + team[i + 1:]
                k = sim_key(evaluate(trial, slots, series))
                if stats is not None:
                    stats['checked'] = stats.get('checked', 0) + 1
                if k > best:
                    team, best, improved = (trial, k, True)
                    used = {pid(x) for kk, x in enumerate(team) if kk != i}
            if time.time() - t0 > seconds:
                break
    return team

def polish_pairs(team, slots, series, pool, seconds=300, per=40, stats=None):
    t0 = time.time()
    role = lambda s: 1 if s in CTRL else 0 if s in ATT else 2
    team = list(team)
    best = sim_key(evaluate(team, slots, series))
    B = series.get('boosts', [])

    def cands(tm, j, n):
        E, _ = effective(tm, series)
        r = role(slots[j])
        used = {pid(x) for k, x in enumerate(tm) if k != j}
        keys = {(f, x.get(f)) for x in tm for f in ('nationId', 'leagueId', 'clubId')}
        out = [c for c in pool if slots[j] in c['P'] and c['id'] != tm[j]['id'] and (pid(c) not in used) and (boosted(c, B)[r] + 2 >= E[j][r] - 1 or any(((f, c.get(f)) in keys for f in ('nationId', 'leagueId', 'clubId'))))]
        out.sort(key=lambda c: -(boosted(c, B)[r] * 10 + sum(boosted(c, B)) / 10))
        return out[:n]
    improved = True
    while improved and time.time() - t0 < seconds:
        improved = False

        def scan(i, tm=tuple(team), b=best):
            tm = list(tm)
            top = None
            for c in cands(tm, i, per):
                if time.time() - t0 > seconds:
                    break
                t1 = tm[:i] + [c] + tm[i + 1:]
                if _evo_clash(t1):
                    continue
                for j in range(len(slots)):
                    if j == i:
                        continue
                    for d in cands(t1, j, per):
                        t2 = t1[:j] + [d] + t1[j + 1:]
                        if _evo_clash(t2):
                            continue
                        k = sim_key(evaluate(t2, slots, series))
                        if k > b and (top is None or k > top[0]):
                            top = (k, t2)
            return top
        found = [r for r in pmap(scan, len(slots)) if r]
        if stats is not None:
            stats['pairs'] = stats.get('pairs', 0) + 1
        if found:
            k, t2 = max(found, key=lambda r: r[0])
            if k > best:
                team, best, improved = (t2, k, True)
    return team

def build_sim(series, cards, formations=None, margin=4, topk=20, time_limit=300, log=print, refs=(), polish_seconds=150, n_reddit=None):
    """margin: control-position shortlist = every card within `margin` control of the best (2 was too narrow:
    it missed Beste at LM in the 77 series)."""
    search_b = int(__import__('os').environ.get('SIM_SEARCH') or 0) == 1
    global CARD_DUEL
    CARD_DUEL = not search_b
    XL = (24, 200, 10) if search_b else (20, 150, 6)
    CV = (6, 6) if search_b else (4, 5)
    if search_b:
        margin, topk, time_limit = (margin + 1, int(topk * 1.5), int(time_limit * 1.2))
    if __import__('os').environ.get('SMOKE'):
        topk, time_limit, polish_seconds, XL, CV = (4, 5, 5, (6, 5, 2), (2, 3))
    formations = formations or series.get('formations') or SIM_FORMATIONS
    pool = _pool(series, cards)
    _byid = {c['id']: c for c in pool}
    _red = [[_byid.get(c['id']) for c in r] for r in list(refs or [])[:n_reddit if n_reddit is not None else len(refs or [])]]
    set_reddit([r for r in _red if all(r)], series)
    maxC = max((x['C'] for x in pool if x['P'] & CTRL))
    global MAXA
    MAXA = _max_attack(pool, series)
    UNB = {x['_i'] for x in pool if x['D'] + 2 + sum((b.get('def', 0) for b in series.get('bonuses', []))) > MAXA}
    CONFIGS = ((margin, topk, 2, 2), (margin + 2, topk * 3, 4, 3), (margin + 4, topk * 6, 6, 4))
    cap = series.get('cap', 99)
    floor = series.get('attack_floor', 0 if str(series.get('key')) == 'X' else cap - 1)
    results = []
    totals = []
    variants = []
    band = []
    bonus_variants = [{}]
    for b in series.get('bonuses', []):
        k = b['kind']
        mx = b.get('max')

        def with_bonus(v, k=k, b=b, mx=mx):
            v = dict(v)
            if k.startswith('same_'):
                if mx is not None:
                    v['max_same'] = dict(v.get('max_same') or {}, **{k[5:]: mx})
            elif k == 'specials':
                v['group_rules'] = list(v.get('group_rules') or ()) + [(is_special, '<=' if mx is not None else '>=', mx if mx is not None else b['min'])]
            elif mx is not None:
                d = dict(v.get('distinct') or {})
                lo = (d.get(k[:-1]) or (None, None))[0]
                d[k[:-1]] = (lo, mx)
                v['distinct'] = d
            elif k == 'nations':
                v['min_nations'] = b['min']
            elif k == 'types':
                v['min_types'] = b['min']
            elif k in ('clubs', 'leagues'):
                d = dict(v.get('distinct') or {})
                d[k[:-1]] = (b['min'], (d.get(k[:-1]) or (None, None))[1])
                v['distinct'] = d
            return v
        if k in ('nations', 'clubs', 'leagues', 'specials') or (k == 'types' and mx is None) or (k.startswith('same_') and mx is not None):
            bonus_variants = bonus_variants + [with_bonus(v) for v in bonus_variants]

    def job(form, cfg, duel=None, wide=False):
        mg, tk, sm, per = cfg
        slots = FORMATIONS[form]
        cand = set()
        src = []
        for s in {x for x in slots if x in CTRL}:
            el = [x for x in pool if s in x['P']]
            top = max((x['C'] for x in el))
            cand |= {x['_i'] for x in el if x['C'] >= top - mg}
            src += [x for x in el if x['C'] >= top - sm]
        src_club = {x['clubId'] for x in src}
        src_nl = {(x['nationId'], x['leagueId']) for x in src}
        for s in set(slots):
            if s not in CTRL:
                key = (lambda x: x['A']) if s in ATT else lambda x: x['D']
                el = [x for x in pool if s in x['P']]
                cand |= {x['_i'] for x in sorted(el, key=lambda x: -key(x))[:tk]}
                ok = (lambda x: x['A'] >= floor) if s in ATT else lambda x: True
                for gk, keep in ((lambda x: x['clubId'], src_club), (lambda x: (x['nationId'], x['leagueId']), src_nl)):
                    by = {}
                    for x in el:
                        if gk(x) in keep and ok(x):
                            by.setdefault(gk(x), []).append(x)
                    for L in by.values():
                        cand |= {x['_i'] for x in sorted(L, key=lambda x: -key(x))[:per]}
        if wide:
            for s in {x for x in slots if x in CTRL}:
                el = [x for x in pool if s in x['P']]
                key = (lambda x: x['A']) if s in ATT else lambda x: x['C'] + x['D'] / 3
                cand |= {x['_i'] for x in sorted(el, key=lambda x: -key(x))[:tk]}
                for gk, keep in ((lambda x: x['clubId'], src_club), (lambda x: (x['nationId'], x['leagueId']), src_nl)):
                    by = {}
                    for x in el:
                        if gk(x) in keep:
                            by.setdefault(gk(x), []).append(x)
                    for L in by.values():
                        cand |= {x['_i'] for x in sorted(L, key=lambda x: -key(x))[:per]}
        cards_f = [pool[i] for i in cand]
        sw = attack_weights(slots, list(slots))
        slot_w = {}
        for k2, sl in enumerate(slots):
            slot_w[sl] = max(slot_w.get(sl, 0), sw[k2])
        nD = max(1, sum((1 for x in slots if x in DEF)))

        def value(c, s):
            T = c['A'] + c['C'] + c['D']
            v = 0
            if s in CTRL:
                v += 10000 * c['C'] + 0.5 * T
            if s in ATT:
                v += 100 * slot_w.get(s, 0.2) * (c['A'] + T / 400)
            if s in DEF:
                v += 100 / (3 * nD) * (c['D'] + T / 400)
            return v

        def chem_w(c, s):
            return (3 if s in ATT else 0) + (1 if s in DEF else 0) + 0.01
        if duel:
            bA = lambda c, off: _gA(duel, c, off)
            bD = lambda c, off: _gD(duel, c, off)
            wA = lambda s: 100 * slot_w.get(s, 0.2)
            wD = 100 / (3 * nD)

            def value(c, s):
                T = c['A'] + c['C'] + c['D']
                v = 0
                if s in CTRL:
                    v += 10000 * c['C'] + 0.5 * T
                if s in ATT:
                    v += wA(s) * (bA(c, -3) + T / 400)
                if s in DEF:
                    v += wD * (bD(c, -3) + T / 400)
                return v

            def chem_w(c, s):
                return (wA(s) * (bA(c, 2) - bA(c, -3)) / 3 if s in ATT else 0) + (wD * (bD(c, 2) - bD(c, -3)) / 3 if s in DEF else 0) + 0.01

        def full(c, s):
            return s in CTRL and (not full_chem(c))
        return (slots, cards_f, value, chem_w, full)
    jobs = [(form, job(form, cfg), bv) for form in formations for cfg in CONFIGS for bv in bonus_variants]
    for form in formations:
        dslots = [x for x in FORMATIONS[form] if x in DEF and x not in CTRL]
        if all((sum((1 for i in UNB if sl in pool[i]['P'])) >= dslots.count(sl) for sl in set(dslots))) and dslots:
            for cfg in CONFIGS[:2]:
                sl_, cf, val, cw, fu = job(form, cfg)
                val2 = (lambda val: lambda c, s: None if s in DEF and s not in CTRL and (c['_i'] not in UNB) else val(c, s))(val)
                jobs += [(form, (sl_, cf, val2, cw, fu), bv) for bv in bonus_variants]

    def run(i):
        form, (slots, cards_f, value, chem_w, full), bv = jobs[i]
        sq = build(cards_f, slots, value, chem_weight=chem_w, force_full=full, time_limit=time_limit, **bv)
        return (evaluate(sq, slots, series), form, sq, bv) if sq else None
    for r in pmap(run, len(jobs)):
        if not r:
            continue
        ev, form, sq, bv = r
        results.append((ev, form, sq))
        log(f"  {form} {bv or ''}: control {ev['control']} attack {ev['attack']} defence {ev['defence']}")
    style_teams = []

    def style_job(i):
        form, style = STYLES[i]
        slots, cards_f, _, chem_w, full = job(form, CONFIGS[1])
        wt = {'attack': (100, 10000, 100), 'defence': (100, 100, 10000), 'balanced': (100, 100, 100), 'control': (10000, 100, 100), 'mid control, strong defence': (1, 100, 10000)}[style]

        def value(c, s):
            return (wt[0] * c['C'] if s in CTRL else 0) + (wt[1] * c['A'] if s in ATT else 0) + (wt[2] * c['D'] if s in DEF else 0)
        sq = build(cards_f, slots, value, chem_weight=lambda c, s: 1, force_full=full, time_limit=min(time_limit, 60))
        return (evaluate(sq, slots, series), form, sq) if sq else None
    STYLES = [(f, st) for f in formations for st in ('attack', 'balanced', 'defence', 'control', 'mid control, strong defence')]
    for r in pmap(style_job, len(STYLES)):
        if r:
            results.append(r)
            style_teams.append(r)
    byid = {c['id']: c for c in pool}
    ref_sigs = set()
    for k, ref in enumerate(refs or []):
        rc = [byid.get(c['id']) for c in ref]
        if not all(rc):
            log(f'  Reddit team {k + 1}: has cards above the cap, skipped')
            continue
        for form in formations:
            slots = FORMATIONS[form]
            sq = build(rc, slots, lambda c, s: (1000 * c['C'] if s in CTRL else 0) + (3 * c['A'] if s in ATT else 0) + (c['D'] if s in DEF else 0), time_limit=10)
            if sq:
                ev = evaluate(sq, slots, series)
                results.append((ev, form, sq))
                ref_sigs.add((form, frozenset((c['id'] for c in sq)))) if n_reddit is None or k < n_reddit else None
                log(f"  Reddit {k + 1} as {form}: control {ev['control']} attack {ev['attack']} defence {ev['defence']}")
    global OPP
    OPP = None
    results.sort(key=lambda r: sim_key(r[0]), reverse=True)
    prof, sigs = ([], set())
    for ev, form, sq in results:
        sg = (form, frozenset((c['id'] for c in sq)))
        if sg in sigs:
            continue
        sigs.add(sg)
        prof.append((sq, FORMATIONS[form], series))
        if sg in ref_sigs:
            prof += [(sq, FORMATIONS[form], series)] * 2
        if len(sigs) == 6:
            break
    for ev, form, sq in style_teams:
        sg = (form, frozenset((c['id'] for c in sq)))
        if sg not in sigs:
            sigs.add(sg)
            prof.append((sq, FORMATIONS[form], series))
    global FIELD
    FIELD = None
    if prof:
        OPP = opp_profile(prof)
        FIELD = [_side(sq, sl, sr) for sq, sl, sr in prof] if MATCH_TB else None
        results = [(evaluate(sq, FORMATIONS[form], series), form, sq) for ev, form, sq in results]
    if OPP:
        seenf, forms2 = (set(), [])
        for ev, form, sq in sorted(results, key=lambda r: sim_key(r[0]), reverse=True):
            if form not in seenf:
                seenf.add(form)
                forms2.append(form)
            if len(forms2) == 3:
                break
        jobs2 = [(form, job(form, cfg, OPP), bv) for form in forms2 for cfg in CONFIGS[:2] for bv in bonus_variants]

        def run2(i):
            form, (slots, cards_f, value, chem_w, full), bv = jobs2[i]
            sq = build(cards_f, slots, value, chem_weight=chem_w, force_full=full, time_limit=time_limit, **bv)
            return (evaluate(sq, slots, series), form, sq) if sq else None
        for r in pmap(run2, len(jobs2)):
            if r:
                results.append(r)
                log(f"  duel pass {r[1]}: control {r[0]['control']} attack {r[0]['attack']} defence {r[0]['defence']}")

        def run3(i):
            form, (slots, cards_f, value, chem_w, full), bv = jobs2[i]
            v2 = lambda c, s: None if value(c, s) is None else value(c, s) + (49.5 * (c['A'] + c['C'] + c['D']) if s in CTRL else 0)
            sq = build(cards_f, slots, v2, chem_weight=chem_w, force_full=full, time_limit=time_limit, **bv)
            return (evaluate(sq, slots, series), form, sq) if sq else None
        for r in pmap(run3, len(jobs2)):
            if r:
                totals.append(r)
                log(f"  high totals {r[1]}: control {r[0]['control']} attack {r[0]['attack']} defence {r[0]['defence']}")
        BAND_W = (120, 50, 20)
        jobs4 = [(form, cfg, bv, w) for form in forms2 for cfg in CONFIGS[:2] for bv in bonus_variants for w in BAND_W]

        def run4(i):
            form, cfg, bv, w = jobs4[i]
            slots, cards_f, value, chem_w, full = job(form, cfg, OPP)
            v4 = lambda c, sl: None if value(c, sl) is None else value(c, sl) - ((10000 - w) * c['C'] if sl in CTRL else 0)
            sq = build(cards_f, slots, v4, chem_weight=chem_w, force_full=full, time_limit=time_limit, **bv)
            return (evaluate(sq, slots, series), form, sq) if sq else None
        for r in pmap(run4, len(jobs4)):
            if r:
                band.append(r)
                log(f"  control band {r[1]}: control {r[0]['control']} attack {r[0]['attack']} defence {r[0]['defence']}")
        if RULES2:
            jobs5 = [(form, job(form, cfg, OPP, wide=True), bv, w) for form in formations for cfg in CONFIGS[:2] for bv in bonus_variants for w in (150, 300)]

            def run5(i):
                form, (slots, cards_f, value, chem_w, full), bv, w = jobs5[i]
                nC = sum((1 for x in slots if x in CTRL))
                v5 = lambda c, sl: value(c, sl) + (w / nC * _gC(OPP, c, 2) - 10000 * c['C'] if sl in CTRL else 0)
                sq = build(cards_f, slots, v5, chem_weight=chem_w, force_full=full, time_limit=time_limit, **bv)
                return (evaluate(sq, slots, series), form, sq) if sq else None
            for r in pmap(run5, len(jobs5)):
                if r:
                    band.append(r)
                    log(f"  battles pass {r[1]}: control {r[0]['control']} battles {r[0]['ctrl_win']} attack {r[0]['attack']} defence {r[0]['defence']}")
    results.sort(key=lambda r: sim_key(r[0]), reverse=True)
    seen, top = (set(), [])
    for ev, form, sq in results:
        sig = (form, tuple(sorted((c['id'] for c in sq))))
        if sig in seen:
            continue
        seen.add(sig)
        top.append((ev, form, sq))
        if len(top) == 6:
            break
    pol = pmap(lambda i: polish(top[i][2], FORMATIONS[top[i][1]], series, pool, polish_seconds), len(top))
    for (ev, form, sq), p in zip(top, pol):
        slots = FORMATIONS[form]
        pe = evaluate(p, slots, series)
        if sim_key(pe) > sim_key(ev):
            log(f"  polished {form}: control {ev['control']} -> {pe['control']}, attack {ev['attack']} -> {pe['attack']}")
            results.append((pe, form, p))
    results.sort(key=lambda r: sim_key(r[0]), reverse=True)
    if OPP:
        bA = lambda x: _beat(x, OPP['D'], TIE_ATT) * 100
        bD = lambda x: _beat(x, OPP['A'], 1 - TIE_ATT) * 100
        seen2, tops = (set(), [])
        for ev, form, sq in results:
            sg = (form, frozenset((c['id'] for c in sq)))
            if sg not in seen2:
                seen2.add(sg)
                tops.append((form, sq))
            if len(tops) == 6:
                break
        rjobs = []
        for t, (form, sq) in enumerate(tops):
            slots = FORMATIONS[form]
            for grp in ({'GK', 'CB'}, {'ST', 'CF'}):
                idx = [i for i, sl in enumerate(slots) if sl in grp]
                if not idx:
                    continue
                rjobs.append((form, sq, idx, ()))

        def rsolve(j):
            form, sq, idx, excl = rjobs[j]
            return resolve_line(form, sq, idx, series, pool, excl)
        for r in pmap(rsolve, len(rjobs)):
            if r:
                results.append(r)
                log(f"  re-solve {r[1]}: control {r[0]['control']} attack {r[0]['attack']} defence {r[0]['defence']}")
        results.sort(key=lambda r: sim_key(r[0]), reverse=True)
        seen3, best3, perf = (set(), [], {})
        for ev, form, sq in results:
            sg = (form, frozenset((c['id'] for c in sq)))
            if sg in seen3 or (form not in perf and len(perf) == 3) or perf.get(form, 0) == 2:
                continue
            seen3.add(sg)
            best3.append((form, sq))
            perf[form] = perf.get(form, 0) + 1
            if len(best3) == 6:
                break
        xjobs = [(form, sq, grp) for form, sq in best3 for grp in ({'GK', 'CB'}, {'ST', 'CF'})]
        for r in pmap(lambda j: exact_line(xjobs[j][1], FORMATIONS[xjobs[j][0]], series, pool, xjobs[j][2], per_slot=XL[0], seconds=XL[1], links=XL[2]), len(xjobs)):
            if r:
                form = xjobs[0][0]
                results.append((evaluate(r[1], r[0], series), next((f for f in FORMATIONS if FORMATIONS[f] == r[0] and f in formations)), r[1]))
                log(f"  exact line: control {results[-1][0]['control']} attack {results[-1][0]['attack']} defence {results[-1][0]['defence']}")
        results.sort(key=lambda r: sim_key(r[0]), reverse=True)
        vjobs = control_variants(results, series, pool, n_teams=CV[0], per_slot=CV[1])
        for r in pmap(lambda j: variant_line(vjobs[j][0], vjobs[j][1], series, pool), len(vjobs)):
            if r and sim_key(r[0]) > sim_key(results[0][0]):
                log(f"  control variant {r[1]}: control {r[0]['control']} attack {r[0]['attack']} defence {r[0]['defence']}")
            if r:
                results.append(r)
                variants.append(r)
        results.sort(key=lambda r: sim_key(r[0]), reverse=True)
    results = [r for r in results if r[0]['ctrl_not_full'] == 0] or results
    if results:
        ev, form, sq = results[0]
        slots = FORMATIONS[form]
        st = {}
        p = polish(sq, slots, series, pool, 600, stats=st)
        pe = evaluate(p, slots, series)
        if sim_key(pe) > sim_key(ev):
            log(f"  swap check improved {form}: attack {ev['attack']} -> {pe['attack']}, defence {ev['defence']} -> {pe['defence']}")
            results[0] = (pe, form, p)
        p2 = polish_pairs(results[0][2], slots, series, pool, 600, stats=st)
        pe2 = evaluate(p2, slots, series)
        if sim_key(pe2) > sim_key(results[0][0]):
            log(f"  pair swaps improved {form}: attack {results[0][0]['attack']} -> {pe2['attack']}, defence {results[0][0]['defence']} -> {pe2['defence']}")
            results[0] = (pe2, form, polish(p2, slots, series, pool, 120))
            results[0] = (evaluate(results[0][2], slots, series), form, results[0][2])
        t2 = tie_cleanup(results[0][2], slots, series, pool, log)
        if t2 != results[0][2]:
            results[0] = (evaluate(t2, slots, series), form, t2)
        results[0][0]['swaps_checked'] = st.get('checked', 0)
        log(f"  swap check: {st.get('checked', 0)} swaps tried on the final team")
        done = {form}
        for i in range(1, len(results)):
            ev2, f2, sq2 = results[i]
            if f2 in done or ev2['ctrl_not_full']:
                continue
            done.add(f2)
            sl2 = FORMATIONS[f2]
            q = polish(polish_pairs(sq2, sl2, series, pool, 300), sl2, series, pool, 60)
            q = tie_cleanup(q, sl2, series, pool)
            qe = evaluate(q, sl2, series)
            if sim_key(qe) > sim_key(ev2):
                log(f"  pair swaps improved {f2}: attack {ev2['attack']} -> {qe['attack']}, defence {ev2['defence']} -> {qe['defence']}")
                results.append((qe, f2, q))
            if len(done) == 3:
                break
        results.sort(key=lambda r: sim_key(r[0]), reverse=True)

    def final(results):
        results = sorted(results, key=lambda r: sim_key(r[0]), reverse=True)
        if results:
            top = results[0][0]
            hard = lambda e: (e['ctrl_not_full'] == 0, e.get('def_unbeatable', False), min(e.get('vs_reddit') or 0, 0))
            fin, sigs4 = ([], set())
            for ev, form, sq in results:
                sg = (form, frozenset((c['id'] for c in sq)))
                if sg in sigs4 or hard(ev) != hard(top):
                    continue
                sigs4.add(sg)
                fin.append((ev, form, sq))
                if len(fin) == 12:
                    break
            for ev, form, sq in sorted(variants, key=lambda r: sim_key(r[0]), reverse=True):
                sg = (form, frozenset((c['id'] for c in sq)))
                if sg in sigs4 or hard(ev) != hard(top):
                    continue
                sigs4.add(sg)
                fin.append((ev, form, sq))
                if len(fin) >= 16:
                    break
            base = lambda e: (e['ctrl_not_full'] == 0, e.get('def_unbeatable', False), min(e.get('vs_reddit') or 0, 0))
            cmax = max((round(e['control'], 2) for e, f, q in results + totals if base(e) == base(top)))
            extra = [r for r in results + totals if base(r[0]) == base(top) and round(r[0]['control'], 2) == cmax and (cmax > round(top['control'], 2))]
            n0 = len(fin)
            for ev, form, sq in extra + sorted(totals, key=lambda r: sim_key(r[0]), reverse=True):
                sg = (form, frozenset((c['id'] for c in sq)))
                if sg in sigs4 or base(ev) != base(top):
                    continue
                if hard(ev) != hard(top) and round(ev['control'], 2) != cmax:
                    continue
                sigs4.add(sg)
                fin.append((ev, form, sq))
                if len(fin) >= n0 + 6:
                    break
            n1 = len(fin)
            if RULES2:
                bs = {}
                for r in band:
                    if not r[0]['ctrl_not_full'] and base(r[0])[1:] >= base(top)[1:]:
                        bs.setdefault((r[1], frozenset((c['id'] for c in r[2]))), r)
                sides_f = [_side(q, FORMATIONS[f], series) for _, f, q in style_teams]
                val = {k: sum((points(_side(r[2], FORMATIONS[r[1]], series), y) for y in sides_f)) for k, r in bs.items()}
                for k in sorted(val, key=lambda k: -val[k])[:10]:
                    if k not in sigs4:
                        sigs4.add(k)
                        fin.append(bs[k])
            for ev, form, sq in () if RULES2 else sorted(band, key=lambda r: (round(r[0]['control'], 2), sim_key(r[0])), reverse=True):
                sg = (form, frozenset((c['id'] for c in sq)))
                if sg in sigs4 or ev['ctrl_not_full'] or round(ev['control'], 2) < cmax - 1:
                    continue
                sigs4.add(sg)
                fin.append((ev, form, sq))
                if len(fin) >= n1 + 8:
                    break
            level = [r for r in results + totals if hard(r[0]) == hard(top)]
            for part in (lambda e: e.get('ctrl_win') or 0, lambda e: e.get('p_def') or 0, lambda e: e.get('p_att') or 0, lambda e: (e.get('attack') or 0) + (e.get('defence') or 0)):
                k = 0
                for ev, form, sq in sorted(level, key=lambda r: part(r[0]), reverse=True):
                    sg = (form, frozenset((c['id'] for c in sq)))
                    if sg in sigs4:
                        continue
                    sigs4.add(sg)
                    fin.append((ev, form, sq))
                    k += 1
                    if k == 4:
                        break
            for ev, form, sq in form_best.values():
                sg = (form, frozenset((c['id'] for c in sq)))
                if sg in sigs4 or base(ev) != base(top):
                    continue
                sigs4.add(sg)
                fin.append((ev, form, sq))
            if len(fin) > 1:
                sides = [_side(sq, FORMATIONS[form], series) for ev, form, sq in fin]
                opp = [(_side(sq, FORMATIONS[form], series), 1) for ev, form, sq in style_teams]
                for groups in REDDIT:
                    opp += [(g, 3 / len(groups)) for g in groups]
                score = []
                for i, a in enumerate(sides):
                    tot = wt = 0.0
                    for j, b in enumerate(sides):
                        if j != i:
                            tot += points(a, b)
                            wt += 1
                    for b, w in opp:
                        tot += w * points(a, b)
                        wt += w
                    score.append((round(tot / wt, 4) if wt else 0, 0))
                order = sorted(range(len(fin)), key=lambda i: (score[i], sim_key(fin[i][0])), reverse=True)
                win = control_first([r[0] for r in fin], [x[0] for x in score], sides, [sim_key(r[0]) for r in fin], won=battles(sides, opp))
                order = [win] + [i for i in order if i != win]
                if __import__('os').environ.get('SIM_DEBUG'):
                    for i in order:
                        log(f"  final {fin[i][1]} {score[i]} {','.join((c['id'] for c in fin[i][2]))}")
                if order[0] != 0:
                    log(f"  final: {fin[order[0]][1]} over the ranking's pick ({score[order[0]][0]:.3f} vs {score[0][0]:.3f} points per match)")
                w_ev, w_form, w_sq = fin[order[0]]
                w_slots = FORMATIONS[w_form]
                t2 = tie_cleanup(w_sq, w_slots, series, pool, log)
                if t2 != w_sq:
                    w_sq = t2
                    w_ev = evaluate(t2, w_slots, series)
                w_ev['round_robin'] = {'points': score[order[0]][0], 'teams': len(sides) - 1 + len(opp)}
                w_ev['field'] = [[f, [c['id'] for c in q]] for _, f, q in style_teams]
                rest = [fin[i] for i in order[1:]]
                results = [(w_ev, w_form, w_sq)] + rest + [r for r in results if r not in fin]
        return results
    form_best = {}
    for r in results + totals:
        if r[0]['ctrl_not_full'] == 0 and (r[1] not in form_best or sim_key(r[0]) > sim_key(form_best[r[1]][0])):
            form_best[r[1]] = r
    results = final(results)
    counters_found = []
    for rnd in range(1 if SMOKE else COUNTER_ROUNDS):
        if not results:
            break
        ev0, f0, sq0 = results[0]
        W = _side(sq0, FORMATIONS[f0], series)
        prof1 = opp_profile([(sq0, FORMATIONS[f0], series)])
        cjobs = [(form, job(form, cfg, prof1)) for form in formations for cfg in CONFIGS[:2]]

        def crun(i):
            form, (slots, cards_f, value, chem_w, full) = cjobs[i]
            sq = build(cards_f, slots, value, chem_weight=chem_w, force_full=full, time_limit=min(time_limit, 150))
            if not sq:
                return None
            sq = polish(sq, slots, series, pool, 20)
            _, x, y = _match(_side(sq, slots, series), W)
            return (evaluate(sq, slots, series), form, sq, x - y)
        beat = [r for r in pmap(crun, len(cjobs)) if r and r[3] > 0.0005]
        if not beat:
            log(f'  counter test {rnd + 1}: nothing beats {f0}')
            break
        beat.sort(key=lambda r: -r[3])
        log(f'  counter test {rnd + 1}: {len(beat)} teams beat {f0} (best {beat[0][1]} by {beat[0][3]:+.3f}), final again')
        new = [(e, f, q) for e, f, q, _ in beat[:6]]
        counters_found += new
        style_teams.extend(new)
        results = results + new
        for r in new:
            if r[0]['ctrl_not_full'] == 0 and (r[1] not in form_best or sim_key(r[0]) > sim_key(form_best[r[1]][0])):
                form_best[r[1]] = r
        results = final(results)

    def field_points(S):
        opp = [(_side(q, FORMATIONS[f], series), 1) for _, f, q in style_teams] + [(g, 3 / len(gr)) for gr in REDDIT for g in gr]
        wt = sum((w for _, w in opp))
        return sum((w * points(S, b) for b, w in opp)) / wt if wt else 0
    if results:
        ev0, f0, sq0 = results[0]
        sl0 = FORMATIONS[f0]

        def relaxed(t):
            e = evaluate(t, sl0, series)
            ch = effective(t, series)[1]
            ok = e['ctrl_not_full'] <= 1 and min((c for c, s_ in zip(ch, sl0) if s_ in CTRL)) >= 2
            vr = e.get('vs_reddit')
            return (ok, e.get('def_unbeatable', False), -e.get('attack_short', 0), min(vr, 0) if vr is not None else 0, rank_key(e))
        op = polish_chain(sq0, sl0, series, pool, 20 if SMOKE else 300, key=relaxed)
        oe = evaluate(op, sl0, series)
        if op != sq0 and oe['ctrl_not_full'] == 1:
            A_, W_ = (_side(op, sl0, series), _side(sq0, sl0, series))
            _, x, y = _match(A_, W_)
            vr0, vr1 = (min(ev0.get('vs_reddit') or 0, 0), min(oe.get('vs_reddit') or 0, 0))
            if x - y >= OP_MARGIN and field_points(A_) >= field_points(W_) and (vr1 >= vr0):
                log('  2-chem control card worth it: ' + ', '.join((f"{a['name']} -> {b['name']}" for a, b in zip(sq0, op) if a['id'] != b['id'])) + f' (beats the pick {x - y:+.3f})')
                oe['two_chem'] = True
                results[0] = (oe, f0, op)
            else:
                log(f'  2-chem option not worth it ({x - y:+.3f} vs the pick)')
    if results:
        ev0, f0, sq0 = results[0]
        sl0 = FORMATIONS[f0]
        q = tie_cleanup(polish(polish_pairs(sq0, sl0, series, pool, 300), sl0, series, pool, 60), sl0, series, pool)
        q3 = polish_chain(q, sl0, series, pool, 20 if SMOKE else 420)
        if q3 != q:
            log('  three-card change: ' + ', '.join((f"{a['name']} -> {b['name']}" for a, b in zip(q, q3) if a['id'] != b['id'])))
            q = tie_cleanup(polish(q3, sl0, series, pool, 60), sl0, series, pool)
        qe = evaluate(q, sl0, series)
        if q != sq0 and sim_key(qe) > sim_key(ev0):
            _, x, y = _match(_side(q, sl0, series), _side(sq0, sl0, series))
            if x >= y - 0.0005 and field_points(_side(q, sl0, series)) >= field_points(_side(sq0, sl0, series)) - 0.0005:
                log(f'  final pair swaps: ' + ', '.join((f"{a['name']} -> {b['name']}" for a, b in zip(sq0, q) if a['id'] != b['id'])) + f' (head to head {x:.3f} vs {y:.3f})')
                for k_ in ('round_robin', 'swaps_checked'):
                    if k_ in ev0:
                        qe[k_] = ev0[k_]
                results[0] = (qe, f0, q)
    if results:
        results[0][0]['field'] = [[f, [c['id'] for c in q]] for _, f, q in style_teams]
    out = []
    for ev, form, sq in results[:3]:
        d = describe(sq, series)
        d['formation'] = form
        slots = FORMATIONS[form]
        d['players'] = [dict(p, slot=s) for p, s in zip(_slot_rows(sq, series), slots)]
        d['metrics'] = ev
        out.append(d)
    return out

def _slot_rows(sq, series):
    E, ch = effective(sq, series)
    return [{'id': x['id'], 'name': x['name'], 'rating': x['rating'], 'color': x['color'], 'position': x['position'], 'nationId': x['nationId'], 'leagueId': x['leagueId'], 'clubId': x['clubId'], 'card': [x['attack'], x['control'], x['defense']], 'chem': ch[i], 'eff': list(E[i][:3]), **({'evos': list(x['evos'])} if x.get('evos') else {})} for i, x in enumerate(sq)]
CTRL_WINDOW = 99
OP_MARGIN = 0.03
COUNTER_ROUNDS = 3
SMOKE = bool(__import__('os').environ.get('SMOKE'))
KEEP_MARGIN = 0.05
BATTLE_LIMIT = 12

def battles(sides, opp):
    if not RULES2:
        return None
    out = []
    for i, a in enumerate(sides):
        L = [(b, 1) for j, b in enumerate(sides) if j != i] + list(opp)
        out.append(round(100 * sum((w * _match(a, b)[0] for b, w in L)) / max(sum((w for _, w in L)), 1e-09), 2))
    return out

def control_first(evs, score, sides, keys, keep=None, won=None):
    n = len(evs)
    if n == 0:
        return 0
    c = won or [round(e['control'], 2) for e in evs]
    lim = BATTLE_LIMIT if won else 1
    cmax = max(c)
    top = max((i for i in range(n) if c[i] == cmax), key=lambda i: (score[i], keys[i]))
    ch = [i for i in range(n) if i != top and c[i] >= cmax - lim and (score[i] > score[top]) and (points(sides[i], sides[top]) > points(sides[top], sides[i]))]
    win = max(ch, key=lambda i: (score[i], keys[i])) if ch else top
    if keep is not None and keep != win and (c[keep] >= cmax - lim) and (c[win] <= c[keep]) and (score[win] < score[keep] + KEEP_MARGIN):
        return keep
    return win

def free_upgrades(sq, slots, series, pool, log=None, passes=3):
    mxA = _max_attack(pool, series)
    mxD = max((x['D'] for x in pool if x['P'] & DEF)) + 2 + sum((b.get('def', 0) for b in series.get('bonuses', [])))
    W = attack_weights(slots, [x['position'] for x in sq])

    def sig(team):
        E, _ = effective(team, series)
        ctrl = [E[i] for i, sl in enumerate(slots) if sl in CTRL]
        att = [min(E[i][0], mxD + 1) if W[i] else 0 for i in range(len(slots))]
        dfn = [min(E[i][2], mxA + 1) if slots[i] in DEF else 0 for i in range(len(slots))]
        tot = sum((sum(E[i][:3]) * (0.1 if slots[i] == 'GK' else 1) for i in range(len(slots))))
        return (ctrl, att, dfn, tot)

    def ok(new, base):
        return all((a[0] >= b[0] and a[1] >= b[1] and (a[2] >= b[2]) for a, b in zip(new[0], base[0]))) and all((a >= b for a, b in zip(new[1], base[1]))) and all((a >= b for a, b in zip(new[2], base[2])))
    cur = list(sq)
    base = sig(cur)
    changed = False
    for _ in range(passes):
        best = None
        for i, sl in enumerate(slots):
            if sl in CTRL:
                continue
            others = {pid(x) for j, x in enumerate(cur) if j != i}
            for c in pool:
                if sl not in c['P'] or pid(c) in others or c['id'] == cur[i]['id']:
                    continue
                t = cur[:i] + [c] + cur[i + 1:]
                if _evo_clash(t):
                    continue
                g = sig(t)
                if g[3] > base[3] + 0.5 and ok(g, base) and (best is None or g[3] > best[0][3]):
                    best = (g, t, i, c)
        if not best:
            break
        if log:
            log(f"  free upgrade: {best[3]['name']} {best[3]['rating']} for {cur[best[2]]['name']} {cur[best[2]]['rating']} ({slots[best[2]]})")
        base, cur, changed = (best[0], best[1], True)
    return (cur, changed)

def best_of(series, cards, teams, log=print):
    pool = _pool(series, cards)
    by = {c['id']: c for c in pool}
    MA = _max_attack(pool, series)
    global MAXA, OPP
    MAXA, OPP = (MA, None)
    rows = []
    for t in teams:
        sq = [by.get(p['id']) for p in t['players']]
        if not all(sq):
            continue
        sl = FORMATIONS[t['formation']]
        ev = evaluate(sq, sl, series)
        rows.append((ev, t, _side(sq, sl, series)))
    if not rows:
        return teams[0]
    prev_sig = {(t['formation'], tuple(sorted((p['id'] for p in t['players'])))) for t in teams if t.get('source') == 'Previous Best'}
    seen = {(t['formation'], tuple(sorted((p['id'] for p in t['players'])))) for _, t, _ in rows}
    for ev, t, _ in list(rows):
        cs = [by[p['id']] for p in t['players']]
        for f in SIM_FORMATIONS:
            sg = (f, tuple(sorted((c['id'] for c in cs))))
            if sg in seen:
                continue
            sl = FORMATIONS[f]
            sq = build(cs, sl, lambda c, s: (1000 * c['C'] if s in CTRL else 0) + (3 * c['A'] if s in ATT else 0) + (c['D'] if s in DEF else 0), time_limit=10)
            if not sq:
                continue
            seen.add(sg)
            e2 = evaluate(sq, sl, series)
            t2 = {'formation': f, 'players': [dict(r, slot=x) for r, x in zip(_slot_rows(sq, series), sl)], 'metrics': e2}
            rows.append((e2, t2, _side(sq, sl, series)))
    full = [r for r in rows if r[0]['ctrl_not_full'] == 0] or rows
    unb = [r for r in full if r[0].get('def_unbeatable')] or full
    fin = [r for r in unb if r[0].get('vs_reddit') is None or r[0]['vs_reddit'] >= -0.0005] or unb
    if len(fin) == 1:
        return _upgraded(fin[0][1], series, pool, by, log)
    field, fs = ([], set())
    for t in teams:
        for f, ids in (t.get('metrics') or {}).get('field') or []:
            sq = [by.get(i) for i in ids]
            if f in FORMATIONS and all(sq) and ((f, frozenset(ids)) not in fs):
                fs.add((f, frozenset(ids)))
                field.append((_side(sq, FORMATIONS[f], series), 1))
    field += [(g, 3 / len(gr)) for gr in REDDIT for g in gr]
    score = []
    for i, a in enumerate(fin):
        tot = wt = 0.0
        for j, b in enumerate(fin):
            if i != j:
                tot += points(a[2], b[2])
                wt += 1
        for b, w in field:
            tot += w * points(a[2], b)
            wt += w
        score.append(round(tot / wt, 4) if wt else 0)
    kp = next((k for k, r in enumerate(fin) if (r[1]['formation'], tuple(sorted((p['id'] for p in r[1]['players'])))) in prev_sig), None)
    i = control_first([r[0] for r in fin], score, [r[2] for r in fin], [sim_key(r[0]) for r in fin], keep=kp, won=battles([r[2] for r in fin], field))
    log(f"  best of {len(teams)} searched teams: {fin[i][1]['formation']} control {fin[i][0]['control']} ({score[i]:.3f} points per match against {len(fin) - 1} teams + a field of {len(field)})")
    return _upgraded(fin[i][1], series, pool, by, log)

def _upgraded(t, series, pool, by, log=None):
    try:
        sq = [by[p['id']] for p in t['players']]
        sl = FORMATIONS[t['formation']]
        sq2, ch = free_upgrades(sq, sl, series, pool, log=log)
        if not ch:
            return t
        m = dict(t.get('metrics') or {})
        m.update(evaluate(sq2, sl, series))
        return dict(t, players=[dict(r, slot=x) for r, x in zip(_slot_rows(sq2, series), sl)], metrics=m)
    except Exception as e:
        if log:
            log(f'  free upgrades skipped: {e}')
        return t
