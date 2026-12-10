# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from gevent import socket
from gevent.pywsgi import WSGIServer

from cps.gevent_wsgi import MyWSGIHandler


class _Log(list):
    def write(self, line):
        self.append(line)


def _app(environ, start_response):
    start_response("200 OK", [])
    return [b""]


def test_format_request_logs_rejected_request():
    """gevent rejects a TLS hello on the plain HTTP port before it builds the environ."""
    access_log = _Log()
    server = WSGIServer(("127.0.0.1", 0), _app, handler_class=MyWSGIHandler,
                        log=access_log, error_log=_Log())
    server.start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_port)) as sock:
            sock.sendall(b"\x16\x03\x01\x00\x05hello\r\n\r\n")
            # The server logs the request before it closes the connection
            while sock.recv(1024):
                pass
    finally:
        server.stop()
    assert len(access_log) == 1
    assert " 400 " in access_log[0]
