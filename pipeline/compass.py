"""Inflation Compass (monitor only): second dashboard tab. Writes site/compass.json.

Rules (daily; signals at the close of day t, held from t+1, unlevered, no confirmation days):
  growth up       = S&P (dashboard ES futures series) above its 200-day SMA
  inflation rising = T5YIE > 2.0 and (T5YIE above its value 60 trading days ago
                     or the 60-day regression slope of log(pos/neg) > 0)
      pos = 0.5 XLE + 1/6 XLI + 1/6 XLF + 1/6 XLB, neg = 1/3 XLU + 1/3 XLV + 1/3 XLP (cumulative, rebalanced daily)
  holdings: growth up & inflation rising -> XLE; growth up & not rising -> XLK;
            growth down & rising -> XLU; growth down & not rising -> 50% XLP / 50% IEF
Prices: Yahoo adjusted closes (dividends in) in data/compass.csv; if that file holds the price-only seed from the
workbook (data/compass_meta.json source 'seed'), estimated dividend yields are added. IEF before Jul 2002 (and in the
seed) is an 8-year Treasury total return built from DGS10. T5YIE carried forward past its last published day is
provisional: the inflation flag keeps its previous value on those rows.
"""
import json, pathlib, datetime as dt
import numpy as np, pandas as pd
import model as M

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA, SITE = ROOT / 'data', ROOT / 'site'
START = pd.Timestamp('2003-07-01')
DAILY_YEARS = 3
SECTORS = ['XLE', 'XLK', 'XLU', 'XLP', 'XLI', 'XLF', 'XLB', 'XLV']
HOLD = ['XLE', 'XLK', 'XLU', 'XLP', 'IEF']
YLD = {'XLE': 3.0, 'XLK': 1.0, 'XLU': 3.5, 'XLP': 2.6, 'XLI': 1.8, 'XLF': 1.8, 'XLB': 2.0, 'XLV': 1.5}   # seed only, % a year
POS = {'XLE': 0.5, 'XLI': 1 / 6, 'XLF': 1 / 6, 'XLB': 1 / 6}
NEG = {'XLU': 1 / 3, 'XLV': 1 / 3, 'XLP': 1 / 3}
BE_THR, BE_MOM, BASKET_N, SMA = 2.0, 60, 60, 200
# quadrant index: 0 growth up & inflation rising, 1 growth up & not, 2 growth down & rising, 3 growth down & not
QUADS = [{'name': 'Boom', 'g': True, 'i': True, 'w': {'XLE': 1.0}},
         {'name': 'Goldilocks', 'g': True, 'i': False, 'w': {'XLK': 1.0}},
         {'name': 'Stagflation', 'g': False, 'i': True, 'w': {'XLU': 1.0}},
         {'name': 'Disinflation', 'g': False, 'i': False, 'w': {'XLP': 0.5, 'IEF': 0.5}}]
NAMES = {'XLE': 'Energy (XLE)', 'XLK': 'Technology (XLK)', 'XLU': 'Utilities (XLU)', 'XLP': 'Staples (XLP)',
         'IEF': '7-10Y Treasuries (IEF)', 'spx': 'S&P 500 (growth signal)'}


def bond_tr(dates, yld_pct, years):
    """Daily total return of a par bond of `years` maturity at the given yield (same maths as the 10Y leg)."""
    y = yld_pct.values / 100
    yp = np.r_[np.nan, y[:-1]]
    n = 2 * years
    gap = dates.diff().dt.days.fillna(1).values
    with np.errstate(invalid='ignore', divide='ignore'):
        dur = (1 - (1 + yp / 2) ** -n) / yp
        conv = 2 / yp ** 2 * (1 - (1 + yp / 2) ** -n) - 2 * years / (yp * (1 + yp / 2) ** (n + 1))
    dy = y - yp
    return np.nan_to_num(yp * gap / 365 - dur * dy + 0.5 * conv * dy ** 2)


def slope_stat(x, n=BASKET_N):
    """Sign-equivalent of the n-day OLS slope: sum of centred time x value over the window."""
    t = np.arange(n) - (n - 1) / 2
    return x.rolling(n).apply(lambda v: (t * v).sum(), raw=True)


def inputs(d, fred, path=None, source=None):
    """d: model.prepare(daily). Returns (R returns frame, prices frame, breakeven series, provisional mask, source).
    data/compass_seed.csv (workbook prices, price only) is the fallback when data/compass.csv is missing."""
    dates = d.date
    if path is None:
        path = DATA / 'compass.csv'
        if not path.exists():
            path, source = DATA / 'compass_seed.csv', 'seed'
    cp = pd.read_csv(path, parse_dates=['date']).set_index('date')
    if source is None:
        try:
            source = json.loads((DATA / 'compass_meta.json').read_text()).get('source', 'seed')
        except (OSError, ValueError):
            source = 'seed'
    px = cp.reindex(dates.values).ffill(limit=5)
    px.index = dates.index
    R = px.pct_change(fill_method=None)
    if source == 'seed':
        for k, y in YLD.items():
            R[k] = R[k] + y / 100 / 261
    proxy = pd.Series(bond_tr(dates, d.dgs10.ffill(), 8), index=dates.index)
    R['IEF'] = R['IEF'].where(R['IEF'].notna(), proxy) if 'IEF' in R else proxy
    R['SPY'] = M.spx_tr(d, R['SPY'] if 'SPY' in R else None)
    R['cash'] = d.r_cash
    be_s = fred['T5YIE']
    be = be_s.reindex(be_s.index.union(dates)).ffill(limit=5).reindex(dates.values)
    be.index = dates.index
    prov = (dates > be_s.index.max()).values
    return R, px, be, prov, source


def signals(d, R, be, prov):
    spx = d.spx
    ma = spx.rolling(SMA).mean()
    growth = (spx > ma).values
    f = lambda k: R[k].fillna(0)
    pos = (1 + sum(w * f(k) for k, w in POS.items())).cumprod()
    neg = (1 + sum(w * f(k) for k, w in NEG.items())).cumprod()
    lr = np.log(pos / neg)
    sl = slope_stat(lr)
    level = (be > BE_THR).values
    mom = (be > be.shift(BE_MOM)).values
    bup = (sl > 0).values
    infl = level & (mom | bup)
    for i in np.where(prov)[0]:                      # carried-forward breakeven: keep the last final reading
        if i:
            infl[i] = infl[i - 1]
    ok = (be.notna() & ma.notna()).values
    quad = np.where(growth, np.where(infl, 0, 1), np.where(infl, 2, 3)).astype(float)
    quad[~ok] = np.nan
    return dict(growth=growth, infl=infl, level=level, mom=mom, bup=bup, quad=quad, ma=ma, lr=lr, sl=sl)


def gate(d, fred):
    """Compass inflation flag for the Countercyclical WTI gate, on d's rows: 1.0 on, 0.0 off, NaN before the
    breakeven exists (live rule treats NaN as on). Same final/provisional handling as the Compass tab."""
    R, px, be, prov, source = inputs(d, fred)
    sig = signals(d, R, be, prov)
    flag = np.where(be.notna().values, sig['infl'].astype(float), np.nan)
    return flag, sig, be, prov


def run(d, R, sig):
    W = np.full((len(d), len(HOLD)), np.nan)
    for q, Q in enumerate(QUADS):
        m = sig['quad'] == q
        W[m] = [Q['w'].get(a, 0.0) for a in HOLD]
    W = pd.DataFrame(W, columns=HOLD, index=d.index)
    Wl = W.shift(1)
    ret = (Wl * R[HOLD]).sum(axis=1, min_count=1)
    return W, Wl, ret


def rnd(a, n):
    return [None if (x is None or not np.isfinite(x)) else round(float(x), n) for x in np.asarray(a, float)]


def build(d, fred):
    R, px, be, prov, source = inputs(d, fred)
    sig = signals(d, R, be, prov)
    W, Wl, ret = run(d, R, sig)
    m = (d.date >= START).values & ret.notna().values
    dates = d.date[m].reset_index(drop=True)
    r, c, spy = ret[m].values, R.cash[m].values, R.SPY[m].values
    last = dates.iloc[-1]
    L = len(d) - 1

    # stats per look-back window
    windows = {'1M': last - pd.DateOffset(months=1), '3M': last - pd.DateOffset(months=3),
               'YTD': pd.Timestamp(last.year - 1, 12, 31), '1Y': last - pd.DateOffset(years=1),
               '3Y': last - pd.DateOffset(years=3), '5Y': last - pd.DateOffset(years=5),
               '10Y': last - pd.DateOffset(years=10), 'Max': dates.iloc[0] - pd.Timedelta(days=1)}
    turn = Wl[m].diff().abs().sum(axis=1).values
    stats = {}
    for k, t0 in windows.items():
        w = (dates > t0).values
        stats[k] = {'from': dates[w].iloc[0].strftime('%Y-%m-%d')}
        for nm, rr in (('strat', r), ('spy', spy)):
            s = M.stats(rr[w], c[w], dates[w])
            stats[k][nm] = {a: (None if v is None else round(float(v), 4)) for a, v in s.items()}
        yrs = max((dates[w].iloc[-1] - dates[w].iloc[0]).days / 365.25, 1e-9)
        stats[k]['strat']['switches_per_yr'] = round(float((turn[w] > 0).sum() / yrs), 1)

    # chart series: daily for recent years, Fridays before
    keep = ((dates >= last - pd.DateOffset(years=DAILY_YEARS)) | (dates.dt.day_of_week == 4)).to_numpy(copy=True)
    keep[-1] = True
    dm = d[m].reset_index(drop=True)
    q_m = sig['quad'][m]
    eq_s, eq_b = np.cumprod(1 + r), np.cumprod(1 + spy)
    series = {'t': [x.strftime('%Y-%m-%d') for x in dates[keep]],
              'strat': rnd(eq_s[keep], 5), 'spy': rnd(eq_b[keep], 5), 'quad': [int(x) for x in q_m[keep]],
              'be': rnd(be[m].values[keep], 3), 'be60': rnd(be.shift(BE_MOM)[m].values[keep], 3),
              'ratio': rnd(np.exp(sig['lr'][m].values[keep]), 5),
              'spx': rnd(dm.spx.values[keep], 2), 'spx_ma': rnd(sig['ma'][m].values[keep], 2)}
    assets = []
    for k in HOLD:
        p = px[k] if k in px else None
        if k == 'IEF' and (p is None or p.isna().all()):         # seed has no IEF: index the proxy
            p = pd.Series(np.cumprod(1 + R['IEF'].fillna(0).values) * 100, index=d.index)
        ma = p.rolling(SMA).mean()
        series[k] = rnd(p[m].values[keep], 3)
        series[k + '_ma'] = rnd(ma[m].values[keep], 3)
        pl, ml = float(p.iloc[-1]), float(ma.iloc[-1])
        last_px = p.dropna().index.max()
        assets.append({'key': k, 'name': NAMES[k], 'price': round(pl, 3), 'ma': round(ml, 3), 'dist': round(pl / ml - 1, 4),
                       'above': bool(pl > ml), 'asof': d.date[last_px].strftime('%Y-%m-%d'), 'held': bool(W[k].iloc[-1] > 0)})
    spx_l, ma_l = float(d.spx.iloc[-1]), float(sig['ma'].iloc[-1])
    assets.insert(0, {'key': 'spx', 'name': NAMES['spx'], 'price': round(spx_l, 2), 'ma': round(ma_l, 2),
                      'dist': round(spx_l / ma_l - 1, 4), 'above': bool(spx_l > ma_l), 'asof': last.strftime('%Y-%m-%d'), 'held': False})

    # quadrant spans and changes
    spans, cur, a0 = [], None, None
    for t, q in zip(dates, q_m):
        if q != cur:
            if cur is not None:
                spans.append({'a': a0.strftime('%Y-%m-%d'), 'b': t.strftime('%Y-%m-%d'), 'q': int(cur)})
            cur, a0 = q, t
    spans.append({'a': a0.strftime('%Y-%m-%d'), 'b': last.strftime('%Y-%m-%d'), 'q': int(cur)})
    chg = [i for i in range(1, len(q_m)) if q_m[i] != q_m[i - 1]]
    changes = [{'d': dates[i].strftime('%Y-%m-%d'), 'q': int(q_m[i]),
                'w': [QUADS[int(q_m[i])]['w'].get(a, 0.0) for a in HOLD]} for i in chg[-8:][::-1]]

    # calendar years and return by quadrant (quadrant decided at t, return earned at t+1)
    yr = dates.dt.year.values
    annual = [{'y': int(y), 'strat': round(float(np.prod(1 + r[yr == y]) - 1), 4),
               'spy': round(float(np.prod(1 + spy[yr == y]) - 1), 4)} for y in np.unique(yr)]
    held_q = pd.Series(sig['quad']).shift(1).values[m]
    by_quad = []
    for q, Q in enumerate(QUADS):
        w = held_q == q
        ann = lambda x: round(float(np.mean(x) * 261), 4) if w.sum() else None
        by_quad.append({'q': q, 'share': round(float(w.mean()), 4), 'strat': ann(r[w]), 'spy': ann(spy[w]),
                        'assets': {k: ann(R[k][m].values[w]) for k in HOLD}})

    # pulse and checklist
    q_now, q_prev = int(sig['quad'][L]), int(sig['quad'][L - 1])
    since = spans[-1]['a']
    be_now, be_60 = float(be.iloc[-1]), float(be.shift(BE_MOM).iloc[-1])
    waiting = ['5Y breakeven'] if prov[-1] else []
    target = {a: float(W[a].iloc[-1]) for a in HOLD}
    prev_t = {a: float(W[a].iloc[-2]) for a in HOLD}
    moved = [a for a in HOLD if abs(target[a] - prev_t[a]) > 1e-9]
    last_chg = changes[0]['d'] if changes else None
    pulse = {'asof': last.strftime('%Y-%m-%d'), 'quad': q_now, 'since': since, 'source': source,
             'growth': {'up': bool(sig['growth'][L]), 'spx': round(spx_l, 2), 'ma': round(ma_l, 2), 'dist': round(spx_l / ma_l - 1, 4)},
             'be': {'v': round(be_now, 3), 'v60': round(be_60, 3), 'thr': BE_THR, 'level': bool(sig['level'][L]),
                    'mom': bool(sig['mom'][L]), 'obs': fred['T5YIE'].index.max().strftime('%Y-%m-%d')},
             'basket': {'slope_up': bool(sig['bup'][L]), 'ratio': round(float(np.exp(sig['lr'].iloc[-1])), 4)},
             'infl': bool(sig['infl'][L]), 'target': target, 'provisional': waiting,
             'last_change': last_chg, 'changed_today': q_now != q_prev}
    gd = pulse['growth']
    rows = [
        {'check': 'Growth flag (S&P vs 200-day)', 'yes': gd['up'], 'attention': bool(sig['growth'][L] != sig['growth'][L - 1]),
         'detail': f"S&P {spx_l:,.0f} vs 200d {ma_l:,.0f} ({gd['dist']:+.1%})"
                   + (' · flipped today' if sig['growth'][L] != sig['growth'][L - 1] else '')},
        {'check': f'Breakeven above {BE_THR:.1f}%', 'yes': pulse['be']['level'], 'attention': False,
         'detail': f"5Y breakeven {be_now:.2f}%" + (' (provisional)' if prov[-1] else '')},
        {'check': 'Breakeven up vs 60 days ago', 'yes': pulse['be']['mom'], 'attention': False,
         'detail': f"{be_now:.2f}% vs {be_60:.2f}% ({be_now - be_60:+.2f})"},
        {'check': 'Pro-inflation basket rising (60-day slope)', 'yes': pulse['basket']['slope_up'], 'attention': False,
         'detail': 'XLE/XLI/XLF/XLB vs XLU/XLV/XLP ' + ('trending up' if sig['bup'][L] else 'trending down')},
        {'check': 'Quadrant changed today', 'yes': q_now != q_prev, 'attention': q_now != q_prev,
         'detail': f"{QUADS[q_prev]['name']} → {QUADS[q_now]['name']}" if q_now != q_prev else QUADS[q_now]['name']},
        {'check': 'Target weights changed', 'yes': bool(moved), 'attention': bool(moved),
         'detail': ', '.join(f"{a} {prev_t[a]:.0%} → {target[a]:.0%}" for a in moved)},
        {'check': 'Data final', 'yes': not prov[-1], 'attention': False,
         'detail': 'Provisional, waiting for 5Y breakeven (FRED/Treasury); the inflation flag keeps its last final reading'
                   if prov[-1] else 'All signal inputs published'},
    ]
    verdict = ('Would switch at next session: ' + ', '.join(f"{a} {prev_t[a]:.0%} → {target[a]:.0%}" for a in moved)) if moved \
        else 'No change'
    checklist = {'asof': pulse['asof'], 'verdict': verdict, 'rows': rows}
    return {'pulse': pulse, 'assets': assets, 'stats': stats, 'series': series, 'spans': spans, 'changes': changes,
            'annual': annual, 'by_quad': by_quad, 'checklist': checklist,
            'quads': [{'name': Q['name'], 'g': Q['g'], 'i': Q['i'], 'w': Q['w']} for Q in QUADS], 'hold': HOLD}


def main(d, fred, cc_infl_note=True):
    out = build(d, fred)
    out['generated'] = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    try:
        out['fetched'] = json.loads((DATA / 'fetched.json').read_text())
    except (OSError, ValueError):
        out['fetched'] = {}
    (SITE / 'compass.json').write_text(json.dumps(out, separators=(',', ':')))
    p = out['pulse']
    print('compass.json', round((SITE / 'compass.json').stat().st_size / 1024), 'KB;', p['asof'], QUADS[p['quad']]['name'],
          'Max', {k: out['stats']['Max']['strat'][k] for k in ('cagr', 'sharpe', 'maxdd')})
    return out
