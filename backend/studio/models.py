"""DB 모델: 올린 자료(Document)와 그 자료로 실행한 작업(Job)."""
from django.db import models


class Document(models.Model):
    """올린 PDF 한 개. 같은 파일을 다시 올리면 새로 만들지 않고 기존 기록을 쓴다 (sha256으로 구분)."""

    title = models.CharField("제목", max_length=200)               # 원래 파일 이름에서 확장자를 뺀 것
    file = models.CharField("파일 이름", max_length=300)            # storage/uploads 아래의 이름
    sha256 = models.CharField(max_length=64, unique=True)
    size = models.PositiveIntegerField("크기(바이트)")
    pages = models.PositiveIntegerField("쪽수")
    profile = models.JSONField("사전 점검 결과", default=dict)       # 코드로 살펴본 결과 (종류 추정, 예상 호출 수)
    uploaded_at = models.DateTimeField("올린 때", auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.title


class Job(models.Model):
    """자료 한 개를 시험 대비 자료로 만드는 실행 한 번."""

    class Status(models.TextChoices):
        RUNNING = "running", "실행 중"
        DONE = "done", "완료"
        FAILED = "failed", "실패"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField("상태", max_length=10, choices=Status.choices, default=Status.RUNNING)
    options = models.JSONField("옵션", default=dict)               # 페이지 범위, 그림 사용, 문제 수, 보완 라운드, 언어
    report = models.JSONField("실행 기록", null=True, blank=True)   # 단계별 시간과 수치, 모델별 호출량, 보완 라운드 기록
    error = models.TextField("오류", blank=True)
    created_at = models.DateTimeField("시작한 때", auto_now_add=True)
    finished_at = models.DateTimeField("끝난 때", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.document.title} ({self.get_status_display()})"
