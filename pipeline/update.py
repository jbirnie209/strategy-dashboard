"""Nightly: pull the latest FRED series and market prices and append them to data/.

FRED: official API when FRED_API_KEY is set, otherwise the public fredgraph CSV.
Treasury: the 1Y and 10Y yields come out the same afternoon on the US Treasury's daily par yield curve (the source of
FRED's DGS1/DGS10, which FRED posts a day later). Saved to data/treasury.csv and used for days FRED doesn't have yet.
Prices: Yahoo Finance daily bars, chain-linked onto the workbook history so levels stay continuous.
A failed source is logged and skipped; the previous data stays in place.
"""
import os, io, re, sys, json, pathlib, datetime as dt
import numpy as np, pandas as pd, requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
UA = {'User-Agent': 'Mozilla/5.0 (strategy-dashboard nightly update)'}
FRED_IDS = ['BAMLH0A0HYM2', 'DGS1', 'DGS10', 'DTB3', 'BAA10Y', 'DFII10',
            'SAHMREALTIME', 'UNRATE', 'NFCI', 'ICSA', 'CPIAUCSL', 'T5YIE']
# Inflation Compass tab: Yahoo adjusted closes (dividends in) for these ETFs, full history, saved to data/compass.csv
COMPASS_ETFS = ['XLE', 'XLK', 'XLU', 'XLP', 'XLI', 'XLF', 'XLB', 'XLV', 'IEF', 'SPY']
# column -> (Yahoo symbol, transform from Yahoo quote to the workbook's convention)
PRICES = {'spx': ('ES=F', lambda x: x),            # S&P 500 e-mini front month
          'gold': ('GC=F', lambda x: x),           # COMEX gold front month
          'jpy': ('JPY=X', lambda x: 100 / x),     # USD per 100 JPY
          'chf': ('CHF=X', lambda x: 1 / x),       # USD per CHF
          'aud': ('AUD=X', lambda x: x),           # AUD per USD
          'r2k': ('RTY=F', lambda x: x),           # Russell 2000 e-mini front month
          'ndx': ('NQ=F', lambda x: x),            # Nasdaq 100 e-mini front month
          'wti': ('CL=F', lambda x: x.where(x > 0))}   # WTI crude front month (drop non-positive prints)
from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
                                    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday)


class NYSEHolidays(AbstractHolidayCalendar):
    """US stock market holidays: the S&P futures trade a short session on some of these, but there is no
    settlement close, so no daily row is added for them."""
    rules = [Holiday('New Year', month=1, day=1, observance=nearest_workday), USMartinLutherKingJr, USPresidentsDay,
             GoodFriday, USMemorialDay, Holiday('Juneteenth', month=6, day=19, start_date='2022-01-01', observance=nearest_workday),
             Holiday('Independence Day', month=7, day=4, observance=nearest_workday), USLaborDay, USThanksgivingDay,
             Holiday('Christmas', month=12, day=25, observance=nearest_workday)]


LOOKBACK_DAYS = 60
FFILL_LIMIT = 5
RELINK_ROWS = 5            # re-pull the last few price rows each run (late or partial bars)
HISTORY_TOL = 0.001          # saved prices on or before the relink anchor may not move more than 0.1%
LEVEL_TOL = 0.0025           # futures columns must match Yahoo's own close within 0.25%
LEVEL_COLS = ['spx', 'r2k', 'ndx', 'gold', 'wti']
MOVE_LIMITS = {'spx': 0.06, 'r2k': 0.06, 'ndx': 0.07, 'gold': 0.06, 'wti': 0.12}   # one-day moves flagged for review
REVISE_TOL = 0.005           # a saved close may later be revised (settlement) by up to 0.5%; bigger revisions are refused
TICKS = {'spx': 0.25, 'r2k': 0.10, 'ndx': 0.25}   # ES, RTY and NQ trade in these ticks; a close off the tick is an index settlement value
TICK_TOL = 0.05              # in ticks: Yahoo sends single-precision closes (2718.6 arrives as 2718.6001), so allow rounding noise


def fetch_fred(sid, start):
    key = os.environ.get('FRED_API_KEY')
    if key:
        r = requests.get('https://api.stlouisfed.org/fred/series/observations', timeout=30,
                         params=dict(series_id=sid, api_key=key, file_type='json', observation_start=start))
        r.raise_for_status()
        obs = r.json()['observations']
        s = pd.Series({o['date']: o['value'] for o in obs})
    else:
        r = requests.get('https://fred.stlouisfed.org/graph/fredgraph.csv', params=dict(id=sid, cosd=start),
                         headers=UA, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        s = pd.Series(df.iloc[:, 1].values, index=df.iloc[:, 0].values)
    s.index = pd.to_datetime(s.index)
    return pd.to_numeric(s.replace('.', np.nan), errors='coerce').dropna()


TREASURY_URL = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
TREASURY_COLS = {'BC_1YEAR': 'DGS1', 'BC_5YEAR': 'DGS5', 'BC_10YEAR': 'DGS10'}
TREASURY_REAL_COLS = {'TC_5YEAR': 'DFII5'}          # real par yield curve; T5YIE = DGS5 - DFII5 (as FRED computes it)
TREASURY_FEEDS = {'daily_treasury_yield_curve': TREASURY_COLS, 'daily_treasury_real_yield_curve': TREASURY_REAL_COLS}


def parse_treasury(xml, cols=None):
    """Treasury yield curve XML (Atom feed) -> DataFrame indexed by date, one column per mapped tag (%)."""
    cols = cols or TREASURY_COLS
    rows = {}
    for block in re.findall(r'<m:properties>(.*?)</m:properties>', xml, flags=re.S):
        d = re.search(r'<d:NEW_DATE[^>]*>([0-9-]{10})', block)
        if not d:
            continue
        rec = {}
        for tag, col in cols.items():
            v = re.search(rf'<d:{tag}[^>]*>([0-9.]+)</d:{tag}>', block)
            if v:
                rec[col] = float(v.group(1))
        if rec:
            rows[pd.Timestamp(d.group(1))] = rec
    return pd.DataFrame.from_dict(rows, orient='index').sort_index()


def update_treasury():
    """Fetch this month and last month from Treasury and merge into data/treasury.csv. Failures are logged."""
    path = DATA / 'treasury.csv'
    old = pd.read_csv(path, parse_dates=['date']).set_index('date') if path.exists() else pd.DataFrame()
    today = pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
    frames = []
    for feed, cols in TREASURY_FEEDS.items():
        parts = []
        for m in sorted({(today - pd.Timedelta(days=k)).strftime('%Y%m') for k in (0, 20)}):
            try:
                r = requests.get(TREASURY_URL, params={'data': feed, 'field_tdr_date_value_month': m}, headers=UA, timeout=30)
                r.raise_for_status()
                f = parse_treasury(r.text, cols)
                print(f'Treasury {feed} {m}: {len(f)} days' + (f', last {f.index.max().date()} {f.iloc[-1].to_dict()}' if len(f) else ''))
                parts.append(f)
            except Exception as e:
                print(f'Treasury {feed} {m}: FAILED ({e})')
        if parts:
            frames.append(pd.concat(parts))
    new = pd.concat(frames, axis=1) if frames else pd.DataFrame()
    if len(new):
        new = new.T.groupby(level=0).last().T if new.columns.duplicated().any() else new
    if len(new):
        merged = new.combine_first(old).sort_index() if len(old) else new
        merged = merged[merged.index >= today - pd.Timedelta(days=LOOKBACK_DAYS * 2)]   # only the recent overlay is needed
        merged.rename_axis('date').reset_index().to_csv(path, index=False, date_format='%Y-%m-%d')
        old = merged
        stamp('treasury')
    return old


def with_treasury(fred, tsy):
    """FRED series with Treasury's same-day 1Y/10Y yields added for dates FRED hasn't published yet."""
    fred = dict(fred)
    for col in TREASURY_COLS.values():
        if col in fred and len(tsy) and col in tsy:
            t = tsy[col].dropna()
            f = fred[col]
            t = t[t.index > (f.index.max() if len(f) else pd.Timestamp.min)]
            fred[col] = pd.concat([f, t]).sort_index()
    if 'T5YIE' in fred and len(tsy) and {'DGS5', 'DFII5'} <= set(tsy):
        t = (tsy.DGS5 - tsy.DFII5).dropna().round(2)
        f = fred['T5YIE']
        t = t[t.index > (f.index.max() if len(f) else pd.Timestamp.min)]
        fred['T5YIE'] = pd.concat([f, t]).sort_index()
    return fred


def fetch_yahoo(sym, days=LOOKBACK_DAYS):
    r = requests.get(f'https://query1.finance.yahoo.com/v8/finance/chart/{sym}',
                     params=dict(range=f'{days}d', interval='1d'), headers=UA, timeout=30)
    r.raise_for_status()
    res = r.json()['chart']['result'][0]
    tz = res['meta'].get('exchangeTimezoneName', 'UTC')
    local = pd.to_datetime(np.array(res['timestamp']), unit='s', utc=True).tz_convert(tz)
    close = res['indicators']['quote'][0]['close']
    s = pd.Series(close, index=local.tz_localize(None).normalize(), dtype=float).dropna()
    s = s[~s.index.duplicated(keep='last')]
    now = pd.Timestamp.now(tz=tz)
    if len(s) and s.index[-1] == now.tz_localize(None).normalize() and now.hour < 17:
        s = s.iloc[:-1]                              # today's session is still trading
    return s


def stamp(key):
    """Record when a source was last fetched successfully (data/fetched.json), shown on the dashboard."""
    path = DATA / 'fetched.json'
    try:
        cur = json.loads(path.read_text())
    except (OSError, ValueError):
        cur = {}
    cur[key] = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    path.write_text(json.dumps(cur, indent=1) + '\n')


def fetch_yahoo_adj(sym, start='1993-01-01', field='adjclose'):
    """Full-history daily adjusted closes (splits and dividends) from Yahoo, completed sessions only.
    field='close': split-adjusted close without dividends (price return, like a futures contract)."""
    p1 = int(pd.Timestamp(start, tz='UTC').timestamp())
    p2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    r = requests.get(f'https://query1.finance.yahoo.com/v8/finance/chart/{sym}', headers=UA, timeout=30,
                     params=dict(period1=p1, period2=p2, interval='1d', events='div,split'))
    r.raise_for_status()
    res = r.json()['chart']['result'][0]
    tz = res['meta'].get('exchangeTimezoneName', 'America/New_York')
    local = pd.to_datetime(np.array(res['timestamp']), unit='s', utc=True).tz_convert(tz)
    adj = res['indicators']['adjclose'][0]['adjclose'] if field == 'adjclose' else res['indicators']['quote'][0]['close']
    s = pd.Series(adj, index=local.tz_localize(None).normalize(), dtype=float).dropna()
    s = s[~s.index.duplicated(keep='last')]
    now = pd.Timestamp.now(tz=tz)
    if len(s) and s.index[-1] == now.tz_localize(None).normalize() and now.hour < 17:
        s = s.iloc[:-1]
    return s


def update_compass():
    """Replace data/compass.csv with Yahoo adjusted history, but only if every ETF came back with full history."""
    path = DATA / 'compass.csv'
    old = pd.read_csv(path, parse_dates=['date']).set_index('date') if path.exists() else pd.DataFrame()
    got = {}
    for sym in COMPASS_ETFS:
        try:
            got[sym] = fetch_yahoo_adj(sym)
            print(f'Yahoo adj {sym}: {len(got[sym])} days {got[sym].index.min().date()} to {got[sym].index.max().date()}, '
                  f'last {got[sym].iloc[-1]:.2f}')
        except Exception as e:
            print(f'Yahoo adj {sym}: FAILED ({e})')
    short = [k for k, v in got.items() if len(v) < 1000]
    if len(got) < len(COMPASS_ETFS) or short:
        print(f'Compass prices NOT updated (missing or short: {sorted(set(COMPASS_ETFS) - set(got)) + short})')
        return
    try:                                       # live XLU leg is held via XAU futures: price only, no dividends
        got['XLU_PX'] = fetch_yahoo_adj('XLU', field='close')
        print(f"Yahoo close XLU (price only): {len(got['XLU_PX'])} days, last {got['XLU_PX'].iloc[-1]:.2f}")
    except Exception as e:
        if 'XLU_PX' in old:
            got['XLU_PX'] = old['XLU_PX'].dropna()
        print(f'Yahoo close XLU: FAILED ({e}), kept saved column')
    new = pd.DataFrame(got).sort_index()
    new = new[new.index.dayofweek < 5]
    if len(old) and new.index.max() < old.index.max():
        print('Compass prices NOT updated (Yahoo history ends before the saved data)')
        return
    new.rename_axis('date').reset_index().to_csv(path, index=False, float_format='%.6g', date_format='%Y-%m-%d')
    (DATA / 'compass_meta.json').write_text(json.dumps({'source': 'yahoo_adjusted'}) + '\n')
    stamp('compass')
    print(f'compass.csv: {len(new)} rows, last {new.index.max().date()}')


def update_fred():
    fred, failures = {}, 0
    for sid in FRED_IDS:
        path = DATA / 'fred' / f'{sid}.csv'
        old = pd.read_csv(path, parse_dates=['date']).set_index('date')['value'] if path.exists() else pd.Series(dtype=float)
        start = (old.index.max() - pd.Timedelta(days=LOOKBACK_DAYS)).strftime('%Y-%m-%d') if len(old) else '1960-01-01'
        try:
            if failures >= 2:
                raise RuntimeError('skipped after repeated failures')
            new = fetch_fred(sid, start)
            merged = pd.concat([old[~old.index.isin(new.index)], new]).sort_index()
            merged.rename('value').rename_axis('date').reset_index().to_csv(path, index=False, date_format='%Y-%m-%d')
            print(f'FRED {sid}: {len(new)} obs from {start}, last {merged.index.max().date()}')
            old = merged
        except Exception as e:                       # keep going with what we have
            failures += 1
            print(f'FRED {sid}: FAILED ({e})')
        fred[sid] = old
    if failures < len(FRED_IDS):
        stamp('fred')
    return fred


def link_prices(daily, quotes, anchor):
    """Chain-link Yahoo closes onto daily: level = daily level x Yahoo return since a common date at or before anchor."""
    daily = daily.copy()
    for col, q in quotes.items():
        q = q.dropna()
        if col not in daily:
            daily[col] = np.nan
        # link on the latest date at or before the anchor where both series have a value on that exact day
        # (Yahoo can drop a holiday bar later, e.g. Thanksgiving, so never pair different days)
        have = daily.loc[daily[col].notna() & (daily.date <= anchor), ['date', col]]
        both = have[have.date.isin(q.index)]
        tick = TICKS.get(col)                        # never link on an expiry-day settlement (off the futures tick):
        if tick:                                     # Yahoo later swaps that day's close for the old contract's settlement
            qv = q.reindex(both.date).values
            both = both[np.abs(qv / tick - np.round(qv / tick)) <= TICK_TOL]
        if col in LEVEL_COLS:                        # level columns equal Yahoo's raw close, so link on the latest day
            gap = np.abs(both[col].values / q.reindex(both.date).values - 1)   # that still agrees: an expiry day
            if (gap <= LEVEL_TOL).any():             # where Yahoo now shows the old contract's settlement (e.g. WTI
                both = both[gap <= LEVEL_TOL]        # 21 Dec 2026) is skipped; with no match the level check flags it
        if not len(both):
            print(f'{col}: no common date with Yahoo, skipped')
            continue
        a = both.date.iloc[-1]                       # a column that fell behind links from its own last value
        redo = daily.date > a
        factor = both[col].iloc[-1] / q[a]
        print(f'{col}: linked on {a.date()}, factor {factor:.5f}')
        fresh = q.reindex(daily.date[redo]).values * factor
        cur = daily.loc[redo, col].values
        daily.loc[redo, col] = np.where(np.isfinite(fresh), fresh, cur)
        daily.loc[redo, col] = daily[col].ffill()[redo]
    return daily


def protect_saved(before, after, quotes):
    """Keep saved closes that Yahoo later revises by more than REVISE_TOL. On a quarterly expiry (e.g. 18 Dec 2026)
    Yahoo replaces ES=F/RTY=F's close with the expiring contract's final settlement (the index's opening print),
    so the price saved after the close (the new front month, as shown on the day) is the one to keep."""
    b = before.set_index('date')
    a = after.set_index('date').copy()
    kept = {}
    for col in quotes:
        if col not in b:
            continue
        common = b.index.intersection(a.index)
        x, y = b.loc[common, col], a.loc[common, col]
        ok = x.notna() & y.notna()
        ch = (y[ok] / x[ok] - 1)
        for t, v in ch[ch.abs() > REVISE_TOL].items():
            print(f'{col}: kept saved {x[t]:.2f} on {t.date()} (Yahoo now shows {y[t]:.2f}, {v:+.2%})')
            a.loc[t, col] = x[t]
            kept.setdefault(col, set()).add(t)
    return a.reset_index(), kept


def check_prices(before, after, quotes, anchor, kept=None):
    """Controls on the linked prices. Returns (errors, warnings); any error means the price update is not saved.
    1. history guard: values on or before the anchor must not move (beyond rounding)
    2. level check: futures columns track the raw Yahoo contract, so the last common close must match it
    3. big moves on the new rows are flagged, not blocked"""
    errors, warnings = [], []
    b = before.set_index('date')
    a = after.set_index('date')
    old = b.index[b.index <= anchor]
    for col in quotes:
        if col not in b:
            continue
        x, y = b.loc[old, col], a.loc[old, col]
        ok = x.notna() & y.notna()
        ch = (y[ok] / x[ok] - 1).abs()
        bad = ch[ch > HISTORY_TOL]
        if len(bad):
            errors.append(f'History guard: {col} changed on {len(bad)} past dates '
                          f'({bad.index.min().date()} to {bad.index.max().date()}), up to {bad.max():.2%}')
    for col in LEVEL_COLS:
        q = quotes.get(col)
        if q is None or col not in a:
            continue
        common = a.index[a.index.isin(q.dropna().index) & ~a.index.isin(list((kept or {}).get(col, ())))]
        if len(common):
            t = common[-1]
            gap = a.loc[t, col] / q[t] - 1
            if abs(gap) > LEVEL_TOL:
                errors.append(f'Level check: {col} is {a.loc[t, col]:.2f} on {t.date()} but Yahoo closed at {q[t]:.2f} ({gap:+.2%})')
    for col, tick in TICKS.items():                  # new closes off the futures tick: an index settlement, not a trade
        q = quotes.get(col)
        if q is None:
            continue
        for t in a.index[(a.index > b.index.max()) & a.index.isin(q.index)]:
            if abs(q[t] / tick - round(q[t] / tick)) > TICK_TOL:
                warnings.append(f'Settlement value: {col} close {q[t]:.2f} on {t.date()} is not a futures trade price '
                                f'(likely contract expiry), please check against the front-month close')
    recent = a[a.index > anchor - pd.Timedelta(days=7)]
    for col, lim in MOVE_LIMITS.items():
        if col in recent:
            r = recent[col].pct_change(fill_method=None)
            for t, v in r[(r.abs() > lim) & (r.index > anchor)].items():
                warnings.append(f'Big move: {col} {v:+.1%} on {t.date()} (limit {lim:.0%}), please check')
    return errors, warnings


def report(errors, warnings):
    out = os.environ.get('GUARD_OUT')
    for m in errors + warnings:
        print(('ERROR ' if m in errors else 'WARN ') + m)
    if out and (errors or warnings):
        title = 'Data check failed: prices not updated' if errors else 'Data check: please review'
        with open(out, 'w') as f:
            f.write(title + '\n' + '\n'.join(f'- {m}' for m in errors + warnings) + '\n')


def update_daily(fred):
    path = DATA / 'daily.csv'
    before = pd.read_csv(path, parse_dates=['date'])
    daily = before.copy()
    last = daily.date.max()
    quotes = {}
    for col, (sym, f) in PRICES.items():
        try:
            quotes[col] = f(fetch_yahoo(sym))
            print(f'Yahoo {sym}: last {quotes[col].index.max().date()}')
        except Exception as e:
            print(f'Yahoo {sym}: FAILED ({e})')
    if 'spx' in quotes:                              # the S&P futures calendar drives new rows
        today = pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
        new_dates = quotes['spx'].index[(quotes['spx'].index > last) & (quotes['spx'].index <= today)]
        new_dates = new_dates[new_dates.day_of_week < 5]
        if len(new_dates):                           # no rows for US market holidays
            new_dates = new_dates[~new_dates.isin(NYSEHolidays().holidays(new_dates.min(), new_dates.max()))]
        if len(new_dates):
            daily = pd.concat([daily, pd.DataFrame({'date': new_dates})], ignore_index=True)
    daily = daily.sort_values('date').reset_index(drop=True)
    new = daily.date > last
    old_dates = daily.date[~new]
    anchor = old_dates.iloc[-RELINK_ROWS - 1]       # re-link from a few rows back to fix late or partial bars
    linked, kept = protect_saved(before, link_prices(daily, quotes, anchor), quotes)
    errors, warnings = check_prices(before, linked, quotes, anchor, kept)
    report(errors, warnings)
    if errors:                                       # keep the saved prices; rates below still update
        print('Price update NOT saved because a check failed')
        daily = before.copy()
        new = daily.date > last
    else:
        daily = linked
        if quotes:
            stamp('prices')
    # rates and spreads: recompute the recent tail from FRED (picks up late publications)
    tail = daily.date > last - pd.Timedelta(days=LOOKBACK_DAYS)
    idx = daily.date[tail]

    def asof(sid):
        s = fred.get(sid)
        if s is None or not len(s):
            return pd.Series(np.nan, index=idx)
        return s.reindex(s.index.union(idx)).ffill(limit=FFILL_LIMIT).reindex(idx)
    vals = {'hy': asof('BAMLH0A0HYM2'), 'dgs10': asof('DGS10'), 'tbill': asof('DTB3')}
    vals['slope'] = vals['dgs10'] - asof('DGS1')
    for col, v in vals.items():
        v = v.values
        cur = daily.loc[tail, col].values
        daily.loc[tail, col] = np.where(np.isfinite(v), v, cur)
        daily[col] = daily[col].where(daily.date <= last, daily[col].ffill())
    daily.to_csv(path, index=False, float_format='%.8g', date_format='%Y-%m-%d')
    print(f'daily.csv: {int(new.sum())} new rows, last {daily.date.max().date()}')


if __name__ == '__main__':
    update_daily(with_treasury(update_fred(), update_treasury()))
    try:
        update_compass()
    except Exception as e:                       # the Compass tab must never hold back the main update
        print(f'Compass update FAILED ({e})')
