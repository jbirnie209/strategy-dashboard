"""Daily execution checklist: what changed at the last close and what to do about it.

Each row: check, yes (bool, None for the manual reminder), detail, attention (highlight: Y rows, or stale data).
"""
import numpy as np, pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
import model as M

NAMES = {'spx': 'S&P', 'r2k': 'Russell', 'ndx': 'Nasdaq', 'xlu': 'XLU', 'ty': '10Y', 'gold': 'Gold', 'wti': 'WTI', 'cash': 'Cash'}
# contract multipliers for the sizing helper (price x multiplier = notional per contract)
CONTRACTS = {'spx': ('MES', 5), 'r2k': ('M2K', 5), 'ndx': ('MNQ', 2), 'xlu': ('XLU shares', 1), 'gold': ('MGC', 10), 'wti': ('MCL', 100), 'ty': ('ZN', 1000)}


def zn_price(y10_pct):
    """Rough 10Y note futures price: a 6% coupon 10-year bond priced at the 10Y yield (ZN's notional coupon)."""
    y = y10_pct / 100 / 2
    return 3 * (1 - (1 + y) ** -20) / y + 100 * (1 + y) ** -20


def pct(x):
    return f'{x:.0%}'


def build(d, res, fred, asof, prov=None):
    L, P = res.iloc[-1], res.iloc[-2]
    rows = []
    prov = prov or {'regime': [False], 'ty': [False], 'waiting': {'regime': [], 'ty': []}}
    p_reg, p_ty = bool(prov['regime'][-1]), bool(prov['ty'][-1])
    note = lambda k: 'provisional, waiting for ' + ', '.join(prov['waiting'][k] or ['FRED'])

    # 1. data current: prices moved on the last trading day; FRED no older than the prior trading day
    # FRED posts each day's value the next business day, and Treasury series skip US bond-market holidays,
    # so the newest value we can expect is from the bond-market business day before the last trading day
    bday = pd.offsets.CustomBusinessDay(calendar=USFederalHolidayCalendar())
    prev_day = res.date.iloc[-1] - bday
    stale = [NAMES[a] for a in ('spx', 'r2k', 'ndx', 'gold', 'wti') if d[a].iloc[-1] == d[a].iloc[-2]]
    for nm, sid in (('HY spread', 'BAMLH0A0HYM2'), ('10Y yield', 'DGS10'), ('T-bill', 'DTB3')):
        if sid in fred and fred[sid].index.max() < prev_day:
            stale.append(f"{nm} (FRED to {fred[sid].index.max():%d %b})")
    fred_lag = fred['BAMLH0A0HYM2'].index.max() < res.date.iloc[-1] if 'BAMLH0A0HYM2' in fred else False
    rows.append({'check': 'Data current', 'yes': not stale, 'attention': bool(stale),
                 'detail': ('Stale: ' + ', '.join(stale)) if stale else
                           ('All legs priced; FRED lags a day, as usual' if fred_lag else 'All legs priced')})

    # 2. regime change confirmed today
    chg = L.regime != P.regime
    rows.append({'check': 'Regime change confirmed (5-day rule)', 'yes': bool(chg), 'attention': bool(chg),
                 'detail': f'{P.regime} → {L.regime}, new targets from next session' if chg else ''})

    # 3. regime change pending
    pend = L.raw != L.regime
    n = 0
    if pend:
        for x in res.raw.values[::-1]:
            if x != L.raw:
                break
            n += 1
    rows.append({'check': 'Regime change pending', 'yes': bool(pend), 'attention': bool(pend),
                 'detail': (f'{L.raw}, day {n} of {M.REC["regime_confirm"]}' + (f' ({note("regime")})' if p_reg else ''))
                           if pend else ''})

    # 4 and 5. trend flags: confirmed today, and crossed but not yet confirmed
    legs = [(a, n_, f'{a}_up{n_}', d[a]) for a in M.EQ_LEGS for n_ in M.SPX_MAS]
    legs += [('gold', 200, 'up_gold', d.gold), ('wti', 200, 'up_wti', d.wti), ('ty', 200, 'up_ty', d.ty_tr_idx)]
    flipped, pending = [], []
    for a, n_, col, px in legs:
        on_now, on_prev = bool(L[col]), bool(P[col])
        if on_now != on_prev:
            flipped.append(f"{NAMES[a]} {n_}d {'on' if on_now else 'off'}")
        ma = px.rolling(n_).mean()
        above = (px > ma).values
        if bool(above[-1]) != on_now:
            k = 0
            for x in above[::-1]:
                if bool(x) != bool(above[-1]):
                    break
                k += 1
            dist = px.iloc[-1] / ma.iloc[-1] - 1
            pending.append(f"{NAMES[a]} {n_}d {'on' if above[-1] else 'off'}: day {k} of {M.REC['ma_confirm']}, "
                           f"{dist:+.1%} from MA" + (f" ({note('ty')})" if a == 'ty' and p_ty else ''))
    rows.append({'check': 'Trend flag confirmed on/off', 'yes': bool(flipped), 'attention': bool(flipped),
                 'detail': ', '.join(flipped)})
    rows.append({'check': 'Trend flag pending', 'yes': bool(pending), 'attention': bool(pending), 'detail': '; '.join(pending)})

    # 6. volatility trigger (S&P and Russell each have their own)
    spikes, changed = [], False
    for a in M.EQ_LEGS:
        r = L[a + '_vol10'] / L[a + '_vol252']
        ch = bool(L[a + '_spike']) != bool(P[a + '_spike'])
        changed |= ch
        if L[a + '_spike'] or ch:
            spikes.append(f"{NAMES[a]} 10d/1y vol {r:.1f}x"
                          + (' (switched on today)' if ch and L[a + '_spike'] else ' (switched off today)' if ch else '')
                          + (', exposure halved' if L[a + '_spike'] else ''))
    any_spike = any(bool(L[a + '_spike']) for a in M.EQ_LEGS)
    rows.append({'check': 'Volatility trigger (10d vol > 2× 1y)', 'yes': any_spike or changed, 'attention': any_spike or changed,
                 'detail': '; '.join(spikes) if spikes else
                           ', '.join(f"{NAMES[a]} {L[a + '_vol10'] / L[a + '_vol252']:.1f}x" for a in M.EQ_LEGS)})

    # 6a. credit jump trigger (HY spread >= 0.75 above its 2-month low halves the equity legs)
    if 'hy_trig' in res:
        on, was = bool(L.hy_trig), bool(P.hy_trig)
        lag = d.hy.shift(1)
        low = lag.rolling(M.HY_TRIG['window'], min_periods=1).min().iloc[-1]
        gap = (lag.iloc[-1] - low) * 100
        hy_obs = fred['BAMLH0A0HYM2'].index.max() if 'BAMLH0A0HYM2' in fred else res.date.iloc[-1]
        prov_hy = hy_obs < res.date.iloc[-2]
        rows.append({'check': 'Credit trigger (HY ≥ 75bp over 2-month low)', 'yes': on or on != was,
                     'attention': on != was and not prov_hy,
                     'detail': (f"{'Switched on' if on else 'Switched off'} today: " if on != was else ('On: ' if on else 'Off: '))
                               + f"HY {lag.iloc[-1]:.2f} vs low {low:.2f}, gap {gap:.0f}bp"
                               + (', equities halved' if on else '') + (' (provisional, HY not yet published)' if prov_hy else '')})

    # 6a2. credit healing release (HY >= 50bp below its 3-month high lifts both halvings)
    if 'hy_heal' in res:
        on, was = bool(L.hy_heal), bool(P.hy_heal)
        lag = d.hy.shift(1)
        high = lag.rolling(M.HY_HEAL['window'], min_periods=1).max().iloc[-1]
        gap = (high - lag.iloc[-1]) * 100
        halv = bool(L.hy_trig) or any(bool(L[a + '_spike']) for a in M.EQ_LEGS)
        bites = on != was and (halv or any(bool(P[a + '_spike']) for a in M.EQ_LEGS) or bool(P.hy_trig))
        rows.append({'check': 'Credit healing release (HY ≥ 50bp below 3-month high)', 'yes': on or on != was,
                     'attention': bites,
                     'detail': (f"{'Switched on' if on else 'Switched off'} today: " if on != was else ('On: ' if on else 'Off: '))
                               + f"HY {lag.iloc[-1]:.2f} vs high {high:.2f}, {gap:.0f}bp below"
                               + (', halvings released' if on and halv else '')})

    # 6a3. currency exposure: safe-haven basket vs AUD while the S&P vol spike is on (price data, never provisional)
    if 'fx_on' in res:
        on, was = bool(L.fx_on), bool(P.fx_on)
        sz, lv = M.FX_TRIG['size'], M.LEVERAGE
        legs = f"short 6A {pct(sz * lv)}, long 6J {pct(sz / 3 * lv)}, long 6S {pct(sz / 3 * lv)} of NAV"
        rows.append({'check': 'Currency exposure (follows the S&P volatility trigger)', 'yes': on or on != was, 'attention': on != was,
                     'detail': (f"Switched {'on' if on else 'off'} today: " if on != was else ('On: ' if on else 'Off: '))
                               + (legs + (' from next session' if on != was else '') if on else
                                  ('close the currency legs at next session' if on != was else 'no currency positions'))})

    # 6b. WTI gate (Compass inflation flag): matters for the targets only in Inflation
    if 'gate' in res:
        g_now, g_prev = bool(L.gate), bool(P.gate)
        flip = g_now != g_prev
        bites = flip and L.regime == 'Inflation'
        rows.append({'check': 'Inflation trigger (Compass) changed', 'yes': flip, 'attention': bites,
                     'detail': (f"Turned {'on' if g_now else 'off'}: "
                                + ('in Inflation, so WTI and XLU ' + ('back in (24/24/12/20/20)' if g_now else 'out, 64/16/20') + ' from next session'
                                   if L.regime == 'Inflation' else f'no effect while in {L.regime}')) if flip else
                               f"{'On' if g_now else 'Off'}: in Inflation WTI and XLU " + ('held' if g_now else 'out (64/16/20)')
                               + ('' if L.regime == 'Inflation' else f'; no effect in {L.regime}')})

    # 7. target weights changed (shown at the levered size, % of NAV)
    keys = M.LIVE_ASSETS + ['cash']
    lev = M.LEVERAGE
    new = np.array([L['tw_' + a] for a in keys]); old = np.array([P['tw_' + a] for a in keys])
    moved = [i for i in range(len(keys)) if abs(new[i] - old[i]) > 0.0005 and keys[i] != 'cash']
    detail = ', '.join(f"{NAMES[keys[i]]} {pct(old[i] * lev)} → {pct(new[i] * lev)}" for i in moved)
    rows.append({'check': f'Target weights changed (at {lev}x, % of NAV)', 'yes': bool(moved), 'attention': bool(moved),
                 'detail': detail})

    # 8. drift reminder, always shown
    rows.append({'check': 'Drift check (manual)', 'yes': None, 'attention': False,
                 'detail': 'Compare your positions with targets; trade a leg only if it is more than 5–10% of NAV off target.'})

    fx_sw = 'fx_on' in res and bool(L.fx_on) != bool(P.fx_on)
    fx_txt = (('open currency legs (short 6A, long 6J, 6S)' if bool(L.fx_on) else 'close currency legs') if fx_sw else '')
    todo = ', '.join(x for x in (detail, fx_txt) if x)
    verdict = f'Trade at next session: {todo}' if todo else 'No action today'
    if p_reg or p_ty:                          # say what is still waiting on data
        verdict += f" · {'regime and 10Y' if p_reg and p_ty else 'regime' if p_reg else '10Y'} signals {note('regime' if p_reg else 'ty')}"
    rows.insert(1, {'check': 'Signals final', 'yes': not (p_reg or p_ty), 'attention': False,
                    'detail': ('Regime' + (' and 10Y' if p_ty else '') + ' signals ' + note('regime')
                               + '; confirmations wait for it') if p_reg else
                              ('10Y signal ' + note('ty') + '; confirmations wait for it') if p_ty else
                              'All signal inputs published'})
    sizing = {a: {'code': c, 'notional': round(float((zn_price(d.dgs10.iloc[-1]) if a == 'ty' else d[a].iloc[-1]) * m), 2),
                  'w': round(float(L['tw_' + a]), 4)} for a, (c, m) in CONTRACTS.items()}
    if 'fx_on' in res:                             # currency exposure legs (CME: 6A AUD 100k, 6J JPY 12.5m, 6S CHF 125k)
        on, sz = bool(L.fx_on), M.FX_TRIG['size']
        for k, code, nm, w, notl in (('fx_aud', '6A', 'AUD (short)', -sz, 100000 / d.aud.iloc[-1]),
                                     ('fx_jpy', '6J', 'JPY', sz / 3, 12.5e6 * d.jpy.iloc[-1] / 100),
                                     ('fx_chf', '6S', 'CHF', sz / 3, 125000 * d.chf.iloc[-1])):
            sizing[k] = {'code': code, 'name': nm, 'notional': round(float(notl), 2), 'w': round(w if on else 0.0, 4)}
    return {'asof': asof, 'verdict': verdict, 'rows': rows, 'leverage': lev, 'sizing': sizing}
