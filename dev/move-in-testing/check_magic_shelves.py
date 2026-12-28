# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Whether a magic shelf of Grimmory shows the same books after the move, for each kind of rule that moves.
check_magic_shelves.py make GRIMMORY_URL DATABASE_CONTAINER DATABASE OUT.json   after fill_grimmory.py, before the dump
check_magic_shelves.py compare CWA_URL OUT.json CWA_LIBRARY(host)               after check_move.py"""
import json, sqlite3, subprocess, sys, uuid
from datetime import datetime, timezone
import requests
# Gives the books of the test library something to differ in. Nothing happened on the day that a
# "last N days" starts on: Grimmory counts that one in hours.
VARIETY = """
update book_metadata set language = elt(1 + book_id % 4, 'en', 'de', 'fr'), description = if(book_id % 3 = 0, 'A <b>tale</b> of war', null),
  published_date = if(book_id % 5 = 0, null, date '2015-01-01' + interval book_id * 40 day), age_rating = elt(1 + book_id % 6, 0, 6, 13, 16, 18),
  content_rating = elt(1 + book_id % 4, 'EVERYONE', 'TEEN', 'ADULT'), publisher = elt(1 + book_id % 3, 'Real House', 'Test Press');
update book_metadata set series_name = 'Moved series', series_number = 1 + book_id % 4 / 2 where book_id % 2 = 0;
update book set added_on = utc_date() - interval (id * 3 + 1) day + interval 12 hour;
update book_file set file_size_kb = book_id * 1000;
insert ignore into mood (name) values ('Dark'), ('Cosy, warm');
insert ignore into book_metadata_mood_mapping select m.book_id, mood.id from book_metadata m, mood where m.book_id % 7 = if(mood.name = 'Dark', 0, 1) or m.book_id % 11 = 0;
insert into user_book_progress (user_id, book_id, read_status) select u.id, b.id, elt(1 + b.id % 4, 'WONT_READ', 'ABANDONED', 'PAUSED', 'UNREAD')
  from users u, book b where u.username = 'mia' and b.id % 3 = 1 on duplicate key update read_status = if(user_book_progress.read_status = 'READ', 'READ', values(read_status));
update user_book_progress set date_finished = timestamp(utc_date() - interval book_id * 5 day, '12:00:00'), last_read_time = date_finished where read_status = 'READ';
update user_book_progress set last_read_time = timestamp(utc_date() - interval book_id * 2 day, '12:00:00') where read_status in ('READING', 'PAUSED');
update user_book_progress set last_read_time = null where read_status not in ('READ', 'READING', 'PAUSED');
delete from reading_sessions;
delete from magic_shelf;
"""
WORDS = {'title': ['volume', '1007'], 'publisher': ['Real'], 'seriesName': ['Moved'], 'authors': ['Writer 1'], 'categories': ['Moved'], 'moods': ['dark']}
ASK = [
    *[(f, o, w) for f, ws in WORDS.items() for w in ws for o in ('contains', 'does_not_contain', 'starts_with', 'ends_with', 'equals')],
    *[(f, o, v) for f, v in (('authors', ['Writer 1', 'Writer 2']), ('categories', ['Moved']), ('moods', ['Dark', 'Cosy, warm']), ('publisher', ['Real House']),
                             ('language', ['en', 'fr']), ('fileType', ['epub']), ('fileType', ['pdf'])) for o in ('includes_any', 'excludes_all')],
    ('moods', 'includes_all', ['Dark', 'Cosy, warm']), ('language', 'equals', 'de'), ('language', 'is_empty'), ('language', 'is_not_empty'),
    ('description', 'contains', 'war'), ('description', 'is_empty'), ('description', 'is_not_empty'), ('publisher', 'is_empty'),
    ('contentRating', 'equals', 'TEEN'), ('contentRating', 'not_equals', 'TEEN'), ('contentRating', 'excludes_all', ['TEEN', 'ADULT']),
    ('description', 'does_not_contain', 'war'), ('publisher', 'not_equals', 'Real House'), ('language', 'not_equals', 'de'),
    ('seriesNumber', 'not_equals', 1.5), ('personalRating', 'not_equals', 5), ('ageRating', 'not_equals', 13), ('readStatus', 'equals', 'PAUSED'),
    ('readingProgress', 'greater_than_equal_to', 0), ('readingProgress', 'in_between', 10, 90), ('contentRating', 'includes_any', ['TEEN', 'ADULT']),
    *[('ageRating', o, 13) for o in ('equals', 'greater_than', 'greater_than_equal_to', 'less_than', 'less_than_equal_to')], ('ageRating', 'in_between', 6, 16),
    *[('seriesNumber', o, 1.5) for o in ('equals', 'greater_than', 'greater_than_equal_to', 'less_than', 'less_than_equal_to')],
    *[('personalRating', o, 5) for o in ('equals', 'greater_than', 'greater_than_equal_to', 'less_than', 'less_than_equal_to')],
    ('personalRating', 'in_between', 3, 7), ('personalRating', 'is_empty'), ('personalRating', 'is_not_empty'),
    ('readingProgress', 'greater_than', 50), ('readingProgress', 'greater_than_equal_to', 30), ('readingProgress', 'less_than', 50),
    *[(f, o, d) for f, d in (('publishedDate', '2017-05-20'), ('addedOn', '2026-10-15'), ('dateFinished', '2026-10-15'), ('lastReadTime', '2026-11-15'))
      for o in ('equals', 'greater_than', 'greater_than_equal_to', 'less_than', 'less_than_equal_to')],
    ('publishedDate', 'in_between', '2016-01-01', '2017-12-31'), ('publishedDate', 'is_empty'), ('publishedDate', 'is_not_empty'),
    *[(f, o, 9, 'weeks') for f in ('publishedDate', 'addedOn', 'dateFinished', 'lastReadTime') for o in ('within_last', 'older_than')],
    ('dateFinished', 'is_empty'), ('dateFinished', 'is_not_empty'), ('lastReadTime', 'is_empty'), ('lastReadTime', 'is_not_empty'),
    *[('readStatus', o, v) for o in ('equals', 'not_equals') for v in ('READ', 'READING', 'UNREAD', 'UNSET', 'ABANDONED')],
    *[('readStatus', o, v) for o in ('includes_any', 'excludes_all') for v in (['UNREAD', 'UNSET'], ['READING', 'PAUSED'], ['READ', 'ABANDONED', 'WONT_READ'])],
    ('shelf', 'includes_any', 'Beach reads'), ('shelf', 'excludes_all', 'Beach reads'), ('metadataPresence', 'equals', 'thumbnailUrl'),
    ('metadataPresence', 'not_equals', 'thumbnailUrl'), ('metadataPresence', 'equals', 'description'), ('narrator', 'is_empty'), ('addedOn', 'this_period', 'year')]
PW = 'Mia#12345'


def make(url, container, database, out):
    subprocess.run(['docker', 'exec', '-i', container, 'mariadb', '-uroot', '-proot', database], input=VARIETY, text=True, check=True)
    s = requests.Session()
    s.headers['Authorization'] = 'Bearer ' + s.post(url + '/api/v1/auth/login', json={'username': 'mia', 'password': PW}).json()['accessToken']
    on = {shelf['name']: shelf['id'] for shelf in s.get(url + '/api/v1/shelves').json()}

    def ids(**params):
        found, page = [], 0
        while True:
            got = s.get(url + '/api/v1/app/books', params={'page': page, 'size': 50, **params})
            got.raise_for_status()
            found += [b['id'] for b in got.json()['content']]
            page += 1
            if not got.json().get('hasNext'):
                return found

    added = subprocess.run(['docker', 'exec', container, 'mariadb', '-uroot', '-proot', database, '-Ne', "select id, added_on from book"],
                           capture_output=True, text=True, check=True).stdout
    found = {'books': dict(line.split('\t') for line in added.splitlines()), 'all': len(ids()), 'shelves': []}
    for field, operator, *value in ASK:
        rule = {'type': 'rule', 'field': field, 'operator': operator, 'value': None, 'valueStart': None, 'valueEnd': None}
        if operator == 'in_between':
            rule.update(valueStart=value[0], valueEnd=value[1])
        else:
            rule.update(zip(('value', 'valueEnd'), [[on[value[0]]]] if field == 'shelf' else value))
        name = ' '.join([field, operator, *map(json.dumps, value)])
        r = s.post(url + '/api/magic-shelves', json={'name': name, 'icon': 'star', 'iconType': 'LUCIDE', 'isPublic': False,
                                                    'filterJson': json.dumps({'name': 'g', 'type': 'group', 'join': 'and', 'rules': [rule]})})
        r.raise_for_status()
        try:
            found['shelves'].append({'name': name, 'books': ids(magicShelfId=r.json()['id'])})
        except requests.HTTPError as ex:
            print('Grimmory itself fails on', name, ex.response.status_code)
    json.dump(found, open(out, 'w'))
    print(len(found['shelves']), 'magic shelves,', found['all'], 'books')


def compare(url, out, library):
    found, bad, behind = json.load(open(out)), 0, 0
    here = dict(sqlite3.connect('file:{}/metadata.db?mode=ro'.format(library), uri=True).execute('select uuid, id from books'))

    def book(there):    # as cps/migration/importer.py names it
        added = datetime.fromisoformat(found['books'][str(there)]).replace(tzinfo=timezone.utc).isoformat(timespec='seconds')
        return here.get(str(uuid.uuid5(uuid.NAMESPACE_URL, 'cwa-move:grimmory:{}:{}'.format(there, added))))

    s = requests.Session()
    s.headers['X-CSRFToken'] = s.get(url + '/api/v1/auth/csrf').json()['csrf_token']
    s.post(url + '/api/v1/auth/login', json={'username': 'mia', 'password': PW}).raise_for_status()
    shelves = {m['name']: m['id'] for m in s.get(url + '/api/v1/magic-shelves').json()['items']}
    for shelf in found['shelves']:
        if shelf['name'] not in shelves:
            behind += 1
            print('BEHIND', shelf['name'])
            continue
        ids, page, pages = set(), 1, 1
        while page <= pages:
            got = s.get(url + '/api/v1/magic-shelves/{}/books'.format(shelves[shelf['name']]), params={'page': page, 'per_page': 100}).json()['books']
            ids |= {b['id'] for b in got['items']}
            pages, page = got.get('pages') or 1, page + 1
        want = {book(b) for b in shelf['books']} - {None}
        if ids != want:
            bad += 1
            print('FAIL', shelf['name'], len(want), 'more here:', sorted(ids - want)[:8], 'missing:', sorted(want - ids)[:8])
    print(len(found['shelves']), 'magic shelves:', behind, 'stay behind,', bad, 'differ')
    sys.exit(bool(bad))


{'make': make, 'compare': compare}[sys.argv[1]](*sys.argv[2:])
