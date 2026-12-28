# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The move from a small BookOrbit, with the books and the database copy of the tests.
check_bookorbit.py make FOLDER      writes FOLDER/books, FOLDER/data and FOLDER/bookorbit.sql
check_bookorbit.py check CWA_URL FOLDER      moves them into a fresh CWA and looks at what arrived
CWA needs FOLDER/books at /cwa-move/books and FOLDER/data at /cwa-move/data."""
import io, json, os, shutil, sys, time, zipfile
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
SAMPLES = os.path.join(ROOT, 'tests', 'fixtures', 'sample_books')
FAKE = '$2b$12$' + 'x' * 53
PASSWORD = 'Moved#12345'     # of both accounts, jackadmin and maria; maria's for KOReader is "password"
BOOKS = {'fiction/Arthur Conan Doyle/Sherlock Holmes/sherlock_holmes.epub': 'sherlock_holmes.epub',
         'fiction/Franz Kafka/Metamorphosis/metamorphosis.epub': 'metamorphosis.epub',
         'fiction/Jane Austen/Pride and Prejudice/pride_and_prejudice.epub': 'pride_and_prejudice.epub',
         'fiction/Lewis Carroll/Alice/alice.epub': 'alice_in_wonderland.epub',
         'fiction/Lewis Carroll/Alice/alice.mobi': 'alice_in_wonderland.mobi',
         'fiction/Charles Dickens/A Christmas Carol/christmas_carol.epub': 'christmas_carol.epub'}
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                    '1f15c4890000000d49444154789c636060606000000005000180a4e5d60000000049454e44ae426082')
START, END = '/body/DocFragment[3]/body/div/p[2]/text().1', '/body/DocFragment[3]/body/div/p[2]/text().21'
PLACE = '\t2\t12.5\t{}\t\\N\t\\N\t2026-12-26 12:00:00.158+00\t{}\t'
CHANGES = (     # a highlight only KOReader has placed, and a place only a Kobo has named
    ('3\t3\t1\t\\N\tcfi\tepubcfi(/6/6!/4/2/6,/5:8,/5:27)\t\\N', '3\t3\t1\t2\txpointer\t{}\t{}'.format(START, END)),
    (PLACE.format('epubcfi(/6/6!/4/2/8/7:68)', '\\N\t\\N\t\\N\t\\N'),
     PLACE.format('\\N', 'OEBPS/3024803926727201407_11-h-0.htm.html\tKoboSpan\tkobo.11.2\t10')))


def make(folder):
    import bcrypt
    for name, sample in BOOKS.items():
        path = os.path.join(folder, 'books', name); os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy(os.path.join(SAMPLES, sample), path)
    comic = io.BytesIO()
    with zipfile.ZipFile(comic, 'w') as z: z.writestr('1.png', PNG); z.writestr('2.png', PNG)
    for name, data in (('other/Manual/Manual.pdf', b'%PDF-1.4\n%manual\n'), ('other/Zine/Zine 01.cbz', comic.getvalue()),
                       ('other/Audio Tale/01.mp3', b'ID3 one' * 400), ('other/Audio Tale/02.mp3', b'ID3 two' * 400)):
        path = os.path.join(folder, 'books', name); os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').write(data)
    os.makedirs(os.path.join(folder, 'data'), exist_ok=True)
    dump = open(os.path.join(ROOT, 'tests', 'fixtures', 'migration', 'bookorbit.sql'), encoding='utf-8').read()
    for old, new in CHANGES: assert dump.count(old) == 1, old; dump = dump.replace(old, new)
    dump = dump.replace(FAKE, bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(10)).decode())
    open(os.path.join(folder, 'bookorbit.sql'), 'w', encoding='utf-8').write(dump); print('made', folder)


def check(url, folder):
    import requests
    api = url.rstrip('/') + '/api/v1'; fails = []

    def ok(what, good, more=''):
        print('PASS' if good else 'FAIL', what, '' if good else str(more)[:600]); good or fails.append(what)

    def session(name, password):
        s = requests.Session(); s.headers['X-CSRFToken'] = s.get(api + '/auth/csrf').json()['csrf_token']
        s.ok = s.post(api + '/auth/login', json={'username': name, 'password': password}).ok
        s.headers['X-CSRFToken'] = s.get(api + '/auth/csrf').json()['csrf_token']; return s

    admin = session('admin', 'admin123'); ok('admin signs in', admin.ok)

    def move():
        r = admin.post(api + '/admin/move-in', files={'file': open(os.path.join(folder, 'bookorbit.sql'), 'rb')})
        ok('dump is read', r.ok, r.text); people = {p['id']: {'account': p['account']} for p in r.json()['people']}
        r = admin.post(api + '/admin/move-in/start', json={'folder': '/cwa-move', 'people': people}); ok('starts', r.ok, r.text)
        while True:
            state = admin.get(api + '/admin/move-in').json()
            if state['phase'] in ('done', 'failed'): break
            time.sleep(1)
        ok('move done', state['phase'] == 'done', state['error']); return state['report'] or {}
    report = move(); print(json.dumps(report)[:900])
    ok('counts', [report.get(k) for k in ('books_added', 'formats_added', 'highlights', 'places', 'ratings', 'reviews')] == [8, 1, 4, 5, 3, 1], report)
    jack, maria = session('jackadmin', PASSWORD), session('maria', PASSWORD); ok('old passwords work', jack.ok and maria.ok)
    ok('a wrong one does not', not session('maria', 'x').ok)
    books = {b['title']: b['id'] for b in jack.get(api + '/books?per_page=50').json()['items']}; ok('jackadmin sees 8 books', len(books) == 8, books)
    seen = [b['title'] for b in maria.get(api + '/books?per_page=50').json()['items']]; ok('maria sees one', seen == ['Alice in Wonderland (my edit)'], seen)
    marks = jack.get(api + f"/books/{books['The Adventures of Sherlock Holmes']}/highlights").json()
    ok("KOReader's highlight has its place", '/4/2[pgepubid00002]/8,/1:1,/1:21)' in json.dumps(marks), marks)
    start = maria.get(api + f'/books/{books[seen[0]]}/reader?format=EPUB').json().get('start')
    ok("the Kobo's place is in its chapter", str((start or {}).get('cfi')).startswith('epubcfi(/6/4!'), start)
    again = move(); ok('a second move adds nothing', not any(k in again for k in ('books_added', 'accounts_added', 'places', 'highlights', 'reviews')), again)
    admin.delete(api + '/admin/move-in'); print('FAILED:' if fails else 'ALL PASS', fails or ''); return bool(fails)


if __name__ == '__main__':
    sys.exit({'make': make, 'check': check}[sys.argv[1]](*sys.argv[2:]))
