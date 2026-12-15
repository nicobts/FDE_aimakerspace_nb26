"""Who is asking.

In production the Google SSO proxy in front of Traefik puts the signed-in user's email in a request
header. That header can only be trusted because the proxy OVERWRITES any copy the browser sends and
Traefik is the only way in (see use_case/deployment.md, "Before production"). On the laptop there is no
proxy, so a stand-in email is allowed, and it must never work in production: a stand-in there would let
anyone sign verdicts as a colleague.
"""

import os
from collections.abc import Mapping
from http.cookies import SimpleCookie
from urllib.parse import unquote

UNKNOWN = "unknown"
DEV_HEADER = "X-Dev-User-Email"
DEV_COOKIE = "dev_user_email"
# IAP prefixes the address with the identity provider; oauth2-proxy sends it bare.
_IAP_PREFIX = "accounts.google.com:"


def _production(env: Mapping[str, str]) -> bool:
    return env.get("APP_ENV") == "production"


def _local(env: Mapping[str, str]) -> bool:
    # Opt-in, not opt-out: a deployment that forgets APP_ENV gets no stand-ins.
    return env.get("APP_ENV") in ("local", "dev")


def _header(headers: Mapping[str, str], name: str) -> str:
    wanted = name.lower()
    return next((value for key, value in headers.items() if key.lower() == wanted), "")


def _cookie(headers: Mapping[str, str], name: str) -> str:
    jar = SimpleCookie()
    try:
        jar.load(_header(headers, "Cookie"))
    except Exception:  # noqa: BLE001 -- a malformed cookie header just means no stand-in
        return ""
    return unquote(jar[name].value) if name in jar else ""


def _clean(value: str) -> str:
    value = (value or "").strip()
    if value.startswith(_IAP_PREFIX):
        value = value[len(_IAP_PREFIX):]
    value = value.strip().lower()
    return value if "@" in value else ""


def user_email(headers: Mapping[str, str], *, env: Mapping[str, str] = os.environ) -> str:
    """The asking user's email, lowercased, or "unknown"."""
    email = _clean(_header(headers, env.get("USER_EMAIL_HEADER", "X-Forwarded-Email")))
    if not email and _local(env):
        email = (_clean(_header(headers, DEV_HEADER)) or _clean(_cookie(headers, DEV_COOKIE))
                 or _clean(env.get("DEV_USER_EMAIL", "")))
    return email or UNKNOWN


def check_startup(*, env: Mapping[str, str] = os.environ) -> None:
    """Refuse to start a production app that carries a development stand-in."""
    if _production(env) and env.get("DEV_USER_EMAIL"):
        raise RuntimeError("DEV_USER_EMAIL is set with APP_ENV=production: remove it, the SSO proxy names the user")
