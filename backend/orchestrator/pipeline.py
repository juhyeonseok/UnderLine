"""오케스트레이터: 단계 순서를 정하고, 단계마다 하위 작업자를 페이지·그림·단원 수만큼 동시에 실행한다.

순서는 코드가 정한다(Workflow). LLM은 각 단계의 작업자로만 쓰인다(Orchestrator-Workers).
단원 구성(outline)과 보완 라운드(review)만 LLM이 제안하고 코드가 채택 여부를 정한다.
"""
import asyncio
import json
import re
import time
from pathlib import Path

import pymupdf

from . import config, export, prompts, review, stages
from .llm import LLM
from .store import Run, digest

# 단계의 고정 이름. 화면과 기록이 이 이름으로 단계를 구분한다.
STAGES = ("classify", "layout", "read", "verify", "outline", "figures", "write", "review", "export")
LLM_STAGES = {"read", "verify", "outline", "figures", "write", "review"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", text).strip("_")[:80] or "document"


async def run_pipeline(pdf: Path, pages: list[int] | None = None, use_figures: bool = True,
                       n_mc: int = 3, n_sa: int = 2, review_rounds: int = 2, language: str = "ko",
                       title: str | None = None, run_name: str | None = None, on_event=None) -> dict:
    """PDF 한 개를 시험 대비 자료로 만들고 실행 기록(report)을 돌려준다.

    on_event가 주어지면 단계의 시작, 진행, 완료를 그때그때 알린다 (웹 화면이 진행 상황을 그리는 데 쓴다).
    """
    cfg = config.load()
    llm = LLM(cfg)
    run = Run(pdf, run_name)
    title = title or pdf.stem
    started = time.time()

    total_pages = pymupdf.open(pdf).page_count
    pages = sorted({p for p in (pages or range(1, total_pages + 1)) if 1 <= p <= total_pages})
    if not pages:
        raise ValueError("처리할 페이지가 없습니다. 페이지 범위를 확인해 주세요.")
    options = {"pages": pages if len(pages) < total_pages else "all", "use_figures": use_figures,
               "n_mc": n_mc, "n_sa": n_sa, "review_rounds": review_rounds, "language": language}
    run.page_key = digest(pages)
    run.scope = digest([pages, n_mc, n_sa, language, prompts.VERSION])

    report = {"title": title, "pdf": pdf.name, "options": options,
              "models": {"reader": cfg.model_reader, "verifier": cfg.model_verifier, "writer": cfg.model_writer},
              "stages": {}}
    retries_seen = 0

    def emit(kind: str, **data):
        if on_event:
            on_event({"type": kind, **data})

    async def each(stage: str, jobs):
        """하위 작업자들을 동시에 실행하고, 하나가 끝날 때마다 진행 상황을 알린다."""
        jobs = list(jobs)
        finished = 0
        emit("stage_start", stage=stage, total=len(jobs))

        async def one(job):
            nonlocal finished
            out = await job
            finished += 1
            emit("progress", stage=stage, done=finished, total=len(jobs))
            return out
        return await asyncio.gather(*(one(j) for j in jobs))

    def done(stage: str, t0: float, **stats):
        nonlocal retries_seen
        total = sum(u["retries"] for u in llm.usage.values())
        if stage in LLM_STAGES and total > retries_seen:   # LLM을 호출하는 단계만 재시도 횟수를 기록한다
            stats["재시도"] = total - retries_seen
        retries_seen = total
        report["stages"][stage] = {"seconds": round(time.time() - t0, 1), **stats}
        emit("stage_done", stage=stage, **report["stages"][stage])
        log(f"{stage} 완료 ({report['stages'][stage]['seconds']}초) "
            + ", ".join(f"{k}={v}" for k, v in stats.items()))

    # 1. classify: 페이지를 이미지로 만들고, 글자 정보가 있는지에 따라 경로를 정한다 ------------------
    t0 = time.time()
    emit("stage_start", stage="classify", total=0)
    page_list = await asyncio.to_thread(stages.render, run, pages)
    page_by_no = {p["page"]: p for p in page_list}
    n_vision = sum(p["route"] == "vision" for p in page_list)
    done("classify", t0, 전체=len(page_list), 이미지뿐=n_vision, 글자정보있음=len(page_list) - n_vision)

    # 2. layout: 그림 후보 잘라 내기 (MinerU는 GPU를 쓰는 별도 프로세스라서 읽기와 동시에 돌린다) ---------
    layout_task = None
    if use_figures and cfg.mineru_cmd:
        def timed_layout():
            t = time.time()
            return stages.layout(run, pages, cfg.mineru_cmd), t
        layout_task = asyncio.create_task(asyncio.to_thread(timed_layout))
        emit("stage_start", stage="layout", total=0)

    # 3. read: 읽기 담당 × 페이지 수 ----------------------------------------------------------
    t1 = time.time()
    reads = await each("read", (stages.read_page(llm, run, p) for p in page_list))
    read_by_no = {r["page"]: r for r in reads}
    done("read", t1, 페이지=len(reads))

    # 4. verify: 규칙 검사 → 필요한 페이지만 검증 담당 호출 -----------------------------------------
    t1 = time.time()
    verified = await each("verify", (stages.verify_page(llm, run, p, read_by_no[p["page"]])
                                     for p in page_list))
    count = lambda key, val: sum(v[key] == val for v in verified)
    done("verify", t1, 통과=count("status", "pass"), 수정=count("status", "fixed"),
         확인필요=count("status", "flagged"), 규칙만=count("method", "rule"), LLM검증=count("method", "llm"),
         글자정보_불일치=sum(v["agreement"] is not None and v["agreement"] < stages.RECALL_MIN for v in verified))

    # 5. outline: 목차 담당이 자료의 종류와 단원 구성을 제안하고, 코드가 검사해서 단원을 확정한다 ---------
    t1 = time.time()
    emit("stage_start", stage="outline", total=0)
    try:
        outline = await stages.propose_outline(llm, run, list(verified), read_by_no)
    except Exception as e:   # 목차 제안이 실패해도 구분 페이지 기준으로 계속 진행한다
        log(f"outline 실패: {type(e).__name__} → 구분 페이지 기준으로 나눕니다")
        outline = {}
    sections, method = stages.apply_outline(outline, list(verified), read_by_no)
    profile = {k: outline.get(k, "") for k in ("kind", "subject", "language", "summary")}
    report["profile"] = profile
    report["sections"] = [{"id": s["id"], "title": s["title"],
                           "pages": [s["pages"][0]["page"], s["pages"][-1]["page"]]} for s in sections]
    llm.system = prompts.system_for(profile, language)
    done("outline", t1, 종류=profile["kind"] or "알 수 없음", 단원=len(sections), 방식=method)
    if not sections:
        raise ValueError("정리할 내용이 있는 페이지를 찾지 못했습니다.")

    # 6. figures: 그림 선별 담당 × 그림 후보 수 --------------------------------------------------
    candidates = []
    if layout_task:
        try:
            candidates, t_layout = await layout_task
            done("layout", t_layout, 후보=len(candidates))
        except Exception as e:  # MinerU가 실패해도 전체를 멈추지 않고 페이지 전체 이미지로 대신한다
            log(f"layout 실패: {type(e).__name__} → 페이지 전체 이미지로 대신합니다")
            report["stages"]["layout"] = {"error": str(e)[:200]}
            emit("stage_done", stage="layout", seconds=0, 실패="페이지 전체 이미지로 대신함")
    t1 = time.time()
    found = len(candidates)
    candidates = stages.drop_text_tables(candidates, page_by_no)
    judged = await each("figures", (stages.judge_figure(llm, run, f, read_by_no[f["page"]])
                                    for f in candidates))
    figures = stages.choose_figures(list(judged), read_by_no, page_by_no)
    whole = sum(f["id"].endswith("_slide") for f in figures)
    done("figures", t1, 후보=found, 글로옮긴표=found - len(candidates), 채택=sum(f["keep"] for f in judged),
         최종그림=len(figures), 페이지전체=whole)

    # 7. write: 정리 담당과 출제 담당 × 단원 수 (두 담당을 동시에 실행) -------------------------------
    t1 = time.time()
    results = await each("write",
                         [stages.summarize(llm, run, s, figures) for s in sections]
                         + [stages.make_quiz(llm, run, s, n_mc, n_sa) for s in sections])
    summaries, quizzes = results[:len(sections)], results[len(sections):]
    kept = sum(len(z["questions"]) for z in quizzes)
    dropped = sum(len(z["dropped"]) for z in quizzes)
    done("write", t1, 단원=len(sections), 문제=kept, 근거없어_버림=dropped)

    # 8. review: Planner가 상태를 보고 작업을 제안하고, Worker가 실행하고, 코드가 채택한다 ---------------
    review_stats = None
    if review_rounds > 0 and kept:
        t1 = time.time()
        emit("stage_start", stage="review", total=0)
        quizzes, review_stats, report["review"] = await review.run_review(
            llm, run, sections, list(quizzes), read_by_no, review_rounds)
        kept = sum(len(z["questions"]) for z in quizzes)
        done("review", t1, **review_stats)

    # 9. export: 정리와 문제를 하나의 PDF로 만든다 ------------------------------------------------
    t1 = time.time()
    emit("stage_start", stage="export", total=0)
    out_dir = run.dir / "output" / run.scope
    out_dir.mkdir(parents=True, exist_ok=True)
    doc_title = f"{title} 시험 대비 자료"
    overview = [
        f"| 원본 | {title} ({len(page_list)}쪽) |",
        f"| 자료 | {profile['kind'] or '알 수 없음'} · {profile['subject'] or '주제 미상'} |",
        f"| 모델 | 읽기 {cfg.model_reader} / 검증 {cfg.model_verifier} / 정리·출제 {cfg.model_writer} |",
        f"| 검증 결과 | 통과 {count('status', 'pass')}쪽, 수정 {count('status', 'fixed')}쪽, "
        f"확인 필요 {count('status', 'flagged')}쪽 |",
        f"| 그림 | 잘라 낸 그림 {len(figures) - whole}개 (후보 {len(candidates)}개), 페이지 전체 {whole}개 |",
        f"| 문제 | {kept}문항 (근거가 확인되지 않아 버린 문항 {dropped}개) |",
    ]
    if review_stats:
        overview.append(
            f"| 보완 | {review_stats['라운드']}라운드: 문제 추가 {review_stats['추가']}개, 교체 {review_stats['교체']}개, "
            f"검사 탈락 {review_stats['검사_탈락']}개 / 문제가 없는 페이지 {review_stats['문제없는_페이지'].replace('→', '쪽 → ')}쪽 |")

    def write_output():
        md = export.build_notes(doc_title, overview, summaries, quizzes, figures, out_dir)
        (out_dir / "notes.md").write_text(md, encoding="utf-8")
        html_path = out_dir / "notes.html"
        html_path.write_text(export.to_html(md, doc_title), encoding="utf-8")
        pdf_path = out_dir / f"{safe_name(title)}_시험대비.pdf"
        return html_path, pdf_path, export.to_pdf(html_path, pdf_path)
    html_path, pdf_path, has_pdf = await asyncio.to_thread(write_output)
    done("export", t1, PDF="생성" if has_pdf else "브라우저 없음(HTML만 생성)")

    result = pdf_path if has_pdf else html_path
    report["usage"] = {m: dict(u) for m, u in llm.usage.items()}
    report["output"] = {"file": result.name, "path": result.relative_to(config.RUNS).as_posix(), "is_pdf": has_pdf,
                        "pages": len(page_list), "questions": kept, "figures": len(figures),
                        "sections": len(sections)}
    report["total_seconds"] = round(time.time() - started, 1)
    report["flagged_pages"] = [{"page": v["page"], "issues": v["issues"]} for v in verified
                               if v["status"] == "flagged"]
    run.path("reports", time.strftime("%Y%m%d_%H%M%S") + ".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"전체 {report['total_seconds']}초 | 결과: {result}")
    for model, u in llm.usage.items():
        log(f"  {model}: 요청 {u['requests']}건, 입력 {u['input_tokens']:,}토큰, "
            f"출력 {u['output_tokens']:,}토큰, 재시도 {u['retries']}회")
    emit("finished", total_seconds=report["total_seconds"])
    return report
