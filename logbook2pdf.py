#!/usr/bin/env python3
"""logbook2pdf - turn airline e-logbook CSV exports into a tiny PDF laid out
like an EASA paper logbook (FCL.050), so entries can be copied by hand.

Supported exports (auto-detected from the header): flylog, smartlogbook,
pilotnotebook. Pure standard library, no dependencies.

Size tricks: standard-14 fonts (nothing embedded), the page grid and headers
drawn once as a shared Form XObject, relative text positioning, all
dictionaries packed into one compressed object stream, compressed xref
stream, no metadata. If the optional `zopfli` package is installed it is
used instead of zlib for a few % more.
"""
import argparse, csv, json, os, re, sys, zlib
from datetime import datetime

try:
    import zopfli.zlib as _zz
    def deflate(b): return _zz.compress(bytes(b))
except ImportError:
    def deflate(b): return zlib.compress(bytes(b), 9)

# --------------------------------------------------------------- input formats
FORMATS = {
    'flylog': (('DURATION_BLOCK', 'TIME_BLOCK_START'), dict(
        date='DATE', dep='DEPARTURE_AIRPORT', arr='ARRIVAL_AIRPORT',
        out='TIME_BLOCK_START', inn='TIME_BLOCK_END', total='DURATION_BLOCK',
        toff='TIME_TAKEOFF', ldg='TIME_LANDING', type='AIRCRAFT_TYPE',
        reg='AIRCRAFT_REGISTRATION', to_d='TAKEOFFS_DAY', to_n='TAKEOFFS_NIGHT',
        ld_d='LDGS_DAY', ld_n='LDGS_NIGHT', ifr='DURATION_IFR',
        mp='DURATION_MULTI_PILOT', pic='DURATION_PIC', cop='DURATION_SIC',
        pic_name='NAME_PIC', fo_name='NAME_COPILOT', flight='FLIGHT_NUMBER',
        remarks='REMARKS', sim='DURATION_SIMULATOR', sim_type='SIMULATOR_TYPE')),
    'smartlogbook': (('Total (hh:mm)', 'Departed (zulu)'), dict(
        date='Date (yyyy-mm-dd)', dep='From', arr='To', total='Total (hh:mm)',
        flight='Flight #', reg='Aircraft', type='Aircraft Model',
        out='Departed (zulu)', inn='Arrived (zulu)', toff='Takeoff Time (zulu)',
        ldg='Landing Time (zulu)', to_d='Takeoffs (day)', to_n='Takeoffs (night)',
        ld_d='Landings (day)', ld_n='Landings (night)', night='Night (duration)',
        pic_name='PIC/Captain (crew)', fo_name='FO/Copilot (crew)',
        remarks='Remarks', sim='Simulator')),
    'pilotnotebook': (('total_time', 'asPicus'), dict(
        date='dte', dep='departure', out='atd', arr='arrival', inn='ata',
        type='ac_type', reg='registration', total='total_time',
        pic_name='pic_name', to_d='to_day', to_n='to_night', ld_d='ldg_day',
        ld_n='ldg_night', night='night', ifr='ifr', pic='pic', cop='copilot',
        dual='dual', instr='fi', sim_date='sim_dte', sim_type='sim_type',
        sim='sim_time', remarks='remarks', flight='number', toff='takeoff',
        ldg='landing', picus='asPicus')),
}
TIME_F = ('total', 'mp', 'ifr', 'night', 'pic', 'cop', 'dual', 'instr', 'sim')
INT_F = ('to_d', 'to_n', 'ld_d', 'ld_n')
TOT_K = ('se', 'me', 'mp', 'total', 'ld_d', 'ld_n', 'night', 'ifr',
         'pic', 'cop', 'dual', 'instr', 'sim')
COUNT_K = ('ld_d', 'ld_n')


def hm(s):
    """'1:13' / '01:13' / '1.5' (decimal hours) -> minutes; '' -> None."""
    s = s.strip()
    if not s:
        return None
    try:
        if ':' in s:
            h, m = s.split(':')[:2]
            return int(h) * 60 + int(m)
        return round(float(s.replace(',', '.')) * 60)
    except ValueError:
        return None


def toint(s):
    try:
        return int(s) if s.strip() else None
    except ValueError:
        return None


def load(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        hdr = {h.strip() for h in rd.fieldnames or ()}
        for fmt, (sig, cmap) in FORMATS.items():
            if all(s in hdr for s in sig):
                break
        else:
            sys.exit(f'{path}: unrecognised CSV format (supported: {", ".join(FORMATS)})')
        recs = []
        for row in rd:
            row = {k.strip(): (v or '').strip() for k, v in row.items() if k}
            if not any(row.values()):
                continue
            r = {k: row.get(c, '') for k, c in cmap.items()}
            for k in TIME_F:
                if k in r:
                    r[k] = hm(r[k])
            for k in INT_F:
                if k in r:
                    r[k] = toint(r[k])
            recs.append(r)
    return fmt, set(cmap), recs


def norm(s):
    return ' '.join(s.lower().split())


def prepare(paths, a):
    recs, warn, fmts = [], [], []
    n_conv = 0
    for p in paths:
        fmt, have, rr = load(p)
        fmts.append(fmt)
        # owner: the only name present on every row (unless --name given)
        owner = norm(a.name) if a.name else None
        if not owner:
            common = None
            for r in rr:
                s = {norm(r.get(k, '')) for k in ('pic_name', 'fo_name')} - {''}
                common = s if common is None else common & s
            if common and len(common) == 1:
                owner = common.pop()
                print(f'{os.path.basename(p)}: detected format {fmt}, logbook owner "{owner.title()}"')
            else:
                print(f'{os.path.basename(p)}: detected format {fmt}')
        else:
            print(f'{os.path.basename(p)}: detected format {fmt}')
        lacks = []
        if 'night' not in have:
            lacks.append('night time')
        if 'ifr' not in have and not a.assume_ifr:
            lacks.append('IFR time (use --assume-ifr)')
        if 'mp' not in have and not a.assume_mp:
            lacks.append('multi-pilot time (use --assume-mp)')
        if lacks:
            warn.append(f'{fmt} export has no {", ".join(lacks)}: those cells are left blank')
        for r in rr:
            t = r.get('total') or 0
            sim = r.get('sim') or 0
            r['fstd'] = not t and sim > 0
            r['incomplete'] = (not r['fstd'] and not r.get('ldg') and
                               all(r.get(k) is None for k in INT_F))
            if 'mp' not in have and a.assume_mp and not r['fstd']:
                r['mp'] = t
            if 'ifr' not in have and a.assume_ifr and not r['fstd']:
                r['ifr'] = t
            if 'pic' not in have and 'cop' not in have and not r['fstd']:
                if owner and norm(r.get('pic_name', '')) == owner:
                    r['pic'] = t
                elif owner and norm(r.get('fo_name', '')) == owner:
                    r['cop'] = t
            if owner and norm(r.get('pic_name', '')) == owner:
                r['pic_name'] = 'SELF'
            picus = r.get('picus', '').lower() in ('x', '1', 'true', 'yes', 'y')
            if picus and a.picus_as_cop and (r.get('date') or '') >= a.picus_as_cop:
                # PF sectors flown as plain co-pilot: time moves to CO-PILOT,
                # takeoffs/landings stay as they are
                r['cop'] = (r.get('cop') or 0) + (r.get('pic') or 0)
                r['pic'] = None
                picus = False
                n_conv += 1
            parts = []
            if a.flight_number and r.get('flight'):
                parts.append(r['flight'])
            if picus:
                parts.append('PICUS')
            if r.get('remarks'):
                parts.append(r['remarks'])
            r['rem'] = ' '.join(parts)
            r['src'] = fmt
            recs.append(r)
    # merge multiple files, drop duplicates, sort chronologically
    # same flight in several files: first file wins, its empty cells are
    # filled from the others (e.g. flylog for MP/IFR + smartlogbook for night)
    seen, out = {}, []
    for r in sorted(recs, key=lambda r: (r.get('date', ''), r.get('out', ''))):
        key = tuple(r.get(k) or '' for k in ('date', 'out', 'sim_date', 'sim_type'))
        if key in seen:
            first = seen[key]
            for k, v in r.items():
                if first.get(k) in (None, '') and v not in (None, ''):
                    first[k] = v
            continue
        seen[key] = r
        out.append(r)
    kept = []
    for r in out:
        if r['incomplete'] and not a.include_incomplete:
            warn.append(f'skipped incomplete flight {r.get("date")} {r.get("dep")}-{r.get("arr")} '
                        f'{r.get("flight", "")} (no takeoff/landing data; --include-incomplete to keep)')
            continue
        kept.append(r)
    if n_conv:
        print(f'{n_conv} PICUS sectors logged as CO-PILOT time')
    for w in warn:
        print('WARNING:', w)
    return kept, sorted(set(fmts))


def rkey(r):
    return (r.get('date') or r.get('sim_date') or '', r.get('out') or '')


def desc(r):
    return f'{rkey(r)[0]} {r.get("dep", "")}-{r.get("arr", "")} {r.get("flight", "")}'.strip()


def find(recs, spec, opt):
    """Index of the first entry matching 'DATE', 'DATE HH:MM', 'FLIGHT' or 'DATE FLIGHT'."""
    d = t = fl = None
    for tok in spec.split():
        m = re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)|(\d\d?)[/.](\d\d?)[/.](\d{4})', tok)
        if m:
            d = tok if m.group(1) else f'{m.group(6)}-{int(m.group(5)):02d}-{int(m.group(4)):02d}'
        elif re.fullmatch(r'\d\d?:\d\d', tok):
            t = tok.zfill(5)
        else:
            fl = tok.upper()
    hits = [i for i, r in enumerate(recs)
            if (d is None or rkey(r)[0] == d)
            and (t is None or (r.get('out') or '').zfill(5) == t)
            and (fl is None or (r.get('flight') or '').replace(' ', '').upper() == fl)]
    if not hits:
        sys.exit(f'{opt} "{spec}": no matching flight in the export')
    i = hits[0] if opt == '--from' else hits[-1]
    if len(hits) > 1 and d is None:
        print(f'{opt} "{spec}": {len(hits)} flights match, using {desc(recs[i])} (add the date to choose)')
    return i


# ------------------------------------------------------------------ totals
def parse_totals(s):
    t = dict.fromkeys(TOT_K, 0)
    if not s:
        return t
    if os.path.isfile(s):
        with open(s) as f:
            t.update(json.load(f))
        return t
    for kv in s.split(','):
        k, _, v = kv.partition('=')
        k = k.strip()
        if k not in t:
            sys.exit(f'unknown totals key "{k}" (valid: {", ".join(TOT_K)})')
        t[k] = int(v) if k in COUNT_K else hm(v) or 0
    return t


def add(t, r):
    for k in TOT_K:
        v = r.get(k)
        if isinstance(v, int):
            t[k] += v


def fhm(m):
    return f'{m // 60}:{m % 60:02d}' if m else ''


def fval(k, v):
    if k in COUNT_K:
        return str(v) if v else ''
    return fhm(v) if isinstance(v, int) else ''


# ---------------------------------------------------------------- font metrics
_HV = [int(x) for x in (
    '278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 '
    '556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 '
    '722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 '
    '556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 '
    '260 334 584').split()]
_HB = [int(x) for x in (
    '278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 '
    '556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 '
    '722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 '
    '556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 '
    '280 389 584').split()]


def tw(s, size, bold=False):
    t = _HB if bold else _HV
    return sum(t[ord(c) - 32] if 32 <= ord(c) < 127 else 556 for c in s) * size / 1000


def num(v):
    s = f'{v:.2f}'.rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def pstr(s):
    b = s.encode('cp1252', 'replace')
    return b'(' + b.replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)') + b')'


class Text:
    """Collects text runs and serialises them with relative Td moves."""
    def __init__(self):
        self.runs = []

    def put(self, x, y, s, size, font=1, align='l', w=0):
        if not s:
            return
        bold = font == 2
        if align == 'c':
            x += (w - tw(s, size, bold)) / 2
        self.runs.append((round(x, 1), round(y, 1), font, size, s))

    def ops(self):
        if not self.runs:
            return b''
        o, lx, ly, cur = [b'BT'], 0.0, 0.0, None
        for x, y, f, size, s in self.runs:
            if (f, size) != cur:
                o.append(f'/F{f} {num(size)} Tf'.encode())
                cur = (f, size)
            o.append(f'{num(x - lx)} {num(y - ly)} Td'.encode() + pstr(s) + b'Tj')
            lx, ly = x, y
        o.append(b'ET')
        return b'\n'.join(o) + b'\n'


# ------------------------------------------------------------------- layout
# key, width, group, subheader, align
COLS = [
    ('date', 34, 'DATE', '', 'c'),
    ('dep', 30, 'DEPARTURE', 'PLACE', 'c'), ('out', 26, 'DEPARTURE', 'TIME', 'c'),
    ('arr', 30, 'ARRIVAL', 'PLACE', 'c'), ('inn', 26, 'ARRIVAL', 'TIME', 'c'),
    ('type', 30, 'AIRCRAFT', 'TYPE', 'c'), ('reg', 34, 'AIRCRAFT', 'REG.', 'c'),
    ('se', 22, 'SINGLE PILOT TIME', 'SE', 'c'), ('me', 22, 'SINGLE PILOT TIME', 'ME', 'c'),
    ('mp', 28, 'MULTI PILOT TIME', '', 'c'),
    ('total', 30, 'TOTAL TIME OF FLIGHT', '', 'c'),
    ('pic_name', 88, 'NAME PIC', '', 'l'),
    ('ld_d', 18, 'LANDINGS', 'DAY', 'c'), ('ld_n', 18, 'LANDINGS', 'NIGHT', 'c'),
    ('night', 26, 'OPERATIONAL CONDITION TIME', 'NIGHT', 'c'),
    ('ifr', 26, 'OPERATIONAL CONDITION TIME', 'IFR', 'c'),
    ('pic', 26, 'PILOT FUNCTION TIME', 'PIC', 'c'), ('cop', 26, 'PILOT FUNCTION TIME', 'CO-PILOT', 'c'),
    ('dual', 26, 'PILOT FUNCTION TIME', 'DUAL', 'c'), ('instr', 26, 'PILOT FUNCTION TIME', 'INSTR.', 'c'),
    ('sim_date', 34, 'FSTD SESSION', 'DATE', 'c'), ('sim_type', 30, 'FSTD SESSION', 'TYPE', 'c'),
    ('sim', 26, 'FSTD SESSION', 'TIME', 'c'),
    ('rem', 0, 'REMARKS AND ENDORSEMENTS', '', 'l'),
]
LABEL_COLS = 7  # date..reg are merged in the totals rows
PAPER = {'a4': (842, 595), 'letter': (792, 612)}


def wrap(s, w, h, size=5.5, bold=True):
    while size > 3:
        lines, cur = [], ''
        ok = True
        for word in s.split():
            if tw(word, size, bold) > w:
                ok = False
                break
            t = f'{cur} {word}'.strip()
            if tw(t, size, bold) <= w:
                cur = t
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        if ok and len(lines) * size * 1.15 <= h:
            return lines, size
        size -= 0.25
    return [s], size


def fit(s, w, size, minsize=5.0):
    while tw(s, size) > w and size > minsize:
        size -= 0.25
    while s and tw(s, size) > w:
        s = s[:-1]
    return s, size


class Layout:
    def __init__(self, paper, rows):
        self.PW, self.PH = PAPER[paper]
        M = 18
        self.x0, self.yb = M, M
        tw_ = self.PW - 2 * M
        fixed = sum(c[1] for c in COLS)
        self.widths = [c[1] or (tw_ - fixed) for c in COLS]
        self.xs = [M]
        for w in self.widths:
            self.xs.append(self.xs[-1] + w)
        self.x1 = self.xs[-1]
        self.y0 = self.PH - M - 12
        self.h1, self.h2 = 21, 10
        self.hy = self.y0 - self.h1 - self.h2
        self.rows = rows
        self.rh = (self.hy - self.yb) / (rows + 3)
        self.ty = self.hy - rows * self.rh  # top of totals block
        self.fs = min(8.0, round(self.rh * 0.5 * 4) / 4)

    def groups(self):
        g, i = [], 0
        while i < len(COLS):
            j = i
            while j + 1 < len(COLS) and COLS[j + 1][2] == COLS[i][2]:
                j += 1
            g.append((i, j))
            i = j + 1
        return g

    def template(self):
        L, o = self, []
        X0, X1, W = L.x0, L.x1, L.x1 - L.x0
        o.append(f'0.9 g {num(X0)} {num(L.hy)} {num(W)} {num(L.y0 - L.hy)} re '
                 f'{num(X0)} {num(L.yb)} {num(W)} {num(L.ty - L.yb)} re f 0 g')
        thin = []
        for i in range(1, L.rows + 3):  # row separators
            if i == L.rows:
                continue
            y = L.hy - i * L.rh
            thin.append(f'{num(X0)} {num(y)} m {num(X1)} {num(y)} l')
        for a, b in L.groups():  # line under multi-column group titles
            if b > a:
                y = L.y0 - L.h1
                thin.append(f'{num(L.xs[a])} {num(y)} m {num(L.xs[b + 1])} {num(y)} l')
        gstart = {a for a, _ in L.groups()}
        for k in range(1, len(COLS)):
            top = L.y0 if k in gstart else L.y0 - L.h1
            bot = L.ty if k < LABEL_COLS else L.yb
            thin.append(f'{num(L.xs[k])} {num(top)} m {num(L.xs[k])} {num(bot)} l')
        o.append('0.3 w ' + ' '.join(thin) + ' S')
        o.append(f'0.9 w {num(X0)} {num(L.yb)} {num(W)} {num(L.y0 - L.yb)} re '
                 f'{num(X0)} {num(L.hy)} m {num(X1)} {num(L.hy)} l '
                 f'{num(X0)} {num(L.ty)} m {num(X1)} {num(L.ty)} l S')
        t = Text()
        for a, b in L.groups():
            label = COLS[a][2]
            multi = b > a or COLS[a][3]
            h = L.h1 if multi else L.h1 + L.h2
            w = L.xs[b + 1] - L.xs[a]
            lines, size = wrap(label, w - 2, h - 2)
            lh = size * 1.15
            ytop = L.y0 - (h - len(lines) * lh) / 2
            for n, ln in enumerate(lines):
                t.put(L.xs[a], ytop - (n + 1) * lh + size * 0.25, ln, size, 2, 'c', w)
            if multi:
                for k in range(a, b + 1):
                    s, size = fit(COLS[k][3], L.widths[k] - 2, 5.5)
                    t.put(L.xs[k], L.hy + 3.3, s, size, 2, 'c', L.widths[k])
        for i in range(L.rows):  # paper line numbers in the left margin
            n_ = str(i + 1)
            t.put(X0 - 1.5 - tw(n_, 5), L.hy - i * L.rh - L.rh / 2 - 1.7, n_, 5)
        for i, s in enumerate(('TOTAL THIS PAGE', 'TOTAL FROM PREVIOUS PAGES', 'TOTAL TIME')):
            y = L.ty - i * L.rh - L.rh / 2 - 2.5
            t.put(X0 + 4, y, s, 7, 2)
        return ('\n'.join(o) + '\n').encode() + t.ops()

    def page(self, title, entries, start, page_tot, prev, datefmt):
        L, t = self, Text()
        t.put(L.x0, L.PH - L.yb - 7, title, 8, 2)
        base = L.fs * 0.35
        for j, r in enumerate(entries, start):
            yc = L.hy - j * L.rh - L.rh / 2 - base
            for k, (key, _, _, _, al) in enumerate(COLS):
                w = L.widths[k]
                v = r.get(key)
                if key in ('date', 'sim_date'):
                    if key == 'date' and r['fstd']:
                        v = ''
                    if key == 'sim_date' and r['fstd']:
                        v = r.get('sim_date') or r.get('date')
                    try:
                        v = datetime.strptime(v, '%Y-%m-%d').strftime(datefmt) if v else ''
                    except ValueError:
                        pass
                elif key == 'sim' and not r['fstd']:
                    v = ''
                elif key in TOT_K:
                    v = fval(key, v)
                v = v or ''
                if not v:
                    continue
                s, size = fit(str(v), w - 3, L.fs)
                if al == 'l':
                    t.put(L.xs[k] + 2, yc, s, size)
                else:
                    t.put(L.xs[k], yc, s, size, 1, 'c', w)
        total = {k: prev[k] + page_tot[k] for k in TOT_K}
        for i, tot in enumerate((page_tot, prev, total)):
            yc = L.ty - i * L.rh - L.rh / 2 - base
            for k, (key, *_) in enumerate(COLS):
                if key in TOT_K:
                    s, size = fit(fval(key, tot[key]), L.widths[k] - 2, L.fs)
                    t.put(L.xs[k], yc, s, size, 2 if i == 2 else 1, 'c', L.widths[k])
        return b'/T Do\n' + t.ops()


# --------------------------------------------------------------- PDF writer
def write_pdf(path, PW, PH, template, contents):
    out = bytearray(b'%PDF-1.5\n%\xe2\xe3\xcf\xd3\n')
    n = len(contents)
    off = {}
    F = b'/Font<</F1 4 0 R/F2 5 0 R>>'

    def stream(num_, extra, data):
        z = deflate(data)
        off[num_] = len(out)
        out.extend(b'%d 0 obj<<%s/Filter/FlateDecode/Length %d>>stream\n' % (num_, extra, len(z)))
        out.extend(z + b'\nendstream\nendobj\n')

    stream(6, b'/Subtype/Form/BBox[0 0 %d %d]/Resources<<%s>>' % (PW, PH, F), template)
    for i, c in enumerate(contents):
        stream(8 + 2 * i, b'', c)
    small = {
        1: b'<</Type/Catalog/Pages 2 0 R>>',
        2: b'<</Type/Pages/Kids[%s]/Count %d/MediaBox[0 0 %d %d]/Resources 3 0 R>>' % (
            b' '.join(b'%d 0 R' % (7 + 2 * i) for i in range(n)), n, PW, PH),
        3: b'<<%s/XObject<</T 6 0 R>>>>' % F,
        4: b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>',
        5: b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold/Encoding/WinAnsiEncoding>>',
    }
    for i in range(n):
        small[7 + 2 * i] = b'<</Type/Page/Parent 2 0 R/Contents %d 0 R>>' % (8 + 2 * i)
    ostm, xref = 7 + 2 * n, 8 + 2 * n
    head, body, idx = [], bytearray(), {}
    for k, (num_, obj) in enumerate(small.items()):
        head.append(b'%d %d' % (num_, len(body)))
        body.extend(obj + b'\n')
        idx[num_] = k
    head = b' '.join(head) + b'\n'
    stream(ostm, b'/Type/ObjStm/N %d/First %d' % (len(small), len(head)), head + body)
    off[xref] = len(out)
    nb = max(1, (off[xref].bit_length() + 7) // 8)
    rows = bytearray()
    for i in range(xref + 1):
        if i in idx:
            rows.extend(bytes([2]) + ostm.to_bytes(nb, 'big') + bytes([idx[i]]))
        elif i in off:
            rows.extend(bytes([1]) + off[i].to_bytes(nb, 'big') + b'\0')
        else:
            rows.extend(bytes(2 + nb))
    stream(xref, b'/Type/XRef/Size %d/W[1 %d 1]/Root 1 0 R' % (xref + 1, nb), rows)
    out.extend(b'startxref\n%d\n%%%%EOF\n' % off[xref])
    with open(path, 'wb') as f:
        f.write(out)
    return len(out)


# --------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('csv', nargs='+', help='one or more exports (formats may be mixed)')
    ap.add_argument('-o', '--output', default='logbook.pdf')
    ap.add_argument('--rows', type=int, default=14, help='lines per page of your paper logbook (default 14)')
    ap.add_argument('--paper', choices=PAPER, default='a4')
    ap.add_argument('--name', help='your name as it appears in the export (auto-detected if omitted)')
    ap.add_argument('--assume-mp', action='store_true', help='log block time as multi-pilot when the export lacks it')
    ap.add_argument('--assume-ifr', action='store_true', help='log block time as IFR when the export lacks it')
    ap.add_argument('--no-flight-number', dest='flight_number', action='store_false',
                    help='do not put the flight number in remarks')
    ap.add_argument('--include-incomplete', action='store_true',
                    help='keep flights without takeoff/landing data (e.g. not flown yet)')
    ap.add_argument('--picus-as-copilot', dest='picus_as_cop', nargs='?', const='0000-00-00',
                    metavar='FROM_DATE', help='log sectors marked PICUS as CO-PILOT time (landings unchanged); '
                    'optionally only from FROM_DATE (yyyy-mm-dd) on')
    ap.add_argument('--date-format', default='%d/%m/%y')
    ap.add_argument('--state', help='JSON file: read to continue where the last run stopped, then updated')
    ap.add_argument('--prev', help='totals from previous pages, e.g. "total=1234:56,mp=1200:00,ld_d=150" or a JSON file')
    ap.add_argument('--page-prev', help='totals of the lines already written on the current paper page '
                    '(same syntax; normally computed automatically, see --start-line)')
    ap.add_argument('--start-line', type=int, help='paper logbook line (1 = first) where the first flight goes; '
                    'lines above are left blank')
    ap.add_argument('--from', dest='first', metavar='FLIGHT',
                    help='first flight to print: "2026-12-07", "2026-12-07 16:25" (off-block), "EN278" '
                    'or "2026-12-07 EN278"')
    ap.add_argument('--to', dest='last', metavar='FLIGHT', help='last flight to print (same syntax as --from)')
    ap.add_argument('--page-no', type=int, help='paper logbook page number of the first page')
    a = ap.parse_args()

    st = {}
    if a.state and os.path.isfile(a.state):
        with open(a.state) as f:
            st = json.load(f)
    prev = parse_totals(a.prev) if a.prev else {**dict.fromkeys(TOT_K, 0), **st.get('prev', {})}
    page_no = a.page_no if a.page_no is not None else st.get('page_no')
    if a.start_line is not None:
        if not 1 <= a.start_line <= a.rows:
            sys.exit(f'--start-line must be between 1 and {a.rows}')
        start = a.start_line - 1
    else:
        start = st.get('row', 0)

    recs, fmts = prepare(a.csv, a)
    i0, i1 = 0, len(recs)
    if a.first:
        i0 = find(recs, a.first, '--from')
    elif st.get('last') and a.prev is None:  # skip what a previous run already printed
        last = tuple(st['last'])
        while i0 < len(recs) and rkey(recs[i0]) <= last:
            i0 += 1
        if i0:
            print(f'{i0} entries already printed in a previous run, skipped')
    if a.last:
        i1 = find(recs, a.last, '--to') + 1
    before, recs = recs[:i0], recs[i0:i1]
    if not recs:
        sys.exit('nothing to print')

    # totals of the lines already written on the current paper page
    if a.page_prev:
        ptot = parse_totals(a.page_prev)
    elif a.start_line is None:
        ptot = {**dict.fromkeys(TOT_K, 0), **st.get('page', {})}
    else:
        ptot = dict.fromkeys(TOT_K, 0)
        if start and len(before) >= start:
            above = before[-start:]
            for r in above:
                add(ptot, r)
            print(f'lines 1-{start} assumed to hold the {start} flights before the first one printed '
                  f'({desc(above[0])} ... {desc(above[-1])}): their times are included in TOTAL THIS PAGE')
        elif start:
            print(f'WARNING: lines 1-{start} are not in the export, so TOTAL THIS PAGE counts only the new '
                  f'lines; pass their totals with --page-prev to fix it')
    L = Layout(a.paper, a.rows)

    # paginate
    pages, i, row0 = [], 0, start
    while i < len(recs):
        take = recs[i:i + a.rows - row0]
        pages.append((row0, take))
        i += len(take)
        row0 = 0
    contents = []
    for p, (row0, take) in enumerate(pages):
        for r in take:
            add(ptot, r)
        d0, d1 = take[0].get('date') or take[0].get('sim_date'), take[-1].get('date') or take[-1].get('sim_date')
        label = f'LOGBOOK PAGE {page_no + p}' if page_no else f'PAGE {p + 1}/{len(pages)}'
        title = f'{label}    {d0} - {d1}    from {"+".join(fmts)}'
        contents.append(L.page(title, take, row0, ptot, prev, a.date_format))
        last_rows = row0 + len(take)
        if p < len(pages) - 1:
            prev = {k: prev[k] + ptot[k] for k in TOT_K}
            ptot = dict.fromkeys(TOT_K, 0)
    size = write_pdf(a.output, L.PW, L.PH, L.template(), contents)
    print(f'{a.output}: {len(recs)} entries, {len(pages)} page(s), {size:,} bytes')

    if a.state:
        if last_rows == a.rows:  # last page is full: next run starts a fresh page
            st = {'prev': {k: prev[k] + ptot[k] for k in TOT_K},
                  'page': dict.fromkeys(TOT_K, 0), 'row': 0,
                  'page_no': page_no + len(pages) if page_no else None}
        else:
            st = {'prev': prev, 'page': ptot, 'row': last_rows,
                  'page_no': page_no + len(pages) - 1 if page_no else None}
        r = recs[-1]
        st['last'] = [r.get('date') or r.get('sim_date') or '', r.get('out') or '']
        with open(a.state, 'w') as f:
            json.dump(st, f, indent=1)
        print(f'state saved to {a.state}')


if __name__ == '__main__':
    main()
