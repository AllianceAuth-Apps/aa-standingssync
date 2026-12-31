"""Create a login session, so that no EVE SSO login is needed."""

import json
import os
from importlib import import_module
from pathlib import Path

from django.conf import settings


def save_session(user, **extra):
    """Log in the user with the dark theme. Extra values (e.g. PKs) go to pages.py."""
    session = import_module(settings.SESSION_ENGINE).SessionStore()
    session["_auth_user_id"] = str(user.pk)
    session["_auth_user_backend"] = settings.AUTHENTICATION_BACKENDS[0]
    session["_auth_user_hash"] = user.get_session_auth_hash()
    session["THEME"] = "allianceauth.theme.darkly.auth_hooks.DarklyThemeHook"
    session.create()
    data = {"name": settings.SESSION_COOKIE_NAME, "key": session.session_key, **extra}
    (Path(os.environ["SHOT_DIR"]) / "session.json").write_text(json.dumps(data))
