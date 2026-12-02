"""Django 설정. 각자 자기 PC에서 여는 로컬 도구를 전제로 한다.

- 서버는 127.0.0.1과 localhost로 온 요청만 받는다 (ALLOWED_HOSTS).
- DB는 SQLite 파일 하나이고, 올린 PDF와 함께 storage/ 아래에 둔다.
- 비밀 값(SECRET_KEY, API 키)은 .env 파일에만 둔다. .env는 저장소에 올리지 않는다.
"""
import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key
from dotenv import set_key

from orchestrator import config

BASE_DIR = Path(__file__).resolve().parent.parent     # backend/
ROOT = config.ROOT                                    # 저장소 최상위 폴더
FRONTEND_DIST = ROOT / "frontend" / "dist"            # `npm run build`의 결과물

for folder in (config.STORAGE, config.UPLOADS, config.RUNS):
    folder.mkdir(parents=True, exist_ok=True)

# SECRET_KEY는 코드에 적지 않는다. 처음 실행할 때 만들어서 .env에 저장한다.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    SECRET_KEY = get_random_secret_key()
    config.ENV_FILE.touch(exist_ok=True)
    set_key(str(config.ENV_FILE), "DJANGO_SECRET_KEY", SECRET_KEY, quote_mode="always")
    os.environ["DJANGO_SECRET_KEY"] = SECRET_KEY

DEBUG = os.environ.get("DJANGO_DEBUG", "1") != "0"
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
# 프런트엔드 개발 서버(Vite)에서 보내는 요청도 CSRF 검사를 통과하도록 한다
CSRF_TRUSTED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "studio",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": config.STORAGE / "db.sqlite3",
        "OPTIONS": {"timeout": 20},
    }
}

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
X_FRAME_OPTIONS = "SAMEORIGIN"          # 결과 PDF를 같은 화면 안의 미리보기 창에 띄운다

MAX_UPLOAD_MB = 200                     # 올릴 수 있는 PDF의 최대 크기
