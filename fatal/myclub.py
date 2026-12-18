import collections, random, time
from .core import AUTO, ICON, full_chem, FORMATIONS, boosted, effective, formation_fit, pid, describe, CTRL, CHEM_BONUS, bonus_build_kwargs
from .game import play
from .milp import build
from .par import pmap, cores
_fit_cache = {}
MAX_ICONS = 5
ICON_RULE = [(lambda c: c['color'] in ICON, '<=', MAX_ICONS)]

def set_icon_limit(series):
    global MAX_ICONS, ICON_RULE
    if str(series.get('key', '')).split('--')[0].upper() == 'X' or (series.get('cap') or 0) >= 99:
        MAX_ICONS, ICON_RULE = (11, [])
    else:
        MAX_ICONS, ICON_RULE = (5, [(lambda c: c['color'] in ICON, '<=', 5)])

def evo_clash(team):
    seen = set()
    for x in team:
        for e in x.get('evos') or ():
            if e in seen:
                return True
            seen.add(e)
    return False

def fits(team):
    if sum((1 for x in team if x['color'] in ICON)) > MAX_ICONS:
        return False
    if evo_clash(team):
        return False
    key = tuple(sorted((tuple(sorted(x['P'])) for x in team)))
    v = _fit_cache.get(key)
    if v is None:
        v = formation_fit(team) is not None
        _fit_cache[key] = v
    return v

class Pool:

    def __init__(self, series, cards):
        self.series = series
        self.cards = []
        for c in cards:
            if c['rating'] > series['cap']:
                continue
            a, k, d = boosted(c, series.get('boosts', []))
            c = dict(c)
            c['bA'], c['bC'], c['bD'] = (a, k, d)
            c['T3'] = a + k + d
            c['pid'] = pid(c)
            self.cards.append(c)
        cs = self.cards
        top = {}
        for key in ('bA', 'bC', 'bD', 'T3'):
            for x in sorted(cs, key=lambda x: -x[key])[:70]:
                top[x['id']] = x
        for a, b in (('bA', 'bC'), ('bC', 'bD'), ('bA', 'bD')):
            for x in sorted(cs, key=lambda x: -min(x[a], x[b]))[:40]:
                top[x['id']] = x
        self.top = list(top.values())
        self.by = {k: collections.defaultdict(list) for k in ('nationId', 'leagueId', 'clubId')}
        for x in cs:
            for k in self.by:
                self.by[k][x[k]].append(x)
        for k in self.by:
            for g in self.by[k]:
                self.by[k][g].sort(key=lambda x: -x['T3'])
                self.by[k][g] = self.by[k][g][:60]
        self.auto = sorted([x for x in cs if full_chem(x)], key=lambda x: -x['T3'])[:80]
        self.pos_top = {}
        for p in {q for x in cs for q in x['P']}:
            el = [x for x in cs if p in x['P']]
            sel = {}
            for key in ('bA', 'bC', 'bD', 'T3'):
                for x in sorted(el, key=lambda x: -x[key])[:15]:
                    sel[x['id']] = x
            for x in sorted((x for x in el if full_chem(x)), key=lambda x: -x['T3'])[:10]:
                sel[x['id']] = x
            self.pos_top[p] = list(sel.values())

    def eff(self, team, full=False):
        E, _ = effective(team, self.series, full)
        return E

    def propose(self, team, rng):
        i = rng.randrange(11)
        r = rng.random()
        if r < 0.3:
            c = rng.choice(self.top)
        elif r < 0.5:
            L = self.pos_top.get(rng.choice(sorted(team[i]['P'])))
            if not L:
                return None
            c = rng.choice(L)
        elif r < 0.9:
            y = rng.choice(team)
            key = rng.choice(('nationId', 'leagueId', 'clubId'))
            L = self.by[key][y[key]]
            if not L:
                return None
            c = rng.choice(L[:30])
        else:
            c = rng.choice(self.auto or self.top)
        if any((z['pid'] == c['pid'] for k, z in enumerate(team) if k != i)):
            return None
        new = team[:i] + [c] + team[i + 1:]
        return new if fits(new) else None

class Unbeat:
    CTR = (2, 1, 0)

    def __init__(self, field, series):
        bon = [0, 0, 0]
        for b in series.get('bonuses') or []:
            bon[0] += b.get('att', 0)
            bon[1] += b.get('ctl', 0)
            bon[2] += b.get('def', 0)
        self.bon = bon
        self.n_ref = 0
        self.maxV, self.maxT = ([], [])
        for q in range(3):
            cs = self.CTR[q]
            best, tot = (-99, -1)
            for x in field.cards:
                v = (x['bA'], x['bC'], x['bD'])[cs] + 2 + bon[cs]
                t = x['attack'] + x['control'] + x['defense'] + 6
                if v > best:
                    best, tot = (v, t)
                elif v == best and t > tot:
                    tot = t
            self.maxV.append(best)
            self.maxT.append(tot)
        self.maxTotal = max((x['attack'] + x['control'] + x['defense'] + 6 for x in field.cards))

    def ok(self, q, v, tot):
        return v > self.maxV[q] or (v == self.maxV[q] and tot >= self.maxT[q])

    def key(self, E):
        best = (0, 0, 0, -1, 0, -99)
        for q in range(3):
            U = sorted((i for i, e in enumerate(E) if self.ok(q, e[q], e[3])), key=lambda i: E[i][3])
            if len(U) >= 5:
                keep = set(U[:5])
                tb = max((e[3] for i, e in enumerate(E) if i not in keep))
                rest = [i for i in range(len(E)) if i not in keep]
                xu = sum((1 for i in rest if any((self.ok(r, E[i][r], E[i][3]) for r in range(3) if r != q))))
                close = max((E[i][r] - self.maxV[r] for i in rest for r in range(3) if r != q))
                k = (1, min(len(U), 6), tb, q, xu, close) if tb >= self.maxTotal - 5 else (0, len(U), 0, q, 0, -99)
            else:
                k = (0, len(U), 0, q, 0, -99)
            if k[:3] + k[4:] > best[:3] + best[4:]:
                best = k
        return best

    def full_key(self, E, per):
        k = self.key(E)
        w, s = (min(per), sum(per)) if per else (0, 0)
        ref = min(min(per[:self.n_ref]), 0) if self.n_ref and per else 0
        return (1, k[2], k[4], k[5], w, ref, s, secondary(E)) if k[0] else (0, w, ref, k[1], s, secondary(E))

    def full_key_min(self, E, opps, need):
        k = self.key(E)
        head = (1, k[2], k[4], k[5]) if k[0] else (0,)
        nh = tuple(need[:len(head)])
        if head < nh:
            return None
        eq, wi = (head == nh, len(head))
        per = []
        for O in opps:
            per.append(pscore(E, O))
            if eq and per[-1] < need[wi]:
                return None
        return self.full_key(E, per)

def pair_score(a, b):
    return 3 * (a + b) - (a < 0) - (b < 0)

def pscore(E, O):
    return pair_score(play(E, O, 0)[0], play(E, O, 1)[0])

def evaluate(E, opps, weights, bound=None, robust=False, floor=None, order=None, need=None):
    tot = lv = 0
    if robust:
        worst = 99
        idx = list(order) if order is not None else list(range(len(opps)))
        if need is not None and floor is None:
            floor = need[0]
        rem = sum((2 * weights[k] for k in idx))
        for n, k in enumerate(idx):
            O, w = (opps[k], weights[k])
            oo = []
            for f in (0, 1):
                o, l = play(E, O, f)
                oo.append(o)
                tot += w * o
                lv += w * l
            s = pair_score(*oo)
            worst = min(worst, s)
            rem -= 2 * w
            if floor is not None and s < floor or (need is not None and worst <= need[0] and (tot + rem < need[1])):
                if order is not None and n:
                    order.insert(0, order.pop(order.index(k)))
                return None
        return ((worst, tot), lv)
    rem = sum((2 * w for w in weights))
    for O, w in zip(opps, weights):
        for f in (0, 1):
            o, l = play(E, O, f)
            tot += w * o
            lv += w * l
            rem -= w
            if bound is not None and tot + rem < bound:
                return None
    return (tot, lv)

def catscore(E):
    best = {(0, 0, 0): 0}
    for e in E:
        nxt = {}
        for (a, c, d), v in best.items():
            for q, cnt in ((0, a), (1, c), (2, d)):
                if cnt >= 4:
                    continue
                k = (a + (q == 0), c + (q == 1), d + (q == 2))
                w = v + e[q]
                if nxt.get(k, -1) < w:
                    nxt[k] = w
        best = nxt
    return max((v for k, v in best.items() if min(k) >= 3))

def stat_strength(E):
    s = 0
    for k in range(3):
        v = sorted((e[k] for e in E), reverse=True)
        s += sum(v[:7])
    return s + sum((e[3] for e in E)) / 10

def secondary(E):
    return catscore(E) * 10000 + stat_strength(E)
DEADLINE = None

def _fit(seconds):
    return seconds if DEADLINE is None else max(2, min(seconds, DEADLINE - time.time()))

def timed_rank(items, keyfn, seconds, pre=None):
    seconds = _fit(seconds)
    order = sorted(items, key=pre, reverse=True) if pre else list(items)
    t0, scored, rest = (time.time(), [], [])
    for i, t in enumerate(order):
        if time.time() - t0 > seconds:
            rest = order[i:]
            break
        scored.append((keyfn(t), t))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored] + rest

def optimize(pool, seed, opps, weights, seconds, rng, log=None, label='', robust=False, guard=None):
    seconds = _fit(seconds)
    "guard(E) -> tuple: when given, no move may lower it (keeps a team's unbeatable cards and tiebreak)."
    cur = seed[:]
    E = pool.eff(cur)
    g0 = guard(E) if guard else None
    order = list(range(len(opps))) if robust else None
    o, l = evaluate(E, opps, weights, robust=robust)
    ckey = (o, l, secondary(E))
    best = (ckey, cur[:])
    head = (lambda k: k[0][0]) if robust else lambda k: k[0]
    t0 = time.time()
    it = 0
    while time.time() - t0 < seconds:
        it += 1
        new = pool.propose(cur, rng)
        if new is None:
            continue
        if rng.random() < 0.3:
            n2 = pool.propose(new, rng)
            if n2 is not None:
                new = n2
        E2 = pool.eff(new)
        if guard and guard(E2) < g0:
            continue
        r = evaluate(E2, opps, weights, bound=None if robust else ckey[0] - 1, robust=robust, need=ckey[0] if robust else None, order=order)
        if r is None:
            continue
        k2 = (r[0], r[1], secondary(E2))
        if k2 > ckey or (k2[:2] == ckey[:2] and rng.random() < 0.3) or (k2[0] == ckey[0] and k2[1] >= ckey[1] - 1 and (rng.random() < 0.05)):
            cur = new
            ckey = k2
            if k2 > best[0]:
                best = (k2, cur[:])
                if log:
                    log(f'  [{label}] {time.time() - t0:.0f}s score={k2[0]} margin={k2[1]}')
        if head(ckey) < head(best[0]) - (0 if robust else 1):
            cur = best[1][:]
            ckey = best[0]
    return best

def polish(pool, team, opps, weights, seconds, log=None, per_link=25, rng=None, guard=None):
    seconds = _fit(seconds)
    t0 = time.time()
    order = list(range(len(opps)))
    chem = lambda tm: sum(effective(tm, pool.series)[1])

    def score(tm):
        E = pool.eff(tm)
        r = evaluate(E, opps, weights, robust=True)
        return (r[0], secondary(E))
    cur = team[:]
    ck = score(cur)
    g0 = guard(pool.eff(cur)) if guard else None

    def cands(tm):
        seen = {}
        for x in tm:
            for k in ('nationId', 'leagueId', 'clubId'):
                for c in pool.by[k][x[k]][:per_link]:
                    seen[c['id']] = c
        for c in pool.auto[:2 * per_link] + sorted(pool.top, key=lambda x: -x['T3'])[:3 * per_link]:
            seen[c['id']] = c
        for x in tm:
            for p in x['P']:
                for c in pool.pos_top.get(p, []):
                    seen[c['id']] = c
        used = {x['pid'] for x in tm}
        L = [c for c in seen.values() if c['pid'] not in used]
        if rng:
            rng.shuffle(L)
        return sorted(L, key=lambda c: -(c['T3'] // 8))

    def sweep(base, bkey, collect):
        ties, ch0, tried = ([], chem(base), 0)
        C = cands(base)
        E0 = pool.eff(base)
        per = [[] for _ in range(11)]
        for c in C:
            for i in range(11):
                new = base[:i] + [c] + base[i + 1:]
                if not fits(new) or chem(new) < ch0:
                    continue
                e = pool.eff(new)[i]
                per[i].append((sum(e[:3]) - sum(E0[i][:3]), c))
        for L in per:
            L.sort(key=lambda z: -z[0])
        pairs = [(i, per[i][r][1]) for r in range(max((len(L) for L in per), default=0)) for i in range(11) if r < len(per[i])]
        for i, c in pairs:
            if time.time() - t0 > seconds:
                return (None, ties, tried)
            new = base[:i] + [c] + base[i + 1:]
            tried += 1
            E2 = pool.eff(new)
            if guard and guard(E2) < g0:
                continue
            r = evaluate(E2, opps, weights, robust=True, need=bkey[0], order=order)
            if r is None:
                continue
            k2 = (r[0], secondary(E2))
            if k2[0] > ck[0]:
                return ((k2, new), ties, tried)
            if collect and k2[0] == bkey[0]:
                ties.append((k2, new, c))
        return (None, ties, tried)
    while time.time() - t0 < seconds:
        hit, ties, n = sweep(cur, ck, True)
        if log:
            log(f'  polish: {n} swaps tried, {len(ties)} ties, {time.time() - t0:.0f}s')
        if not hit:
            for k2, tie, c in sorted(ties, key=lambda t: (not full_chem(t[2]), -t[0][1])):
                if time.time() - t0 > seconds:
                    break
                hit, _, _ = sweep(tie, k2, False)
                if hit:
                    break
        if not hit:
            break
        ck, cur = hit
        if log:
            log(f"  polish: better team, worst {ck[0][0]} total {ck[0][1]}: {[c['name'] for c in cur]}")
    return (ck, cur)

def upgrade_dominated(pool, team, log=None):
    cur = team[:]
    while True:
        E0 = pool.eff(cur)
        used = {x['pid'] for x in cur}
        best = None
        for i in range(11):
            P0 = set(cur[i]['P'])
            for c in pool.cards:
                if c['pid'] in used or not P0 & set(c['P']):
                    continue
                new = cur[:i] + [c] + cur[i + 1:]
                if not fits(new):
                    continue
                E = pool.eff(new)
                e, e0 = (E[i], E0[i])
                if not all((e[k] >= e0[k] for k in range(4))) or tuple(e[:4]) == tuple(e0[:4]):
                    continue
                if any((E[j] != E0[j] for j in range(11) if j != i)):
                    continue
                gain = (e[3] - e0[3], sum(e[:3]) - sum(e0[:3]))
                if best is None or gain > best[0]:
                    best = (gain, i, c)
        if not best:
            return cur
        _, i, c = best
        if log:
            log(f"  upgrade: {cur[i]['name']} {cur[i]['rating']} -> {c['name']} {c['rating']} (same team otherwise, stronger card)")
        cur = cur[:i] + [c] + cur[i + 1:]
ROLE = {'GK': 'bD', 'CB': 'bD', 'LB': 'bD', 'RB': 'bD', 'LWB': 'bD', 'RWB': 'bD', 'CDM': 'bC', 'CM': 'bC', 'CAM': 'bC', 'LM': 'bC', 'RM': 'bC', 'ST': 'bA', 'CF': 'bA', 'LW': 'bA', 'RW': 'bA'}

def seed_cards(pool, series=None):
    chosen = {}
    positions = {p for f in FORMATIONS.values() for p in f}
    for p in positions:
        el = [x for x in pool.cards if p in x['P']]
        for key in ('T3', 'bA', 'bC', 'bD'):
            for x in sorted(el, key=lambda x: -x[key])[:25]:
                chosen[x['id']] = x
    for x in pool.auto:
        chosen[x['id']] = x
    KEYS = {'nation': 'nationId', 'league': 'leagueId', 'club': 'clubId'}
    for b in (series or pool.series or {}).get('boosts', []):
        k = KEYS.get(b.get('on'))
        if k:
            for x in pool.cards:
                if x[k] == b['id']:
                    chosen[x['id']] = x
    cards = []
    for i, c in enumerate(chosen.values()):
        c = dict(c)
        c['_i'] = i
        cards.append(c)
    return cards
CAT_FORMS = ('3-4-3', '4-3-3', '4-4-2', '3-5-2', '3-4-1-2', '4-2-3-1', '4-1-2-1-2 (2)', '5-3-2', '4-3-3 (2)', '4-2-2-2', '3-4-2-1', '4-4-2 (2)', '4-1-4-1', '5-2-1-2', '4-3-1-2', '3-1-4-2', '4-2-4', '5-4-1', '4-5-1', '4-3-2-1')
SPLITS = ({0: (3, 3), 1: (4, 4), 2: (4, 4)}, {0: (4, 4), 1: (3, 3), 2: (4, 4)}, {0: (4, 4), 1: (4, 4), 2: (3, 3)})

def cat_seeds(pool, series=None, seconds=300, log=None, time_limit=20):
    cards = seed_cards(pool, series)
    t0 = time.time()
    out, seen = ([], set())
    bkw = bonus_build_kwargs(series or pool.series)
    for cw in (4, 2):
        for form in CAT_FORMS:
            for bnd in SPLITS:
                for kw in [{}] + (bkw if cw == 4 else []):
                    if time.time() - t0 > seconds:
                        return out
                    sq = build(cards, FORMATIONS[form], lambda c, s: 0, chem_weight=lambda c, s, cw=cw: cw, cats=(lambda c: (c['bA'], c['bC'], c['bD']), bnd), time_limit=time_limit, gap=0.002, group_rules=ICON_RULE, **kw)
                    if not sq:
                        continue
                    k = frozenset((c['id'] for c in sq))
                    if k in seen:
                        continue
                    seen.add(k)
                    out.append(sq)
                    if log:
                        log(f"  seed: stat split {form} {[v[0] for v in bnd.values()]} chem {cw}{(' + bonus' if kw else '')}")
    return out

def milp_seeds(pool, series=None, time_limit=15, log=None):
    cards = seed_cards(pool, series)
    boosts = (series or pool.series or {}).get('boosts', [])
    KEYS = {'nation': 'nationId', 'league': 'leagueId', 'club': 'clubId'}
    groups = []
    for b in boosts:
        k = KEYS.get(b.get('on'))
        if k:
            groups.append((f"{b['on']} {b['id']}", lambda c, k=k, v=b['id']: c[k] == v))
    if len(groups) > 1:
        gs = [f for _, f in groups]
        groups.append(('boosted', lambda c, gs=gs: any((f(c) for f in gs))))
    seeds, seen = ([], set())

    def add(sq, label):
        if not sq:
            return
        k = frozenset((c['id'] for c in sq))
        if k in seen:
            return
        seen.add(k)
        seeds.append(sq)
        if log:
            log(f'  seed: {label}')
    forms = ('4-4-2', '4-3-3', '3-4-3', '3-4-1-2', '4-2-3-1', '4-1-2-1-2 (2)', '3-5-2', '5-3-2')
    best = []
    for form in forms:
        sq = build(cards, FORMATIONS[form], lambda c, s: c['T3'], chem_weight=lambda c, s: 6, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE)
        if sq:
            best.append((sum((e[0] + e[1] + e[2] for e in pool.eff(sq))), form, sq))
    for tot, form, sq in sorted(best, key=lambda z: -z[0])[:3]:
        add(sq, f'strongest {form}')
    for kw in bonus_build_kwargs(series or pool.series):
        for form in forms:
            add(build(cards, FORMATIONS[form], lambda c, s: c['T3'], chem_weight=lambda c, s: 6, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE, **kw), f'strongest {form} + bonus')
    for form in ('4-4-2', '3-4-3', '5-3-2'):
        sq = build(cards, FORMATIONS[form], lambda c, s: c['T3'] + 2 * c[ROLE.get(s, 'bC')], chem_weight=lambda c, s: 6, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE)
        add(sq, f'specialists {form}')
    for label, f in groups:
        sub = [c for c in cards if f(c) or full_chem(c)]
        for form in ('4-4-2', '3-4-3'):
            sq = build(sub, FORMATIONS[form], lambda c, s: c['T3'] + c[ROLE.get(s, 'bC')], chem_weight=lambda c, s: 6, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE)
            add(sq, f'{label} {form}')
    return seeds

def chain_seeds(pool, series=None, seconds=600, time_limit=30, log=None, carriers=6, forms=('4-4-2', '4-3-3', '4-1-2-1-2 (2)', '4-2-3-1', '3-4-3', '4-1-4-1')):
    s = series or pool.series
    bkw = [kw for kw in bonus_build_kwargs(s) if kw.get('distinct')]
    if not bkw:
        return []
    t0 = time.time()
    out, seen = ([], set())
    cs = [x for x in pool.cards if x['rating'] >= s['cap'] - 20]
    base = {}
    for x in pool.auto:
        base[x['id']] = x
    for x in cs:
        if x.get('specialChem') == 'solo':
            base[x['id']] = x
    positions = {p for f in FORMATIONS.values() for p in f}
    for p in positions:
        for x in sorted((x for x in cs if p in x['P']), key=lambda x: -x['T3'])[:8]:
            base.setdefault(x['id'], x)
    g = collections.defaultdict(list)
    for x in cs:
        g[x['nationId'], x['clubId']].append(x)
    pairs = sorted((sorted(L, key=lambda x: -x['T3'])[:3] for L in g.values() if len(L) >= 2), key=lambda L: -(L[0]['T3'] + L[1]['T3']))
    for L in pairs[:120]:
        for x in L:
            base.setdefault(x['id'], x)
    for kw in bkw:
        for kind, (lo, hi) in kw['distinct'].items():
            if not lo:
                continue
            ckey = 'nationId' if kind in ('league', 'club') else 'leagueId'
            okey = {'league': 'leagueId', 'nation': 'nationId', 'club': 'clubId'}[kind]
            span = collections.defaultdict(dict)
            for x in cs:
                d = span[x[ckey]]
                d[x[okey]] = max(d.get(x[okey], 0), x['T3'])
            top = sorted(span, key=lambda k: -sum(sorted(span[k].values(), reverse=True)[:8]))[:carriers]
            for car in top:
                cards = dict(base)
                for x in sorted((x for x in cs if x[ckey] == car), key=lambda x: -x['T3'])[:120]:
                    cards.setdefault(x['id'], x)
                L = [dict(c, _i=i) for i, c in enumerate(cards.values())]
                for form in forms:
                    if time.time() - t0 > seconds:
                        return out
                    sq = build(L, FORMATIONS[form], lambda c, sl: c['T3'], chem_weight=lambda c, sl: 12, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE, **kw)
                    if not sq:
                        continue
                    k = frozenset((c['id'] for c in sq))
                    if k in seen:
                        continue
                    seen.add(k)
                    out.append(sq)
                    if log:
                        log(f'  seed: chain {kind}s {lo}+ via {ckey} {car} {form}, chem {team_chem(sq)}')
    return out
BAL_FORMS = ('4-4-2', '4-3-3', '3-4-3', '3-4-1-2', '4-2-3-1', '4-1-2-1-2', '3-5-2', '5-3-2', '4-5-1', '4-2-2-2', '3-4-2-1', '5-2-1-2', '4-1-4-1', '4-3-2-1')

def balanced_teams(pool, series=None, forms=BAL_FORMS, time_limit=12, log=None, seconds=600):
    cards = seed_cards(pool, series)
    out, seen, t0 = ([], set(), time.time())
    full = lambda c, s: True
    bkw = bonus_build_kwargs(series or pool.series)
    for form in forms:
        for label, val in (('balanced', lambda c, s: c['T3']), ('balanced specialists', lambda c, s: c['T3'] + c[ROLE.get(s, 'bC')])):
            for kw in [{}] + bkw:
                if time.time() - t0 > seconds:
                    break
                sq = build(cards, FORMATIONS[form], val, chem_weight=lambda c, s: 1, force_full=full, time_limit=time_limit, gap=0.002, group_rules=ICON_RULE, **kw)
                if not sq:
                    continue
                k = frozenset((c['id'] for c in sq))
                if k in seen:
                    continue
                seen.add(k)
                out.append(sq)
                if log:
                    log(f"  {label} {form}{(' + bonus' if kw else '')}")
    return out

def team_chem(team):
    from .core import chem
    return sum(chem(team))

def unbeat_seeds(pool, series, ub, forms=None, time_limit=20, log=None, seconds=900):
    import pulp
    bon = ub.bon
    cards = seed_cards(pool, series)
    have = {c['id'] for c in cards}
    able = [x for x in pool.cards if any((ub.ok(q, (x['bA'], x['bC'], x['bD'])[q] + 2 + bon[q], x['attack'] + x['control'] + x['defense'] + 6) for q in range(3)))]
    extra_cards = {x['id']: x for x in able}
    for x in able:
        for k in ('nationId', 'leagueId', 'clubId'):
            for y in pool.by[k][x[k]][:30]:
                extra_cards[y['id']] = y
    for y in extra_cards.values():
        if y['id'] not in have:
            y = dict(y)
            y['_i'] = len(cards)
            cards.append(y)
            have.add(y['id'])
    t0 = time.time()
    out, seen = ([], set())
    tot0 = lambda x: x['attack'] + x['control'] + x['defense']

    def need_of(x, q):
        if full_chem(x):
            return 3 if ub.ok(q, (x['bA'], x['bC'], x['bD'])[q] + 2 + bon[q], tot0(x) + 6) else None
        return next((ch for ch in (1, 2, 3) if ub.ok(q, (x['bA'], x['bC'], x['bD'])[q] + bon[q] + CHEM_BONUS[ch], tot0(x) + 3 * CHEM_BONUS[ch])), None)

    def add(sq, label):
        if not sq:
            return False
        k = frozenset((c['id'] for c in sq))
        if k in seen:
            return False
        seen.add(k)
        out.append(sq)
        if log:
            log(f'  seed: {label} -> {ub.key(pool.eff(sq))}')
        return ub.key(pool.eff(sq))[0] == 1
    for q in (0, 2, 1):
        ableq = [x for x in able if need_of(x, q) is not None]
        pids = sorted({x['pid'] for x in ableq}, key=str)
        if len(pids) < 5:
            continue
        import itertools
        rep = {p: [x for x in ableq if x['pid'] == p] for p in pids}
        link = lambda a, b: sum((1 for k in ('nationId', 'leagueId', 'clubId') if any((x[k] == y[k] for x in rep[a] for y in rep[b]))))
        groups = sorted(itertools.combinations(pids, 5), key=lambda g: -sum((link(a, b) for a, b in itertools.combinations(g, 2))))
        found = 0
        for g in groups[:3000]:
            if time.time() - t0 > seconds * 0.7 or found >= 6:
                break
            gset = set(g)
            ids = {x['id'] for p in g for x in rep[p]}
            for form in forms or CAT_FORMS:
                slots = FORMATIONS[form]
                P = [set().union(*(x['P'] for x in rep[p])) for p in g]
                match = [-1] * len(slots)

                def tr(i, seen2):
                    for j, sl in enumerate(slots):
                        if sl in P[i] and j not in seen2:
                            seen2.add(j)
                            if match[j] < 0 or tr(match[j], seen2):
                                match[j] = i
                                return True
                    return False
                if not all((tr(i, set()) for i in range(5))):
                    continue

                def extra(prob, X, Y, H, byi, used, obj, q=q, ids=ids, gset=gset):
                    T = {}
                    for i in used:
                        x = byi[i]
                        if x['id'] in ids:
                            nd = need_of(x, q)
                            if nd and (not full_chem(x)):
                                prob += H[i] >= nd * Y[i]
                        elif x['pid'] not in gset:
                            T[i] = pulp.LpVariable(f't_{i}', cat='Binary')
                            prob += T[i] <= Y[i]
                            prob += H[i] >= 3 * T[i]
                            obj.append((tot0(x) + 6) * T[i])
                            nds = [need_of(x, r) for r in range(3) if r != q]
                            nds = [n for n in nds if n]
                            if nds:
                                Xu = pulp.LpVariable(f'xu_{i}', cat='Binary')
                                prob += Xu <= Y[i]
                                prob += Xu + T[i] <= 1
                                if not full_chem(x):
                                    prob += H[i] >= min(nds) * Xu
                                obj.append(0.9 * Xu)
                    prob += pulp.lpSum(T.values()) == 1
                rules = ICON_RULE + [(lambda c, p=p, ids=ids: c['pid'] == p and c['id'] in ids, '>=', 1) for p in g]
                sq = build(cards, slots, lambda c, s: c['T3'] / 50, chem_weight=lambda c, s: 0.01, time_limit=8, gap=0.001, group_rules=rules, extra=extra)
                if sq and add(sq, f"unbeatable {'ACD'[q]} locked {form}"):
                    hits = getattr(add, 'hits', 0) + 1
                    add.hits = hits
                    if hits >= 8:
                        break
            if getattr(add, 'hits', 0):
                found += 1
                add.hits = 0
        if found:
            continue

        def extra(prob, X, Y, H, byi, used, obj, q=q):
            F, T = ({}, {})
            for i in used:
                x = byi[i]
                base = (x['bA'], x['bC'], x['bD'])[q] + bon[q]
                tot0 = x['attack'] + x['control'] + x['defense']
                need = next((ch for ch in (1, 2, 3) if ub.ok(q, base + CHEM_BONUS[ch], tot0 + 3 * CHEM_BONUS[ch])), None)
                if need is not None and (not full_chem(x)):
                    F[i] = pulp.LpVariable(f'f_{i}', cat='Binary')
                    prob += F[i] <= Y[i]
                    prob += H[i] >= need * F[i]
                elif need is not None:
                    F[i] = pulp.LpVariable(f'f_{i}', cat='Binary')
                    prob += F[i] <= Y[i]
                T[i] = pulp.LpVariable(f't_{i}', cat='Binary')
                prob += T[i] <= Y[i]
                prob += H[i] >= 3 * T[i]
                if i in F:
                    prob += F[i] + T[i] <= 1
                obj.append((tot0 + 6) * T[i])
            u = pulp.LpVariable('u_unbeat', 0, 5)
            prob += u <= pulp.lpSum(F.values())
            prob += pulp.lpSum(T.values()) == 1
            obj.append(100000 * u)
        for form in forms or CAT_FORMS:
            if time.time() - t0 > seconds:
                return out
            sq = build(cards, FORMATIONS[form], lambda c, s: c['T3'] / 50, chem_weight=lambda c, s: 1, time_limit=time_limit, gap=0.0005, group_rules=ICON_RULE, extra=extra)
            add(sq, f"unbeatable {'ACD'[q]} {form}")
    return out

def milp_seed(pool, rng=None, time_limit=60):
    s = milp_seeds(pool, time_limit=time_limit)
    return s[0] if s else None

def _key(team):
    return frozenset((c['id'] for c in team))

def dedupe(out):
    teams, res = (out.get('opponent_teams', {}), out.get('results', {}))
    mine = frozenset((p['id'] for p in out['players']))
    order = sorted(res, key=lambda n: (not n.startswith(('reference', 'target')), n != 'mirror'))
    seen, keep = (set(), [])
    for n in order:
        if n not in teams:
            keep.append((n, n))
            continue
        k = frozenset((p['id'] for p in teams[n]['players']))
        if k in seen:
            continue
        seen.add(k)
        if k == mine and (not n.startswith(('reference', 'target'))):
            keep.append((n, 'mirror'))
            continue
        keep.append((n, 'counter 0' if n == 'mirror' else n))
    count, new_res, new_teams = ({}, {}, {})
    for old, new in keep:
        base = new.rstrip('0123456789').strip()
        if base == 'counter p':
            base = new = 'counter'
        if base in ('counter', 'fresh test', 'final check', 'balanced'):
            count[base] = count.get(base, 0) + 1
            new = f'{base} {count[base]}'
        new_res[new] = res[old]
        if old in teams:
            new_teams[new] = teams[old]
    KINDS = ['reference', 'target', 'mirror', 'balanced', 'counter', 'fresh test', 'final check']
    order_rank = lambda n: next((KINDS.index(b) for b in KINDS if n.startswith(b)), len(KINDS))
    out['results'] = dict(sorted(new_res.items(), key=lambda kv: (order_rank(kv[0]), int('0' + ''.join((ch for ch in kv[0] if ch.isdigit()))))))
    if teams:
        out['opponent_teams'] = {n: new_teams[n] for n in out['results'] if n in new_teams}
    return out

def build_myclub(series, owned_cards, all_cards, opponents=(), minutes=30, rounds=4, seed=1, log=print, mode='standard', verify=0, candidates=(), polish_share=0.25):
    set_icon_limit(series)
    global DEADLINE
    DEADLINE = time.time() + minutes * 60 * 1.25 + 900
    rng = random.Random(seed)
    robust = mode == 'robust'
    if mode == 'beat':
        rounds = 0
    elif robust:
        rounds = max(rounds, 8)
    me = Pool(series, owned_cards)
    field = Pool(series, all_cards)
    T = minutes * 60
    owned_ids = {c['id']: c for c in me.cards}
    pool_opps = [field.eff(o) for o in opponents]
    weights = [1 if mode == 'beat' else 10] * len(pool_opps)
    names = [f"{('target' if mode == 'beat' else 'reference')} {i + 1}" for i in range(len(pool_opps))]
    seeds = []
    for o in opponents:
        v = [owned_ids.get(c['id']) for c in o]
        if all(v) and fits(v):
            seeds.append(v)
    opp_cards = dict(zip(names, opponents))
    t_pop = time.time()
    field_ids = {c['id']: c for c in field.cards}
    same_pool = len(me.cards) == len(field.cards)
    ub = Unbeat(field, series)
    ub.n_ref = len(opponents)
    useeds = unbeat_seeds(field, series, ub, seconds=min(T * 0.12, 1500), log=log)
    pop = cat_seeds(field, series, seconds=min(T * 0.15, 1800), log=log)
    bal = balanced_teams(field, series, log=log, seconds=min(T * 0.06, 600))
    if mode != 'beat':
        for k, t in enumerate(bal):
            pool_opps.append(field.eff(t))
            weights.append(3)
            names.append(f'balanced {k + 1}')
            opp_cards[f'balanced {k + 1}'] = t
    bal_mine = bal if same_pool else balanced_teams(me, series, seconds=min(T * 0.04, 400))
    bal_mine = [[owned_ids[c['id']] for c in t] for t in bal_mine if all((c['id'] in owned_ids for c in t))]
    pop += milp_seeds(field, series, log=log)
    pop += chain_seeds(field, series, seconds=min(T * 0.06, 600), log=log)
    pop += useeds
    mine = pop if same_pool else cat_seeds(me, series, seconds=min(T * 0.08, 900), log=log) + milp_seeds(me, series, log=log) + chain_seeds(me, series, seconds=min(T * 0.06, 600), log=log) + unbeat_seeds(me, series, ub, seconds=min(T * 0.08, 900), log=log)
    shape = lambda E: (lambda k: (k[0], k[2], k[4], k[5]) if k[0] else (k[0], k[1]))(ub.key(E))
    if mode != 'beat':
        Ep = [field.eff(t) for t in pop]
        for k, t in enumerate(pop):
            pool_opps.append(Ep[k])
            weights.append(1)
            names.append(f'counter p{k + 1}')
            opp_cards[f'counter p{k + 1}'] = t
    n_rank = len(opponents) + len(bal)

    def rr(t):
        Et = me.eff(t)
        per = [pscore(Et, O) for O in pool_opps[:n_rank]]
        return ub.full_key(Et, per)
    mine = [[owned_ids[c['id']] for c in t] for t in mine if all((c['id'] in owned_ids for c in t))]
    ranked = timed_rank(mine, rr, min(T * 0.05, 600), pre=lambda t: ub.key(me.eff(t)))
    log(f'  population: {len(pop)} teams, {len(mine)} starting teams, {time.time() - t_pop:.0f}s')
    seeds += ranked[:6]
    ushape = [t for t in ranked if ub.key(me.eff(t))[0]][:3]
    for t in ushape:
        if t not in seeds:
            seeds.append(t)
    log(f'  unbeatable-shape teams: {len([t for t in mine if ub.key(me.eff(t))[0]])}, best {(ub.key(me.eff(ranked[0])) if ranked else None)}')
    if not pool_opps:
        base = seeds[-1]
        pool_opps = [field.eff(base)]
        weights = [1]
        names = ['mirror']
        opp_cards['mirror'] = base
    left = max(0.3, 1 - (time.time() - t_pop) / T)
    share = (0.95 if mode == 'beat' else 0.45) * left
    verify_share = (0.1 if verify else 0) * left
    W = cores()
    per_seed = T * (share - verify_share / 2) / max(1, -(-len(seeds) // W))

    def seed_job(k):
        sd = seeds[k]
        g = shape if ub.key(me.eff(sd))[0] else None
        return optimize(me, sd, pool_opps, weights, per_seed, random.Random(seed * 1000 + k), log, f'seed{k}', robust, guard=g)
    cands = pmap(seed_job, len(seeds))
    fk = lambda t: ub.full_key(me.eff(t), [pscore(me.eff(t), O) for O in pool_opps])
    team = max((b[1] for b in cands), key=fk)
    ubest = max((b[1] for b in cands if ub.key(me.eff(b[1]))[0]), key=fk, default=None)
    counters = []
    for rd in range(rounds):
        E = me.eff(team)
        strong = timed_rank(pop, lambda t: sum((play(field.eff(t), E, f)[0] for f in (0, 1))), min(T * 0.01, 90))[:4]
        starts = list(opponents) + [team] + counters + strong
        picks = [[next((y for y in field.cards if y['id'] == c['id']), c) for c in rng.choice(starts)] for _ in range(W)]
        brs = pmap(lambda j: optimize(field, picks[j], [E], [1], T * 0.25 * left / rounds, random.Random(seed * 7919 + rd * 31 + j), None, f'counter{rd}'), W)
        tg = shape if ub.key(E)[0] else None
        seen_k = {_key(x) for x in list(opponents) + counters}
        for j, br in enumerate(sorted(brs, key=lambda b: b[0], reverse=True)):
            log(f'  counter-team {rd + 1}.{j + 1}: result vs my team {br[0][0]:+d}')
            if _key(br[1]) in seen_k:
                log('    same as an earlier opponent: not added again')
                continue
            seen_k.add(_key(br[1]))
            counters.append(br[1])
            lab_ = f'counter {rd + 1}' if j == 0 else f'counter {rd + 1}.{j + 1}'
            pool_opps.append(field.eff(br[1]))
            weights.append(1)
            names.append(lab_)
            opp_cards[lab_] = br[1]
        bs = pmap(lambda j: optimize(me, team, pool_opps, weights, T * (0.3 * left - verify_share / 2) / rounds, random.Random(seed * 104729 + rd * 37 + j), log if j == 0 else None, f'improve{rd}', robust, guard=tg), W)
        team = max((b[1] for b in bs), key=fk)
    E = me.eff(team)
    res = {}
    lab = {1: 'WIN', 0: 'DRAW', -1: 'LOSS'}
    for n, O in zip(names, pool_opps):
        res[n] = {'you_lead_first': lab[play(E, O, 0)[0]], 'they_lead_first': lab[play(E, O, 1)[0]]}
    vr = random.Random(seed + 1000)
    for k in range(verify):
        start = vr.choice(list(opponents) + [team] + counters)
        start = [next((y for y in field.cards if y['id'] == c['id']), c) for c in start]
        br = optimize(field, start, [E], [1], T * verify_share / verify, vr, None, f'fresh{k}')
        O = field.eff(br[1])
        opp_cards[f'fresh test {k + 1}'] = br[1]
        pool_opps.append(O)
        names.append(f'fresh test {k + 1}')
        res[f'fresh test {k + 1}'] = {'you_lead_first': lab[play(E, O, 0)[0]], 'they_lead_first': lab[play(E, O, 1)[0]]}
        log(f"  fresh test {k + 1}: {res[f'fresh test {k + 1}']}")
    source = 'builder'
    if ubest is not None and _key(ubest) != _key(team):
        candidates = [('Unbeatable', ubest)] + list(candidates)
    if mode != 'beat' and bal_mine:
        bk = lambda t: ub.full_key(me.eff(t), [pscore(me.eff(t), O) for O in pool_opps])
        for t in timed_rank(bal_mine, bk, min(T * 0.02, 240))[:2]:
            if _key(t) != _key(team):
                candidates = list(candidates) + [('Balanced', t)]
    if candidates:
        valid = []
        for label, cand in candidates:
            cand = [owned_ids.get(c['id']) for c in cand]
            if len(cand) == 11 and all(cand) and fits(cand):
                valid.append((label, cand))
            else:
                log(f'  {label}: skipped (not ownable or no formation fits)')
        n_chk = max(verify, 2)
        i = 0
        for label, cand in valid:
            Ec = me.eff(cand)
            for k in range(n_chk):
                start = vr.choice(list(opponents) + [cand, team] + counters)
                start = [next((y for y in field.cards if y['id'] == c['id']), c) for c in start]
                br = optimize(field, start, [Ec], [1], max(20, min(T * 0.1, 600) / n_chk), vr, None, f'check{i}')
                i += 1
                pool_opps.append(field.eff(br[1]))
                names.append(f'final check {i}')
                opp_cards[f'final check {i}'] = br[1]

        def worst_case(Et):
            return ub.full_key(Et, [pscore(Et, O) for O in pool_opps])
        best_key = worst_case(E)
        log(f'  built team: worst case {best_key}')
        for label, cand in valid:
            k = worst_case(me.eff(cand))
            log(f'  {label}: worst case {k}')
            if k > best_key or (label == 'Previous Best' and k[:5] >= best_key[:5]):
                best_key, team, source = (k, cand, label)
        E = me.eff(team)
    if polish_share and mode != 'beat':
        ck, pteam = polish(me, team, pool_opps, [1] * len(pool_opps), T * polish_share * left, log, rng=random.Random(seed + 7), guard=shape if ub.key(E)[0] else None)
        if _key(pteam) != _key(team):
            Ep = me.eff(pteam)
            n_chk = max(verify, 2)
            for k in range(n_chk):
                start = vr.choice(list(opponents) + [pteam, team] + counters)
                start = [next((y for y in field.cards if y['id'] == c['id']), c) for c in start]
                br = optimize(field, start, [Ep], [1], max(20, min(T * 0.1, 600) / n_chk), vr, None, f'pcheck{k}')
                nm = f"final check {sum((1 for n in names if n.startswith('final check'))) + 1}"
                pool_opps.append(field.eff(br[1]))
                names.append(nm)
                opp_cards[nm] = br[1]
            key = lambda Et: ub.full_key(Et, [pscore(Et, O) for O in pool_opps])
            ko, kp = (key(E), key(Ep))
            log(f'  polished team {kp} vs chosen team {ko}')
            if kp[:5] > ko[:5]:
                team, source, E = (pteam, 'Polished', Ep)
    if mode != 'beat':
        vkey = lambda Et: ub.full_key(Et, [pscore(Et, O) for O in pool_opps])
        by_pid = collections.defaultdict(list)
        for c in me.cards:
            by_pid[c['pid']].append(c)
        ck = vkey(E)
        improved = True
        while improved and (DEADLINE is None or time.time() < DEADLINE + 600):
            improved = False
            for i, c in enumerate(team):
                for v in by_pid[c['pid']]:
                    if v['id'] == c['id']:
                        continue
                    t = team[:i] + [v] + team[i + 1:]
                    if not fits(t):
                        continue
                    if DEADLINE is not None and time.time() > DEADLINE + 600:
                        break
                    Et = me.eff(t)
                    k = ub.full_key_min(Et, pool_opps, ck)
                    if k is not None and k[:5] >= ck[:5] and (k > ck):
                        log(f"  version swap: {c['name']} {c['rating']} -> {v['rating']} {k} vs {ck}")
                        team, E, ck, improved = (t, Et, k, True)
                        if source == 'builder':
                            source = 'Polished'
                        break
                if improved:
                    break
    if mode != 'beat':
        from .core import chem as chem_of
        vkey = lambda Et: ub.full_key(Et, [pscore(Et, O) for O in pool_opps])
        ck, cc, t0c = (vkey(E), team_chem(team), time.time())
        improved = True
        while improved and time.time() - t0c < min(T * 0.08, 900) and (DEADLINE is None or time.time() < DEADLINE + 600):
            improved = False
            ch = chem_of(team)
            for i in sorted(range(11), key=lambda i: ch[i]):
                if ch[i] >= 3:
                    continue
                opts = {}
                for p in team[i]['P']:
                    for c in me.pos_top.get(p, []):
                        opts[c['id']] = c
                for y in team:
                    for key in ('nationId', 'leagueId', 'clubId'):
                        for c in me.by[key][y[key]][:25]:
                            opts[c['id']] = c
                for c in opts.values():
                    if c['id'] == team[i]['id'] or any((z['pid'] == c['pid'] for k2, z in enumerate(team) if k2 != i)):
                        continue
                    t = team[:i] + [c] + team[i + 1:]
                    if not fits(t):
                        continue
                    tc = team_chem(t)
                    if tc <= cc:
                        continue
                    Et = me.eff(t)
                    k = ub.full_key_min(Et, pool_opps, ck)
                    if k is not None and k[:5] >= ck[:5]:
                        log(f"  chem swap: {team[i]['name']} {team[i]['rating']} (chem {ch[i]}) -> {c['name']} {c['rating']}, team chem {cc} -> {tc}, {k[:5]} vs {ck[:5]}")
                        team, E, ck, cc, improved = (t, Et, k, tc, True)
                        if source == 'builder':
                            source = 'Polished'
                        break
                    if time.time() - t0c > min(T * 0.08, 900):
                        break
                if improved:
                    break
    res = {n: {'you_lead_first': lab[play(E, O, 0)[0]], 'they_lead_first': lab[play(E, O, 1)[0]]} for n, O in zip(names, pool_opps)}
    out = describe(team, series)
    out['results'] = res
    out['source'] = source
    k = ub.key(me.eff(team))
    out['shape'] = {'unbeatable': k[1], 'stat': ('attack', 'control', 'defence')[k[3]] if k[3] >= 0 else None, 'tiebreak': k[2] if k[0] else None, 'extra_unbeatable': k[4] if k[0] else 0}
    out['mode'] = mode
    out['opponent_teams'] = {}
    for n, cards in opp_cards.items():
        try:
            out['opponent_teams'][n] = describe(cards, series)
        except Exception as e:
            log(f'  could not describe {n}: {e}')
    return dedupe(out)
