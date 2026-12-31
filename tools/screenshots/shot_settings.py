"""Settings for a temporary site: the app's testauth, but isolated from the dev site."""

import os

from testauth.settings_aa5.local import *  # noqa: F403

DEBUG = True
SITE_NAME = "Alliance Auth"
SESSION_COOKIE_SECURE = False
SESSION_ENGINE = "django.contrib.sessions.backends.db"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.path.join(os.environ["SHOT_DIR"], "db.sqlite3"),
    }
}
# Nothing listens on this port, so the dev Redis stays untouched.
# It must be django_redis, as Alliance Auth does not start with another backend.
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": "redis://127.0.0.1:6399/1",
    }
}
DJANGO_REDIS_IGNORE_EXCEPTIONS = True
BROKER_URL = CELERY_BROKER_URL = "memory://"
STANDINGSSYNC_ADD_WAR_TARGETS = True
