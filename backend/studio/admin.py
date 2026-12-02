from django.contrib import admin

from .models import Document, Job


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "pages", "size", "uploaded_at")
    search_fields = ("title",)
    readonly_fields = ("sha256", "file", "size", "pages", "profile", "uploaded_at")


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("document", "status", "created_at", "finished_at")
    list_filter = ("status",)
    readonly_fields = ("report", "options", "created_at", "finished_at")
