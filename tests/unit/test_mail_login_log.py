# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The mail server login must not reach the debug log, whichever way the server asks for it."""

import base64
import logging
import socketserver
import threading

import pytest

pytestmark = pytest.mark.unit

USER, PASSWORD = "relay-user@example.com", "s3cret-relay-pass"


def _b64(text):
    return base64.b64encode(text.encode()).decode()


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        def say(line):
            self.wfile.write(line.encode() + b"\r\n")

        def hear():
            line = self.rfile.readline().decode().strip()
            self.server.heard.append(line)
            return line
        say("220 test")
        while True:
            line = hear()
            if line.upper().startswith("EHLO"):
                say("250-test")
                say("250 AUTH " + self.server.mechanism)
            elif line.startswith("AUTH LOGIN"):
                if len(line.split()) == 2:
                    say("334 " + _b64("Username:"))
                    hear()
                say("334 " + _b64("Password:"))
                hear()
                say("235 welcome " + USER)
            elif line.startswith("AUTH CRAM-MD5"):
                say("334 " + _b64("<1.2@test>"))
                hear()
                say("235 welcome " + USER)
            elif line.startswith("AUTH PLAIN"):
                say("235 welcome " + USER)
            elif line.upper().startswith("NOOP"):
                say("250 still here")
            else:
                say("221 bye")
                return


@pytest.mark.parametrize("mechanism", ["LOGIN", "PLAIN", "CRAM-MD5"])
def test_login_stays_out_of_the_debug_log(mechanism, caplog):
    from cps.tasks.mail import Email, log
    server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
    server.mechanism, server.heard = mechanism, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with caplog.at_level(logging.DEBUG, logger=log.name):
            log.addHandler(caplog.handler)
            smtp = Email("127.0.0.1", server.server_address[1], timeout=10)
            smtp.set_debuglevel(1)
            smtp.login(USER, PASSWORD)
            smtp.noop()
            smtp.quit()
    finally:
        log.removeHandler(caplog.handler)
        server.shutdown()
        server.server_close()
    text = caplog.text
    for line in server.heard:
        if line.startswith("AUTH") or " " not in line and line not in ("quit", "QUIT", "noop", "NOOP"):
            assert line.split()[-1] == mechanism or line.split()[-1] not in text
    for secret in (USER, PASSWORD, _b64(USER), _b64(PASSWORD), _b64("\0{}\0{}".format(USER, PASSWORD))):
        assert secret not in text
    assert "AUTH " + mechanism in text  # which method was used is still worth knowing
    assert "still here" in text  # and everything after the login is logged again
