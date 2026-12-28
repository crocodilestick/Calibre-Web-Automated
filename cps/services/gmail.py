# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import json
import os.path
from urllib.parse import parse_qs, urlsplit

from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.exceptions import RefreshError  # noqa: F401  (cps/api/admin.py catches it)
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials

from datetime import datetime
import base64
from flask_babel import gettext as _
from ..constants import CONFIG_DIR
from .. import logger


log = logger.create()

SCOPES = ['openid', 'https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/userinfo.email']

class GmailNotConfigured(Exception):
    """There is no gmail.json with the OAuth client the authorization needs."""


class InteractiveAuthorizationRequired(Exception):
    """Authorizing needs the interactive sign-in, which runs a local server on this host."""


class ConsentRefused(Exception):
    """The address pasted back from Google holds no usable approval."""


def _token(creds, email):
    return {
        'token': creds.token,
        'refresh_token': creds.refresh_token,
        'token_uri': creds.token_uri,
        'client_id': creds.client_id,
        'client_secret': creds.client_secret,
        'scopes': creds.scopes,
        'expiry': creds.expiry.isoformat(),
        'email': email
    }


def _web_flow():
    """The sign-in from any browser. Google sends the browser to http://localhost, which leads
    nowhere unless it runs on this host, so the person pastes that address back."""
    cred_file = os.path.join(CONFIG_DIR, 'gmail.json')
    if not os.path.exists(cred_file):
        raise GmailNotConfigured(_("Found no valid gmail.json file with OAuth information"))
    flow = InstalledAppFlow.from_client_secrets_file(cred_file, SCOPES, autogenerate_code_verifier=True)
    # A "Desktop app" client may use any localhost address; a "Web application" one only its own list.
    with open(cred_file, encoding='utf-8') as f:
        registered = (json.load(f).get('web') or {}).get('redirect_uris')
    flow.redirect_uri = registered[0] if registered else 'http://localhost'
    return flow


def start_consent():
    """(Google's consent page, what finish_consent needs to know about it)."""
    flow = _web_flow()
    # prompt=consent: without it a second approval comes without a refresh token.
    url, state = flow.authorization_url(access_type='offline', prompt='consent')
    return url, {'state': state, 'verifier': flow.code_verifier}


def finish_consent(address, started):
    """The token to store, from the address Google sent the browser to after the approval."""
    query = parse_qs(urlsplit(address.strip()).query)
    if query.get('error'):
        raise ConsentRefused(_("Google reports: %(error)s", error=query['error'][0]))
    if not query.get('code'):
        raise ConsentRefused(_("This address has no sign-in code. Copy the whole address, starting with http://localhost"))
    if not started or query.get('state') != [started['state']]:
        raise ConsentRefused(_("This address belongs to another sign-in. Start again"))
    flow = _web_flow()
    flow.code_verifier = started['verifier']
    try:
        flow.fetch_token(code=query['code'][0])
    except Warning as exc:  # oauthlib: fewer rights than asked for
        raise ConsentRefused(_("Allow every permission Google lists, including sending email")) from exc
    return _token(flow.credentials, get_user_info(flow.credentials))


def setup_gmail(token, interactive=True):
    """Credentials for sending through Gmail, as stored in config.mail_gmail_token.

    A still valid token is returned unchanged and an expired one is refreshed; otherwise
    the installed-app OAuth flow runs (a local server on this host plus a browser), or,
    with interactive=False, InteractiveAuthorizationRequired is raised instead.
    """
    # If there are no (valid) credentials available, let the user log in.
    creds = None
    user_info = None
    if "token" in token:
        creds = Credentials(
            token=token['token'],
            refresh_token=token['refresh_token'],
            token_uri=token['token_uri'],
            client_id=token['client_id'],
            client_secret=token['client_secret'],
            scopes=token['scopes'],
        )
        creds.expiry = datetime.fromisoformat(token['expiry'])

    if not creds or not creds.valid:
        # don't forget to dump one more time after the refresh
        # also, some file-locking routines wouldn't be needless
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            # a refresh doesn't tell who signed in; keep the address from the sign-in
            user_info = token.get('email')
        else:
            cred_file = os.path.join(CONFIG_DIR, 'gmail.json')
            if not os.path.exists(cred_file):
                raise GmailNotConfigured(_("Found no valid gmail.json file with OAuth information"))
            if not interactive:
                raise InteractiveAuthorizationRequired(
                    "Signing in to Gmail needs the interactive OAuth flow, which runs on the server itself")
            flow = InstalledAppFlow.from_client_secrets_file(
                os.path.join(CONFIG_DIR, 'gmail.json'), SCOPES)
            creds = flow.run_local_server(port=0)
            user_info = get_user_info(creds)
        return _token(creds, user_info)
    # Still valid: keep it (returning nothing here used to wipe the stored sign-in).
    return token

def get_user_info(credentials):
    user_info_service = build(serviceName='oauth2', version='v2',credentials=credentials)
    user_info = user_info_service.userinfo().get().execute()
    return user_info.get('email', "")

def send_messsage(token, msg):
    log.debug("Start sending e-mail via Gmail")
    creds = Credentials(
        token=token['token'],
        refresh_token=token['refresh_token'],
        token_uri=token['token_uri'],
        client_id=token['client_id'],
        client_secret=token['client_secret'],
        scopes=token['scopes'],
    )
    creds.expiry = datetime.fromisoformat(token['expiry'])
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    service = build('gmail', 'v1', credentials=creds)
    message_as_bytes = msg.as_bytes()  # the message should converted from string to bytes.
    message_as_base64 = base64.urlsafe_b64encode(message_as_bytes)  # encode in base64 (printable letters coding)
    raw = message_as_base64.decode()  # convert to something  JSON serializable
    body = {'raw': raw}

    (service.users().messages().send(userId='me', body=body).execute())
    log.debug("E-mail send successfully via Gmail")
