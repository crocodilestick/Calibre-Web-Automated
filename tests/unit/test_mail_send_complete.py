# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""An emailed book must leave whole, also when the connection takes only part of a write."""

import base64
import hmac
import smtplib
import socketserver
import threading

import pytest

from cps.services.worker import STAT_FINISH_SUCCESS
from cps.tasks.mail import Email, TaskEmail

pytestmark = pytest.mark.unit


class SlowSocket:
    """send() takes at most 1000 bytes, which a real socket may do when its buffer is full."""

    def __init__(self):
        self.arrived = b""

    def send(self, data):
        self.arrived += data[:1000]
        return min(len(data), 1000)

    def sendall(self, data):
        while data:
            data = data[self.send(data):]


@pytest.mark.parametrize("as_text", [False, True])
def test_every_byte_of_a_book_is_sent(as_text):
    mail = Email()
    mail.sock = SlowSocket()
    book = b"".join(b"%070d\r\n" % i for i in range(1000))
    mail.transferSize = len(book)
    mail.send(book.decode() if as_text else book)
    assert mail.sock.arrived == book


def test_a_lost_connection_is_an_error():
    mail = Email()
    mail.sock = SlowSocket()
    mail.sock.close = lambda: None

    def lost(data):
        raise OSError("gone")
    mail.sock.sendall = lost
    mail.transferSize = 10
    with pytest.raises(smtplib.SMTPServerDisconnected):
        mail.send(b"0123456789")


class _Server(socketserver.StreamRequestHandler):
    """Takes one mail. With server.rude it hangs up at QUIT, as some do."""

    def handle(self):
        def say(line):
            self.wfile.write(line + b"\r\n")
        say(b"220 test")
        for line in self.rfile:
            line = line.strip()
            self.server.heard.append(line)
            if line.startswith(b"ehlo"):
                say(b"250-test")
                say(b"250 AUTH " + self.server.mechanism)
            elif line.startswith(b"AUTH CRAM-MD5"):
                say(b"334 " + base64.b64encode(b"<1@test>"))
                self.server.heard.append(self.rfile.readline().strip())
                say(b"235 ok")
            elif line.startswith(b"AUTH"):
                say(b"235 ok")
            elif line == b"data":
                say(b"354 go")
                while self.rfile.readline() != b".\r\n":
                    pass
                self.server.mails += 1
                say(b"250 queued")
            elif line == b"quit":
                if not self.server.rude:
                    say(b"221 bye")
                return
            else:
                say(b"250 ok")


@pytest.fixture
def server():
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Server) as srv:
        srv.heard, srv.mails, srv.rude, srv.mechanism = [], 0, False, b"PLAIN"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield srv
        srv.shutdown()


def _send(server, login="", password=""):
    settings = {"mail_server": "127.0.0.1", "mail_port": server.server_address[1], "mail_use_ssl": 0,
                "mail_login": login, "mail_password_e": password, "mail_from": "cwa@example.com",
                "mail_server_type": 0}
    task = TaskEmail("Subject", None, None, settings, "me@example.com", "task", "text")
    task.run(None)
    return task


def test_a_server_that_hangs_up_after_taking_the_mail_has_taken_it(server):
    server.rude = True
    task = _send(server)
    assert server.mails == 1
    assert (task.stat, task.error) == (STAT_FINISH_SUCCESS, None)


def test_a_password_with_an_umlaut_logs_in(server):
    task = _send(server, "me", "pässwörd")
    assert (task.stat, task.error) == (STAT_FINISH_SUCCESS, None)
    sent = next(line for line in server.heard if line.startswith(b"AUTH PLAIN"))
    assert base64.b64decode(sent.split()[2]).decode() == "\0me\0pässwörd"


def test_and_with_cram_md5(server):
    server.mechanism = b"CRAM-MD5"
    task = _send(server, "me", "pässwörd")
    assert (task.stat, task.error) == (STAT_FINISH_SUCCESS, None)
    digest = hmac.new("pässwörd".encode(), b"<1@test>", "md5").hexdigest()
    assert base64.b64encode(f"me {digest}".encode()) in server.heard
