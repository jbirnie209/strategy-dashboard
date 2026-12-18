"""Replays 16-17 Dec 2026: the 17 Dec price run carried 16 Dec's 10Y yield (4.90) forward because FRED hadn't posted
17 Dec yet. With the yield unchanged the 10Y total-return index stayed above its 200d MA, so 17 Dec counted as day 5
and the 10Y flag confirmed; FRED then posted 4.99 and the index was below the MA. Provisional rows must never confirm."""
import sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import model as M
import update as U

DATA = pathlib.Path(__file__).resolve().parents[1] / 'data'
DAY = pd.Timestamp('2026-12-17')


def as_of_17_dec_run():
    """daily.csv and FRED as the 17 Dec price run saw them: 17 Dec yields and spread carried from 16 Dec."""
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    daily = daily[daily.date <= DAY].reset_index(drop=True)
    for col in ('hy', 'slope', 'dgs10', 'tbill'):
        daily.loc[daily.date == DAY, col] = daily.loc[daily.date == DAY - pd.Timedelta(days=1), col].values
    fred = {sid: pd.read_csv(DATA / 'fred' / f'{sid}.csv', parse_dates=['date']).set_index('date')['value']
            for sid in ('BAMLH0A0HYM2', 'DGS1', 'DGS10')}
    fred = {k: v[v.index < DAY] for k, v in fred.items()}
    return daily, fred


def test_carried_yield_confirmed_the_10y_without_the_guard():
    daily, _ = as_of_17_dec_run()
    assert daily.dgs10.iloc[-1] == 4.9
    base = M.run(M.prepare(daily), **M.REC)
    assert base.up_ty.iloc[-1] and not base.up_ty.iloc[-2]          # the bad signal Jonathan received


def test_provisional_row_does_not_confirm_10y():
    daily, fred = as_of_17_dec_run()
    d = M.prepare(daily)
    prov = M.provisional(d.date, fred)
    assert prov['ty'][-1] and not prov['ty'][-2] and prov['regime'][-1]
    base = M.run(d, **M.REC, prov=prov)
    assert not base.up_ty.iloc[-1]
    res = M.live(d, base)
    assert res.tw_ty.iloc[-1] == res.tw_ty.iloc[-2]                  # no 10Y trade on a provisional row


def test_published_17_dec_yield_does_not_confirm_10y():
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    daily = daily[daily.date <= DAY].reset_index(drop=True)
    assert daily.dgs10.iloc[-1] == 4.99
    base = M.run(M.prepare(daily), **M.REC)
    assert not base.up_ty.iloc[-1]


def test_treasury_same_day_yield_fills_the_gap():
    xml = ('<feed><entry><content><m:properties><d:NEW_DATE m:type="Edm.DateTime">2026-12-17T00:00:00</d:NEW_DATE>'
           '<d:BC_1YEAR m:type="Edm.Double">4.73</d:BC_1YEAR><d:BC_10YEAR m:type="Edm.Double">4.99</d:BC_10YEAR>'
           '</m:properties></content></entry></feed>')
    tsy = U.parse_treasury(xml)
    assert tsy.loc[DAY, 'DGS10'] == 4.99 and tsy.loc[DAY, 'DGS1'] == 4.73
    _, fred = as_of_17_dec_run()
    f = U.with_treasury(fred, tsy)
    assert f['DGS10'].index.max() == DAY and f['DGS10'][DAY] == 4.99
    prov = M.provisional(pd.Series(pd.to_datetime(['2026-12-16', '2026-12-17'])), f)
    assert not prov['ty'][-1] and prov['regime'][-1]                 # 10Y final; regime still waits for the HY spread


def test_confirm_holds_on_provisional_rows():
    raw = np.array([0, 0, 1, 1, 1, 1, 1])
    hold = np.array([0, 0, 0, 0, 0, 0, 1], bool)
    assert list(M.confirm(raw, 5)) == [0, 0, 0, 0, 0, 0, 1]
    assert list(M.confirm(raw, 5, hold)) == [0] * 7
