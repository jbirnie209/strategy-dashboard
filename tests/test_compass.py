"""Inflation Compass: reproduces the research engine's check figures on the workbook seed (price only + estimated
dividend yields, IEF from DGS10): 2003-07-01 to 2026-12-18 CAGR 19.5%, Sharpe 0.96, max DD -25.8%, ending in XLP/IEF."""
import sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import model as M
import compass as CP
import update as U

DATA = pathlib.Path(__file__).resolve().parents[1] / 'data'


def load():
    daily = pd.read_csv(DATA / 'daily.csv', parse_dates=['date'])
    daily = daily[daily.date <= '2026-12-18'].reset_index(drop=True)
    fred = {'T5YIE': pd.read_csv(DATA / 'fred' / 'T5YIE.csv', parse_dates=['date']).set_index('date')['value']}
    fred['T5YIE'] = fred['T5YIE'][fred['T5YIE'].index <= '2026-12-18']
    return M.prepare(daily), fred


def test_check_figures_on_seed():
    d, fred = load()
    R, px, be, prov, src = CP.inputs(d, fred, path=DATA / 'compass_seed.csv', source='seed')
    sig = CP.signals(d, R, be, prov)
    W, Wl, ret = CP.run(d, R, sig)
    m = ((d.date >= '2003-07-01') & ret.notna()).values
    s = M.stats(ret[m].values, R.cash[m].values, d.date[m].reset_index(drop=True))
    assert abs(s['cagr'] - 0.1949) < 0.001 and abs(s['sharpe'] - 0.961) < 0.005 and abs(s['maxdd'] + 0.2578) < 0.002
    assert W.iloc[-1].to_dict() == {'XLE': 0, 'XLK': 0, 'XLU': 0, 'XLP': 0.5, 'IEF': 0.5}


def test_provisional_breakeven_keeps_last_inflation_flag():
    d, fred = load()
    R, px, be, prov, _ = CP.inputs(d, fred, path=DATA / 'compass_seed.csv', source='seed')
    be2 = be.copy()
    be2.iloc[-1] = 5.0                                 # a carried value that would flip the flag
    prov2 = np.zeros(len(be), bool); prov2[-1] = True
    a = CP.signals(d, R, be, prov)['infl']
    b = CP.signals(d, R, be2, prov2)['infl']
    assert b[-1] == a[-2]


def test_treasury_breakeven_same_day():
    tsy = pd.DataFrame({'DGS5': [4.30], 'DFII5': [2.17]}, index=pd.to_datetime(['2026-12-21']))
    fred = {'T5YIE': pd.Series([2.13], index=pd.to_datetime(['2026-12-18']))}
    f = U.with_treasury(fred, tsy)
    assert f['T5YIE'].index.max() == pd.Timestamp('2026-12-21') and abs(f['T5YIE'].iloc[-1] - 2.13) < 1e-9
    real = ('<feed><m:properties><d:NEW_DATE m:type="Edm.DateTime">2026-12-21T00:00:00</d:NEW_DATE>'
            '<d:TC_5YEAR m:type="Edm.Double">2.17</d:TC_5YEAR></m:properties></feed>')
    assert U.parse_treasury(real, U.TREASURY_REAL_COLS).loc['2026-12-21', 'DFII5'] == 2.17
