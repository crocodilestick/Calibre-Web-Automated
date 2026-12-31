"""Discovery and ID-token validation for the configured OpenID Provider."""

import base64
import json
from urllib.parse import urlsplit

import jwt
import requests

from . import constants


def _https_url(url):
    if not isinstance(url, str):
        raise ValueError("Missing OIDC URL")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment:
        raise ValueError("Invalid OIDC URL")
    return parts


def _get_json(url, access_token=None):
    headers = {"User-Agent": constants.USER_AGENT, "Accept": "application/json"}
    if access_token is not None:
        headers["Authorization"] = "Bearer " + access_token
    with requests.get(url, headers=headers, allow_redirects=False, verify=True,
                      timeout=5, stream=True) as response:
        if response.status_code != 200:
            raise ValueError("OIDC endpoint did not return HTTP 200")
        body = bytearray()
        for chunk in response.iter_content(chunk_size=16384):
            body.extend(chunk)
            if len(body) > 1024 * 1024:
                raise ValueError("OIDC response is too large")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("OIDC response is not a JSON object")
    return data


def discover(issuer):
    if _https_url(issuer).query or not constants.OAUTH_SSL_STRICT:
        raise ValueError("OIDC requires an HTTPS issuer and TLS verification")
    metadata = _get_json(issuer.rstrip("/") + "/.well-known/openid-configuration")
    if metadata.get("issuer") != issuer:
        raise ValueError("OIDC discovery issuer mismatch")
    for endpoint in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint", "jwks_uri"):
        _https_url(metadata.get(endpoint))
    return metadata


def verified_userinfo(metadata, token, client_id, nonce):
    id_token = token.get("id_token")
    if not isinstance(id_token, str) or not id_token:
        raise ValueError("Missing ID token")
    header = jwt.get_unverified_header(id_token)
    if header.get("alg") != "RS256":
        raise ValueError("Unsupported ID-token signing algorithm")
    keys = jwt.PyJWKSet.from_dict(_get_json(metadata["jwks_uri"])).keys
    candidates = [key for key in keys if key.algorithm_name == "RS256" and
                  key.public_key_use in (None, "sig") and
                  ("kid" not in header or key.key_id == header["kid"])]
    if len(candidates) != 1:
        raise ValueError("No unique ID-token signing key")
    claims = jwt.decode(id_token, candidates[0], algorithms=["RS256"], audience=client_id,
                        issuer=metadata["issuer"],
                        options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"],
                                 "enforce_minimum_key_length": True})
    if claims["aud"] not in (client_id, [client_id]) or claims.get("azp", client_id) != client_id:
        raise ValueError("Unexpected ID-token audience or authorized party")
    if claims["nonce"] != nonce:
        raise ValueError("Invalid ID-token nonce")
    subject = claims["sub"]
    if not isinstance(subject, str) or not 1 <= len(subject) <= 255 or not subject.isascii():
        raise ValueError("Invalid ID-token subject")
    if any(type(claims[name]) not in (int, float) for name in ("exp", "iat")):
        raise ValueError("Invalid ID-token date")
    access_token = token.get("access_token")
    token_type = token.get("token_type")
    if (not isinstance(access_token, str) or not access_token or
            not isinstance(token_type, str) or token_type.lower() != "bearer"):
        raise ValueError("Missing bearer access token")
    if "at_hash" in claims:
        digest = jwt.get_algorithm_by_name("RS256").compute_hash_digest(access_token.encode("ascii"))
        expected = base64.urlsafe_b64encode(digest[:len(digest) // 2]).rstrip(b"=").decode("ascii")
        if claims["at_hash"] != expected:
            raise ValueError("Access token does not match the ID token")
    userinfo = _get_json(metadata["userinfo_endpoint"], access_token)
    if userinfo.get("sub") != subject:
        raise ValueError("UserInfo subject does not match the ID token")
    return userinfo
