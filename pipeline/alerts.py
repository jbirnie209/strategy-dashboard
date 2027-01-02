"""Compare the previous and new site/data.json and describe notable changes, for phone alerts.

Usage: python alerts.py prev.json new.json out.md
Writes out.md (first line = title) only when something changed; prints the title.
Notable: confirmed regime change, a new raw regime signal starting its confirmation count,
a change in target allocation, an equity volatility trigger switching on/off, the credit jump trigger switching on/off (final data only),
the WTI gate flipping while in Inflation (a flip in other regimes changes nothing and is not alerted).
"""
import json, sys

URL = 'https://jbirnie209.github.io/strategy-dashboard/'
NAMES = ['S&P', 'Russell', 'Nasdaq', 'XLU', '10Y', 'Gold', 'WTI', 'Cash']
EQ = {'spx': 'S&P 500', 'r2k': 'Russell 2000', 'ndx': 'Nasdaq 100'}


def mix(w):
    return ' · '.join(f'{n} {x:.0%}' for n, x in zip(NAMES, w) if x > 0.0005) or 'none'


def main(prev_path, new_path, out_path):
    try:
        old = json.load(open(prev_path))['pulse']
    except (OSError, ValueError, KeyError):
        print('no previous data, nothing to compare')
        return
    new = json.load(open(new_path))['pulse']
    items, title = [], None
    if new['regime'] != old['regime']:
        title = f"Regime change: {old['regime']} → {new['regime']}"
        items.append(f"**Regime confirmed: {new['regime']}** (was {old['regime']}).")
    pn, po = new.get('pending'), old.get('pending')
    # no alerts on provisional signals (inputs carried forward until FRED/Treasury publish); compare with the last
    # final reading instead, so a signal alerts once its data is in
    if pn and pn.get('provisional'):
        pn = None
    if po and po.get('provisional'):
        po = None
    if pn and (not po or po['regime'] != pn['regime']):
        title = title or f"Regime signal: {pn['regime']} (day {pn['days']} of {pn['needed']})"
        items.append(f"Raw signal now reads **{pn['regime']}**: day {pn['days']} of {pn['needed']} needed to confirm.")
    elif po and not pn and new['regime'] == old['regime'] and not new.get('pending'):
        title = title or f"{po['regime']} signal faded"
        items.append(f"The {po['regime']} signal faded before confirming; regime stays {new['regime']}.")
    # (a different length means the asset list itself changed, e.g. the Nasdaq added 20 Dec 2026: not an allocation change)
    if len(new['target']) == len(old.get('target', [])) and any(abs(a - b) > 0.005 for a, b in zip(new['target'], old['target'])):
        title = title or 'Allocation change'
        items.append(f"**Target allocation:** {mix(new['target'])} (was {mix(old['target'])}). "
                     f"Trades at the next close.")
    hn, ho = new.get('hytrig') or {}, old.get('hytrig') or {}
    if 'on' in hn and 'on' in ho and hn['on'] != ho['on'] and not hn.get('provisional'):
        title = title or f"Credit trigger {'on' if hn['on'] else 'off'}"
        items.append(f"HY spread {hn['hy']:.2f} vs 2-month low {hn['low']:.2f} (gap {hn['gap'] * 100:.0f}bp vs 75bp): "
                     + ('**equity legs halved**.' if hn['on'] else 'trigger off, equity legs back to their trend sizing.'))
    en, eo = hn.get('heal') or {}, ho.get('heal') or {}
    if 'on' in en and 'on' in eo and en['on'] != eo['on'] and not hn.get('provisional') and (en.get('overrides') or eo.get('overrides')):
        title = title or f"Credit healing release {'on' if en['on'] else 'off'}"
        items.append(f"HY spread {hn['hy']:.2f} is {en['gap'] * 100:.0f}bp below its 3-month high {en['high']:.2f}: "
                     + ('**equity halvings released**.' if en['on'] else 'release off, equity halvings apply again.'))
    fn, fo = new.get('fxtrig') or {}, old.get('fxtrig') or {}
    if 'on' in fn and 'on' in fo and fn['on'] != fo['on']:
        title = title or f"Currency exposure {'on' if fn['on'] else 'off'}"
        legs = ', '.join(f"{l['side']} {l['code']} {abs(l['w']):.0%}" for l in fn['legs'])
        items.append(('S&P volatility trigger on: **open the currency legs** at the next session: ' + legs + ' of NAV.')
                     if fn['on'] else 'S&P volatility trigger off: **close the currency legs** (6A, 6J, 6S) at the next session.')
    gn, go = new.get('gate') or {}, old.get('gate') or {}
    if 'on' in gn and 'on' in go and gn['on'] != go['on'] and new['regime'] == 'Inflation':
        title = title or f"Inflation trigger {'on' if gn['on'] else 'off'}"
        items.append(f"Compass inflation flag turned **{'on' if gn['on'] else 'off'}**: in Inflation, WTI "
                     + ('and XLU are held again (S&P 24 / XLU 24 / Nasdaq 12 / gold 20 / WTI 20).' if gn['on'] else 'and XLU are out and the mix is 64/16/20.'))
    eq_n, eq_o = new.get('risk', {}).get('eq', {}), old.get('risk', {}).get('eq', {})
    for k, e in eq_n.items():
        was = eq_o.get(k, {}).get('spike')
        if was is not None and e['spike'] != was:
            title = title or f"{EQ[k]} volatility trigger {'on' if e['spike'] else 'off'}"
            items.append(f"{EQ[k]} 10-day vol {e['vol10']:.1%} vs trigger {e['trigger']:.1%}: "
                         f"volatility trigger {'on, exposure halved' if e['spike'] else 'off'}.")
    if not items:
        print('no notable change')
        return
    body = '\n'.join(f'- {x}' for x in items)
    body += f"\n\nData to {new['asof']}. [Open the dashboard]({URL})"
    open(out_path, 'w').write(title + '\n' + body + '\n')
    print(title)


if __name__ == '__main__':
    main(*sys.argv[1:4])
