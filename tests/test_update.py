"""Replays the Thanksgiving 2026 linking error: the saved data had a 26 Nov row, Yahoo later dropped that bar,
and the old code linked 26 Nov to Yahoo's 25 Nov close, scaling every later price by 1.7%."""
import sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import update as U

YAHOO = {'2026-11-20': 7100.0, '2026-11-23': 7150.0, '2026-11-24': 7180.0, '2026-11-25': 7195.75,
         '2026-11-27': 7308.25, '2026-11-30': 7351.0, '2026-12-01': 7415.25, '2026-12-02': 7414.75, '2026-12-03': 7404.25}


def saved():
    rows = dict(YAHOO)
    rows['2026-11-26'] = 7315.25                     # holiday row from an earlier run, no longer on Yahoo
    rows.pop('2026-12-03')
    d = pd.DataFrame({'date': pd.to_datetime(sorted(rows)), 'spx': [rows[k] for k in sorted(rows)]})
    return d


def quotes():
    q = pd.Series(YAHOO)
    q.index = pd.to_datetime(q.index)
    return {'spx': q}


def run_link():
    before = saved()
    daily = pd.concat([before, pd.DataFrame({'date': [pd.Timestamp('2026-12-03')]})], ignore_index=True)
    anchor = pd.Timestamp('2026-11-26')              # RELINK_ROWS back lands on the holiday
    return before, U.link_prices(daily, quotes(), anchor), anchor


def test_levels_unchanged_across_dropped_holiday_bar():
    before, after, anchor = run_link()
    a = after.set_index('date').spx
    for k, v in YAHOO.items():
        assert abs(a[pd.Timestamp(k)] / v - 1) < 1e-9, k
    errors, warnings = U.check_prices(before, after, quotes(), anchor)
    assert errors == [] and warnings == []


def test_checks_catch_the_old_rescale():
    before, after, anchor = run_link()
    bad = after.copy()
    bad.loc[bad.date >= '2026-11-27', 'spx'] *= 7315.25 / 7195.75   # what the old code produced
    errors, _ = U.check_prices(before, bad, quotes(), anchor)
    assert any(e.startswith('Level check') for e in errors)


def test_history_guard():
    before, after, anchor = run_link()
    bad = after.copy()
    bad.loc[bad.date == '2026-11-20', 'spx'] *= 1.01
    errors, _ = U.check_prices(before, bad, quotes(), anchor)
    assert any(e.startswith('History guard') for e in errors)


def test_big_move_flagged_not_blocked():
    before, after, anchor = run_link()
    q = quotes()
    q['spx'][pd.Timestamp('2026-12-03')] = 7414.75 * 0.92
    after = U.link_prices(pd.concat([before, pd.DataFrame({'date': [pd.Timestamp('2026-12-03')]})], ignore_index=True), q, anchor)
    errors, warnings = U.check_prices(before, after, q, anchor)
    assert errors == [] and any('Big move' in w for w in warnings)


def test_market_holidays():
    h = set(U.NYSEHolidays().holidays('2026-01-01', '2030-12-31').strftime('%Y-%m-%d'))
    for day in ['2026-11-26', '2026-12-25', '2027-01-01', '2026-04-03', '2027-03-26', '2026-06-19', '2026-07-03']:
        assert day in h, day
    assert '2026-11-11' not in h and '2026-10-12' not in h   # Veterans Day, Columbus Day: market open
