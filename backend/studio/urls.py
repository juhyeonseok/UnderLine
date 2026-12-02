from django.urls import path

from . import views

urlpatterns = [
    path("bootstrap", views.bootstrap),
    path("settings", views.llm_config),
    path("settings/connect", views.llm_connect),
    path("documents", views.documents),
    path("jobs", views.jobs),
    path("jobs/<int:job_id>", views.job_detail),
    path("jobs/<int:job_id>/progress", views.job_progress),
    path("jobs/<int:job_id>/result", views.job_result),
]
