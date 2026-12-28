# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fills a fresh BookOrbit with people and reading data for whatever library it holds. Half of the
places and highlights come in the way KOReader sends them.
fill_bookorbit.py URL SETUP_BOOTSTRAP_TOKEN BOOKS_FOLDER_ON_HOST OUT.json [library:path ...]"""
import collections, hashlib, json, os, random, sys, time
import requests
from epub_place import place
B, TOKEN, HOST, OUT = sys.argv[1:5]; B = B.rstrip('/') + '/api/v1'
LIBS = [a.split(':', 1) for a in sys.argv[5:]] or [['Books', '/books']]
PW = {'oldadmin': 'Admin#12345', 'mia': 'Mia#12345', 'leo': 'Leo#12345'}
bad = []
def c(s, m, p, ok=True, **k):
    for _ in range(8):
        r = s.request(m, B + p, **k)
        if r.status_code != 429: break
        time.sleep(15)      # it lets nobody sign in more than a few times a minute
    if ok and not r.ok: bad.append((m, p, r.status_code)); print(m, p, r.status_code, r.text[:200])
    try: return r.json()
    except ValueError: return None
def login(u):
    s = requests.Session(); s.headers['Authorization'] = 'Bearer ' + c(s, 'POST', '/auth/login', json={'username': u, 'password': PW[u]})['accessToken']; return s
def partial_md5(path):      # KOReader's fingerprint of a file
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for i in range(-1, 11):
            f.seek(0 if i < 0 else 1024 << (2 * i)); part = f.read(1024)
            if not part: break
            h.update(part)
    return h.hexdigest()
def everything():
    found, page = [], 0
    while True:
        items = c(A, 'POST', '/books/query', json={'pagination': {'page': page, 'size': 100}})['items']; found += items; page += 1
        if len(items) < 100: return sorted(found, key=lambda b: b['id'])
c(requests.Session(), 'POST', '/auth/setup', ok=False, headers={'x-setup-token': TOKEN}, json={'username': 'oldadmin', 'name': 'Old Admin', 'email': 'old@example.org', 'password': PW['oldadmin']})
A = login('oldadmin')
libs = [c(A, 'POST', '/libraries', json={'name': n, 'icon': 'book', 'folders': [p]})['id'] for n, p in LIBS]
n = same = 0
while same < 5:
    time.sleep(5); now = len(everything()); same = same + 1 if now == n and n else 0; n = now
books = everything(); print('books', len(books))
for u, name in (('mia', 'Mia Reader'), ('leo', 'Leo Kid')):
    d = c(A, 'POST', '/users', json={'username': u, 'name': name, 'email': u + '@example.org', 'libraryIds': libs if u == 'mia' else libs[:1],
                                     'permissionNames': ['library_download', 'kobo_sync', 'koreader_sync', 'opds_access']})
    link = c(A, 'POST', f"/users/{d['id']}/reset-password")['resetUrl']
    c(requests.Session(), 'POST', '/auth/reset-password', json={'token': link.split('token=')[1], 'newPassword': PW[u]})
who = {u: login(u) for u in ('mia', 'leo')}; mia = who['mia']
c(mia, 'POST', '/koreader/credentials', json={'username': 'mia-ko', 'password': 'kosecret'})
KO = requests.Session(); KO.headers.update({'x-auth-user': 'mia-ko', 'x-auth-key': hashlib.md5(b'kosecret').hexdigest()})
DEVICE = {'deviceId': 'E1', 'deviceModel': 'Kobo_monza', 'pluginVersion': '3.0.0'}
on_host = {}
for d, _, fs in os.walk(HOST):
    for f in fs: on_host.setdefault(f, []).append(os.path.join(d, f))
paths = {}
def details(b):
    if b['id'] not in paths: paths[b['id']] = c(A, 'GET', f"/books/{b['id']}")
    return paths[b['id']]
iso = lambda epoch: time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(epoch))
base = lambda f: os.path.basename(f.get('absolutePath') or f.get('path') or f.get('filename') or f.get('fileName') or '')
rnd = random.Random(5); want = {'read': [], 'place': {}, 'marks': [], 'rate': {}, 'edit': {}, 'shelf': {}, 'sessions': [], 'bookmarks': [], 'goal': 24}
epubs = [b for b in books if any(f['format'] == 'epub' for f in b['files'])]
def fingerprint(b):
    real = on_host.get(base(next(f for f in details(b)['files'] if f['format'] == 'epub')), []); return partial_md5(real[0]) if len(real) == 1 else None
prints = {b['id']: fingerprint(b) for b in epubs}; often = collections.Counter(prints.values())
epubs = [b for b in epubs if prints[b['id']] and often[prints[b['id']]] == 1]      # check_move.py can't tell two copies of one file apart
pick = rnd.sample(epubs, min(100, len(epubs))); done = pick[:len(pick) // 3]; half = pick[len(pick) // 3:]
for b in done: c(mia, 'PATCH', f"/books/{b['id']}/status", json={'status': 'read'}); want['read'].append(b['id'])
for n, b in enumerate(half):
    f = next(f for f in details(b)['files'] if f['format'] == 'epub'); share = rnd.uniform(.2, .8); real = on_host.get(base(f), [])
    if len(real) != 1: continue
    try: p = place(real[0], share)
    except Exception as ex: print('no place in', base(f), type(ex).__name__); continue
    if not p: continue
    note = 'Look at this again' if n % 3 == 0 else None
    if n % 2:
        doc = partial_md5(real[0])
        r = c(KO, 'PUT', '/koreader/syncs/progress', ok=False, json={'document': doc, 'percentage': round(share, 4), 'progress': p['start'], 'device': 'Kobo_monza', 'device_id': 'E1'})
        if 'statusCode' in (r or {}): print('KOReader is refused for', base(f), r['message']); continue    # the same file twice
        c(KO, 'POST', '/koreader/plugin/annotations', json={**DEVICE, 'books': [{'hash': doc, 'annotations': [
            {'datetime': '2026-12-01 10:00:00', 'drawer': 'lighten', 'color': 'blue', 'text': p['text'], 'posFormat': 'xpointer', 'pos0': p['start'], 'pos1': p['end'], **({'note': note} if note else {})}]}]})
    else:
        for u in who if n < 12 else ('mia',):
            c(who[u], 'POST', f"/books/files/{f['id']}/progress", json={'percentage': round(share * 100, 1), 'cfi': p['cfi']}); want['place'][f"{u}:{b['id']}"] = [p['cfi'], round(share, 3)]
        c(mia, 'POST', f"/books/{b['id']}/annotations", json={'cfi': p['range'], 'text': p['text'], 'color': '#38BDF8', 'style': 'highlight', 'note': note, 'chapterTitle': 'A chapter'})
    began = 1764612000 + n * 86400      # one evening after another from 1 December 2025
    if n % 2:
        c(KO, 'POST', '/koreader/plugin/page-stats', json={**DEVICE, 'books': [{'hash': doc, 'events': [
            {'page': 20 + i, 'startTime': began + 60 * i, 'durationSeconds': 50, 'totalPages': 200} for i in range(10)]}]})
        want['sessions'].append([b['id'], 'koreader', began, 500])
    else:
        c(mia, 'POST', f"/books/files/{f['id']}/sessions", json={'sessionId': f'web-{n}', 'startedAt': iso(began), 'endedAt': iso(began + 1200),
                                                                 'durationSeconds': 1200, 'progressDelta': 5, 'endProgress': 25})
        c(mia, 'POST', f"/books/{b['id']}/bookmarks", json={'bookFileId': f['id'], 'cfi': p['cfi'], 'title': f'Mark {n}'})
        want['sessions'].append([b['id'], 'web', began, 1200]); want['bookmarks'].append([b['id'], p['cfi'], f'Mark {n}'])
    want['place'][f"mia:{b['id']}"] = [p['cfi'], round(share, 3)]; want['marks'].append([b['id'], p['range'], p['text'], note])
c(mia, 'PATCH', '/users/me/settings', json={'settings': {'dashboardConfig': {'readingGoal': want['goal']}}})
for i, b in enumerate(done[:12]): c(mia, 'PATCH', f"/books/{b['id']}/personal-rating", json={'rating': (i % 10 + 1) / 2}); want['rate'][b['id']] = i % 10 + 1
if done: c(mia, 'PATCH', f"/books/{done[0]['id']}/personal-note", json={'note': 'Loved the ending.'})
for b in rnd.sample(books, min(10, len(books) // 2)):
    t = (b.get('title') or 'x') + ' (edited there)'; r = c(A, 'PATCH', f"/books/{b['id']}/metadata", json={'title': t, 'seriesName': 'Moved series', 'seriesIndex': '2.5', 'publisher': 'Real House', 'genres': ['Moved', 'With, comma']})
    if r: want['edit'][b['id']] = t
for name, bs in (('Beach reads', half[:8]), ('For the Kobo', half[:3] + done[:2])):
    s = c(mia, 'POST', '/collections', json={'name': name, 'icon': 'star', 'syncToKobo': 'Kobo' in name})
    if s and bs: c(mia, 'POST', f"/collections/{s['id']}/books", json={'bookIds': [b['id'] for b in bs]}); want['shelf'][name] = [b['id'] for b in bs]
paths.clear(); want['books'] = [{'id': b['id'], 'title': b.get('title'), 'files': [base(f) for f in details(b)['files']]} for b in everything() if b['files']]     # an empty file makes a book without one
json.dump(want, open(OUT, 'w'), indent=1); print('refused calls', len(bad), {k: v if k == 'goal' else len(v) for k, v in want.items()})
