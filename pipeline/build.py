"""Run the model on data/ and write site/data.json for the dashboard."""
import json, pathlib, datetime as dt
import numpy as np, pandas as pd
import model as M
import checklist
import compass
from update import with_treasury

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA, SITE = ROOT / 'data', ROOT / 'site'
START = pd.Timestamp('1987-01-02')          # first day of the backtest (needs 200d MA and 10y medians)
DAILY_YEARS = 3                             # full daily detail for recent years, Fridays before that
MACRO = {'sahm': 'SAHMREALTIME', 'unrate': 'UNRATE', 'nfci': 'NFCI', 'claims': 'ICSA', 'real10': 'DFII10'}


def rnd(a, n):
    return [None if (x is None or not np.isfinite(x)) else round(float(x), n) for x in np.asarray(a, float)]


def ds(ts):
    return [t.strftime('%Y-%m-%d') for t in ts]


def gate_pulse(d, flag, sig, be, prov, fred):
    """Today's WTI gate (Compass inflation flag) and the three inputs behind it."""
    if flag is None:
        return None
    on = not flag[-1] == 0
    since = None
    for i in range(len(flag) - 1, 0, -1):
        if (flag[i - 1] == 0) != (flag[-1] == 0):
            since = d.date.iloc[i].strftime('%Y-%m-%d')
            break
    fin = np.where(~prov)[0]
    j = fin[-1] if len(fin) else len(flag) - 1         # inputs as of the last final reading
    s = fred.get('T5YIE')
    return {'on': bool(on), 'since': since, 'provisional': bool(prov[-1]),
            'be': round(float(be.iloc[-1]), 3), 'be60': round(float(be.shift(compass.BE_MOM).iloc[-1]), 3),
            'thr': compass.BE_THR, 'level': bool(sig['level'][j]), 'mom': bool(sig['mom'][j]), 'bup': bool(sig['bup'][j]),
            'obs': s.index.max().strftime('%Y-%m-%d') if s is not None else None}


def main():
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    fred = {p.stem: pd.read_csv(p, parse_dates=['date']).set_index('date')['value'] for p in (DATA / 'fred').glob('*.csv')}
    tp = DATA / 'treasury.csv'
    if tp.exists():                            # same-day 1Y/10Y from Treasury for days FRED hasn't posted yet
        fred = with_treasury(fred, pd.read_csv(tp, parse_dates=['date']).set_index('date'))
    d = M.prepare(daily)
    M.add_xlu(d, DATA / 'compass.csv')         # XLU (Inflation, gate on), adjusted closes from the Compass data
    prov = M.provisional(d.date, fred)         # rows on carried-forward inputs: no confirmations on them
    base = M.run(d, **M.REC, prov=prov)        # regimes and trend flags
    try:                                       # Compass inflation flag gates WTI in Inflation (missing = on)
        gflag, gsig, gbe, gprov = compass.gate(d, fred)
    except Exception as e:
        print(f'WTI gate FAILED, treating as on ({e!r})')
        gflag = gsig = gbe = gprov = None
    res = M.live(d, base, gate=gflag)          # live rule: 6 legs, equities sized by 'A + B', WTI gated in Inflation
    prev = M.live(d, base, M.ALLOC_3)          # previous 3-asset rule, for comparison
    z_hy, z_sl, dep = M.depth(d, res)
    hy_on, hy_gap, hy_low = M.hy_trigger(d)
    hy_obs = fred['BAMLH0A0HYM2'].index.max() if 'BAMLH0A0HYM2' in fred else d.date.iloc[-1]
    hy_since = None
    for i in range(len(hy_on) - 1, 0, -1):
        if hy_on[i - 1] != hy_on[-1]:
            hy_since = d.date.iloc[i].strftime('%Y-%m-%d')
            break
    hytrig = {'on': bool(hy_on[-1]), 'since': hy_since, 'hy': round(float(d.hy.iloc[-2]), 3),
              'low': round(float(hy_low[-1]), 3), 'gap': round(float(hy_gap[-1]), 3), 'jump': M.HY_TRIG['jump'],
              'window': M.HY_TRIG['window'], 'obs': hy_obs.strftime('%Y-%m-%d'),
              'provisional': bool(hy_obs < d.date.iloc[-2])}   # previous day's HY not yet published
    hl_on, hl_gap, hl_high = M.hy_heal(d)
    halving = bool(hy_on[-1]) or any(bool(res[a + '_spike'].iloc[-1]) for a in M.EQ_LEGS)
    hytrig['heal'] = {'on': bool(hl_on[-1]), 'high': round(float(hl_high[-1]), 3), 'gap': round(float(hl_gap[-1]), 3),
                      'drop': M.HY_HEAL['drop'], 'window': M.HY_HEAL['window'],
                      'overrides': bool(hl_on[-1]) and halving}   # a halving would apply but is released
    fx_on = res.fx_on.values.astype(bool)
    fx_since = None
    for i in range(len(fx_on) - 1, 0, -1):
        if fx_on[i - 1] != fx_on[-1]:
            fx_since = d.date.iloc[i].strftime('%Y-%m-%d')
            break
    pairs = {'jpy': d.jpy * d.aud, 'chf': d.chf * d.aud, 'usd': d.aud}
    i0 = d.index[d.date == fx_since][0] if (fx_since and fx_on[-1]) else None
    sz, lv = M.FX_TRIG['size'], M.LEVERAGE
    fxtrig = {'on': bool(fx_on[-1]), 'since': fx_since, 'size': sz, 'leverage': lv,
              'legs': [{'code': '6A', 'name': 'AUD', 'side': 'short', 'w': -sz * lv if fx_on[-1] else 0},
                       {'code': '6J', 'name': 'JPY', 'side': 'long', 'w': sz / 3 * lv if fx_on[-1] else 0},
                       {'code': '6S', 'name': 'CHF', 'side': 'long', 'w': sz / 3 * lv if fx_on[-1] else 0}],
              'pairs': [{'k': k, 'name': {'jpy': 'JPY/AUD', 'chf': 'CHF/AUD', 'usd': 'USD/AUD'}[k],
                         'move': None if i0 is None else round(float(pairs[k].iloc[-1] / pairs[k].loc[i0] - 1), 4),
                         'carry': M.FX_TRIG['carry'][k]} for k in M.FX_LEGS],
              'days_on_1y': int(fx_on[-261:].sum())}
    F = M.features(d, res, fred)
    P = M.regime_probs(F, pd.Series(res.regime.values, index=res.date), start='1980-01-01')

    m = (res.date >= START).values
    r, c, dates = res.ret[m].values, res.cash[m].values, res.date[m].reset_index(drop=True)
    spx_tr = M.spx_tr(d, M.spy_returns(d, DATA / 'compass.csv'))   # S&P 500 total return (SPY adjusted)
    b6040 = (0.6 * spx_tr + 0.4 * d.r_ty_tr)[m].values
    bspx = spx_tr[m].values
    lev = M.lever(r, c)
    rec = prev.ret[m].values
    rets = {'strat': r, 'lev': lev, 'rec': rec, 'b6040': b6040, 'spx': bspx}
    eq = {k: np.cumprod(1 + v) for k, v in rets.items()}

    # ---- stats per look-back window
    last = dates.iloc[-1]
    windows = {'1M': last - pd.DateOffset(months=1), '3M': last - pd.DateOffset(months=3),
               'YTD': pd.Timestamp(last.year - 1, 12, 31), '1Y': last - pd.DateOffset(years=1),
               '3Y': last - pd.DateOffset(years=3), '5Y': last - pd.DateOffset(years=5),
               '10Y': last - pd.DateOffset(years=10), 'Max': dates.iloc[0] - pd.Timedelta(days=1)}
    stats = {}
    for k, t0 in windows.items():
        w = (dates > t0).values
        stats[k] = {'from': dates[w].iloc[0].strftime('%Y-%m-%d')}
        for nm, rr in rets.items():
            s = M.stats(rr[w], c[w], dates[w])
            stats[k][nm] = {a: (None if v is None else round(float(v), 4)) for a, v in s.items()}
        stats[k]['strat']['reb_per_yr'] = round(float(res.reb[m].values[w].sum() / max((dates[w].iloc[-1] - dates[w].iloc[0]).days / 365.25, 1e-9)), 1)

    # ---- chart series: daily for recent years, Fridays before
    full = res[m].reset_index(drop=True)
    dd = d[m].reset_index(drop=True)
    keep = ((dates >= last - pd.DateOffset(years=DAILY_YEARS)) | (dates.dt.day_of_week == 4)).to_numpy(copy=True)
    keep[-1] = True
    k = np.where(keep)[0]
    ma = lambda s, n: s.rolling(n).mean()
    reg_code = pd.Categorical(full.regime, categories=M.REGS).codes
    series = {
        't': ds(dates[k]),
        'strat': rnd(eq['strat'][k], 5), 'b6040': rnd(eq['b6040'][k], 5), 'spx_bh': rnd(eq['spx'][k], 5),
        'dd': rnd((eq['strat'] / np.maximum.accumulate(eq['strat']) - 1)[k], 4),
        'lev': rnd(eq['lev'][k], 5), 'rec': rnd(eq['rec'][k], 5),
        'dd_lev': rnd((eq['lev'] / np.maximum.accumulate(eq['lev']) - 1)[k], 4),
        'e_spx': rnd(full.e_spx.values[k], 3), 'e_r2k': rnd(full.e_r2k.values[k], 3), 'e_ndx': rnd(full.e_ndx.values[k], 3),
        'vol10': rnd(full.spx_vol10.values[k], 4), 'vol_trig': rnd(M.VOL_SPIKE[2] * full.spx_vol252.values[k], 4),
        'r2k_vol10': rnd(full.r2k_vol10.values[k], 4), 'r2k_vol_trig': rnd(M.VOL_SPIKE[2] * full.r2k_vol252.values[k], 4),
        'ndx_vol10': rnd(full.ndx_vol10.values[k], 4), 'ndx_vol_trig': rnd(M.VOL_SPIKE[2] * full.ndx_vol252.values[k], 4),
        'rv_lev': rnd(pd.Series(lev).rolling(63).std().values[k] * np.sqrt(261), 4),
        'regime': [int(x) for x in reg_code[k]],
        'hy': rnd(dd.hy[k], 3), 'hy_med': rnd(full.hy_thr[k], 3),
        'slope': rnd(dd.slope[k], 3), 'sl_med': rnd(full.sl_thr[k], 3),
        'z_hy': rnd(z_hy[m][k], 3), 'z_sl': rnd(z_sl[m][k], 3),
        'hy_gap': rnd(hy_gap[m][k], 3), 'hy_heal_gap': rnd(M.hy_heal(d)[1][m][k], 3), 'hy_trig': [int(x) for x in full.hy_trig.values[k]],
        'fx_on': [int(x) for x in full.fx_on.values[k]],
        'fx_basket': rnd(np.cumprod(1 + np.mean([M.fx_legs(d)[x] for x in M.FX_LEGS], axis=0))[m][k], 4),
    }
    if gflag is not None:                      # inflation gate inputs (Compass): breakeven, 60d-ago value, basket
        series['be'] = rnd(gbe[m].values[k], 3)
        series['be60'] = rnd(gbe.shift(compass.BE_MOM)[m].values[k], 3)
        series['basket'] = rnd(np.exp(gsig['lr'])[m].values[k], 4)   # pro-inflation / defensive, cumulative
        series['gate'] = [None if not np.isfinite(x) else int(x) for x in gflag[m][k]]
    assets = [('spx', 'S&P 500', d.spx, 200), ('r2k', 'Russell 2000', d.r2k, 200), ('ndx', 'Nasdaq 100', d.ndx, 200),
              ('xlu', 'XLU (via XAU futures)', d.xlu, 200),
              ('ty', '10Y Treasury TR', d.ty_tr_idx * 100, 200), ('gold', 'Gold', d.gold, 200),
              ('wti', 'WTI crude', d.wti, 200)]
    asset_meta = []
    for key, name, px, n in assets:
        mv = ma(px, n)
        series[key] = rnd(px[m].values[k], 5)
        series[key + '_ma'] = rnd(mv[m].values[k], 5)
        if key in M.EQ_LEGS:                         # shorter trends used for equity exposure
            for n2 in M.SPX_MAS[:-1]:
                series[f'{key}_ma{n2}'] = rnd(ma(px, n2)[m].values[k], 5)
        p_last, ma_last = float(px.iloc[-1]), float(mv.iloc[-1])
        meta = {'key': key, 'name': name, 'ma_len': n, 'price': round(p_last, 5), 'ma': round(ma_last, 5),
                'dist': round(p_last / ma_last - 1, 4), 'above': bool(p_last > ma_last), 'in_rules': n == 200}
        meta['asof'] = min(last, fred['DGS10'].index.max()).strftime('%Y-%m-%d') if key == 'ty' else last.strftime('%Y-%m-%d')
        if key == 'xlu':                             # no trend filter of its own: follows the S&P's exposure
            meta['in_rules'] = False
            meta['sized_by'] = 'spx'
            meta['confirmed_up'] = bool(res['e_spx'].iloc[-1] > 0)
        elif key in M.LIVE_ASSETS:
            meta['confirmed_up'] = bool(res[f'{key}_up200' if key in M.EQ_LEGS else 'up_' + key].iloc[-1])
        asset_meta.append(meta)

    # ---- weekly: probabilities and macro indicators
    Pw = P[P.index >= START - pd.DateOffset(years=1)].dropna()
    weekly = {'t': ds(Pw.index), 'G': rnd(Pw.Growth, 3), 'I': rnd(Pw.Inflation, 3), 'S': rnd(Pw.Slowdown, 3)}
    macro = {}
    for key, sid in MACRO.items():
        s = fred.get(sid)
        if s is None:
            continue
        if sid == 'ICSA':
            s = s.rolling(4).mean() / 1000                   # 4-week average, thousands
        s = s[s.index >= START]
        if sid in ('DFII10',):
            s = s.resample('W-FRI').last().dropna()
        macro[key] = {'t': ds(s.index), 'v': rnd(s.values, 3), 'last': ds(s.index[-1:])[0]}

    # ---- regime spans, annual returns, by-regime returns, recent allocation changes
    spans, cur, s0 = [], full.regime.iloc[0], dates.iloc[0]
    for i in range(1, len(full)):
        if full.regime.iloc[i] != cur:
            spans.append({'r': cur, 'a': s0.strftime('%Y-%m-%d'), 'b': dates.iloc[i].strftime('%Y-%m-%d')})
            cur, s0 = full.regime.iloc[i], dates.iloc[i]
    spans.append({'r': cur, 'a': s0.strftime('%Y-%m-%d'), 'b': last.strftime('%Y-%m-%d')})
    yr = dates.dt.year.values
    annual = [{'y': int(y), **{nm: round(float(np.prod(1 + rr[yr == y]) - 1), 4) for nm, rr in rets.items()}}
              for y in np.unique(yr)]
    held = np.concatenate([full.regime.values[:1], full.regime.values[:-1]])
    # each asset as the strategy holds it: futures price returns, 10Y total return minus cash
    leg = {'spx': dd.r_spx, 'r2k': dd.r_r2k.where(dd.r2k.notna()), 'ndx': dd.r_ndx.where(dd.ndx.notna()),
           'xlu': dd.r_xlu.where(dd.xlu.notna()), 'ty': dd.r_ty_tr - dd.r_cash,
           'gold': dd.r_gold, 'wti': dd.r_wti.where(dd.wti.notna())}
    ann = lambda x: round(float(np.prod(1 + x) ** (261 / len(x)) - 1), 4) if len(x) else None
    # strategy return split by source: held weight x leg return, plus T-bill on the unfunded part (adds up exactly)
    contrib = {a: full['w_' + a].values * leg[a].fillna(0).values for a in M.LIVE_ASSETS}
    funded = sum(full['w_' + a].values for a in M.LIVE_ASSETS if a != 'ty')
    contrib['cash'] = dd.r_cash.values * np.maximum(1 - funded, 0)
    by_regime = []
    for rg in M.REGS:
        w = held == rg
        by_regime.append({'r': rg, 'share': round(float(w.mean()), 3), 'ann': ann(r[w]), 'ann_lev': ann(lev[w]),
                          'ann_6040': ann(b6040[w]),
                          'assets': {a: ann(x.values[w & x.notna().values]) for a, x in leg.items()},
                          'contrib': {k: round(float(v[w].mean() * 261), 4) for k, v in contrib.items()}})
    tw = full[['tw_' + a for a in M.LIVE_ASSETS] + ['tw_cash']].round(4)
    wchg = (tw.diff().abs().sum(axis=1) > 1e-9).values
    rchg = (full.regime != full.regime.shift()).to_numpy().copy()
    rchg[0] = False
    chg = np.where(wchg | rchg)[0]               # weight changes, plus regime changes that left weights unchanged
    changes = [{'d': dates.iloc[i].strftime('%Y-%m-%d'), 'r': full.regime.iloc[i],
                'w': [float(x) for x in tw.iloc[i]], 'wc': bool(wchg[i]), 'rc': bool(rchg[i])} for i in chg[-8:][::-1]]
    wchanges = [c for c in changes if c['wc']] or [{'d': dates.iloc[i].strftime('%Y-%m-%d')} for i in np.where(wchg)[0][-1:]]

    # ---- pulse
    L = full.iloc[-1]
    since = spans[-1]['a']
    pending = None
    if L.raw != L.regime:                      # raw regime differs: count days towards the 5-day confirmation
        n = 0
        for x in full.raw.values[::-1]:
            if x != L.raw:
                break
            n += 1
        pending = {'regime': L.raw, 'days': n, 'needed': M.REC['regime_confirm'], 'provisional': bool(prov['regime'][-1])}
    pl = P.dropna().iloc[-1]
    blend = np.array([[M.LIVE_ALLOC[g].get(a, 0) for a in M.LIVE_ASSETS] for g in M.REGS]).T @ pl.values
    pulse = {
        'asof': last.strftime('%Y-%m-%d'), 'regime': L.regime, 'since': since, 'pending': pending,
        'provisional': {k: prov['waiting'][k] for k in ('regime', 'ty') if prov[k][-1]},
        'hy': round(float(dd.hy.iloc[-1]), 3), 'hy_med': round(float(L.hy_thr), 3),
        'slope': round(float(dd.slope.iloc[-1]), 3), 'sl_med': round(float(L.sl_thr), 3),
        'obs': {k: fred[sid].index.max().strftime('%Y-%m-%d') for k, sid in
                (('hy', 'BAMLH0A0HYM2'), ('slope', 'DGS10'), ('tbill', 'DTB3')) if sid in fred},
        'z_hy': round(float(z_hy[-1]), 2), 'z_sl': round(float(z_sl[-1]), 2), 'depth': round(float(dep[-1]), 2),
        'probs': {'date': pl.name.strftime('%Y-%m-%d'), **{g: round(float(pl[g]), 3) for g in M.REGS}},
        'blend': [round(float(x), 3) for x in blend],
        'target': [float(L['tw_' + a]) for a in M.LIVE_ASSETS] + [float(L.tw_cash)],
        'alloc': M.LIVE_ALLOC, 'alloc_infl_off': M.INFL_NO_WTI,
        'hytrig': hytrig,
        'fxtrig': fxtrig,
        'gate': gate_pulse(d, gflag, gsig, gbe, gprov, fred),
        'tbill': round(float(d.tbill.iloc[-1]), 2), 'rebalance_today': bool(wchanges and wchanges[0]['d'] == last.strftime('%Y-%m-%d')),
        'last_change': wchanges[0]['d'] if wchanges else None,
        'risk': {'eq': {a: {'trend': {str(n): bool(L[f'{a}_up{n}']) for n in M.SPX_MAS}, 'e': round(float(L['e_' + a]), 3),
                            'vol10': round(float(L[a + '_vol10']), 4), 'vol252': round(float(L[a + '_vol252']), 4),
                            'trigger': round(float(M.VOL_SPIKE[2] * L[a + '_vol252']), 4), 'spike': bool(L[a + '_spike'])}
                        for a in M.EQ_LEGS},
                 'leverage': M.LEVERAGE, 'target_vol': round(float(stats['Max']['spx']['vol']), 4),
                 'rv_lev': round(float(np.std(lev[-63:]) * np.sqrt(261)), 4)},
    }
    try:
        fetched = json.loads((DATA / 'fetched.json').read_text())
    except (OSError, ValueError):
        fetched = {}
    out = {'generated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'fetched': fetched,
           'pulse': pulse, 'assets': asset_meta, 'stats': stats, 'series': series, 'weekly': weekly,
           'macro': macro, 'spans': spans, 'annual': annual, 'by_regime': by_regime, 'changes': changes,
           'checklist': checklist.build(d, res, fred, pulse['asof'], prov)}
    SITE.mkdir(exist_ok=True)
    (SITE / 'data.json').write_text(json.dumps(out, separators=(',', ':')))
    print('data.json', round((SITE / 'data.json').stat().st_size / 1024), 'KB; as of', pulse['asof'], pulse['regime'])
    try:                                       # Inflation Compass tab (monitor only); never blocks the main page
        compass.main(d, fred)
    except Exception as e:
        print(f'compass.json FAILED ({e!r})')


if __name__ == '__main__':
    main()
