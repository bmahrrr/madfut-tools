import collections, json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class _IconTypes(frozenset):

    def __contains__(self, c):
        return frozenset.__contains__(self, c) or (isinstance(c, str) and c.endswith('_icon'))

class _AutoTypes(frozenset):

    def __contains__(self, c):
        return frozenset.__contains__(self, c) or (isinstance(c, str) and (c.endswith('_icon') or c.endswith('_hero')))
AUTO = _AutoTypes({'icon', 'debut_icon', 'thunderstruck_icon', 'hero', 'hall_of_fut', 'hall_of_fut_upgraded'})
ICON = _IconTypes({'icon', 'debut_icon', 'thunderstruck_icon'})
BOOST_GROUP = {'icons': lambda c: str(c['color']) == 'icon' or str(c['color']).endswith('_icon'), 'heroes': lambda c: str(c['color']) == 'hero' or str(c['color']).endswith('_hero')}
CHEM_BONUS = {0: -3, 1: 0, 2: 1, 3: 2}
FORMATIONS = json.load(open(os.path.join(ROOT, 'fatal', 'formations.json')))
SIM_FORMATIONS = ['3-1-4-2', '3-4-1-2', '3-5-2', '5-2-1-2', '5-3-2', '5-4-1']
CTRL = {'LM', 'LW', 'RM', 'RW', 'CAM', 'CM', 'CDM', 'LB', 'RB'}
ATT = {'ST', 'CAM', 'LW', 'LM', 'RW', 'RM', 'CF'}
DEF = {'LB', 'RB', 'CDM', 'CB', 'GK'}

def build_week():
    try:
        return json.load(open(os.path.join(ROOT, os.environ.get('WEEK_FILE') or os.path.join('config', 'week.json')))).get('week') or ''
    except Exception:
        return ''

def season_ids(week):
    f = os.path.join(ROOT, 'data', 'seasons', f'{week}.json')
    return set(json.load(open(f))['ids']) if week and os.path.exists(f) else None

def load_evos_all():
    try:
        raw = json.load(open(os.path.join(ROOT, 'data', 'evos_all.json')))
    except FileNotFoundError:
        return []
    out = []
    for row in raw['cards']:
        c = dict(zip(raw['fields'], row))
        c['owned'] = True
        c.setdefault('specialChem', '')
        c['altPositions'] = c.get('altPositions') or ''
        c['P'] = frozenset([c['position']] + [p for p in c['altPositions'].split(',') if p])
        out.append(c)
    return out

def load_cards(owned_only=False):
    raw = json.load(open(os.path.join(ROOT, 'data', 'cards.json')))
    F = raw['fields']
    cards = [dict(zip(F, row)) for row in raw['cards']]
    wk = build_week()
    keep = season_ids(wk)
    if keep is not None:
        try:
            early = json.load(open(os.path.join(ROOT, 'config', 'card_seasons.json')))['cards']
            keep |= {i for i, w in early.items() if w <= wk}
        except FileNotFoundError:
            pass
        cards = [c for c in cards if c['id'] in keep]
    for c in cards:
        c['owned'] = True
    ex = json.load(open(os.path.join(ROOT, 'config', 'extras.json')))['cards']
    for e in ex:
        if e.get('from_week') and wk and (e['from_week'] > wk):
            continue
        if e.get('until_week') and wk and (e['until_week'] <= wk):
            continue
        if e.get('estimated'):
            continue
        e = dict(e)
        e.setdefault('specialChem', '')
        e.setdefault('altPositions', '')
        cards.append(e)
    if owned_only:
        cards = [c for c in cards if c.get('owned', True)]
    for c in cards:
        c['P'] = frozenset([c['position']] + [p for p in str(c.get('altPositions') or '').split(',') if p])
    return cards
_BASE = {}

def pid(c):
    if not _BASE:
        for x in load_cards():
            if isinstance(x.get('baseId'), int) and x['baseId'] > 0:
                _BASE.setdefault((x['name'], x['nationId']), x['baseId'])
    b = c.get('baseId')
    if isinstance(b, int) and b > 0:
        return b
    return _BASE.get((c['name'], c['nationId']), c['name'])

def card_type(c):
    return 'evo' if c.get('evos') else str(c['color']).replace('rare_', '')

def is_special(c):
    return card_type(c) not in ('gold', 'silver', 'bronze')

def solo(x):
    return x.get('specialChem') == 'solo'
ICON_CLUB = 112658

def club_icon(x):
    return x['color'] in ICON and x.get('clubId') not in (None, ICON_CLUB)

def icon_chem(x):
    return x['color'] in ICON and (not club_icon(x))

def full_chem(x):
    return x['color'] in AUTO and (not club_icon(x)) or solo(x) or x.get('specialChem') == 'auto'

def w2(x, k):
    return 2 if k + '2' in str(x.get('specialChem') or '').split(',') else 1

def chem(team):
    nat, club, lg = (collections.Counter(), collections.Counter(), collections.Counter())
    for x in team:
        nat[x['nationId']] += w2(x, 'nation')
        if not full_chem(x) or solo(x):
            club[x['clubId']] += w2(x, 'club')
    icons = sum((1 for x in team if icon_chem(x)))
    for x in team:
        if icon_chem(x):
            continue
        lg[x['leagueId']] += w2(x, 'league')
    out = []
    for x in team:
        if full_chem(x):
            out.append(3)
            continue
        n, l, k = (nat[x['nationId']], lg[x['leagueId']] + icons, club[x['clubId']])
        pts = (3 if n >= 8 else 2 if n >= 5 else 1 if n >= 2 else 0) + (3 if l >= 8 else 2 if l >= 5 else 1 if l >= 3 else 0) + (3 if k >= 7 else 2 if k >= 4 else 1 if k >= 2 else 0)
        out.append(min(3, pts))
    return out
KEYMAP = {'nation': 'nationId', 'league': 'leagueId', 'club': 'clubId', 'color': 'color', 'type': 'color'}

def boosted(c, boosts):
    a, k, d = (c['attack'], c['control'], c['defense'])
    for b in boosts:
        key = KEYMAP[b['on']]
        val = c.get(key)
        if key == 'color':
            g = BOOST_GROUP.get(str(b['id']))
            match = g(c) if g else card_type(c) == str(b['id']).replace('rare_', '')
        else:
            match = val == b['id']
        if match:
            a += b.get('att', 0)
            k += b.get('ctl', 0)
            d += b.get('def', 0)
    return (a, k, d)

def bonus_met(b, n):
    if b.get('min') is not None and n < b['min']:
        return False
    if b.get('max') is not None and n > b['max']:
        return False
    return b.get('min') is not None or b.get('max') is not None
SAME_KEY = {'same_nation': 'nationId', 'same_league': 'leagueId', 'same_club': 'clubId'}

def bonus_build_kwargs(series):
    out = []
    for b in (series or {}).get('bonuses') or []:
        k, mx, mn = (b['kind'], b.get('max'), b.get('min'))
        if k in SAME_KEY and mx is not None:
            out.append({'max_same': {k[5:]: mx}})
        elif k in ('nations', 'clubs', 'leagues'):
            out.append({'distinct': {k[:-1]: (mn, mx)}})
    return out

def squad_bonus(team, bonuses):
    out = [0, 0, 0]
    for b in bonuses or []:
        if b['kind'] == 'nations':
            n = len({x['nationId'] for x in team})
        elif b['kind'] == 'clubs':
            n = len({x['clubId'] for x in team})
        elif b['kind'] == 'leagues':
            n = len({x['leagueId'] for x in team})
        elif b['kind'] == 'types':
            n = len({card_type(x) for x in team})
        elif b['kind'] == 'specials':
            n = sum((1 for x in team if is_special(x)))
        elif b['kind'] in SAME_KEY:
            n = max(collections.Counter((x[SAME_KEY[b['kind']]] for x in team)).values())
        else:
            continue
        if bonus_met(b, n):
            out[0] += b.get('att', 0)
            out[1] += b.get('ctl', 0)
            out[2] += b.get('def', 0)
    return out
TIE_OTHER_TWO = False

def tie_values(x, b):
    s = (x['attack'] + b, x['control'] + b, x['defense'] + b)
    t = sum(s)
    return (t - s[0], t - s[1], t - s[2]) if TIE_OTHER_TWO else (t, t, t)

def effective(team, series, force_full_chem=False):
    ch = [3] * len(team) if force_full_chem else chem(team)
    sb = squad_bonus(team, series.get('bonuses'))
    out = []
    for x, c in zip(team, ch):
        a, k, d = boosted(x, series.get('boosts', []))
        b = CHEM_BONUS[c]
        tot = x['attack'] + x['control'] + x['defense'] + 3 * b
        out.append((a + b + sb[0], k + b + sb[1], d + b + sb[2], tot) + tie_values(x, b))
    return (out, ch)

def formation_fit(team, formations=None):
    formations = formations or list(FORMATIONS)
    P = [x['P'] for x in team]
    for name in formations:
        slots = FORMATIONS.get(name)
        if not slots:
            continue
        match = [-1] * 11

        def tr(i, seen):
            for j, s in enumerate(slots):
                if s in P[i] and (not seen[j]):
                    seen[j] = True
                    if match[j] < 0 or tr(match[j], seen):
                        match[j] = i
                        return True
            return False
        if all((tr(i, [False] * 11) for i in range(11))):
            return (name, [(slots[j], match[j]) for j in range(11)])
    return None

def team_rating(ratings):
    tot = sum(ratings)
    avg = tot / len(ratings)
    excess = sum((r - avg for r in ratings if r > avg))
    return int((tot + excess) / len(ratings) + 1e-09)

def describe(team, series=None, force_full_chem=False):
    series = series or {'boosts': []}
    E, ch = effective(team, series, force_full_chem)
    fit = formation_fit(team)
    rows = []
    order = fit[1] if fit else [('?', i) for i in range(11)]
    for slot, i in order:
        x = team[i]
        rows.append({'slot': slot, 'id': x['id'], 'name': x['name'], 'rating': x['rating'], 'color': x['color'], 'position': x['position'], 'nationId': x['nationId'], 'leagueId': x['leagueId'], 'clubId': x['clubId'], 'card': [x['attack'], x['control'], x['defense']], 'chem': ch[i], 'eff': list(E[i][:3]), 'tiebreak': E[i][3], **({'evos': list(x['evos'])} if x.get('evos') else {})})
    return {'formation': fit[0] if fit else None, 'chem': sum(ch), 'players': rows}
