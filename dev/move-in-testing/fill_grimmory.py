# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fills a fresh Grimmory with people and reading data for whatever library it holds.
fill_grimmory.py URL BOOKS_FOLDER_ON_HOST OUT.json [library:path ...]"""
import json, posixpath, random, sys, time, urllib.parse, zipfile
import xml.etree.ElementTree as ET
import requests
B, HOST, OUT = sys.argv[1:4]
LIBS = [a.split(':', 1) for a in sys.argv[4:]] or [['Books', '/books']]
bad = []
def c(s, m, p, quiet=False, **k):
    r = s.request(m, B + p, **k)
    if not r.ok and not quiet:
        bad.append((m, p, r.status_code)); print(m, p, r.status_code, r.text[:160])
    try: return r.json()
    except Exception: return None
def login(u, p):
    s = requests.Session(); r = s.post(B + '/api/v1/auth/login', json={'username': u, 'password': p}); r.raise_for_status()
    s.headers['Authorization'] = 'Bearer ' + r.json()['accessToken']; return s
PW = {'gadmin': 'Admin#12345', 'mia': 'Mia#12345', 'leo': 'Leo#12345'}
r = requests.post(B + '/api/v1/setup', json={'username': 'gadmin', 'password': PW['gadmin'], 'email': 'gadmin@example.org', 'name': 'Old Admin'}); print('setup', r.status_code, r.text[:200])
A = login('gadmin', PW['gadmin'])
libs = [c(A, 'POST', '/api/v1/libraries', json={'name': n, 'paths': [{'path': p}], 'watch': False, 'metadataSource': 'EMBEDDED', 'organizationMode': 'AUTO_DETECT', 'formatPriority': [], 'allowedFormats': []})['id'] for n, p in LIBS]
n = same = 0
while same < 6:
    time.sleep(5); now = len(c(A, 'GET', '/api/v1/books') or []); same = same + 1 if now == n and n else 0; n = now
print('books', n)
for u, name in (('mia', 'Mia Reader'), ('leo', 'Leo Kid')):
    d = dict(username=u, password=PW[u], name=name, email=u + '@example.org', selectedLibraries=libs if u == 'mia' else libs[:1])
    for p in 'Upload Download EditMetadata ManageLibrary EmailBook DeleteBook SyncKoreader SyncKobo AccessOpds Admin ManageMetadataConfig AccessBookdrop AccessLibraryStats AccessUserStats AccessTaskManager ManageGlobalPreferences ManageIcons ManageFonts DemoUser BulkAutoFetchMetadata BulkCustomFetchMetadata BulkEditMetadata BulkRegenerateCover MoveOrganizeFiles BulkLockUnlockMetadata BulkResetBookloreReadProgress BulkResetKoReaderReadProgress BulkResetBookReadStatus'.split():
        d['permission' + p] = p in ('Download', 'BulkResetBookReadStatus', 'SyncKoreader', 'SyncKobo', 'AccessOpds', 'EmailBook') or (u == 'mia' and p in ('Upload', 'EditMetadata'))
    c(A, 'POST', '/api/v1/auth/register', json=d)
mia, leo = login('mia', PW['mia']), login('leo', PW['leo'])
books = sorted(c(A, 'GET', '/api/v1/books'), key=lambda b: b['id'])
files = lambda b: [f for f in [b.get('primaryFile') or b] + (b.get('alternativeFormats') or []) if f.get('id')]
kind = lambda f: f.get('bookType') or f.get('primaryFileType')
name = lambda f: f.get('fileName') or ''

def place(book, f, share):
    """(cfi of a real paragraph about this far in, cfi range, its text, href)"""
    import glob, os
    hit = [p for p in glob.glob(glob.escape(HOST) + '/**/' + glob.escape(name(f)), recursive=True)]
    if not hit: return None
    try:
        with zipfile.ZipFile(hit[0]) as z:
            opf = ET.fromstring(z.read('META-INF/container.xml')).find('.//{*}rootfile').get('full-path')
            tree = ET.fromstring(z.read(opf)); at = [e.tag.rpartition('}')[2] for e in tree if isinstance(e.tag, str)].index('spine')
            refs = tree.find('{*}spine').findall('{*}itemref'); href = {i.get('id'): i.get('href') for i in tree.iter('{http://www.idpf.org/2007/opf}item')}
            for i in range(int(len(refs) * share), len(refs)):
                h = href[refs[i].get('idref')]; doc = z.read(posixpath.normpath(posixpath.join(posixpath.dirname(opf), urllib.parse.unquote(h))))
                root = ET.fromstring(doc); body = root.find('{*}body')
                if body is None: continue
                bi = [e for e in root if isinstance(e.tag, str)].index(body)
                def walk(e, path):
                    for k, x in enumerate([y for y in e if isinstance(y.tag, str)]):
                        q = path + '/%d' % (2 * k + 2)
                        if x.tag.endswith('}p') and x.text and len(x.text.strip()) > 45 and x.text == x.text.lstrip(): return q, x.text
                        r = walk(x, q)
                        if r: return r
                r = walk(body, '/%d' % (2 * bi + 2))
                if r:
                    base = '/%d/%d' % (2 * at + 2, 2 * i + 2)
                    return f'epubcfi({base}!{r[0]}/1:0)', f'epubcfi({base}!{r[0]},/1:0,/1:40)', r[1][:40], h, posixpath.normpath(posixpath.join(posixpath.dirname(opf), urllib.parse.unquote(h)))
    except Exception as ex: print('no place in', name(f), type(ex).__name__)
rnd = random.Random(5); want = {'read': {}, 'place': {}, 'marks': [], 'rate': {}, 'edit': {}, 'shelf': {}, 'kobo': {}}
epubs = [b for b in books if any(kind(f) == 'EPUB' for f in files(b))]
pick = rnd.sample(epubs, min(60, len(epubs) * 3 // 4)); done = pick[:len(pick) // 2]; half = pick[len(pick) // 2:]
if done: c(mia, 'POST', '/api/v1/books/status', json={'bookIds': [b['id'] for b in done], 'status': 'READ'})
want['read'] = [b['id'] for b in done]
for b in half:
    f = next(f for f in files(b) if kind(f) == 'EPUB'); share = rnd.uniform(.2, .8); p = place(b, f, share)
    if not p: continue
    for who, s in (('mia', mia), ('leo', leo)):
        if who == 'leo' and len(want['place']) > 6: continue
        c(s, 'POST', '/api/v1/books/progress', json={'bookId': b['id'], 'fileProgress': {'bookFileId': f['id'], 'positionData': p[0], 'positionHref': p[3], 'progressPercent': round(share * 100, 1)}, 'epubProgress': {'cfi': p[0], 'href': p[3], 'percentage': round(share * 100, 1)}})
        want['place'][f"{who}:{b['id']}"] = [p[0], round(share, 3)]
    note = 'Look at this again' if rnd.random() < .4 else None
    a = c(mia, 'POST', '/api/v1/annotations', json={'bookId': b['id'], 'cfi': p[1], 'text': p[2], 'color': '#38BDF8', 'style': 'highlight', 'note': note, 'chapterTitle': 'A chapter'})
    if a: want['marks'].append([b['id'], p[1], p[2], note])
c(mia, 'POST', '/api/v1/books/status', json={'bookIds': [b['id'] for b in half], 'status': 'READING'})
for i, b in enumerate(done[:12]):
    if c(mia, 'PUT', '/api/v1/books/personal-rating', json={'ids': [b['id']], 'rating': i % 10 + 1}) is not None: want['rate'][b['id']] = i % 10 + 1
if done: c(mia, 'POST', '/api/v1/book-notes', json={'bookId': done[0]['id'], 'title': 'Thoughts', 'content': 'Loved the ending.'})
for b in (books[:5] if len(books) < 12 else rnd.sample(books, 10)):
    full = c(A, 'GET', f"/api/v1/books/{b['id']}") or b; m = full['metadata']; t = (m.get('title') or 'x') + ' (edited there)'
    m.update(title=t, seriesName='Moved series', seriesNumber=2.5, publisher='Real House', categories=['Moved', 'With, comma'])
    if c(A, 'PUT', f"/api/v1/books/{b['id']}/metadata", params={'replaceMode': 'REPLACE_ALL'}, json={'metadata': m, 'clearFlags': {}}): want['edit'][b['id']] = t
# The Kobo shelf appears with the first sync. Then a Kobo reports its place in a book nobody else has open.
token = (c(mia, 'PUT', '/api/v1/kobo-settings/token') or {}).get('token')
c(mia, 'PUT', '/api/v1/kobo-settings', json=dict(c(mia, 'GET', '/api/v1/kobo-settings') or {}, syncEnabled=True)); c(mia, 'GET', f'/api/kobo/{token}/v1/library/sync')
for b in [b for b in epubs if b not in pick][:3]:
    p = place(b, next(f for f in files(b) if kind(f) == 'EPUB'), .5); now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    if p and c(mia, 'PUT', f"/api/kobo/{token}/v1/library/{b['id']}/state", json={'ReadingStates': [{'EntitlementId': str(b['id']), 'Created': now, 'LastModified': now, 'PriorityTimestamp': now, 'StatusInfo': {'LastModified': now, 'Status': 'Reading', 'TimesStartedReading': 1}, 'Statistics': {'LastModified': now}, 'CurrentBookmark': {'LastModified': now, 'ProgressPercent': 40, 'ContentSourceProgressPercent': 50, 'Location': {'Value': 'kobo.1.1', 'Type': 'KoboSpan', 'Source': p[4]}}}]}):
        want['kobo'][b['id']] = p[0].split('!')[0]
sh = c(mia, 'POST', '/api/v1/shelves', json={'name': 'Beach reads', 'publicShelf': False})
kobo = next((s for s in c(mia, 'GET', '/api/v1/shelves') or [] if 'kobo' in s['name'].lower()), None)
for s, bs in ((sh, half[:8]), (kobo, half[:3] + done[:2])):
    if s and bs: c(mia, 'POST', '/api/v1/books/shelves', json={'bookIds': [b['id'] for b in bs], 'shelvesToAssign': [s['id']], 'shelvesToUnassign': []}); want['shelf'][s['name']] = [b['id'] for b in bs]
c(mia, 'PUT', '/api/v1/koreader-users/me', json={'username': 'mia-ko', 'password': 'kosecret'}); c(mia, 'PATCH', '/api/v1/koreader-users/me/sync', params={'enabled': 'true'})
want['books'] = [{'id': b['id'], 'title': (b.get('metadata') or {}).get('title'), 'files': [name(f) for f in files(b)]} for b in sorted(c(A, 'GET', '/api/v1/books'), key=lambda b: b['id'])]
json.dump(want, open(OUT, 'w'), indent=1); print('refused calls', len(bad), {k: len(v) for k, v in want.items()})
