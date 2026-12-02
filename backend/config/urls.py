"""URL 구성: /api/ 는 JSON API, /admin/ 은 Django 관리 화면, 나머지는 React 화면."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from studio import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("studio.urls")),
    # 빌드된 프런트엔드의 정적 파일 (frontend/dist)
    re_path(r"^(?P<path>(?:assets|icons)/.*)$", serve, {"document_root": settings.FRONTEND_DIST}),
    re_path(r"^(?!api/|admin/|static/).*$", views.index, name="index"),
]
