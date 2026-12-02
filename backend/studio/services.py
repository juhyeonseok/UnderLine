"""자료 등록과 작업 실행. 웹 화면(views)과 명령줄(process 명령)이 같은 함수를 쓴다."""
import asyncio
import hashlib
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from orchestrator import config
from orchestrator.pipeline import run_pipeline
from orchestrator.precheck import inspect_pdf

from .models import Document, Job


class InputError(ValueError):
    """사용자가 고칠 수 있는 입력 오류. 메시지를 그대로 화면에 보여 준다."""


def safe_stem(name: str) -> str:
    stem = re.sub(r"[^0-9A-Za-z가-힣_\-]+", "_", Path(name).stem).strip("_")
    return stem[:60] or "document"


def run_name(doc: Document) -> str:
    """중간 결과를 두는 폴더 이름. 내용이 같은 파일은 같은 폴더를 써서, 이미 끝난 작업을 다시 하지 않는다."""
    return f"{safe_stem(doc.title)}-{doc.sha256[:8]}"


def register_document(filename: str, chunks) -> Document:
    """올린 파일을 저장하고 코드로 살펴본 뒤 DB에 등록한다. 같은 파일이 이미 있으면 그 기록을 돌려준다."""
    if not filename.lower().endswith(".pdf"):
        raise InputError("PDF 파일만 올릴 수 있습니다.")
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    sha, size, head = hashlib.sha256(), 0, b""
    config.UPLOADS.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=config.UPLOADS, suffix=".part", delete=False) as tmp:
        for chunk in chunks:
            head = head or chunk[:5]
            size += len(chunk)
            if size > limit:
                break
            sha.update(chunk)
            tmp.write(chunk)
    part = Path(tmp.name)
    try:
        if size > limit:
            raise InputError(f"파일이 너무 큽니다. {settings.MAX_UPLOAD_MB}MB 이하의 PDF를 올려 주세요.")
        if head != b"%PDF-":
            raise InputError("PDF 형식이 아닌 파일입니다.")
        digest = sha.hexdigest()
        existing = Document.objects.filter(sha256=digest).first()
        if existing and (config.UPLOADS / existing.file).exists():
            return existing
        try:
            profile = inspect_pdf(part)
        except InputError:
            raise
        except ValueError as e:
            raise InputError(str(e))
        except Exception:
            raise InputError("PDF를 열 수 없습니다. 파일이 손상되었는지 확인해 주세요.")
        name = f"{digest[:8]}_{safe_stem(filename)}.pdf"
        part.replace(config.UPLOADS / name)
        doc, _ = Document.objects.update_or_create(
            sha256=digest, defaults={"title": Path(filename).stem[:200], "file": name, "size": size,
                                     "pages": profile["pages"], "profile": profile})
        return doc
    finally:
        part.unlink(missing_ok=True)


def parse_pages(spec: str, total: int) -> list[int] | None:
    """'1-14' 또는 '1-5,8' 형식을 쪽 번호 목록으로 바꾼다. 빈 값이면 전체를 뜻하는 None."""
    spec = str(spec or "").replace(" ", "")
    if not spec:
        return None
    if not re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", spec):
        raise InputError("페이지는 1-14 또는 1-5,8 형식으로 적어 주세요.")
    pages = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        pages.update(range(int(a), min(int(b or a), total) + 1))
    pages = sorted(p for p in pages if 1 <= p <= total)
    if not pages:
        raise InputError(f"이 자료는 {total}쪽까지 있습니다. 페이지 범위를 확인해 주세요.")
    return pages


def clean_options(data: dict, doc: Document) -> dict:
    """화면이나 명령줄에서 받은 옵션을 검사해서 정해진 범위 안의 값으로 만든다."""
    def number(key, default, low, high):
        try:
            return max(low, min(high, int(data.get(key, default))))
        except (TypeError, ValueError):
            return default
    spec = str(data.get("pages") or "").strip()
    parse_pages(spec, doc.pages)   # 형식 검사
    return {"pages": spec, "use_figures": bool(data.get("use_figures", True)),
            "n_mc": number("n_mc", 3, 0, 10), "n_sa": number("n_sa", 2, 0, 10),
            "review_rounds": number("review_rounds", 2, 0, 3),
            "language": "source" if data.get("language") == "source" else "ko"}


def explain(e: Exception) -> str:
    """실패 원인을 사용자가 다음에 할 일을 알 수 있는 문장으로 바꾼다. 원문은 뒤에 짧게 붙인다."""
    raw = f"{type(e).__name__}: {str(e)[:300]}"
    text = raw.lower()
    if "rate limit" in text or "error code: 429" in text or "error code: 503" in text:
        hint = "API 제공자가 요청을 제한해서 멈췄습니다. 잠시 뒤에 같은 자료로 다시 실행하면, 끝난 작업은 건너뛰고 이어서 진행합니다."
    elif "image input" in text or "does not support image" in text or "does not accept image" in text:
        hint = "선택한 모델이 이미지를 읽지 못합니다. 설정에서 읽기 담당과 검증 담당을 이미지를 읽을 수 있는 모델로 바꿔 주세요."
    elif "notfounderror" in text or "error code: 404" in text:
        hint = "설정에 적힌 모델을 이 API에서 찾을 수 없습니다. 설정에서 모델을 다시 골라 주세요."
    elif "authentication" in text or "error code: 401" in text:
        hint = "API 키가 올바르지 않습니다. 설정에서 키를 다시 넣어 주세요."
    elif "connection" in text or "timeout" in text:
        hint = "API 주소에 연결하지 못했습니다. 설정의 주소와 네트워크 상태를 확인한 뒤 다시 실행해 주세요."
    else:
        hint = "실행 중에 문제가 생겼습니다. 다시 실행하면, 끝난 작업은 건너뛰고 이어서 진행합니다."
    return f"{hint} ({raw})"


def execute(job: Job, on_event=None) -> Job:
    """작업 하나를 끝까지 실행하고 결과를 DB에 기록한다.

    on_event는 파이프라인의 이벤트 루프 안에서 불리므로 DB를 건드리면 안 된다 (메모리에만 쌓는다).
    DB 기록은 파이프라인이 끝난 뒤에 이 함수가 한다.
    """
    doc, opt = job.document, job.options
    try:
        report = asyncio.run(run_pipeline(
            config.UPLOADS / doc.file, parse_pages(opt.get("pages", ""), doc.pages),
            use_figures=opt.get("use_figures", True), n_mc=opt.get("n_mc", 3), n_sa=opt.get("n_sa", 2),
            review_rounds=opt.get("review_rounds", 2), language=opt.get("language", "ko"),
            title=doc.title, run_name=run_name(doc), on_event=on_event))
        job.status, job.report = Job.Status.DONE, report
    except Exception as e:
        job.status = Job.Status.FAILED
        job.error = explain(e)
        if on_event:
            on_event({"type": "error", "message": job.error})
    job.finished_at = timezone.now()
    job.save()
    return job


def result_file(job: Job) -> Path | None:
    """결과 파일의 경로. 기록된 경로가 실행 폴더 밖을 가리키면 내주지 않는다."""
    rel = ((job.report or {}).get("output") or {}).get("path")
    if not rel:
        return None
    path = (config.RUNS / rel).resolve()
    if config.RUNS.resolve() not in path.parents or not path.is_file():
        return None
    return path
