from pathlib import Path
import os
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ON_RAILWAY = bool(os.environ.get('RAILWAY_ENVIRONMENT_ID'))
PRODUCTION = ON_RAILWAY or os.environ.get('DJANGO_ENV') == 'production'
DEBUG = not PRODUCTION
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if PRODUCTION and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith('django-insecure-')):
    raise ImproperlyConfigured('Set a strong DJANGO_SECRET_KEY (at least 50 characters).')
if not SECRET_KEY:
    SECRET_KEY = 'local-pokerchips-development-only'

ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
public_domain = os.environ.get('RAILWAY_PUBLIC_DOMAIN', '').strip()
if public_domain:
    ALLOWED_HOSTS.append(public_domain)
ALLOWED_HOSTS += [host.strip() for host in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if host.strip()]
if PRODUCTION and '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('Use exact allowed hostnames in production.')
CSRF_TRUSTED_ORIGINS = [f'https://{host}' for host in ALLOWED_HOSTS if host not in ('localhost', '127.0.0.1', '[::1]')]
ROOT_URLCONF = 'config.urls'
INSTALLED_APPS = [
    'django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions',
    'django.contrib.staticfiles', 'game',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'config.middleware.PrivateAppMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates',
              'APP_DIRS': True, 'OPTIONS': {'context_processors': [
                  'django.template.context_processors.request',
                  'django.contrib.auth.context_processors.auth',
              ]}}]
# Railway supplies its volume mount path at runtime, not at build time.
# The startup script refuses to start on Railway without the /data volume.
DATA_DIR = Path(os.environ.get('RAILWAY_VOLUME_MOUNT_PATH', '/data')) if ON_RAILWAY else Path(os.environ.get('POKER_DATA_DIR', str(BASE_DIR)))
HISTORY_CSV_ROOT = DATA_DIR / 'game_history'
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                         'NAME': DATA_DIR / 'db.sqlite3', 'OPTIONS': {'timeout': 10}}}
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage' if PRODUCTION else 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
TIME_ZONE = 'Asia/Atyrau'
LANGUAGE_CODE = 'en-us'
WSGI_APPLICATION = 'config.wsgi.application'

# Preserve the existing local workflow; production can never disable login.
POKER_REQUIRE_LOGIN = PRODUCTION or os.environ.get('POKER_REQUIRE_LOGIN') == '1'
POKER_KEEPALIVE_ENABLED = PRODUCTION or os.environ.get('POKER_KEEPALIVE_ENABLED') == '1'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'index'
LOGOUT_REDIRECT_URL = 'login'
SESSION_COOKIE_NAME = 'poker_sessionid'
CSRF_COOKIE_NAME = 'poker_csrftoken'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 16}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
if PRODUCTION:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    # Railway terminates TLS and supplies X-Forwarded-Proto. Do not expose a TCP proxy.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_HSTS_SECONDS = 31536000
    SECURE_REFERRER_POLICY = 'same-origin'
    X_FRAME_OPTIONS = 'DENY'

# Keep integration tests from writing CSV exports into real game_history/.
TEST_RUNNER = 'config.test_runner.IsolatedDataRunner'
