"""Write site/layout.js from a layout saved with the dashboard's "Set as default" button.

The layout arrives through a public endpoint (the Cloudflare Worker), so it is checked strictly:
only known cards and sections, colour values that are hex colours or numbers, and nothing else.
Usage: python pipeline/layout.py '<json>'
"""
import json, re, sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / 'site'
HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
NUM = re.compile(r'^(0(\.\d{1,3})?|1(\.0{1,3})?)$')
VAR = re.compile(r'^--[a-z0-9-]{1,20}$')


def check(raw):
    html = (SITE / 'index.html').read_text()
    blocks = set(re.findall(r'data-block="([^"]+)"', html))
    cards = re.findall(r'<section[^>]*id="([^"]+)"[^>]*data-card=', html)
    if len(raw) > 8000:
        raise ValueError('layout too large')
    cfg = json.loads(raw)
    if not isinstance(cfg, dict) or set(cfg) - {'colors', 'blocks', 'cards'}:
        raise ValueError('unknown top-level keys')
    out = {}
    cols = cfg.get('colors', {})
    if not isinstance(cols, dict) or set(cols) - {'sand', 'navy'}:
        raise ValueError('bad colors')
    out['colors'] = {}
    for th, kv in cols.items():
        if not isinstance(kv, dict) or len(kv) > 40:
            raise ValueError('bad colors')
        for k, v in kv.items():
            if not (VAR.match(k) and isinstance(v, str) and (HEX.match(v) or NUM.match(v))):
                raise ValueError(f'bad colour {k}')
        out['colors'][th] = kv
    bl = cfg.get('blocks', {})
    if not isinstance(bl, dict) or set(bl) - blocks or not all(isinstance(v, bool) for v in bl.values()):
        raise ValueError('bad blocks')
    out['blocks'] = bl
    cs = cfg.get('cards')
    if cs is not None:
        if not isinstance(cs, list) or len(cs) > len(cards):
            raise ValueError('bad cards')
        seen = set()
        for c in cs:
            if (not isinstance(c, dict) or set(c) != {'id', 'show', 'wide'} or c['id'] not in cards or c['id'] in seen
                    or not isinstance(c['show'], bool) or not isinstance(c['wide'], bool)):
                raise ValueError('bad card entry')
            seen.add(c['id'])
        out['cards'] = cs
    return out


def write(cfg):
    p = SITE / 'layout.js'
    s = p.read_text()
    new, n = re.subn(r'window\.DEFAULT_CUSTOM = .*?;\n', lambda m: f'window.DEFAULT_CUSTOM = {json.dumps(cfg)};\n', s, count=1, flags=re.S)
    if n != 1:
        raise ValueError('DEFAULT_CUSTOM line not found')
    p.write_text(new)


if __name__ == '__main__':
    write(check(sys.argv[1]))
    print('layout.js updated')
