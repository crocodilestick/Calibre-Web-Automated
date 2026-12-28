# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Whether a smart scope shows the same books after the move, for each kind of rule that moves.
check_scopes.py make BOOKORBIT_URL DATABASE_CONTAINER OUT.json    after fill_bookorbit.py, before the dump
check_scopes.py compare CWA_URL OUT.json CWA_LIBRARY(host)        after check_move.py"""
import json, sqlite3, subprocess, sys, time, uuid
from datetime import datetime, timezone
import requests
# Gives the books of the test library something to differ in. Nothing was added on the day that a
# "last N days" starts on: BookOrbit counts that one in hours.
VARIETY = """
update book_metadata set language = (array['en','de','fr',null])[1 + book_id % 4],
  description = case when book_id % 3 = 0 then 'A <b>tale</b>' end,
  published_date = case book_id % 5 when 2 then date '2015-01-01' + book_id * 20 when 3 then date '2018-03-01' when 4 then date '2019-01-01' end,
  published_date_precision = case book_id % 5 when 2 then 'day' when 3 then 'month' when 4 then 'year' end,
  published_year = case book_id % 5 when 0 then null when 1 then 1990 + book_id % 30 when 2 then extract(year from date '2015-01-01' + book_id * 20)
    when 3 then 2018 else 2019 end;
update book_series_memberships set series_index = (array['1','1.5','2','10','3'])[1 + book_id % 5];
update book_metadata m set series_index = s.series_index from book_series_memberships s where s.book_id = m.book_id;
update books set added_at = date_trunc('day', now()) - (id * 2 + 1) * interval '1 day' + (id % 24) * interval '1 hour';
delete from smart_scopes;
delete from collections where name = 'House picks';
insert into user_book_status (user_id, book_id, status, source)
  select u.id, b.id, (array['want_to_read','abandoned','on_hold','rereading',
         case when exists (select from reading_progress p where p.user_id = u.id and p.book_file_id = b.primary_file_id) then 'abandoned' else 'unread' end
         ])[1 + b.id % 5], 'manual'
  from books b, users u where u.username = 'mia' and b.id % 3 = 1
    and not exists (select from user_book_status s where s.user_id = u.id and s.book_id = b.id and s.status = 'read')
  on conflict (user_id, book_id) do update set status = excluded.status, finished_at = null, started_at = null;
insert into user_book_status (user_id, book_id, status, source, finished_at)
  select u.id, min(p.id), 'read', 'manual', now() from users u, books p where u.username = 'leo' group by u.id
  on conflict (user_id, book_id) do update set status = 'read', finished_at = now(), started_at = null;
insert into reading_progress (user_id, book_file_id, percentage)
  select u.id, b.primary_file_id, 100 from users u, books b where u.username = 'leo' and b.id = (select min(id) from books)
  on conflict do nothing;
update reading_progress p set percentage = 100 from users u, books b
  where p.user_id = u.id and u.username = 'leo' and p.book_file_id = b.primary_file_id and b.id = (select min(id) from books);
"""
BOTH = [('language', 'eq', 'de'), ('language', 'notEq', 'de'), ('language', 'includesAny', ['en', 'fr']), ('language', 'excludesAll', ['en']),
        ('language', 'isEmpty'), ('language', 'isNotEmpty'), ('description', 'isEmpty'), ('description', 'isNotEmpty'), ('cover', 'isMissing'), ('cover', 'isPresent'),
        ('seriesIndex', 'eq', '1'), ('seriesIndex', 'notEq', '1'), ('seriesIndex', 'gt', '1.5'), ('seriesIndex', 'gte', '1.5'), ('seriesIndex', 'lt', '2'),
        ('seriesIndex', 'lte', '2'), ('seriesIndex', 'between', '1.5', '3'),
        ('publishedDate', 'before', '2018-01-01'), ('publishedDate', 'after', '2018-12-31'), ('publishedDate', 'between', '2018-01-01', '2019-12-31'),
        ('publishedDate', 'withinLast', 2000), ('publishedDate', 'moreThanAgo', 2000), ('publishedDate', 'isEmpty'), ('publishedDate', 'isNotEmpty'),
        ('publishedYear', 'eq', 2018), ('publishedYear', 'notEq', 2018), ('publishedYear', 'gt', 2016), ('publishedYear', 'gte', 2016), ('publishedYear', 'lt', 2016),
        ('publishedYear', 'lte', 2016), ('publishedYear', 'between', 2000, 2017), ('publishedYear', 'isEmpty'), ('publishedYear', 'isNotEmpty'),
        ('addedAt', 'before', '2026-10-01'), ('addedAt', 'after', '2026-10-01'), ('addedAt', 'between', '2026-09-01', '2026-11-01'),
        ('addedAt', 'withinLast', 30), ('addedAt', 'moreThanAgo', 90), ('fileSize', 'gt', 3000), ('fileSize', 'lte', 3000), ('fileSize', 'between', 2000, 1048576),
        ('rating', 'isEmpty'), ('rating', 'isNotEmpty'), *[('rating', o, n) for o in ('eq', 'gt', 'gte', 'lt', 'lte') for n in (1, 3, 5)],
        *[('readStatus', o, v) for o in ('includesAny', 'excludesAll') for v in (
            ['read', 'skimmed'], ['reading', 'rereading'], ['unread'], ['want_to_read'], ['abandoned'], ['on_hold'], ['on_hold', 'reading', 'rereading'],
            ['unread', 'want_to_read'], ['read', 'skimmed', 'abandoned'])]]
ASK = {'mia': BOTH + [('finishedAt', 'after', '2026-03-01'), ('finishedAt', 'withinLast', 90), ('finishedAt', 'moreThanAgo', 90), ('finishedAt', 'isEmpty'),
                      ('finishedAt', 'isNotEmpty'), ('collection', 'includesAny', ['Beach reads']), ('collection', 'includesAny', ['Beach reads', 'House picks']),
                      ('collection', 'excludesAll', ['Beach reads', 'House picks']), ('readProgress', 'isInProgress'), ('narrator', 'isEmpty')],
       'leo': [('readProgress', 'isUnread'), ('readProgress', 'isInProgress'), ('readProgress', 'isFinished'), ('readStatus', 'includesAny', ['want_to_read']),
               ('collection', 'includesAny', ['House picks'])]}
PW = {'oldadmin': 'Admin#12345', 'mia': 'Mia#12345', 'leo': 'Leo#12345'}


def make(url, database, out):
    url = url.rstrip('/') + '/api/v1'

    def call(user, path, body):
        r = sessions[user].post(url + path, json=body)
        while r.status_code == 429:     # few sign-ins a minute
            time.sleep(15)
            r = sessions[user].post(url + path, json=body)
        if not r.ok:
            sys.exit('{} {} {}'.format(path, r.status_code, r.text[:300]))
        return r.json()

    subprocess.run(['docker', 'exec', '-i', database, 'sh', '-c', 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'],
                   input=VARIETY, text=True, check=True)
    sessions = {}
    for user, password in PW.items():
        sessions[user] = requests.Session()
        sessions[user].headers['Authorization'] = 'Bearer ' + call(user, '/auth/login', {'username': user, 'password': password})['accessToken']
    books, page = [], 0
    while len(books) == page * 100:
        books += call('oldadmin', '/books/query', {'pagination': {'page': page, 'size': 100}})['items']
        page += 1
    picks = call('oldadmin', '/collections', {'name': 'House picks', 'icon': 'star', 'isPublic': True})['id']
    call('oldadmin', '/collections/{}/books'.format(picks), {'bookIds': [b['id'] for b in books[::9]]})
    found = {'books': {b['id']: b['addedAt'] for b in books}, 'scopes': []}
    for user, rules in ASK.items():
        for field, operator, *value in rules:
            rule = {'type': 'rule', 'field': field, 'operator': operator, **dict(zip(('value', 'valueTo'), value))}
            name = ' '.join([field, operator, *map(json.dumps, value)])
            scope = call(user, '/smart-scopes', {'name': name[:100], 'icon': 'star', 'filter': {'type': 'group', 'join': 'AND', 'rules': [rule]}})
            ids, page = [], 0
            while len(ids) == page * 100:
                ids += [b['id'] for b in call(user, '/smart-scopes/{}/books/query'.format(scope['id']), {'pagination': {'page': page, 'size': 100}})['items']]
                page += 1
            found['scopes'].append({'user': user, 'name': scope['name'], 'books': ids})
    json.dump(found, open(out, 'w'))
    print(len(found['scopes']), 'scopes')


def compare(url, out, library):
    found, bad = json.load(open(out)), 0
    here = dict(sqlite3.connect('file:{}/metadata.db?mode=ro'.format(library), uri=True).execute('select uuid, id from books'))

    def book(there):    # as cps/migration/importer.py names it
        added = datetime.fromisoformat(found['books'][str(there)].replace('Z', '+00:00')).astimezone(timezone.utc).isoformat(timespec='seconds')
        return here.get(str(uuid.uuid5(uuid.NAMESPACE_URL, 'cwa-move:bookorbit:{}:{}'.format(there, added))))

    for user in ASK:
        s = requests.Session()
        s.headers['X-CSRFToken'] = s.get(url + '/api/v1/auth/csrf').json()['csrf_token']
        s.post(url + '/api/v1/auth/login', json={'username': user, 'password': PW[user]}).raise_for_status()
        shelves = {m['name']: m['id'] for m in s.get(url + '/api/v1/magic-shelves').json()['items']}
        for scope in (x for x in found['scopes'] if x['user'] == user):
            if scope['name'] not in shelves:
                print('BEHIND', user, scope['name'])
                continue
            ids, page, pages = set(), 1, 1
            while page <= pages:
                got = s.get(url + '/api/v1/magic-shelves/{}/books'.format(shelves[scope['name']]), params={'page': page, 'per_page': 100}).json()['books']
                ids |= {b['id'] for b in got['items']}
                pages, page = got.get('pages') or 1, page + 1
            want = {book(b) for b in scope['books']} - {None}
            bad += ids != want
            print('PASS' if ids == want else 'FAIL', user, scope['name'], len(want),
                  '' if ids == want else 'more here: {} missing: {}'.format(sorted(ids - want)[:8], sorted(want - ids)[:8]))
    print(bad, 'differ')
    sys.exit(bool(bad))


{'make': make, 'compare': compare}[sys.argv[1]](*sys.argv[2:])
