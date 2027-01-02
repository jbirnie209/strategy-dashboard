"""Countercyclical strategy model: regimes, trend filters, backtest, Mahalanobis regime probabilities, regime depth.

Signals use data up to the close of day t; weights earn the return of day t+1.
Live rules: 200-day MA with 5-day confirmation, trend-filtered weight parked in 10Y (if the 10Y is itself in trend),
10Y leg = DGS10 total return.
"""
import numpy as np, pandas as pd

ASSETS = ['spx', 'ty', 'gold']
REGS = ['Growth', 'Inflation', 'Slowdown']
BASE_ALLOC = {'Growth': (0.8, 0.0, 0.2), 'Inflation': (0.6, 0.0, 0.4), 'Slowdown': (0.0, 1.0, 0.0)}
REC = dict(ma_len=200, ma_confirm=5, regime_confirm=5, trend_out='10y')
SPX_MAS = (50, 100, 200)        # live rule 'A + B': S&P exposure = share of these confirmed trends ...
VOL_SPIKE = (10, 252, 2.0)      # ... halved when 10d realised vol > 2 x 1y realised vol (same day)
# credit jump trigger (adopted 25 Dec 2026): equity legs halved again while the previous day's HY spread is
# >= 0.75 above its low of the last 42 rows; stacks with the vol halving
HY_TRIG = dict(window=42, jump=0.75, factor=0.5)
# credit healing release (adopted 25 Dec 2026): while the previous day's HY spread is >= 0.50 below its high of the
# last 63 rows, neither equity halving (vol spike, credit jump) applies
HY_HEAL = dict(window=63, drop=0.50)
# currency exposure (adopted 2 Jan 2027): while the S&P vol spike is on (row t, held t+1), hold a safe-haven basket
# worth `size` of unlevered NAV: 1/3 each long JPY, CHF and USD against AUD, less constant carry (per year).
# Not cancelled by the healing release. At 2.0x: 6A short 60%, 6J long 20%, 6S long 20% of NAV.
FX_TRIG = dict(size=0.30, carry={'jpy': 0.043, 'chf': 0.037, 'usd': 0.023})
FX_LEGS = ('jpy', 'chf', 'usd')
LIVE_ASSETS = ['spx', 'r2k', 'ndx', 'xlu', 'ty', 'gold', 'wti']   # xlu = utilities ETF, sized by the S&P's trend
EQ_LEGS = ('spx', 'r2k', 'ndx')  # equity legs sized by 'A + B' on their own prices
# Nasdaq 100 = 20% of the equity sleeve in Growth and Inflation, pro rata (adopted 20 Dec 2026)
# XLU (utilities) takes half the S&P slot in Inflation while the WTI gate is on (adopted 24 Dec 2026); it has no
# trend filter of its own and follows the S&P's 'A + B' exposure
LIVE_ALLOC = {'Growth': {'spx': .32, 'r2k': .32, 'ndx': .16, 'gold': .2},
              'Inflation': {'spx': .24, 'xlu': .24, 'ndx': .12, 'gold': .2, 'wti': .2},
              'Slowdown': {'ty': 1.0}}
LIVE_ALLOC_PRE_XLU = {'Growth': LIVE_ALLOC['Growth'], 'Inflation': {'spx': .48, 'ndx': .12, 'gold': .2, 'wti': .2},
                      'Slowdown': {'ty': 1.0}}      # rule before 24 Dec 2026; also Inflation before XLU has a year of history
XLU_HIST = 252
GROWTH_NO_R2K = {'spx': .64, 'ndx': .16, 'gold': .2}   # Growth before the Russell has a year of history (Sep 2002)
# WTI gate (adopted 22 Dec 2026): in Inflation, WTI is held only while the Inflation Compass flag is on;
# with the flag off its 20% goes to the equities pro rata. Flag missing (before Jul 2003) = on.
INFL_NO_WTI = {'spx': .64, 'ndx': .16, 'gold': .2}
LIVE_PRE_HYTRIG = dict(hy_trig=False, heal=False)      # live() keywords for the rule before the credit jump trigger
LIVE_PRE_HEAL = dict(heal=False)                       # ... and before the healing release
LIVE_PRE_FX = dict(fx=False)                           # ... and before the currency exposure (2 Jan 2027)
LIVE_ALLOC_PRE_GATE = LIVE_ALLOC_PRE_XLU               # same mixes, run without the gate, for comparison
LIVE_ALLOC_V6 = {'Growth': {'spx': .4, 'r2k': .4, 'gold': .2}, 'Inflation': {'spx': .6, 'gold': .2, 'wti': .2},
                 'Slowdown': {'ty': 1.0}}            # rule before 20 Dec 2026, for comparison
GROWTH_NO_R2K_V6 = {'spx': .8, 'gold': .2}
ALLOC_3 = {r: dict(zip(ASSETS, w)) for r, w in BASE_ALLOC.items()}   # previous 3-asset rule, for comparison
# S&P 500 dividend yield by year (%), for the total-return benchmark before SPY (Jan 1993)
SPX_DIV_YIELD = {1986: 3.5, 1987: 3.0, 1988: 3.6, 1989: 3.4, 1990: 3.6, 1991: 3.2, 1992: 2.9, 1993: 2.8, 1994: 2.8,
                 1995: 2.6, 1996: 2.2, 1997: 1.8, 1998: 1.5, 1999: 1.2, 2000: 1.2, 2001: 1.3, 2002: 1.6, 2003: 1.7,
                 2004: 1.7, 2005: 1.8, 2006: 1.8, 2007: 1.9, 2008: 2.5, 2009: 2.3, 2010: 1.9, 2011: 2.1, 2012: 2.2,
                 2013: 2.0, 2014: 1.9, 2015: 2.1, 2016: 2.1, 2017: 1.9, 2018: 2.0, 2019: 1.9, 2020: 1.7, 2021: 1.3,
                 2022: 1.6, 2023: 1.5, 2024: 1.3, 2025: 1.2, 2026: 1.2}
LEVERAGE = 2.0                  # levered view: cash + 2.0 x (strategy - cash), roughly S&P TR vol since 1987 (2.1 before 26 Dec 2026)
PROB_COLS = ['hy_gap', 'slope_gap', 'slope_chg13', 'y1_chg26', 'sahm']   # best set from the Mahalanobis study
SAHM_LAG_DAYS = 40                                                      # Sahm/UNRATE released ~5 weeks after month start


def prepare(daily):
    """daily: date, hy, slope, dgs10 (%), tbill (%), spx, gold, ... -> engine frame with returns."""
    out = daily.copy().reset_index(drop=True)
    out['tbill'] = out['tbill'].ffill()
    out['dgs10'] = out['dgs10'].ffill()
    gap = out['date'].diff().dt.days.fillna(1).values
    out['r_cash'] = np.r_[0, out['tbill'].values[:-1] / 100 * gap[1:] / 365]   # prior day's T-bill rate
    for a in ['spx', 'gold', 'r2k', 'wti', 'ndx']:
        if a in out:
            out[a] = out[a].ffill()
            out['r_' + a] = out[a].pct_change(fill_method=None).fillna(0)
    y = out['dgs10'].values / 100
    yp = np.r_[np.nan, y[:-1]]
    with np.errstate(invalid='ignore', divide='ignore'):
        dur = (1 - (1 + yp / 2) ** -20) / yp
        conv = 2 / yp ** 2 * (1 - (1 + yp / 2) ** -20) - 20 / (yp * (1 + yp / 2) ** 21)
    dy = y - yp
    out['r_ty_tr'] = np.nan_to_num(yp * gap / 365 - dur * dy + 0.5 * conv * dy ** 2)
    out['ty_tr_idx'] = np.cumprod(1 + out['r_ty_tr'])
    return out


def rolling_threshold(dates, x, years, q):
    """Quantile q of Friday values in (date - years, date], like the workbook's MEDIAN(FILTER(...))."""
    fri = (dates.dt.day_of_week == 4).values & np.isfinite(x.values)
    fd, fv = dates.values[fri], x.values[fri]
    starts = (dates - pd.DateOffset(years=years)).values
    hi = np.searchsorted(fd, dates.values, side='right')
    lo = np.searchsorted(fd, starts, side='right')
    res = np.full(len(dates), np.nan)
    for i in range(len(dates)):
        if hi[i] > lo[i]:
            res[i] = np.quantile(fv[lo[i]:hi[i]], q)
    return res


def rolling_std(dates, x, years=10):
    """Std of Friday values in (date - years, date], same window as the median thresholds."""
    fri = (dates.dt.day_of_week == 4).values & np.isfinite(x.values)
    fd, fv = dates.values[fri], x.values[fri]
    hi = np.searchsorted(fd, dates.values, side='right')
    lo = np.searchsorted(fd, (dates - pd.DateOffset(years=years)).values, side='right')
    c1 = np.r_[0, np.cumsum(fv)]; c2 = np.r_[0, np.cumsum(fv ** 2)]
    n = hi - lo
    with np.errstate(invalid='ignore', divide='ignore'):
        m = (c1[hi] - c1[lo]) / n
        v = (c2[hi] - c2[lo]) / n - m ** 2
    return np.sqrt(np.maximum(v, 0)) * np.sqrt(n / np.maximum(n - 1, 1))


def confirm(raw, n, hold=None):
    """Switch state only after n consecutive days of a new raw value.
    hold: rows whose inputs are provisional (carried forward, not yet published); no switch can happen on them."""
    out = np.empty(len(raw), dtype=object)
    cur, run, last = raw[0], 0, None
    for i, v in enumerate(raw):
        run = run + 1 if v == last else 1
        last = v
        if v != cur and run >= n and not (hold is not None and hold[i]):
            cur = v
        out[i] = cur
    return out


def trend_flags(price, length, n_confirm, hold=None):
    above = (price > price.rolling(length).mean()).values
    return confirm(above, n_confirm, hold).astype(bool) if n_confirm > 1 else above


def provisional(dates, fred):
    """Rows built on carried-forward inputs: dates after the last published HY spread / 1Y / 10Y value.
    Returns {'regime': mask, 'ty': mask, 'waiting': {'regime': [series], 'ty': [series]}}."""
    last = {k: fred[sid].index.max() for k, sid in (('HY spread', 'BAMLH0A0HYM2'), ('1Y yield', 'DGS1'),
                                                    ('10Y yield', 'DGS10')) if sid in fred and len(fred[sid])}
    d = dates.values
    wait = lambda names: [k for k in names if k in last and dates.iloc[-1] > last[k]]
    ty = d > np.datetime64(last['10Y yield']) if '10Y yield' in last else np.zeros(len(d), bool)
    reg = np.zeros(len(d), bool)
    for k in last:
        reg |= d > np.datetime64(last[k])
    return {'regime': reg, 'ty': ty, 'waiting': {'regime': wait(list(last)), 'ty': wait(['10Y yield'])}}


def run(d, ma_len=200, ma_confirm=5, regime_confirm=5, trend_out='10y', alloc=None, prov=None):
    """Full-history backtest. Returns daily frame with regime, raw regime, thresholds, trend flags,
    target weights (decided at close t) and held weights (lagged one day), and portfolio return.
    prov: provisional() masks; regime and 10Y confirmations can't happen on provisional rows."""
    alloc = alloc or BASE_ALLOC
    prov = prov or {}
    hy_thr = rolling_threshold(d['date'], d['hy'], 10, 0.5)
    sl_thr = rolling_threshold(d['date'], d['slope'], 10, 0.5)
    raw = np.where(d['hy'].values > hy_thr, 'Growth', np.where(d['slope'].values < sl_thr, 'Inflation', 'Slowdown'))
    reg = confirm(raw, regime_confirm, prov.get('regime'))
    up_s = trend_flags(d['spx'], ma_len, ma_confirm)
    up_t = trend_flags(d['ty_tr_idx'], ma_len, ma_confirm, prov.get('ty'))
    up_g = trend_flags(d['gold'], ma_len, ma_confirm)
    A = np.array([alloc[r] for r in reg])
    ok = np.c_[up_s, up_t, up_g]
    W = A * ok
    out_w = (A * ~ok).sum(1)
    if trend_out == '10y':
        W[:, 1] += out_w * up_t
    Wl = np.r_[np.zeros((1, 3)), W[:-1]]
    R = np.c_[d['r_spx'], d['r_ty_tr'] - d['r_cash'], d['r_gold']]
    rc = d['r_cash'].values
    port = (Wl * R).sum(1) + rc * np.maximum(1 - Wl[:, [0, 2]].sum(1), 0)
    res = pd.DataFrame({'date': d['date'], 'ret': port, 'cash': rc, 'regime': reg, 'raw': raw,
                        'hy_thr': hy_thr, 'sl_thr': sl_thr, 'up_spx': up_s, 'up_ty': up_t, 'up_gold': up_g,
                        'reb': np.r_[False, np.any(np.diff(Wl, axis=0) != 0, axis=1)]})
    for i, a in enumerate(ASSETS):
        res['tw_' + a] = W[:, i]
        res['w_' + a] = Wl[:, i]
    res['tw_cash'] = 1 - W.sum(1)
    return res


def ab_exposure(price, ret, ma_confirm=5):
    """Rule 'A + B': share of confirmed 50/100/200d trends, halved when 10d vol > 2 x 1y vol (same day)."""
    fl = {n: trend_flags(price, n, ma_confirm).astype(float) for n in SPX_MAS}
    n_s, n_l, k = VOL_SPIKE
    v_s = ret.rolling(n_s).std().values * np.sqrt(261)
    v_l = ret.rolling(n_l).std().values * np.sqrt(261)
    spike = v_s > k * v_l
    return sum(fl.values()) / len(SPX_MAS) * np.where(spike, 0.5, 1), fl, v_s, v_l, spike


def hy_trigger(d, window=HY_TRIG['window'], jump=HY_TRIG['jump']):
    """Credit jump trigger per row: previous day's HY spread minus its low over the last `window` rows >= jump.
    Returns (on, gap, low) arrays."""
    lag = d['hy'].shift(1)
    low = lag.rolling(window, min_periods=1).min()
    gap = (lag - low).values
    return np.nan_to_num(gap) >= jump - 1e-9, gap, low.values


def hy_heal(d, window=HY_HEAL['window'], drop=HY_HEAL['drop']):
    """Credit healing release per row: previous day's HY spread at least `drop` below its high over the last `window`
    rows. Returns (on, gap, high) arrays."""
    lag = d['hy'].shift(1)
    high = lag.rolling(window, min_periods=1).max()
    gap = (high - lag).values
    return np.nan_to_num(gap) >= drop - 1e-9, gap, high.values


def add_xlu(d, path):
    """Add XLU to an engine frame (columns xlu, r_xlu) from data/compass.csv. The live leg is held via XAU futures, so
    it uses XLU_PX (Yahoo split-adjusted close, price only, like the other futures legs); before that column exists,
    the adjusted close."""
    try:
        cp = pd.read_csv(path, parse_dates=['date']).set_index('date')
        s = (cp['XLU_PX'] if 'XLU_PX' in cp else cp['XLU']).dropna()
    except (OSError, ValueError, KeyError):
        d['xlu'], d['r_xlu'] = np.nan, 0.0
        return d
    px = s.reindex(s.index.union(d.date)).ffill(limit=5).reindex(d.date.values)
    px[px.index < s.index.min()] = np.nan
    d['xlu'] = px.values
    d['r_xlu'] = pd.Series(d['xlu']).pct_change(fill_method=None).fillna(0).values
    return d


def fx_legs(d):
    """Daily returns of the currency exposure legs, each long the safe haven against AUD, net of carry.
    jpy = USD per 100 JPY, chf = USD per CHF, aud = AUD per USD (so the AUD price of each haven is x * aud)."""
    out = {}
    aud = d['aud'] if 'aud' in d else pd.Series(np.nan, index=d.index)
    px = {'jpy': d['jpy'] * aud if 'jpy' in d else aud * np.nan, 'chf': d['chf'] * aud if 'chf' in d else aud * np.nan,
          'usd': aud}
    for k in FX_LEGS:
        out[k] = px[k].pct_change(fill_method=None).fillna(0).values - FX_TRIG['carry'][k] / 261
    return out


def live(d, base, alloc=LIVE_ALLOC, ma_confirm=5, no_r2k=None, gate=None, hy_trig=True, heal=True, fx=True):
    """Live rule on the regimes of `base` (a run() result). S&P and Russell sized by ab_exposure; gold, WTI and
    10Y keep the 200d confirmed flag. Removed weight parks in the 10Y if its flag is on, else cash.
    gate: Compass inflation flag per row (True/False, NaN = missing = on); where it is off, Inflation uses INFL_NO_WTI.
    None = no gate (pre-gate rule). hy_trig: credit jump trigger halves the equity legs (False = LIVE_PRE_HYTRIG,
    the rule before 25 Dec 2026). heal: credit healing release lifts both halvings (False = LIVE_PRE_HEAL). Same maths as the asset study's multi.run."""
    A = LIVE_ASSETS
    X, extra = {}, {}
    no_r2k = no_r2k or (GROWTH_NO_R2K if 'ndx' in alloc['Growth'] else GROWTH_NO_R2K_V6)
    for a in EQ_LEGS:
        e, fl, v_s, v_l, spike = ab_exposure(d[a], d['r_' + a], ma_confirm)
        X[a] = e
        extra[a] = dict(fl=fl, vol10=v_s, vol252=v_l, spike=spike)
    trig = hy_trigger(d)[0] if hy_trig else np.zeros(len(d), bool)
    hl = hy_heal(d)[0] if heal else np.zeros(len(d), bool)
    for a in EQ_LEGS:                                # credit jump: equity legs halved (stacks with the vol halving) ...
        trend_only = sum(extra[a]['fl'].values()) / len(SPX_MAS)
        X[a] = np.where(hl, trend_only, X[a] * np.where(trig, HY_TRIG['factor'], 1.0))   # ... unless credit is healing
    X['xlu'] = X['spx']                              # XLU follows the S&P's exposure
    X['ty'] = base['up_ty'].values.astype(float)
    X['gold'] = base['up_gold'].values.astype(float)
    X['wti'] = trend_flags(d['wti'], 200, ma_confirm).astype(float)
    has_r2k = (d['r2k'].notna().cumsum() > VOL_SPIKE[1]).values
    has_xlu = (d['xlu'].notna().cumsum() > XLU_HIST).values if 'xlu' in d else np.zeros(len(d), bool)
    g_on = np.ones(len(d), bool) if gate is None else ~(pd.Series(gate, dtype=float).values == 0)

    def mix(r, h, on, hx):
        if r == 'Growth' and not h and 'r2k' in alloc[r]:
            return no_r2k
        if r == 'Inflation' and not on:
            return INFL_NO_WTI
        if r == 'Inflation' and not hx and 'xlu' in alloc[r]:
            return LIVE_ALLOC_PRE_XLU['Inflation']    # XLU slice stays in the S&P until XLU has a year of history
        return alloc[r]
    T = np.array([[mix(r, h, on, hx).get(a, 0) for a in A]
                  for r, h, on, hx in zip(base['regime'], has_r2k, g_on, has_xlu)])
    Xm = np.c_[[X[a] for a in A]].T
    W = T * Xm
    k = A.index('ty')
    W[:, k] += (T - W).sum(1) * Xm[:, k]
    Wl = np.r_[np.zeros((1, len(A))), W[:-1]]
    rc = d['r_cash'].values
    R = np.c_[[d['r_ty_tr'].values - rc if a == 'ty' else d['r_' + a].values if 'r_' + a in d else np.zeros(len(d))
               for a in A]].T
    funded = [i for i, a in enumerate(A) if a != 'ty']
    res = base.copy()
    res['ret'] = (Wl * R).sum(1) + rc * np.maximum(1 - Wl[:, funded].sum(1), 0)
    fx_on = np.asarray(extra['spx']['spike'], bool) if fx else np.zeros(len(d), bool)
    fx_held = np.r_[False, fx_on[:-1]]
    legs = fx_legs(d)
    res['ret'] = res['ret'] + np.where(fx_held, FX_TRIG['size'] * np.mean([legs[k] for k in FX_LEGS], axis=0), 0)
    res['fx_on'] = fx_on
    res['fx_held'] = fx_held
    res['reb'] = np.r_[False, np.any(np.abs(np.diff(Wl, axis=0)) > 1e-9, axis=1)]
    for i, a in enumerate(A):
        res['tw_' + a] = W[:, i]
        res['w_' + a] = Wl[:, i]
        res['e_' + a] = Xm[:, i]
    res['tw_cash'] = 1 - W.sum(1)
    for a in EQ_LEGS:
        for n in SPX_MAS:
            res[f'{a}_up{n}'] = extra[a]['fl'][n].astype(bool)
        for f in ('vol10', 'vol252', 'spike'):
            res[f'{a}_{f}'] = extra[a][f]
    res['up_wti'] = X['wti'].astype(bool)
    res['gate'] = g_on
    res['hy_trig'] = trig
    res['hy_heal'] = hl
    return res


def spx_tr(d, spy_ret=None):
    """Daily S&P 500 total return for benchmarks: SPY adjusted close (dividends in) where available, else the
    futures price return plus that year's dividend yield. (Futures price + T-bill overstated it by about T-bill minus
    dividend yield, ~3 points a year in 2026.)"""
    y = d.date.dt.year.map(SPX_DIV_YIELD).ffill().bfill().values / 100 / 261
    proxy = pd.Series(d.r_spx.values + y, index=d.index)
    if spy_ret is None:
        return proxy
    return spy_ret.where(spy_ret.notna(), proxy)


def spy_returns(d, path):
    """SPY adjusted-close daily returns on d's dates, from data/compass.csv (NaN where missing)."""
    try:
        s = pd.read_csv(path, usecols=['date', 'SPY'], parse_dates=['date']).set_index('date').SPY.dropna()
    except (OSError, ValueError):
        return None
    px = s.reindex(s.index.union(d.date)).ffill(limit=5).reindex(d.date.values)
    r = px.pct_change(fill_method=None)
    r[px.index < s.index.min() + pd.Timedelta(days=1)] = np.nan
    r.index = d.index
    return r


def lever(ret, cash, x=LEVERAGE):
    return np.asarray(cash) + x * (np.asarray(ret) - np.asarray(cash))


def stats(ret, cash, dates):
    r, c = np.asarray(ret), np.asarray(cash)
    yrs = (dates.iloc[-1] - dates.iloc[0]).days / 365.25
    eq = np.cumprod(1 + r)
    ex = r - c
    out = dict(ret=eq[-1] - 1, cagr=eq[-1] ** (1 / yrs) - 1 if yrs >= 1 else None,
               vol=r.std() * np.sqrt(261), maxdd=(eq / np.maximum.accumulate(np.r_[1, eq])[1:] - 1).min())
    out['sharpe'] = ex.mean() * 261 / (ex.std() * np.sqrt(261)) if ex.std() > 0 else None
    return out


# ---------- Mahalanobis regime probabilities ----------

def features(d, res, fred):
    """Weekly (Friday) features, each using only data published by that Friday."""
    fri = d[d.date.dt.day_of_week == 4].copy()
    fri['hy_gap'] = (d.hy - res.hy_thr)[fri.index]
    fri['slope_gap'] = (d.slope - res.sl_thr)[fri.index]
    fri['slope_chg13'] = fri.slope.diff(13)
    dgs1 = fred['DGS1'].reindex(fri.date, method='ffill')
    fri['y1_chg26'] = dgs1.diff(26).values
    sahm = fred['SAHMREALTIME'].copy()
    sahm.index = sahm.index + pd.Timedelta(days=SAHM_LAG_DAYS)
    fri['sahm'] = sahm.reindex(fri.date, method='ffill').values
    return fri.set_index('date')


def regime_probs(F, labels, cols=PROB_COLS, min_obs=104, shrink=0.1, start=None):
    """Gaussian (QDA) likelihood of each regime, means/covariances fitted on earlier Fridays only."""
    X = F[cols].values
    lab = labels.reindex(F.index).values
    P = np.full((len(F), 3), np.nan)
    t0 = 0 if start is None else np.searchsorted(F.index.values, np.datetime64(start))
    for t in range(t0, len(F)):
        past = np.isfinite(X[:t]).all(1) & pd.notna(lab[:t])
        if past.sum() < min_obs or not np.isfinite(X[t]).all():
            continue
        Xp, Lp = X[:t][past], lab[:t][past]
        ll = np.full(3, -np.inf)
        for k, r in enumerate(REGS):
            Xk = Xp[Lp == r]
            if len(Xk) < 20:
                continue
            S = np.atleast_2d(np.cov(Xk.T))
            S = (1 - shrink) * S + shrink * np.diag(np.diag(S))
            dx = X[t] - Xk.mean(0)
            ll[k] = -0.5 * dx @ np.linalg.solve(S, dx) - 0.5 * np.linalg.slogdet(S)[1] + np.log(len(Xk) / len(Xp))
        if np.isfinite(ll).any():
            e = np.exp(ll - ll[np.isfinite(ll)].max())
            P[t] = e / e.sum()
    return pd.DataFrame(P, index=F.index, columns=REGS)


def depth(d, res):
    """How far HY spread and slope sit from their 10y medians, in 10y standard deviations."""
    with np.errstate(invalid='ignore', divide='ignore'):
        z_hy = (d.hy.values - res.hy_thr.values) / rolling_std(d.date, d.hy)
        z_sl = (d.slope.values - res.sl_thr.values) / rolling_std(d.date, d.slope)
    reg = res.regime.values
    dep = np.where(reg == 'Growth', z_hy, np.where(reg == 'Slowdown', z_sl, np.minimum(-z_hy, -z_sl)))
    return z_hy, z_sl, dep
