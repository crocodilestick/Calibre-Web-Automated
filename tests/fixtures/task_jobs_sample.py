"""Tasks for tests/unit/test_task_jobs.py (importable by the task runner by module path)."""

from cps.services.worker import CalibreTask, STAT_FINISH_SUCCESS, STAT_CANCELLED, STAT_ENDED

RAN = []


class TaskSample(CalibreTask):
    def __init__(self, message, book_id, when=None, settings=None):
        super().__init__(message)
        self.book_id = book_id
        self.when = when
        self.settings = settings or {}

    def run(self, worker_thread):
        RAN.append((self.book_id, self.when, self.settings))
        self.progress = 0.5
        if self.settings.get("fail"):
            raise RuntimeError("sample failure")
        if self.settings.get("subtask"):
            worker_thread.add("alice", TaskSample("child", self.book_id + 1))
        self._handleSuccess()

    @property
    def name(self):
        return "Sample"

    @property
    def is_cancellable(self):
        return True


class TaskSampleChild(TaskSample):
    def __init__(self, book_id):
        super().__init__("child of", book_id)


class TaskHoldsObject(CalibreTask):
    def __init__(self, thing):
        super().__init__("holds an object")
        self.thing = thing

    def run(self, worker_thread):
        self._handleSuccess()

    @property
    def name(self):
        return "Holds"

    @property
    def is_cancellable(self):
        return False


class TaskWaitsForCancel(CalibreTask):
    def __init__(self):
        super().__init__("waits")

    def run(self, worker_thread):
        import time
        for _ in range(200):
            if self.stat in (STAT_CANCELLED, STAT_ENDED):
                return
            time.sleep(0.05)
        self._handleSuccess()

    @property
    def name(self):
        return "Waits"

    @property
    def is_cancellable(self):
        return True
