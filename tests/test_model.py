"""Live rule check figures (dashboard basis: no dividends, data to 18 Dec 2026), from the research engine v16/nq.py.
New rule (Nasdaq 100 = 20% of the equity sleeve, adopted 20 Dec 2026) and the previous rule it replaced."""
import sys, pathlib
import pandas as pd
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import model as M

DATA = pathlib.Path(__file__).resolve().parents[1] / 'data'
LIVE_2X_1987, LIVE_2X_2003 = (19.49, 0.9, -22.24, 11.46), (19.09, 0.97, -21.47)   # data to 18 Dec, before the currency exposure
LIVE_FX_1987 = (20.47, 0.93, -22.24, 11.93)   # with the currency exposure (2 Jan 2027), 2.0x, data to 18 Dec


def gate_flag(d):
    import compass
    from update import with_treasury
    fred = {p.stem: pd.read_csv(p, parse_dates=['date']).set_index('date')['value'] for p in (DATA / 'fred').glob('*.csv')}
    fred = with_treasury(fred, pd.read_csv(DATA / 'treasury.csv', parse_dates=['date']).set_index('date'))
    return compass.gate(d, fred)[0]


def figures(alloc, start, gated=False, x=2.1, **kw):
    """Levered at x (2.1 = the leverage when these rules were adopted; live leverage is M.LEVERAGE).
    Locks before the currency exposure run with fx=False (M.LIVE_PRE_FX) unless fx is passed."""
    kw.setdefault('fx', False)
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    M.add_xlu(d, DATA / 'compass.csv')
    r = M.live(d, M.run(d, **M.REC), alloc, gate=gate_flag(d) if gated else None, **kw)
    m = (r.date >= start).values
    dts = r.date[m].reset_index(drop=True)
    one = M.stats(r.ret[m].values, r.cash[m].values, dts)
    lev = M.stats(M.lever(r.ret[m].values, r.cash[m].values, x), r.cash[m].values, dts)
    return round(lev['cagr'] * 100, 2), round(lev['sharpe'], 2), round(lev['maxdd'] * 100, 2), round(one['cagr'] * 100, 2)


def test_allocations_sum_to_one():
    for a in list(M.LIVE_ALLOC.values()) + list(M.LIVE_ALLOC_PRE_XLU.values()) + [M.GROWTH_NO_R2K, M.INFL_NO_WTI]:
        assert abs(sum(a.values()) - 1) < 1e-12
    assert abs(M.LIVE_ALLOC['Growth']['ndx'] / (1 - M.LIVE_ALLOC['Growth']['gold']) - 0.2) < 1e-12
    assert abs(M.LIVE_ALLOC['Inflation']['ndx'] / 0.6 - 0.2) < 1e-12
    assert M.LIVE_ALLOC['Inflation']['xlu'] == M.LIVE_ALLOC['Inflation']['spx'] == .24


def test_new_rule_check_figures():
    assert figures(M.LIVE_ALLOC_PRE_XLU, '1987-01-02', **M.LIVE_PRE_HYTRIG) == (18.35, 0.81, -29.31, 10.62)
    assert figures(M.LIVE_ALLOC_PRE_XLU, '2003-01-02', **M.LIVE_PRE_HYTRIG)[:3] == (17.62, 0.86, -22.44)


def test_previous_rule_unchanged():
    assert figures(M.LIVE_ALLOC_V6, '1987-01-02', **M.LIVE_PRE_HYTRIG) == (17.07, 0.76, -29.43, 10.03)


def test_gated_rule_check_figures():
    """WTI gate (adopted 22 Dec 2026). Research engine v20/eng.py sim3 (research Compass signal, ~97.5% agreement):
    1987 on ~19.0-19.1% / 0.83; 2003-07 on ~18.3% / 0.88 / -24.2%. Locked to the dashboard's own Compass flag."""
    assert figures(M.LIVE_ALLOC_PRE_XLU, '1987-01-02', gated=True, **M.LIVE_PRE_HYTRIG) == (18.95, 0.83, -29.31, 10.9)
    assert figures(M.LIVE_ALLOC_PRE_XLU, '2003-07-01', gated=True, **M.LIVE_PRE_HYTRIG)[:3] == (18.27, 0.88, -24.23)
    assert figures(M.LIVE_ALLOC_PRE_GATE, '2003-07-01', **M.LIVE_PRE_HYTRIG)[:3] == (17.25, 0.84, -22.44)


def test_gate_off_in_inflation_drops_wti():
    import numpy as np
    assert abs(sum(M.INFL_NO_WTI.values()) - 1) < 1e-12 and 'wti' not in M.INFL_NO_WTI
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    base = M.run(d, **M.REC)
    base['regime'] = 'Inflation'
    base['up_ty'], base['up_gold'] = False, True
    A = M.LIVE_ALLOC_PRE_XLU
    off = M.live(d, base, A, gate=np.zeros(len(d)))
    on = M.live(d, base, A, gate=np.ones(len(d)))
    miss = M.live(d, base, A, gate=np.full(len(d), np.nan))
    i = int(np.where((off['e_spx'] == 1) & (off['e_ndx'] == 1) & (off['e_gold'] == 1))[0][-1])   # a fully in-trend day
    assert off['tw_wti'].abs().max() == 0                         # never any WTI with the flag off
    T = lambda r, a: r['tw_' + a].iloc[i] / max(r['e_' + a].iloc[i], 1e-12)   # target before trend sizing
    assert abs(T(off, 'spx') - .64) < 1e-9 and abs(T(off, 'ndx') - .16) < 1e-9
    assert abs(on['tw_spx'].iloc[i] - .48) < 1e-9 and abs(on['tw_ndx'].iloc[i] - .12) < 1e-9
    assert abs(off['tw_gold'].iloc[i] - .2) < 1e-9
    assert (on['tw_wti'] == miss['tw_wti']).all()                 # missing flag = on (old rule)
    assert (on['tw_wti'] > 0).any()


def test_xlu_rule_check_figures():
    """XLU in Inflation with the gate on (adopted 24 Dec 2026). Research engine v26 (research Compass signal):
    gate rule 19.05% -> 19.65% / 0.86 from 1987; 18.25 -> 19.26 / 0.93 from Jul 2003. Locked to the dashboard's flag,
    with XLU price only (XLU_PX: held via XAU futures, 24 Dec 2026); with dividends it was 19.69 / 0.86 and 19.53 / 0.95."""
    assert figures(M.LIVE_ALLOC, '1987-01-02', gated=True, **M.LIVE_PRE_HYTRIG) == (19.5, 0.86, -29.31, 11.13)
    assert figures(M.LIVE_ALLOC, '2003-07-01', gated=True, **M.LIVE_PRE_HYTRIG)[:3] == (19.19, 0.93, -24.23)


def test_xlu_follows_sp_exposure_and_waits_for_history():
    import numpy as np
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    M.add_xlu(d, DATA / 'compass.csv')
    base = M.run(d, **M.REC)
    base['regime'] = 'Inflation'
    base['up_ty'] = False
    r = M.live(d, base, gate=np.ones(len(d)), **M.LIVE_PRE_HYTRIG)
    first = d.date[d.xlu.notna()].iloc[0]
    later = r.date > first + pd.Timedelta(days=400)
    assert np.allclose(r.tw_xlu[later], r.tw_spx[later]) and (r.tw_xlu[later] > 0).any()   # same slice, S&P exposure
    early = (r.date > first) & (r.date < first + pd.Timedelta(days=300))
    assert (r.tw_xlu[early] == 0).all()                          # no XLU in its first year ...
    assert np.allclose(r.tw_spx[early], .48 * r.e_spx[early])     # ... its slice stays in the S&P
    off = M.live(d, base, gate=np.zeros(len(d)))
    assert (off.tw_xlu == 0).all()                               # gate off: no XLU


def test_credit_jump_trigger_check_figures():
    """Credit jump trigger (adopted 25 Dec 2026). Research engine v28 (price-only, research Compass signal):
    19.34% / 0.85 / -29.31 -> 19.54% / 0.87 / -23.32 from 1987; Jul 2003 Sharpe 0.92 -> 0.94, maxDD -24.2 -> -22.1."""
    assert figures(M.LIVE_ALLOC, '1987-01-02', gated=True, **M.LIVE_PRE_HEAL) == (19.71, 0.88, -23.32, 11.21)
    assert figures(M.LIVE_ALLOC, '2003-07-01', gated=True, **M.LIVE_PRE_HEAL)[:3] == (19.46, 0.96, -22.07)


def test_credit_jump_trigger_halves_equities_and_stacks():
    import numpy as np
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    M.add_xlu(d, DATA / 'compass.csv')
    base = M.run(d, **M.REC)
    on, gap, low = M.hy_trigger(d)
    lag = d.hy.shift(1)
    assert np.allclose(gap[50:], (lag - lag.rolling(42, min_periods=1).min()).values[50:])   # previous day's HY only
    a = M.live(d, base, **M.LIVE_PRE_HYTRIG)
    b = M.live(d, base, **M.LIVE_PRE_HEAL)
    for leg in ('spx', 'r2k', 'ndx', 'xlu'):
        assert np.allclose(b['e_' + leg], a['e_' + leg] * np.where(on, .5, 1))
    both = on & a.spx_spike.values & (a.e_spx.values > 0)
    assert both.any() and np.allclose(b.e_spx[both], a.e_spx[both] / 2)                       # stacks: 25% of trend size
    assert np.allclose(b.e_gold, a.e_gold) and np.allclose(b.e_wti, a.e_wti)                  # other legs unaffected


def test_healing_release_check_figures():
    """Credit healing release (adopted 25 Dec 2026). Research engine v28 heal.py mode D: 19.54% / 0.87 / -23.32 ->
    20.09% / 0.89 / -23.32 from 1987."""
    assert figures(M.LIVE_ALLOC, '1987-01-02', gated=True) == (20.27, 0.9, -23.32, 11.46)
    assert figures(M.LIVE_ALLOC, '2003-07-01', gated=True)[:3] == (19.93, 0.97, -22.44)


def test_healing_release_lifts_both_halvings():
    import numpy as np
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    M.add_xlu(d, DATA / 'compass.csv')
    base = M.run(d, **M.REC)
    hl, gap, high = M.hy_heal(d)
    lag = d.hy.shift(1)
    assert np.allclose(gap[70:], (lag.rolling(63, min_periods=1).max() - lag).values[70:])
    pre, a = M.live(d, base, **M.LIVE_PRE_HEAL), M.live(d, base)
    for leg in ('spx', 'r2k', 'ndx'):
        trend = sum(a[f'{leg}_up{n}'].astype(float) for n in M.SPX_MAS) / 3
        assert np.allclose(a['e_' + leg][hl], trend[hl])                 # healing: trend sizing only
        assert np.allclose(a['e_' + leg][~hl], pre['e_' + leg][~hl])     # otherwise unchanged
    assert (hl & pre.spx_spike.values & (pre.e_spx.values > 0)).any()
    assert np.allclose(a.e_xlu, a.e_spx)


def test_live_leverage_check_figures():
    """Leverage 2.0x from 26 Dec 2026 (roughly S&P TR vol since 1987). Research thread, data to 24 Dec:
    1987 on 19.49% / vol 18.28% / 0.90 / -22.2%; Jul 2003 on 19.08% / 0.97 / -21.5%."""
    assert M.LEVERAGE == 2.0
    assert figures(M.LIVE_ALLOC, '1987-01-02', gated=True, x=M.LEVERAGE) == LIVE_2X_1987
    assert figures(M.LIVE_ALLOC, '2003-07-01', gated=True, x=M.LEVERAGE)[:3] == LIVE_2X_2003


def test_currency_trigger_check_figures():
    assert figures(M.LIVE_ALLOC, '1987-01-02', gated=True, x=M.LEVERAGE, fx=True) == LIVE_FX_1987


def test_currency_trigger_rule():
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    M.add_xlu(d, DATA / 'compass.csv')
    base = M.run(d, **M.REC)
    on, off = M.live(d, base, gate=gate_flag(d)), M.live(d, base, gate=gate_flag(d), fx=False)
    spike = np.asarray(on['spx_spike'], bool)
    assert (on.fx_on.values == spike).all()                      # follows the S&P vol spike, healing or not
    assert (on.fx_held.values[1:] == spike[:-1]).all()           # held the next day
    legs = M.fx_legs(d)
    basket = M.FX_TRIG['size'] * np.mean([legs[k] for k in M.FX_LEGS], axis=0)
    diff = on.ret.values - off.ret.values
    ok = np.isfinite(diff)
    assert ok[-5000:].all() and np.allclose(diff[ok], np.where(on.fx_held.values, basket, 0)[ok])
    assert on.fx_held.sum() > 100
