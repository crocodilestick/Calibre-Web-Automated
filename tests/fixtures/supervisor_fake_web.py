"""A stand-in web app for the supervisor tests: serves /health/live on the
given port with the status in $FAKE_HEALTH_STATUS (default 200), or hangs
with FAKE_HANG=1, records
each start in $FAKE_LOG and starts a grandchild sleeper in its own group."""
import http.server
import os
import signal
import subprocess
import sys

port = int(sys.argv[1])
# cps.py dumps its stacks on SIGUSR1 (faulthandler) and keeps running
signal.signal(signal.SIGUSR1, lambda *a: None)
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(f"web {os.getpid()}\n")
child = subprocess.Popen(["sleep", "300"])
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(f"grandchild {child.pid}\n")
status = int(os.environ.get("FAKE_HEALTH_STATUS", "200"))
hang = os.environ.get("FAKE_HANG") == "1"


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if hang:  # accepts and never answers: a deadlocked server from outside
            import time
            time.sleep(3600)
        self.send_response(status if self.path == "/health/live" else 404)
        self.end_headers()

    def log_message(self, *a):
        pass


http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
