"""작업 실행기. 파이프라인을 별도 스레드에서 돌리고, 진행 이벤트를 메모리에 모아 화면에 내준다.

한 번에 작업 하나만 실행한다. API 호출 한도(분당 요청 수, 동시 요청 수)를 여러 작업이 나눠 쓰면
모든 작업이 함께 느려지고 재시도만 늘어나기 때문이다.
"""
import threading
import time

from django.db import connection
from django.utils import timezone

from . import services
from .models import Job

_lock = threading.Lock()
_live: dict[int, dict] = {}   # 작업 ID → {"events": [...], "running": bool, "started": 시각}


class Busy(Exception):
    pass


def start(job_id: int) -> None:
    with _lock:
        if any(state["running"] for state in _live.values()):
            raise Busy
        _live.clear()   # 이전 작업의 이벤트는 DB의 실행 기록으로 대신한다
        _live[job_id] = {"events": [], "running": True, "started": time.time()}
    threading.Thread(target=_work, args=(job_id,), daemon=True, name=f"job-{job_id}").start()


def _work(job_id: int) -> None:
    state = _live[job_id]

    def on_event(event: dict) -> None:
        state["events"].append({**event, "at": time.time()})
    try:
        job = Job.objects.select_related("document").get(pk=job_id)
        services.execute(job, on_event)
    except Exception as e:   # execute가 잡지 못한 오류 (DB 문제 등)
        on_event({"type": "error", "message": f"{type(e).__name__}: {str(e)[:300]}"})
        Job.objects.filter(pk=job_id, status=Job.Status.RUNNING).update(
            status=Job.Status.FAILED, error=f"{type(e).__name__}: {str(e)[:500]}", finished_at=timezone.now())
    finally:
        state["running"] = False
        connection.close()


def is_running(job_id: int) -> bool:
    state = _live.get(job_id)
    return bool(state and state["running"])


def progress(job_id: int, since: int = 0) -> dict:
    """since번째 이후의 이벤트. 서버가 다시 시작되어 메모리에 없으면 빈 목록을 돌려준다."""
    state = _live.get(job_id)
    if not state:
        return {"events": [], "next": since, "started": None, "now": time.time(), "live": False}
    events = state["events"]
    return {"events": events[since:], "next": len(events), "started": state["started"],
            "now": time.time(), "live": True}


def reap() -> None:
    """'실행 중'으로 남아 있지만 실제로는 돌고 있지 않은 작업(서버가 꺼졌던 경우)을 실패로 정리한다."""
    stale = [j.pk for j in Job.objects.filter(status=Job.Status.RUNNING) if not is_running(j.pk)]
    if stale:
        Job.objects.filter(pk__in=stale).update(
            status=Job.Status.FAILED, error="서버가 다시 시작되어 작업이 중단되었습니다. 다시 실행하면 끝난 부분은 건너뜁니다.",
            finished_at=timezone.now())
