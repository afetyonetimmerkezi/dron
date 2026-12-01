"""Production settings for the Render web service and external PostgreSQL."""
import os

from psycopg.conninfo import conninfo_to_dict

import settings as base
from settings import *  # noqa: F403

DEBUG = False
SECRET_KEY = os.environ["AFAD_SECRET_KEY"]
ALLOWED_HOSTS = [os.environ["RENDER_EXTERNAL_HOSTNAME"]]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
MIDDLEWARE = [
    base.MIDDLEWARE[0],
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *base.MIDDLEWARE[1:],
]

connection = conninfo_to_dict(os.environ["DATABASE_URL"])
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": connection.pop("dbname"),
    "USER": connection.pop("user"),
    "PASSWORD": connection.pop("password"),
    "HOST": connection.pop("host"),
    "PORT": connection.pop("port", "5432"),
    "OPTIONS": connection,
}}
