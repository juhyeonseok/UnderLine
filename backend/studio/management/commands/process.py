"""화면 없이 PDF 한 개를 처리한다. 결과와 실행 기록은 웹 화면에서도 볼 수 있게 DB에 남는다.

    python manage.py process lecture.pdf
    python manage.py process lecture.pdf --pages 1-12      # 일부 페이지만
    python manage.py process lecture.pdf --no-figures      # MinerU 없이 (그림은 페이지 전체 이미지로)
    python manage.py process lecture.pdf --review-rounds 0 # 보완 라운드 없이
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from orchestrator import config
from studio import services
from studio.models import Job


class Command(BaseCommand):
    help = "PDF 한 개를 시험 대비 자료로 만든다."

    def add_arguments(self, parser):
        parser.add_argument("pdf", type=Path)
        parser.add_argument("--pages", default="", help="예: 1-12 또는 1-5,8")
        parser.add_argument("--no-figures", action="store_true", help="MinerU 그림 잘라 내기를 건너뜀")
        parser.add_argument("--mc", type=int, default=3, help="단원당 객관식 문항 수")
        parser.add_argument("--sa", type=int, default=2, help="단원당 주관식 문항 수")
        parser.add_argument("--review-rounds", type=int, default=2, help="보완 라운드의 최대 횟수 (0이면 건너뜀)")
        parser.add_argument("--language", choices=["ko", "source"], default="ko",
                            help="정리와 문제를 쓸 언어 (ko: 한국어, source: 자료와 같은 언어)")

    def handle(self, *args, **opt):
        pdf: Path = opt["pdf"]
        if not pdf.is_file():
            raise CommandError(f"파일이 없습니다: {pdf}")

        def chunks():
            with pdf.open("rb") as f:
                while block := f.read(1 << 20):
                    yield block
        try:
            doc = services.register_document(pdf.name, chunks())
            options = services.clean_options(
                {"pages": opt["pages"], "use_figures": not opt["no_figures"], "n_mc": opt["mc"],
                 "n_sa": opt["sa"], "review_rounds": opt["review_rounds"], "language": opt["language"]}, doc)
        except services.InputError as e:
            raise CommandError(str(e))

        job = services.execute(Job.objects.create(document=doc, options=options))
        if job.status != Job.Status.DONE:
            raise CommandError(job.error)
        self.stdout.write(self.style.SUCCESS(f"결과: {config.RUNS / job.report['output']['path']}"))
