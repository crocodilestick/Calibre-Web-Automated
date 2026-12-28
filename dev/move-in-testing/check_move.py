# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Moves a dump into a fresh CWA through its API and compares everything with what is there.
check_move.py CWA_URL DUMP WANT.json SOURCE_FOLDERS(host, comma separated) CWA_LIBRARY(host) CWA_CONFIG(host)"""
import calendar, collections, hashlib, html, json, os, re, sqlite3, sys, time, zipfile
import requests
U, DUMP, WANT, SRC, LIB, CONF = sys.argv[1:7]; W = json.load(open(WANT)); fails = []
def ok(what, good, more=''):
    print(('PASS ' if good else 'FAIL ') + what, '' if good and len(str(more)) > 60 else str(more)[:600]); good or fails.append(what)
def session(u, p):
    s = requests.Session(); s.headers['X-CSRFToken'] = s.get(U + '/api/v1/auth/csrf').json()['csrf_token']
    r = s.post(U + '/api/v1/auth/login', json={'username': u, 'password': p}); s.ok = r.ok
    s.headers['X-CSRFToken'] = s.get(U + '/api/v1/auth/csrf').json()['csrf_token']; return s
M = U + '/api/v1/admin/move-in'; A = session('admin', 'admin123'); ok('admin signs in', A.ok)
def move():
    r = A.post(M, files={'file': open(DUMP, 'rb')}); ok('dump is read', r.ok, r.text[:300] if not r.ok else r.json()['holds'])
    if not r.ok: sys.exit(1)
    people = r.json()['people']; t = time.time(); r = A.post(M + '/check', json={'folder': '/cwa-move'}); k = r.json(); print('check %.1fs' % (time.time() - t), {x: k.get(x) for x in ('books', 'new', 'known', 'missing', 'covers', 'covers_found', 'spare_files')}, k.get('missing_files'))
    t = time.time(); r = A.post(M + '/start', json={'folder': '/cwa-move', 'people': {p['id']: {'account': p['account']} for p in people}}); ok('starts', r.ok, r.text[:200])
    while True:
        d = A.get(M).json()
        if d['phase'] in ('done', 'failed'): break
        time.sleep(1)
    print('move took %.0fs' % (time.time() - t)); ok('move done', d['phase'] == 'done', d['error']); r = d['report'] or {}
    print({x: v for x, v in r.items() if isinstance(v, int)}, r.get('left_out')); print([x for x in r.get('listed', [])][:15]); return r
move()
plain = lambda cfi: re.sub(r'\[[^\]]*\]', '', cfi or '')     # without element ids, which not every app writes
sha = lambda p: hashlib.sha256(open(p, 'rb').read()).hexdigest()
src = collections.defaultdict(list)
for root in SRC.split(','):
    for d, _, fs in os.walk(root):
        for f in fs: src[f].append(os.path.join(d, f)); src[os.path.basename(d)].append(os.path.join(d, f))   # an audiobook folder
db = sqlite3.connect('file:%s/metadata.db?mode=ro' % LIB, uri=True)
have = collections.defaultdict(list)
for i, p, n, f in db.execute("select b.id, b.path, d.name, d.format from data d join books b on b.id = d.book"): have[sha(os.path.join(LIB, p, n + '.' + f.lower()))].append(i)
def inside(path):
    """The title in an EPUB, for a book the old app could not read; without one the file's name counts."""
    name = os.path.splitext(os.path.basename(path))[0]
    try:
        with zipfile.ZipFile(path) as z:
            opf = re.search(r'full-path="([^"]+)"', z.read('META-INF/container.xml').decode()).group(1)
            return html.unescape(re.search(r'<dc:title[^>]*>(.*?)</dc:title>', z.read(opf).decode('utf-8', 'replace'), re.S).group(1)).strip() or name
    except Exception: return name
for b in W['books']: b['title'] = b['title'] or inside(next(p for f in b['files'] for p in src[f]))
ids, lost, changed = {}, [], []; titles = dict(db.execute('select id, title from books'))
for b in W['books']:
    for f in b['files']:
        for p in src.get(f, []):
            for i in have.get(sha(p), []):
                ids.setdefault(b['id'], i)
                if titles[i] == b['title']: ids[b['id']] = i
    if b['id'] not in ids: lost.append((b['title'], b['files']))
    elif titles[ids[b['id']]] != b['title']: changed.append((b['title'], titles[ids[b['id']]]))
ok('every book is here with a file identical to the byte', not lost, lost[:5]); ok('titles as there, edited ones too', not changed, changed[:5])
kepub = [p for f, ps in src.items() if f.endswith('.epub') for p in ps if os.path.isfile(p[:-5] + '.kepub')]; gone = [p for p in kepub if sha(p[:-5] + '.kepub') not in have]
ok(f'{len(kepub)} KEPUBs beside EPUBs', not gone, gone[:5])
ok('no more books than there', len(titles) == len(W['books']), (len(titles), len(W['books']))); ok('database intact', db.execute('pragma integrity_check').fetchone()[0] == 'ok')
mia, leo = session('mia', 'Mia#12345'), session('leo', 'Leo#12345'); ok('old passwords work', mia.ok and leo.ok); ok('a wrong one does not', not session('mia', 'x').ok)
who = {'mia': mia, 'leo': leo}; wrong = []; slow = 0
for key, (cfi, share) in W['place'].items():
    n, b = key.split(':'); i = ids.get(int(b)); r = who[n].get(U + f'/api/v1/books/{i}/reader?format=EPUB'); st = r.json().get('start', {}) if r.ok else {}
    if plain(st.get('cfi')) != plain(cfi): wrong.append((key, i, cfi, st))
ok(f"{len(W['place'])} reading places", not wrong, wrong[:3])
off = []
for b, chapter in W.get('kobo', {}).items():
    st = (mia.get(U + f'/api/v1/books/{ids.get(int(b))}/reader?format=EPUB').json() or {}).get('start') or {}
    if not (st.get('cfi') or '').startswith(chapter + '!'): off.append((b, chapter, st))
ok(f"{len(W.get('kobo', {}))} places from a Kobo, in the right chapter", not off, off)
app = sqlite3.connect('file:%s/app.db?mode=ro' % CONF, uri=True); uid = dict(app.execute('select name, id from user'))
read = {b for b, in app.execute('select book_id from book_read_link where user_id=? and read_status=1', (uid['mia'],))}
ok(f"{len(W['read'])} finished books", {ids.get(b) for b in W['read']} == read, (len(read)))
got = {(b, plain(c)): (t, n) for b, c, t, n in app.execute('select book_id, cfi, text, note from reader_annotation where kind=\'highlight\' and user_id=?', (uid['mia'],))}
ok(f"{len(W['marks'])} highlights", all(got.get((ids.get(b), plain(c))) == (t, n or '') for b, c, t, n in W['marks']), len(got))
rated = dict(app.execute('select book_id, rating from reader_review where user_id=? and rating is not null and shared=0', (uid['mia'],))); ok(f"{len(W['rate'])} ratings, private", rated == {ids.get(int(b)): v for b, v in W['rate'].items()}, rated)
if W.get('bookmarks'):
    got = {(b, plain(c), t) for b, c, t in app.execute("select book_id, cfi, text from reader_annotation where kind='bookmark' and user_id=?", (uid['mia'],))}
    ok(f"{len(W['bookmarks'])} bookmarks", got == {(ids.get(b), plain(c), t) for b, c, t in W['bookmarks']}, sorted(got)[:3])
if W.get('sessions'):
    epoch = lambda t: calendar.timegm(time.strptime(t[:19], '%Y-%m-%d %H:%M:%S')); got = sorted((b, s, epoch(t), n) for b, s, t, n in app.execute('select book_id, source, started, seconds from reading_session where user_id=?', (uid['mia'],)))
    ok(f"{len(W['sessions'])} reading sessions", got == sorted((ids.get(b), s, t, n) for b, s, t, n in W['sessions']), got[:3])
if W.get('goal'): goal = mia.get(U + '/api/v1/reading-stats').json().get('goal', {}); ok('yearly goal', goal.get('books') == W['goal'], goal)
for s, bs in W['shelf'].items():
    on = [b for b, in app.execute('select l.book_id from book_shelf_link l join shelf s on s.id=l.shelf where s.name=? and s.user_id=?', (s, uid['mia']))]; ok(f'shelf {s}', set(on) == {ids.get(b) for b in bs}, on)
broken = []
for i, c in db.execute('select id, has_cover from books'):
    if c and (lambda r: not r.ok or 'image' not in r.headers.get('content-type', ''))(A.get(U + f'/cover/{i}/sm')): broken.append(i)
print('books without a cover:', db.execute('select count(*) from books where not has_cover').fetchone()[0], '; covers that do not load:', len(broken), broken[:5])
ok('OPDS with the old password', requests.get(U + '/opds', auth=('leo', 'Leo#12345')).ok)
count = lambda: [app.execute('select count(*) from ' + t).fetchone()[0] for t in ('user', 'shelf', 'book_shelf_link', 'bookmark', 'book_read_link', 'reader_annotation', 'reader_review', 'library_book', *(['reading_session'] if W.get('sessions') else []))] + [db.execute('select count(*) from ' + t).fetchone()[0] for t in ('books', 'data')]
before = count(); r = move(); ok('a second move changes nothing', count() == before, (before, count())); A.delete(M)
json.dump({'ids': ids}, open(WANT + '.ids', 'w')); print('\nFAILED:' if fails else '\nALL PASS', fails or '')
