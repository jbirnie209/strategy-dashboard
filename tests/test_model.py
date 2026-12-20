"""Live rule check figures (dashboard basis: no dividends, data to 18 Dec 2026), from the research engine v16/nq.py.
New rule (Nasdaq 100 = 20% of the equity sleeve, adopted 20 Dec 2026) and the previous rule it replaced."""
import sys, pathlib
import pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import model as M

DATA = pathlib.Path(__file__).resolve().parents[1] / 'data'


def figures(alloc, start):
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    d = M.prepare(daily[daily.date <= '2026-12-18'])
    r = M.live(d, M.run(d, **M.REC), alloc)
    m = (r.date >= start).values
    dts = r.date[m].reset_index(drop=True)
    one = M.stats(r.ret[m].values, r.cash[m].values, dts)
    lev = M.stats(M.lever(r.ret[m].values, r.cash[m].values), r.cash[m].values, dts)
    return round(lev['cagr'] * 100, 2), round(lev['sharpe'], 2), round(lev['maxdd'] * 100, 2), round(one['cagr'] * 100, 2)


def test_allocations_sum_to_one():
    for a in list(M.LIVE_ALLOC.values()) + [M.GROWTH_NO_R2K]:
        assert abs(sum(a.values()) - 1) < 1e-12
    assert abs(M.LIVE_ALLOC['Growth']['ndx'] / (1 - M.LIVE_ALLOC['Growth']['gold']) - 0.2) < 1e-12
    assert abs(M.LIVE_ALLOC['Inflation']['ndx'] / 0.6 - 0.2) < 1e-12


def test_new_rule_check_figures():
    assert figures(M.LIVE_ALLOC, '1987-01-02') == (18.35, 0.81, -29.31, 10.62)
    assert figures(M.LIVE_ALLOC, '2003-01-02')[:3] == (17.62, 0.86, -22.44)


def test_previous_rule_unchanged():
    assert figures(M.LIVE_ALLOC_V6, '1987-01-02') == (17.07, 0.76, -29.43, 10.03)
