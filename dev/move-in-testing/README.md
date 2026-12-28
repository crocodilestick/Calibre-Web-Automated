# Trying the move from Grimmory with a real library

For throwaway containers only: both scripts use fixed test passwords.

1. Start MariaDB and Grimmory with a **copy** of a library mounted as `/books`. Leave the setup page alone.
2. `python3 fill_grimmory.py http://127.0.0.1:6060 /path/to/books want.json Books:/books` makes three accounts and gives them reading places, highlights, ratings, shelves and edited titles. `want.json` notes what CWA should have afterwards. Works with Grimmory 2.3.0 to 3.7.0.
3. Save the database with `mariadb-dump` (see `website/src/content/docs/docs/start/moving.md`).
4. Start a fresh CWA with the book folder at `/cwa-move/books` and Grimmory's data folder at `/cwa-move/data`, both read-only.
5. `python3 check_move.py http://127.0.0.1:8083 dump.sql want.json /path/to/books /path/to/cwa/library /path/to/cwa/config` runs the move twice and compares everything, every file byte by byte.

Both need `requests`.

To compare magic shelves too, run `python3 check_magic_shelves.py make http://127.0.0.1:6060 DATABASE_CONTAINER DATABASE shelves.json` before step 3.
After the move, `python3 check_magic_shelves.py compare http://127.0.0.1:8083 shelves.json /path/to/cwa/library` lists each shelf that shows other books in CWA.

## BookOrbit

`check_bookorbit.py` needs no BookOrbit: `python3 check_bookorbit.py make FOLDER` writes a small one from the tests' books and database copy (needs `bcrypt`). Mount `FOLDER/books` and `FOLDER/data` below `/cwa-move` in a fresh CWA, then run `python3 check_bookorbit.py check http://127.0.0.1:8083 FOLDER`.

With a real library, in place of steps 1 to 3 (tried with BookOrbit 3.13.0; its image has amd64 and arm64):

```sh
docker network create mt-bo
docker run -d --name mt-bo-db --network mt-bo -e POSTGRES_USER=bo -e POSTGRES_PASSWORD=bo -e POSTGRES_DB=bo \
  pgvector/pgvector:pg18-trixie
sleep 15
docker run -d --name mt-bo --network mt-bo -p 127.0.0.1:13000:3000 -e PUID=$(id -u) -e PGID=$(id -g) \
  -v /path/to/books:/books:ro -v "$PWD/bo-data:/data" \
  -e POSTGRES_HOST=mt-bo-db -e POSTGRES_USER=bo -e POSTGRES_PASSWORD=bo -e POSTGRES_DB=bo \
  -e APP_URL=http://127.0.0.1:13000 -e CLIENT_URL=http://127.0.0.1:13000 \
  -e JWT_SECRET=$(openssl rand -hex 32) -e SETUP_BOOTSTRAP_TOKEN=boot-token-for-a-throwaway-test-1 \
  ghcr.io/bookorbit/bookorbit:latest
sleep 20
python3 fill_bookorbit.py http://127.0.0.1:13000 boot-token-for-a-throwaway-test-1 /path/to/books want.json Books:/books
docker exec mt-bo-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > dump.sql
```

Then steps 4 and 5, with `bo-data` as the data folder. Half of the places and highlights are sent the way KOReader does it.

To compare smart scopes too, run `python3 check_scopes.py make http://127.0.0.1:13000 mt-bo-db scopes.json` before the dump. After the
move, `python3 check_scopes.py compare http://127.0.0.1:8083 scopes.json /path/to/cwa-library` lists each scope that shows other books in CWA.
