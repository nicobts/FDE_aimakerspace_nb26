"""TC9 extra: who is asking. The SSO header in production, a stand-in on the laptop, never both."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
from identity import check_startup, user_email  # noqa: E402


def test_sso_header_wins():
    assert user_email({"x-forwarded-email": "Carla@Example.com"}, env={}) == "carla@example.com"


def test_iap_prefix_stripped():
    env = {"USER_EMAIL_HEADER": "X-Goog-Authenticated-User-Email"}
    headers = {"X-Goog-Authenticated-User-Email": "accounts.google.com:a@example.com"}
    assert user_email(headers, env=env) == "a@example.com"


LOCAL = {"APP_ENV": "local"}


def test_dev_header_then_dev_env():
    env = {**LOCAL, "DEV_USER_EMAIL": "dev@example.com"}
    assert user_email({"X-Dev-User-Email": "marco@example.com"}, env=env) == "marco@example.com"
    assert user_email({}, env=env) == "dev@example.com"


def test_stand_ins_need_an_explicit_local_env():
    # Fail safe: a production compose that forgets APP_ENV must not accept a typed identity.
    env = {"DEV_USER_EMAIL": "dev@example.com"}
    assert user_email({"X-Dev-User-Email": "x@example.com"}, env=env) == "unknown"
    assert user_email({}, env={**env, "APP_ENV": "Production"}) == "unknown"


def test_sso_header_beats_dev_header():
    headers = {"X-Forwarded-Email": "sso@example.com", "X-Dev-User-Email": "dev@example.com"}
    assert user_email(headers, env=LOCAL) == "sso@example.com"


def test_production_ignores_dev_stand_ins():
    env = {"APP_ENV": "production", "DEV_USER_EMAIL": "d@example.com"}
    assert user_email({"X-Dev-User-Email": "x@example.com"}, env=env) == "unknown"


def test_not_an_email_is_unknown():
    assert user_email({"X-Forwarded-Email": "nobody"}, env={}) == "unknown"
    assert user_email({}, env={}) == "unknown"


def test_startup_refuses_dev_email_in_production():
    with pytest.raises(RuntimeError):
        check_startup(env={"APP_ENV": "production", "DEV_USER_EMAIL": "d@example.com"})
    check_startup(env={"DEV_USER_EMAIL": "d@example.com"})


def test_dev_cookie_outside_production_only():
    # The page stores ?as= in a cookie: the browser then sends it on every call, the Gradio client's too.
    headers = {"Cookie": "other=1; dev_user_email=marco%40example.com"}
    assert user_email(headers, env=LOCAL) == "marco@example.com"
    assert user_email(headers, env={"APP_ENV": "production"}) == "unknown"
