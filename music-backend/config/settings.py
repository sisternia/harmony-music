from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse
from decouple import config

# =========================
# BASE CONFIG
# =========================

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config("SECRET_KEY", default="local-development-only-change-me")

def _read_debug(value):

    if isinstance(value, bool):
        return value

    if value is None:
        return False

    value = str(value).strip().lower()

    if value in {"1", "true", "yes", "on", "debug"}:
        return True

    if value in {"0", "false", "no", "off", "release", "prod", "production"}:
        return False

    return False


DEBUG = config(
    "DEBUG",
    default="True",
    cast=_read_debug
)

DEFAULT_DEV_SECRET_KEY = "local-development-only-change-me"
if not DEBUG and (not SECRET_KEY or SECRET_KEY == DEFAULT_DEV_SECRET_KEY or len(SECRET_KEY) < 24):
    raise RuntimeError(
        "Refusing to start Django Accounts with DEBUG=False and a default or weak SECRET_KEY. "
        "Set a strong random SECRET_KEY (>= 24 chars) in environment or music-backend/.env."
    )

ALLOWED_HOSTS = [
    h.strip()
    for h in config("ALLOWED_HOSTS", default="localhost,127.0.0.1").split(",")
    if h.strip()
]


# =========================
# INSTALLED APPS
# =========================

INSTALLED_APPS = [
    # Django Default
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third Party
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "django_filters",
    "drf_yasg",

    # Local Apps
    "apps.accounts",
    "apps.roles_permissions.apps.RolesPermissionsConfig",
]


# =========================
# MIDDLEWARE
# =========================

MIDDLEWARE = [
    "config.observability.RequestTracingMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# =========================
# URLS
# =========================

ROOT_URLCONF = "config.urls"


# =========================
# TEMPLATES
# =========================

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# =========================
# WSGI
# =========================

WSGI_APPLICATION = "config.wsgi.application"


# =========================
# DATABASE
# =========================

_database_url = config("DATABASE_URL", default="").strip()
if _database_url.startswith(("postgres://", "postgresql://")):
    _parsed_db = urlparse(_database_url)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote((_parsed_db.path or "").lstrip("/")),
            "USER": unquote(_parsed_db.username or ""),
            "PASSWORD": unquote(_parsed_db.password or ""),
            "HOST": _parsed_db.hostname or "localhost",
            "PORT": str(_parsed_db.port or 5432),
            "CONN_MAX_AGE": config("DB_CONN_MAX_AGE", default=60, cast=int),
        }
    }
elif config("DB_NAME", default=""):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": config("DB_NAME"),
            "USER": config("DB_USER", default=""),
            "PASSWORD": config("DB_PASSWORD", default=""),
            "HOST": config("DB_HOST", default="localhost"),
            "PORT": config("DB_PORT", default="5432"),
            "CONN_MAX_AGE": config("DB_CONN_MAX_AGE", default=60, cast=int),
        }
    }
else:
    _sqlite_override = config("SQLITE_PATH", default="").strip()
    _sqlite_path = Path(_sqlite_override) if _sqlite_override else (BASE_DIR / "db.sqlite3")
    _sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": _sqlite_path}}


# =========================
# PASSWORD VALIDATION
# =========================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# =========================
# INTERNATIONALIZATION
# =========================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Asia/Ho_Chi_Minh"

USE_I18N = True

USE_TZ = True


# =========================
# STATIC FILES
# =========================

STATIC_URL = "static/"


# =========================
# DEFAULT PRIMARY KEY
# =========================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# =========================
# DJANGO REST FRAMEWORK
# =========================

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.accounts.authentication.AccountJWTAuthentication",
    ),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
    ),
}

SIMPLE_JWT = {
    "USER_ID_FIELD": "user_id",
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=config("JWT_ACCESS_MINUTES", default=43200, cast=int)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=config("JWT_REFRESH_DAYS", default=365, cast=int)),
}

# Admin security hardening:
# - Shorter stateless access token for ADMIN (still auto-refreshed silently while valid)
# - Block Admin password changes via public web UI by default (CLI-only recovery)
# - Per-account brute-force lockout across workers
JWT_ADMIN_ACCESS_MINUTES = config("JWT_ADMIN_ACCESS_MINUTES", default=60, cast=int)
ALLOW_ADMIN_WEB_PASSWORD_CHANGE = config("ALLOW_ADMIN_WEB_PASSWORD_CHANGE", default=False, cast=bool)
AUTH_MAX_FAILED_LOGINS = config("AUTH_MAX_FAILED_LOGINS", default=5, cast=int)
AUTH_LOCKOUT_MINUTES = config("AUTH_LOCKOUT_MINUTES", default=15, cast=int)

REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
    "auth_login": config("AUTH_LOGIN_THROTTLE_RATE", default="20/min"),
    "auth_refresh": config("AUTH_REFRESH_THROTTLE_RATE", default="120/min"),
    "auth_otp": config("AUTH_OTP_THROTTLE_RATE", default="15/min"),
}


# =========================
# CORS
# =========================

CORS_ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in config(
        "CORS_ALLOWED_ORIGINS", default="http://localhost:8081,http://127.0.0.1:8081"
    ).split(",")
    if origin.strip()
]

CORS_EXPOSE_HEADERS = ["X-Request-ID", "X-Response-Time-Ms"]

_csrf_trusted_raw = config("CSRF_TRUSTED_ORIGINS", default="")
CSRF_TRUSTED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in (_csrf_trusted_raw.split(",") if _csrf_trusted_raw.strip() else CORS_ALLOWED_ORIGINS)
    if origin.strip() and (origin.strip().startswith("http://") or origin.strip().startswith("https://"))
]

# Respect HTTPS headers when running behind Cloudflare Tunnel / reverse proxy
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

EMAIL_BACKEND = config("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")

EMAIL_HOST = config("EMAIL_HOST", default="localhost")
EMAIL_PORT = config("EMAIL_PORT", default=25, cast=int)
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=False, cast=bool)
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="no-reply@localhost")

VERIFY_CODE_EXPIRE_MINUTES = config(
    "VERIFY_CODE_EXPIRE_MINUTES",
    default=10,
    cast=int,
)

# =========================
# OBSERVABILITY & STRUCTURED LOGGING (P2-03)
# =========================
_log_format = config("LOG_FORMAT", default="").strip().lower()
if _log_format not in {"json", "text"}:
    _log_format = "text" if DEBUG else "json"
_log_level = config("LOG_LEVEL", default="INFO").strip().upper()
if _log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
    _log_level = "INFO"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "config.observability.AccountsJsonFormatter",
        },
        "text": {
            "format": "%(asctime)s [%(levelname)s] accounts %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": _log_format,
        },
    },
    "root": {
        "handlers": ["console"],
        "level": _log_level,
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

from config.observability import init_accounts_sentry as _init_accounts_sentry  # noqa: E402

_init_accounts_sentry()
