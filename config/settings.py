"""Django settings. Every secret and deployment value comes from the environment."""

from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
# Real environment variables take priority over .env.
if (BASE_DIR / ".env").is_file():
    env.read_env(BASE_DIR / ".env")

DEBUG = env.bool("DJANGO_DEBUG", default=False)
SECRET_KEY = env.str("DJANGO_SECRET_KEY", default="")
if not SECRET_KEY or SECRET_KEY == "change-me":
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a random value. See .env.example.")

# Turns student IDs into pseudonyms in the submission records. Changing it breaks verification.
RECORD_KEY = env.str("RECORD_KEY", default="")
if not RECORD_KEY or RECORD_KEY == "change-me":
    raise ImproperlyConfigured("Set RECORD_KEY to a random value. See .env.example.")

# True only behind a proxy of your own that sets X-Forwarded-For and X-Forwarded-Proto.
TRUST_PROXY = env.bool("DJANGO_TRUST_PROXY", default=False)
if TRUST_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "accounts",
    "audit",
    "core",
    "materials",
    "research",
    "reviews",
    "screening",
    "submissions",
    "units",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page needs a login unless its view is marked login_not_required.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.security_headers",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

DATABASES = {"default": env.db("DATABASE_URL")}
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("DATABASE_URL must point to PostgreSQL.")

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "home"

# Login limit. Counting email and address together means a shared campus address
# is not blocked by one person, and nobody can lock out someone else from elsewhere.
# The login form always calls this field "username", although it holds an email.
# Without this line axes looks for "email", finds nothing and never blocks anyone.
AXES_USERNAME_FORM_FIELD = "username"
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_CLIENT_IP_CALLABLE = "core.network.client_ip"
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "registration/locked_out.html"
AXES_DISABLE_ACCESS_LOG = True  # Sign-ins are recorded in the audit log.
AXES_ENABLE_ADMIN = False
_VALIDATORS = "django.contrib.auth.password_validation"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": f"{_VALIDATORS}.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ["name", "email", "id_number"]},
    },
    {"NAME": f"{_VALIDATORS}.MinimumLengthValidator"},
    {"NAME": f"{_VALIDATORS}.CommonPasswordValidator"},
    {"NAME": f"{_VALIDATORS}.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Nairobi"  # Display only: datetimes are stored in UTC.
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# Student work. No URL serves this folder: every download goes through a permission check.
MEDIA_ROOT = env.path("PRIVATE_FILES_ROOT", default=str(BASE_DIR / "var" / "files"))()
FILE_UPLOAD_PERMISSIONS = 0o600
MAX_TEXT_BYTES = env.int("MAX_TEXT_MB", default=20) * 1024 * 1024
MAX_VIDEO_BYTES = env.int("MAX_VIDEO_MB", default=100) * 1024 * 1024
# Stops one account from filling the disk. Counted per student and assignment.
MAX_VERSIONS_PER_DAY = env.int("MAX_VERSIONS_PER_DAY", default=20)
MIN_WORDS_TO_SCORE = env.int("MIN_WORDS_TO_SCORE", default=200)
# Splits and evaluation reports. Never commit this folder.
RESEARCH_DIR = env.str("RESEARCH_DIR", default=str(BASE_DIR / "var" / "research"))
# Course-material comparison. Without these files the platform works, but does not compare.
EMBEDDING_MODEL_DIR = env.str(
    "EMBEDDING_MODEL_DIR", default=str(BASE_DIR / "models" / "all-MiniLM-L6-v2")
)
SCREENING_TIMEOUT_SECONDS = env.int("SCREENING_TIMEOUT_SECONDS", default=60)
MAX_VIDEO_SECONDS = env.int("MAX_VIDEO_SECONDS", default=300)
VIDEO_MAX_FRAMES = env.int("VIDEO_MAX_FRAMES", default=120)
VIDEO_TIMEOUT_SECONDS = env.int("VIDEO_TIMEOUT_SECONDS", default=300)
# Without this file, video frames are shown but no faces are marked.
FACE_DETECTOR_FILE = env.str(
    "FACE_DETECTOR_FILE", default=str(BASE_DIR / "models" / "face_detection_yunet_2023mar.onnx")
)
CHAIN_EXPORT_FILE = env.str(
    "CHAIN_EXPORT_FILE", default=str(BASE_DIR / "var" / "chain" / "latest_hash.jsonl")
)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True  # Students often share lab computers.
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SECURE_HSTS_SECONDS = env.int("DJANGO_HSTS_SECONDS", default=3600)
