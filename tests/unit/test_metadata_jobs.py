# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The worker's metadata lane: scripts/cwa_metadata_jobs.py with a fake fetch child."""

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import cwa_ingest_jobs as ij  # noqa: E402
import cwa_jobs  # noqa: E402
import cwa_metadata_jobs as mj  # noqa: E402
import cwa_worker  # noqa: E402

pytestmark = pytest.mark.unit

# Answers per book as told in books.json: {"12": {"changed": true}}. "crash" ends the child.
FAKE_CHILD = '''
import json, os, sys
job = json.loads(sys.argv[1])
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "calls"), "a") as f:
    f.write(json.dumps(job) + "\\n")
books = json.load(open(os.path.join(here, "books.json")))
def send(**m): print(json.dumps(m), flush=True)
send(op="ready")
for i in job.get("book_ids", []):
    answer = books.get(str(i), {})
    if answer == "crash":
        sys.exit(1)
    send(op="book", id=i, changed=bool(answer.get("changed")), cover=bool(answer.get("cover")), retry=bool(answer.get("retry")))
left = books.get("left", [0])
if "left" in books:
    books["left"] = left[1:] or [0]
    json.dump(books, open(os.path.join(here, "books.json"), "w"))
send(op="done", left=left[0], paused=bool(books.get("paused") and job.get("patient")))
'''


@pytest.fixture
def env(tmp_path, monkeypatch):
    child = tmp_path / "child.py"
    child.write_text(textwrap.dedent(FAKE_CHILD))
    (tmp_path / "books.json").write_text("{}")
    monkeypatch.setenv("CWA_METADATA_FETCH_CMD", f"{sys.executable} {child}")
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "dirty"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    monkeypatch.delenv(cwa_jobs.FETCH_LANE_ENV, raising=False)
    store = cwa_jobs.JobStore(str(tmp_path / "cwa.db"))

    class Env:
        def answers(self, **books):
            (tmp_path / "books.json").write_text(json.dumps({k.lstrip("b"): v for k, v in books.items()}))

        def calls(self):
            path = tmp_path / "calls"
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

        def run(self):
            assert cwa_worker.Worker(db_path=str(tmp_path / "cwa.db"), lanes=["fetch"]).run(once=True) == 0

        def queue(self, *ids, **payload):
            return store.enqueue(mj.FETCH_KIND, {"book_ids": list(ids), **payload}, lane="fetch", max_attempts=2)
    Env.store = store
    yield Env()
    store.close()


def test_post_import_steps_follow_the_fetch_without_fetching_again(env):
    env.answers(b7={"changed": True})
    env.queue(7, post_import={"book_ids": [7]})
    env.run()
    post = env.store.list(kind=ij.POST_IMPORT_KIND)
    assert [j.payload for j in post] == [{"book_ids": [7], "fetched": True}]
    assert len(env.store.list(kind=ij.FOLLOWUP_KIND)) == 1


def test_single_imports_are_looked_up_together(env):
    jobs = [env.queue(i, post_import={"book_ids": [i]}) for i in (1, 2, 3)]
    env.run()
    assert [c["book_ids"] for c in env.calls()] == [[1, 2, 3]]
    assert {env.store.state(j) for j in jobs} == {cwa_jobs.DONE}
    assert sorted(j.payload["book_ids"][0] for j in env.store.list(kind=ij.POST_IMPORT_KIND)) == [1, 2, 3]


def test_unanswered_books_are_tried_again_later_and_only_twice(env):
    env.answers(b1={}, b2={"retry": True})
    env.queue(1, 2)
    env.run()
    for attempt in (1, 2):
        again = env.store.list(kind=mj.FETCH_KIND, states=["queued"])
        assert [j.payload for j in again] == [{"book_ids": [2], "attempt": attempt}]
        assert again[0].not_before > again[0].created_at + 600
        env.store.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (again[0].id,))
        env.run()
    assert env.store.list(kind=mj.FETCH_KIND, states=["queued"]) == []


def test_a_failing_fetch_does_not_cost_the_books_their_other_steps(env):
    env.answers(b5="crash")
    job = env.queue(5, post_import={"book_ids": [5]})
    env.run()
    assert env.store.list(kind=ij.POST_IMPORT_KIND) == []      # one more try first
    env.store.con.execute("UPDATE cwa_jobs SET not_before = 0")
    env.run()
    assert env.store.get(job).state in (cwa_jobs.FAILED, cwa_jobs.DEAD)
    assert [j.payload["book_ids"] for j in env.store.list(kind=ij.POST_IMPORT_KIND)] == [[5]]
    assert "since" in env.calls()[-1]                          # skips books it finished


def test_the_gap_run_goes_on_until_no_book_is_left(env):
    env.answers(left=[5, 2, 0])
    env.store.enqueue(mj.GAPS_KIND, {"started": 123.0, "total": 9}, lane="fetch", priority=-10)
    env.run()
    assert [(c["source"], c["since"]) for c in env.calls()] == [("gaps", 123.0)] * 3
    assert {j.state for j in env.store.list(kind=mj.GAPS_KIND)} == {cwa_jobs.DONE}


def test_the_gap_run_waits_for_a_provider_that_refuses_a_few_times(env):
    env.answers(left=[5] * 4 + [0], paused=True)
    env.store.enqueue(mj.GAPS_KIND, {"started": 1.0}, lane="fetch", priority=-10)
    for pauses in (1, 2, 3):
        env.run()
        waiting = env.store.list(kind=mj.GAPS_KIND, states=["queued"])
        assert [j.payload["pauses"] for j in waiting] == [pauses]
        assert waiting[0].not_before > waiting[0].created_at + 200
        env.store.con.execute("UPDATE cwa_jobs SET not_before = 0")
    env.run()
    assert [c["patient"] for c in env.calls()] == [True, True, True, False, False]


def test_repaired_books_are_looked_up_on_their_own_and_tried_again(env):
    env.answers(b5={"changed": True}, b6={"retry": True})
    env.store.enqueue(mj.REPAIR_KIND, {"book_ids": [5, 6]}, lane="fetch")
    env.run()
    assert env.calls() == [{"source": "repair", "book_ids": [5, 6]}]
    waiting = [j for j in env.store.list(kind=mj.REPAIR_KIND) if j.state == cwa_jobs.QUEUED]
    assert [j.payload for j in waiting] == [{"book_ids": [6], "attempt": 1}]
    assert len(env.store.list(kind=ij.FOLLOWUP_KIND)) == 1
    assert not env.store.list(kind=ij.POST_IMPORT_KIND)


def test_a_cover_that_was_replaced_is_not_replaced_again_by_a_retry(env):
    env.answers(b5={"changed": True, "cover": True, "retry": True}, b6={"retry": True})
    env.store.enqueue(mj.REPAIR_KIND, {"book_ids": [5, 6, 7], "covers": [5, 6]}, lane="fetch")
    env.run()
    assert env.calls() == [{"source": "repair", "book_ids": [5, 6, 7], "covers": [5, 6]}]
    waiting = env.store.list(kind=mj.REPAIR_KIND, states=["queued"])
    assert [j.payload for j in waiting] == [{"book_ids": [5, 6], "covers": [6], "attempt": 1}]


def test_new_books_go_before_the_gap_run(env):
    env.store.enqueue(mj.GAPS_KIND, {"started": 1.0}, lane="fetch", priority=-10)
    env.queue(4)
    env.run()
    assert [c["source"] for c in env.calls()] == ["import", "gaps"]


def test_big_batches_are_split(env):
    ij.queue_fetch(env.store, {"book_ids": list(range(60))})
    jobs = sorted(env.store.list(kind=mj.FETCH_KIND), key=lambda j: j.id)
    assert [len(j.payload["book_ids"]) for j in jobs] == [25, 25, 10]
    assert all(j.payload["post_import"] == {"book_ids": j.payload["book_ids"]} for j in jobs)


def test_the_worker_tells_ingest_whether_it_has_the_lane(env, monkeypatch):
    seen = []
    monkeypatch.setitem(cwa_worker.HANDLERS, "probe", cwa_worker._Handler(
        "probe", "light", lambda ctx, payload: seen.append(os.environ.get(cwa_jobs.FETCH_LANE_ENV)), 30.0))
    for lanes in (["light"], ["light", "fetch"]):
        env.store.enqueue("probe", {}, lane="light")
        cwa_worker.Worker(db_path=str(Path(os.environ["CWA_CONFIG_DIR"]) / "cwa.db"),
                          lanes=lanes).run(once=True)
    assert seen == ["0", "1"]
    assert cwa_jobs.FETCH_LANE_ENV not in os.environ
