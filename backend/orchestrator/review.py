"""보완 라운드: 첫 결과의 상태를 보고 부족한 곳을 다시 채운다.

앞 단계들은 순서가 정해져 있어서 코드가 조율한다. 그런데 "어느 페이지에 문제가 없는가, 어떤 문제가 겹치는가"는
첫 결과가 나와야 알 수 있다. 그래서 이 단계만 Planner-Worker 구조로 둔다.

    상태 표(코드) → Planner(LLM)가 작업을 제안 → 코드가 제안을 걸러 냄 → Worker(LLM)가 실행
    → 코드가 결과를 검사해서 채택 → 실패한 작업이 있으면 그 사실을 들고 다음 라운드

Planner는 제안만 한다. 무엇을 실행할지, 결과를 채택할지, 몇 번까지 할지는 모두 코드가 정한다.
"""
import asyncio
import re
from collections import Counter

from . import prompts
from .llm import LLM
from .stages import check_question, word_recall
from .store import Run

ACTIONS = ("add_question", "replace_question", "skip")   # Planner가 고를 수 있는 작업은 이 세 가지뿐이다
MAX_INTENTS = 16      # 한 라운드에서 실행할 작업 수의 상한
MAX_PER_PAGE = 3      # 한 페이지에서 나올 수 있는 문제 수의 상한
DUPLICATE_MIN = 0.85  # 두 문제의 단어가 서로 이 비율 이상 겹치면 같은 문제로 본다


def _one_line(text: str, limit: int = 0) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text[:limit] + "…" if limit and len(text) > limit else text


class Board:
    """보완 라운드가 공유하는 상태. 페이지별 내용, 지금까지의 문제, 건너뛰기로 한 페이지를 담는다."""

    def __init__(self, sections: list[dict], quizzes: list[dict], reads: dict):
        self.reads = reads
        self.page_md, self.page_section = {}, {}
        for s in sections:
            for v in s["pages"]:
                self.page_md[v["page"]] = v["markdown"]
                self.page_section[v["page"]] = s["id"]
        self.questions = {}   # 문제 ID → 문제. 처음 만든 문제는 Q1, Q2, ... 보완으로 생긴 문제는 R1-1, ...
        for z in quizzes:
            for q in z["questions"]:
                self.questions[f"Q{len(self.questions) + 1}"] = {**q, "section": z["id"]}
        self.skipped = {}     # 페이지 → Planner가 문제를 내지 않기로 한 이유

    def counts(self) -> Counter:
        return Counter(int(q["page"]) for q in self.questions.values())

    def uncovered(self) -> list[int]:
        """문제가 하나도 없고, 건너뛰기로 정하지도 않은 페이지."""
        counts = self.counts()
        return [n for n in sorted(self.page_md) if counts[n] == 0 and n not in self.skipped]

    def text(self) -> tuple[str, str]:
        counts = self.counts()
        pages = []
        for n in sorted(self.page_md):
            r = self.reads[n]
            line = f"p.{n} | {r['page_type']} | {_one_line(r['title'], 40)} | 문제 {counts[n]}개"
            if n in self.skipped:
                line += " | 건너뛰기로 결정됨"
            elif counts[n] == 0:
                line += "\n    내용: " + _one_line(self.page_md[n], 600)
            pages.append(line)
        questions = [f"{qid} | p.{q['page']} | {q['type']} | {_one_line(q['question'], 120)}"
                     for qid, q in self.questions.items()]
        return "\n".join(pages), "\n".join(questions)


def screen(intents: list, board: Board) -> tuple[list[dict], list[dict]]:
    """Planner의 제안을 코드 규칙으로 걸러 낸다. (실행할 작업, 거절한 제안과 이유)를 돌려준다."""
    accepted, rejected = [], []
    counts, seen = board.counts(), set()

    def reject(it, why):
        rejected.append({"intent": it, "reason": why})

    for it in intents:
        if not isinstance(it, dict) or it.get("action") not in ACTIONS:
            reject(it, "허용되지 않은 작업")
            continue
        action = it["action"]
        if action == "replace_question":
            old = board.questions.get(str(it.get("question_id")))
            if not old:
                reject(it, "없는 문제 ID")
                continue
            page = int(old["page"])
        else:
            try:
                page = int(it.get("page"))
            except (TypeError, ValueError):
                reject(it, "페이지 번호 없음")
                continue
        if page not in board.page_md:
            reject(it, "학습 내용이 있는 페이지가 아님")
            continue
        key = (action, page, it.get("question_id"))
        if key in seen:
            reject(it, "같은 제안이 이미 있음")
            continue
        seen.add(key)

        if action == "skip":
            if counts[page] == 0:
                board.skipped[page] = _one_line(it.get("reason", ""))
            continue
        if action == "add_question":
            if page in board.skipped:
                reject(it, "건너뛰기로 정한 페이지")
                continue
            if counts[page] >= MAX_PER_PAGE:
                reject(it, f"한 페이지의 문제 수 상한({MAX_PER_PAGE}개)")
                continue
            counts[page] += 1
        if len(accepted) >= MAX_INTENTS:
            reject(it, f"한 라운드의 작업 수 상한({MAX_INTENTS}개)")
            continue
        qtype = it.get("qtype") if it.get("qtype") in ("객관식", "주관식") else "객관식"
        accepted.append({"action": action, "page": page, "question_id": it.get("question_id"),
                         "qtype": qtype, "focus": _one_line(it.get("focus", "")),
                         "reason": _one_line(it.get("reason", ""))})
    return accepted, rejected


async def plan(llm: LLM, run: Run, rnd: int, board: Board, failed: list[str]) -> list:
    async def work():
        pages, questions = board.text()
        prompt = (prompts.PLAN.replace("{pages}", pages).replace("{questions}", questions or "(없음)")
                  .replace("{previous}", "\n".join(failed) or "(없음)")
                  .replace("{max_intents}", str(MAX_INTENTS)).replace("{max_per_page}", str(MAX_PER_PAGE)))
        out = await llm.chat_json(llm.cfg.model_writer, prompt, system=llm.system)
        intents = out.get("intents", [])
        return {"intents": intents if isinstance(intents, list) else []}
    return (await run.cached("review", run.key(f"round{rnd}_plan"), work))["intents"]


async def write_question(llm: LLM, run: Run, rnd: int, k: int, intent: dict, board: Board) -> dict:
    """Worker: 작업 하나를 맡아 문제 하나를 쓴다. 결과는 기존 문제와 같은 검사를 통과해야 채택된다."""
    async def work():
        page = intent["page"]
        section = board.page_section[page]
        others = [q for qid, q in board.questions.items()
                  if q["section"] == section and qid != intent["question_id"]]
        existing = "\n".join(f"- {_one_line(q['question'], 120)}" for q in others) or "(없음)"
        prompt = (prompts.QUIZ_ONE.replace("{page}", str(page)).replace("{slide}", board.page_md[page])
                  .replace("{qtype}", intent["qtype"]).replace("{focus}", intent["focus"] or "(자유)")
                  .replace("{existing}", existing))
        q = await llm.chat_json(llm.cfg.model_writer, prompt, system=llm.system)
        q = q.get("question") if isinstance(q.get("question"), dict) else q
        q["page"] = page
        why = check_question(q, {page: board.page_md[page]})
        if not why and any(word_recall(q["question"], o["question"]) >= DUPLICATE_MIN
                           and word_recall(o["question"], q["question"]) >= DUPLICATE_MIN for o in others):
            why = "기존 문제와 중복"
        return {"intent": intent, "question": q, "rejected": why}
    return await run.cached("review", run.key(f"round{rnd}_w{k:02d}"), work)


async def run_review(llm: LLM, run: Run, sections: list[dict], quizzes: list[dict], reads: dict,
                     max_rounds: int) -> tuple[list[dict], dict, list[dict]]:
    """보완 라운드를 최대 max_rounds번 돌린다. (보완된 문제 묶음, 통계, 라운드별 기록)을 돌려준다."""
    board = Board(sections, quizzes, reads)
    before = len(board.uncovered())
    stats = Counter()
    rounds, failed = [], []

    for rnd in range(1, max_rounds + 1):
        if rnd > 1 and not failed and not board.uncovered():
            break  # 실패한 작업도 없고 남은 페이지도 없으면 다시 계획할 이유가 없다
        proposed = await plan(llm, run, rnd, board, failed)
        intents, rejected = screen(proposed, board)
        results = await asyncio.gather(*(write_question(llm, run, rnd, k, it, board)
                                         for k, it in enumerate(intents, 1)))
        failed = []
        for k, res in enumerate(results, 1):
            it = res["intent"]
            if res["rejected"]:
                stats["검사_탈락"] += 1
                failed.append(f"{it['action']} p.{it['page']} ({it['focus']}): {res['rejected']}")
                continue
            if it["action"] == "replace_question":
                board.questions.pop(it["question_id"], None)
                stats["교체"] += 1
            else:
                stats["추가"] += 1
            board.questions[f"R{rnd}-{k}"] = {**res["question"], "section": board.page_section[it["page"]],
                                             "added_in_round": rnd}
        stats["제안"] += len(proposed)
        stats["코드가_거절"] += len(rejected)
        rounds.append({"round": rnd, "proposed": len(proposed), "rejected_by_code": rejected,
                       "executed": [{**r["intent"], "result": r["rejected"] or "채택"} for r in results],
                       "skipped_pages": dict(board.skipped)})
        if not intents:
            break

    out = []
    for z in quizzes:
        mine = sorted((q for q in board.questions.values() if q["section"] == z["id"]),
                      key=lambda q: int(q["page"]))
        out.append({**z, "questions": [{k: v for k, v in q.items() if k != "section"} for q in mine]})
    summary = {"라운드": len(rounds), "제안": stats["제안"], "코드가_거절": stats["코드가_거절"],
               "추가": stats["추가"], "교체": stats["교체"], "검사_탈락": stats["검사_탈락"],
               "건너뛴_페이지": len(board.skipped),
               "문제없는_페이지": f"{before}→{len(board.uncovered()) + len(board.skipped)}"}
    return out, summary, rounds
