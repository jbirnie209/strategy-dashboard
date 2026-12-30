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


def test_expiry_settlement_revision_is_refused():
    """18 Dec 2026 (quarterly expiry): saved after the close at 7373 (new front month); Yahoo later replaced the bar
    with the expiring contract's settlement 7215.06. The saved close must stay."""
    before = pd.DataFrame({'date': pd.to_datetime(['2026-12-16', '2026-12-17', '2026-12-18']),
                           'spx': [6972.25, 7196.25, 7373.0], 'gold': [3638.8, 3734.6, 3675.1]})
    after = before.copy()
    after.loc[2, 'spx'] = 7215.06                     # expiry settlement
    after.loc[2, 'gold'] = 3677.9                     # ordinary settlement revision, accepted
    q = {'spx': pd.Series(dtype=float), 'gold': pd.Series(dtype=float)}
    out, kept = U.protect_saved(before, after, q)
    out = out.set_index('date')
    assert out.loc['2026-12-18', 'spx'] == 7373.0
    assert out.loc['2026-12-18', 'gold'] == 3677.9
    yq = {'spx': pd.Series([7196.25, 7215.06], index=pd.to_datetime(['2026-12-17', '2026-12-18']))}
    errors, _ = U.check_prices(before, out.reset_index(), yq, pd.Timestamp('2026-12-16'), kept)
    assert errors == []                               # level check uses 17 Dec, not the refused 18 Dec bar


def test_new_close_off_the_tick_is_flagged():
    before = pd.DataFrame({'date': pd.to_datetime(['2026-12-17']), 'spx': [7196.25]})
    after = pd.DataFrame({'date': pd.to_datetime(['2026-12-17', '2026-12-18']), 'spx': [7196.25, 7215.06]})
    q = {'spx': pd.Series([7196.25, 7215.06], index=after.date)}
    _, warnings = U.check_prices(before, after, q, pd.Timestamp('2026-12-17'))
    assert any(w.startswith('Settlement value') for w in warnings)


def test_single_precision_close_on_the_tick_is_not_flagged():
    """21 Dec 2026: Yahoo sent RTY=F 2718.6 as 2718.60009765625 (float32), which tripped the off-tick warning."""
    import numpy as np
    v = float(np.float32(2718.6))
    before = pd.DataFrame({'date': pd.to_datetime(['2026-12-18']), 'r2k': [2707.4], 'ndx': [28118.25]})
    after = pd.DataFrame({'date': pd.to_datetime(['2026-12-18', '2026-12-21']), 'r2k': [2707.4, v],
                          'ndx': [28118.25, float(np.float32(28171.25))]})
    q = {'r2k': pd.Series([2707.4, v], index=after.date), 'ndx': pd.Series(after.ndx.values, index=after.date)}
    _, warnings = U.check_prices(before, after, q, pd.Timestamp('2026-12-18'))
    assert not any(w.startswith('Settlement value') for w in warnings)


def test_expiry_day_not_used_as_link():
    """29 Dec 2026: the relink anchor reached 18 Dec, the December expiry. Yahoo now shows the expiring contract's
    settlement (7215.06, off the 0.25 tick) for that day, while the saved close is the March contract (7372).
    Linking there scaled later prices by 2.2% and the level check blocked every update."""
    saved_ = {'2026-12-16': 6972.25, '2026-12-17': 7196.25, '2026-12-18': 7372.0, '2026-12-21': 7414.75,
              '2026-12-22': 7383.5, '2026-12-23': 7441.5, '2026-12-24': 7494.25, '2026-12-28': 7482.0}
    yahoo = dict(saved_, **{'2026-12-18': 7215.06, '2026-12-29': 7500.25})
    before = pd.DataFrame({'date': pd.to_datetime(sorted(saved_)), 'spx': [saved_[k] for k in sorted(saved_)]})
    q = pd.Series(yahoo); q.index = pd.to_datetime(q.index); q = q.sort_index()
    daily = pd.concat([before, pd.DataFrame({'date': [pd.Timestamp('2026-12-29')]})], ignore_index=True)
    anchor = pd.Timestamp('2026-12-18')
    linked, kept = U.protect_saved(before, U.link_prices(daily, {'spx': q}, anchor), {'spx': q})
    errors, _ = U.check_prices(before, linked, {'spx': q}, anchor, kept)
    a = linked.set_index('date').spx
    assert errors == []
    assert a[pd.Timestamp('2026-12-18')] == 7372.0 and abs(a[pd.Timestamp('2026-12-29')] - 7500.25) < 1e-6


def test_wti_expiry_settlement_not_used_as_link():
    """30 Dec 2026: CL's January contract expired 21 Dec. Yahoo now shows its settlement (81.94) for that day while
    the saved close is the February contract (81.52). WTI's 0.01 tick can't reveal a settlement, so the link must
    skip any day where the saved level no longer matches Yahoo."""
    saved_ = {'2026-12-17': 81.51, '2026-12-18': 81.25, '2026-12-21': 81.52, '2026-12-22': 84.34,
              '2026-12-23': 81.29, '2026-12-24': 80.93, '2026-12-28': 79.89}
    yahoo = dict(saved_, **{'2026-12-21': 81.94, '2026-12-29': 78.30})
    before = pd.DataFrame({'date': pd.to_datetime(sorted(saved_)), 'wti': [saved_[k] for k in sorted(saved_)]})
    q = pd.Series(yahoo); q.index = pd.to_datetime(q.index); q = q.sort_index()
    daily = pd.concat([before, pd.DataFrame({'date': [pd.Timestamp('2026-12-29')]})], ignore_index=True)
    anchor = pd.Timestamp('2026-12-21')
    linked, kept = U.protect_saved(before, U.link_prices(daily, {'wti': q}, anchor), {'wti': q})
    errors, _ = U.check_prices(before, linked, {'wti': q}, anchor, kept)
    a = linked.set_index('date').wti
    assert errors == []
    assert a[pd.Timestamp('2026-12-21')] == 81.52 and abs(a[pd.Timestamp('2026-12-29')] - 78.30) < 1e-9
    assert abs(a[pd.Timestamp('2026-12-22')] - 84.34) < 1e-9
