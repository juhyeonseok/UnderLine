"""JSON API와 React 화면의 진입점.

모든 변경 요청(POST)은 Django의 CSRF 검사를 거친다. 화면은 처음 열릴 때 받은 쿠키의 값을 X-CSRFToken 헤더로 보낸다.
"""
import json
from functools import wraps

from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from orchestrator.pipeline import STAGES

from . import llm_settings, runner, services
from .models import Document, Job


def api(view):
    """JSON 본문을 읽어 request.json에 넣고, 입력 오류를 {"detail": 메시지} 형식의 400 응답으로 바꾼다."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        request.json = {}
        if request.method == "POST" and request.content_type == "application/json":
            try:
                request.json = json.loads(request.body or b"{}")
            except json.JSONDecodeError:
                return JsonResponse({"detail": "요청 형식이 올바르지 않습니다."}, status=400)
            if not isinstance(request.json, dict):
                return JsonResponse({"detail": "요청 형식이 올바르지 않습니다."}, status=400)
        try:
            return view(request, *args, **kwargs)
        except (services.InputError, llm_settings.SettingsError) as e:
            return JsonResponse({"detail": str(e)}, status=400)
    return wrapper


def document_json(doc: Document) -> dict:
    return {"id": doc.id, "title": doc.title, "pages": doc.pages, "size": doc.size,
            "profile": doc.profile, "uploaded_at": doc.uploaded_at.isoformat()}


def job_json(job: Job, detail: bool = False) -> dict:
    report = job.report or {}
    out = {"id": job.id, "status": job.status, "error": job.error, "options": job.options,
           "document": {"id": job.document_id, "title": job.document.title, "pages": job.document.pages},
           "created_at": job.created_at.isoformat(),
           "finished_at": job.finished_at.isoformat() if job.finished_at else None,
           "questions": (report.get("output") or {}).get("questions"),
           "total_seconds": report.get("total_seconds"),
           "has_result": services.result_file(job) is not None}
    if detail:
        out["report"] = job.report
    return out


# ---------------------------------------------------------------- 화면
@ensure_csrf_cookie
def index(request):
    page = settings.FRONTEND_DIST / "index.html"
    if not page.exists():
        return HttpResponse(
            "<h3>프런트엔드가 아직 빌드되지 않았습니다.</h3>"
            "<p>저장소의 <code>frontend</code> 폴더에서 <code>npm install</code>과 "
            "<code>npm run build</code>를 실행한 뒤 새로 고침하세요.</p>", status=503)
    return HttpResponse(page.read_text(encoding="utf-8"))


@ensure_csrf_cookie
@require_http_methods(["GET"])
def bootstrap(request):
    """화면이 처음 열릴 때 필요한 것을 한 번에 준다. 이 응답과 함께 CSRF 쿠키가 내려간다."""
    runner.reap()
    return JsonResponse({"settings": llm_settings.current(), "stages": list(STAGES),
                         "max_upload_mb": settings.MAX_UPLOAD_MB})


# ---------------------------------------------------------------- 설정
@require_http_methods(["GET", "POST"])
@api
def llm_config(request):
    if request.method == "POST":
        return JsonResponse(llm_settings.save(request.json))
    return JsonResponse(llm_settings.current())


@require_http_methods(["POST"])
@api
def llm_connect(request):
    data = request.json
    return JsonResponse(llm_settings.connect(str(data.get("base_url", "")).strip(),
                                             str(data.get("api_key", "")).strip()))


# ---------------------------------------------------------------- 자료
@require_http_methods(["GET", "POST"])
@api
def documents(request):
    if request.method == "POST":
        upload = request.FILES.get("file")
        if upload is None:
            raise services.InputError("PDF 파일을 선택해 주세요.")
        doc = services.register_document(upload.name, upload.chunks())
        return JsonResponse(document_json(doc), status=201)
    return JsonResponse({"documents": [document_json(d) for d in Document.objects.all()[:100]]})


# ---------------------------------------------------------------- 작업
@require_http_methods(["GET", "POST"])
@api
def jobs(request):
    runner.reap()
    if request.method == "POST":
        data = request.json
        doc = Document.objects.filter(pk=data.get("document_id")).first()
        if doc is None:
            raise services.InputError("먼저 PDF를 올려 주세요.")
        if not llm_settings.current()["ready"]:
            raise services.InputError("먼저 설정에서 API 키를 넣어 주세요.")
        if Job.objects.filter(status=Job.Status.RUNNING).exists():
            return JsonResponse({"detail": "이미 실행 중인 작업이 있습니다. 끝난 뒤에 다시 시도해 주세요."}, status=409)
        job = Job.objects.create(document=doc, options=services.clean_options(data, doc))
        try:
            runner.start(job.id)
        except runner.Busy:
            job.delete()
            return JsonResponse({"detail": "이미 실행 중인 작업이 있습니다. 끝난 뒤에 다시 시도해 주세요."}, status=409)
        return JsonResponse(job_json(job), status=201)
    listed = Job.objects.select_related("document")[:200]
    return JsonResponse({"jobs": [job_json(j) for j in listed]})


@require_http_methods(["GET", "DELETE"])
@api
def job_detail(request, job_id: int):
    if request.method == "DELETE":
        runner.reap()   # 서버가 꺼져서 멈춘 작업은 실패로 정리한 뒤에 지울 수 있게 한다
    job = get_object_or_404(Job.objects.select_related("document"), pk=job_id)
    if request.method == "DELETE":
        services.delete_job(job)
        return JsonResponse({"deleted": job_id})
    return JsonResponse(job_json(job, detail=True))


@require_http_methods(["GET"])
@api
def job_progress(request, job_id: int):
    """실행 중인 작업의 진행 이벤트. 화면이 since번째 이후의 이벤트만 받아 간다."""
    job = get_object_or_404(Job, pk=job_id)
    try:
        since = max(0, int(request.GET.get("since", 0)))
    except ValueError:
        since = 0
    return JsonResponse({"status": job.status, "error": job.error, **runner.progress(job.id, since)})


@require_http_methods(["GET"])
def job_result(request, job_id: int):
    job = get_object_or_404(Job, pk=job_id)
    path = services.result_file(job)
    if path is None:
        return JsonResponse({"detail": "결과 파일이 없습니다."}, status=404)
    return FileResponse(path.open("rb"), as_attachment=request.GET.get("download") == "1", filename=path.name)
