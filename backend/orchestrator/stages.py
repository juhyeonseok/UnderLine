"""파이프라인의 각 단계. 단계마다 '하위 작업자 하나가 하는 일'을 함수 하나로 둔다."""
import json
import re
import subprocess
import unicodedata
from collections import Counter

import pymupdf

from . import prompts
from .llm import LLM
from .precheck import TEXT_LAYER_MIN
from .store import Run

RECALL_MIN = 0.85        # PDF 글자 정보와 읽은 결과의 단어 일치율이 이 값 이상이면 "두 출처가 일치"로 본다
FIG_MIN_SIDE = 0.12      # 그림 후보의 최소 가로·세로 (페이지 대비 비율)
FIG_MIN_AREA = 0.03      # 그림 후보의 최소 넓이 (페이지 대비 비율)
FIG_MAX_PER_PAGE = 2     # 한 페이지에서 이보다 많이 잘렸다면 큰 도식 하나가 조각난 것으로 본다
SKIP_TYPES = ("cover", "toc", "divider")   # 정리와 출제에 넣지 않는 페이지 종류
SECTION_MAX_PAGES = 12   # 한 단원의 최대 쪽수 (정리 담당 하나가 한 번에 읽는 분량)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)  # 아래첨자 ₁ 같은 문자를 일반 문자 1로 맞춘다
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()


def missing_words(truth: str, text: str) -> list[str]:
    """truth의 단어 중 text에 들어 있지 않은 단어 목록."""
    target = norm(text)
    return [w for w in truth.split() if len(norm(w)) >= 2 and norm(w) not in target]


def word_recall(truth: str, text: str) -> float:
    """truth의 단어 중 text에 그대로 들어 있는 단어의 비율."""
    total = sum(len(norm(w)) >= 2 for w in truth.split())
    return 1 - len(missing_words(truth, text)) / max(total, 1)


# ---------------------------------------------------------------- 1. 페이지 추출과 분류
def render(run: Run, pages: list[int]) -> list[dict]:
    """PDF 페이지를 이미지로 저장하고, 글자 정보가 있는지에 따라 경로(route)를 정한다."""
    doc = pymupdf.open(run.pdf)
    out = []
    for n in pages:
        page = doc[n - 1]
        img = run.path("pages", f"p{n:03d}.jpg")
        if not img.exists():
            zoom = 1440 / page.rect.width
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(img, jpg_quality=85)
        text = page.get_text().strip()
        out.append({"page": n, "image": str(img), "text_layer": text,
                    "landscape": page.rect.width > page.rect.height,
                    "route": "text+vision" if len(text) >= TEXT_LAYER_MIN else "vision"})
    return out


# ---------------------------------------------------------------- 2. 그림 후보 잘라 내기 (MinerU)
def layout(run: Run, pages: list[int], mineru_cmd: str) -> list[dict]:
    """MinerU로 그림 영역의 좌표를 얻고, 아이콘 크기를 걸러 낸 뒤 PDF에서 직접 잘라 낸다."""
    name = f"figures_{run.page_key}" if run.page_key else "figures"   # 페이지 범위가 다르면 다시 찾는다
    cached = run.load("layout", name)
    if cached is not None:
        # 저장된 기록의 그림 경로는 쓰지 않고 지금의 실행 폴더 기준으로 다시 만든다 (폴더를 옮겨도 동작하도록)
        return [{**f, "image": str(run.path("figures", f"{f['id']}.png"))} for f in cached]
    out_dir = run.path("layout", f"mineru_{run.page_key}" if run.page_key else "mineru")
    spec = ",".join(str(p) for p in pages)
    subprocess.run([mineru_cmd, "parse", str(run.pdf), "-o", str(out_dir), "-p", spec,
                    "-f", "middle_json", "--tier", "standard"], check=True, capture_output=True)
    middle = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))

    doc = pymupdf.open(run.pdf)
    figures = []
    for p in middle["pages"]:
        n = p["page_idx"] + 1
        page = doc[n - 1]
        k = 0
        for b in p["blocks"]:
            if b["type"] not in ("image", "table", "chart"):
                continue
            x0, y0, x1, y1 = b["bbox"]
            if min(x1 - x0, y1 - y0) < FIG_MIN_SIDE or (x1 - x0) * (y1 - y0) < FIG_MIN_AREA:
                continue  # 규칙 1: 아이콘이나 장식 크기는 LLM에 보내지 않는다
            k += 1
            m = 0.01  # 가장자리가 잘리지 않도록 여백을 둔다
            w, h = page.rect.width, page.rect.height
            clip = pymupdf.Rect(max(0, x0 - m) * w, max(0, y0 - m) * h,
                                min(1, x1 + m) * w, min(1, y1 + m) * h)
            path = run.path("figures", f"p{n:03d}_{k}.png")
            page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip).save(path)
            figures.append({"id": f"p{n:03d}_{k}", "page": n, "kind": b["type"], "image": str(path),
                            "area": round((x1 - x0) * (y1 - y0), 3)})
    run.save("layout", name, figures)
    return figures


# ---------------------------------------------------------------- 3. 읽기 담당
async def read_page(llm: LLM, run: Run, page: dict) -> dict:
    async def work():
        hint = prompts.READ_HINT.format(text=page["text_layer"]) if page["route"] == "text+vision" else ""
        out = await llm.chat_json(llm.cfg.model_reader, prompts.READ.replace("{hint}", hint),
                                  [page["image"]], llm.system)
        return {"page": page["page"], "route": page["route"],
                "title": str(out.get("title", "")), "page_type": str(out.get("page_type", "content")),
                "markdown": fix_markdown(str(out.get("markdown", ""))),
                "has_visual": bool(out.get("has_visual")),
                "visual_summary": str(out.get("visual_summary", ""))}
    return await run.cached("read", f"p{page['page']:03d}", work)


def fix_markdown(md: str) -> str:
    """표 구분선처럼 코드로 확실히 고칠 수 있는 서식 오류를 바로잡는다."""
    lines = []
    for ln in md.splitlines():
        if re.fullmatch(r"\s*\|[\s:\-/|]+\|\s*", ln) and "-" in ln:
            ln = "|" + "---|" * (ln.count("|") - 1)
        lines.append(ln)
    return "\n".join(lines)


# ---------------------------------------------------------------- 4. 검증 (규칙 + 검증 담당)
def rule_check(md: str, page_type: str) -> list[str]:
    """LLM을 부르지 않고 코드로 잡을 수 있는 문제를 찾는다."""
    issues = []
    if len(md.strip()) < 5 and page_type not in SKIP_TYPES:
        issues.append("내용이 비어 있음")
    if re.search(r"(.{8,}?){4,}", md, re.S):
        issues.append("같은 문자열이 반복됨")
    return issues


async def verify_page(llm: LLM, run: Run, page: dict, read: dict) -> dict:
    """규칙 검사를 먼저 하고, 필요한 페이지만 다른 모델에게 검증을 맡긴다.

    - PDF 글자 정보와 읽은 결과가 일치하는 페이지: 두 출처가 같은 내용이므로 LLM 검증을 생략한다.
    - 그 밖의 페이지(이미지뿐이거나, 글자 정보가 화면과 다른 페이지): 다른 모델이 이미지와 대조한다.
    """
    async def work():
        md = read["markdown"]
        issues = rule_check(md, read["page_type"])
        result = {"page": page["page"], "agreement": None}
        if page["route"] == "text+vision":
            result["agreement"] = round(word_recall(page["text_layer"], md), 2)
            if not issues and result["agreement"] >= RECALL_MIN:
                return {**result, "status": "pass", "method": "rule", "issues": [], "markdown": md}
            if result["agreement"] < RECALL_MIN:
                issues.append(f"PDF 글자 정보와 화면 내용이 다름 (일치율 {result['agreement']})")

        out = await llm.chat_json(llm.cfg.model_verifier, prompts.VERIFY.replace("{markdown}", md),
                                  [page["image"]], llm.system)
        llm_issues = [str(i) for i in out.get("issues", [])]
        corrected = fix_markdown(str(out.get("corrected_markdown", "")))
        if out.get("ok") or not corrected.strip():
            return {**result, "status": "pass", "method": "llm", "issues": issues, "markdown": md}
        # 검증 담당이 고친 결과를 다시 규칙으로 검사한다. 통과하지 못하면 사람이 확인하도록 표시한다.
        if rule_check(corrected, read["page_type"]):
            return {**result, "status": "flagged", "method": "llm", "issues": issues + llm_issues, "markdown": md}
        return {**result, "status": "fixed", "method": "llm", "issues": issues + llm_issues, "markdown": corrected}
    return await run.cached("verify", f"p{page['page']:03d}", work)


# ---------------------------------------------------------------- 5. 그림 선별 담당
async def judge_figure(llm: LLM, run: Run, fig: dict, read: dict) -> dict:
    async def work():
        prompt = prompts.FIGURE.replace("{title}", read["title"]).replace("{page}", str(fig["page"]))
        out = await llm.chat_json(llm.cfg.model_reader, prompt, [fig["image"]], llm.system)
        return {**fig, "keep": bool(out.get("keep")), "self_contained": bool(out.get("self_contained")),
                "caption": str(out.get("caption", ""))}
    return {**await run.cached("figures", fig["id"], work), "image": fig["image"]}


def drop_text_tables(candidates: list[dict], pages: dict) -> list[dict]:
    """글자 정보가 있는 세로형 문서의 표는 그림 후보에서 뺀다.

    이런 표는 읽기 담당이 마크다운 표로 옮기고 PDF 글자 정보와 대조까지 하므로,
    잘라 낸 그림을 또 넣으면 같은 표가 두 번 나온다. 슬라이드와 스캔본의 표는 그대로 둔다.
    """
    def redundant(f):
        page = pages[f["page"]]
        return f["kind"] == "table" and page["route"] == "text+vision" and not page.get("landscape", True)
    return [f for f in candidates if not redundant(f)]


def choose_figures(judged: list[dict], reads: dict, pages: dict) -> list[dict]:
    """정리 자료에 넣을 그림을 확정한다.

    - 쓸 만하고 그림만으로 이해되는 것: 잘라 낸 그림을 쓴다.
    - 쓸 만하지만 설명 글자가 잘린 것: 페이지 전체 이미지로 대신한다.
    - 한 페이지에서 그림이 3개 이상 잘린 경우: 큰 도식이 조각난 것이므로 페이지 전체 이미지로 대신한다.
    - 시각 자료가 있다고 읽혔는데 잘라 낸 그림이 없는 페이지: 페이지 전체 이미지를 쓴다.
      단, 세로로 긴 문서(교재, 논문)는 한 쪽이 대부분 글이므로 도식이 중심인 페이지에만 적용한다.
    """
    chosen, whole = [], {}
    kept_pages = set()
    per_page = Counter(f["page"] for f in judged if f["keep"])
    for f in judged:
        if not f["keep"]:
            continue
        kept_pages.add(f["page"])
        if per_page[f["page"]] > FIG_MAX_PER_PAGE:
            whole.setdefault(f["page"], reads[f["page"]]["visual_summary"] or f["caption"])
        elif f["self_contained"]:
            chosen.append({"id": f["id"], "page": f["page"], "image": f["image"], "caption": f["caption"]})
        else:
            whole[f["page"]] = f["caption"]
    for n, r in reads.items():
        wanted = ("diagram", "table", "content") if pages[n].get("landscape", True) else ("diagram",)
        if r["has_visual"] and n not in kept_pages and r["page_type"] in wanted:
            whole.setdefault(n, r["visual_summary"])
    for n, caption in whole.items():
        chosen.append({"id": f"p{n:03d}_slide", "page": n, "image": pages[n]["image"],
                       "caption": caption or reads[n]["title"]})
    return sorted(chosen, key=lambda f: (f["page"], f["id"]))


# ---------------------------------------------------------------- 6~7. 단원 나누기, 정리, 출제
def _flat(text) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


async def propose_outline(llm: LLM, run: Run, verified: list[dict], reads: dict) -> dict:
    """목차 담당: 읽은 결과 전체를 보고 자료의 종류, 주제, 단원 구성을 제안한다."""
    async def work():
        lines = [f"{v['page']} | {reads[v['page']]['page_type']} | {_flat(reads[v['page']]['title'])[:40]} | "
                 f"{_flat(v['markdown'])[:90]}" for v in verified]
        prompt = (prompts.OUTLINE.replace("{pages}", "\n".join(lines))
                  .replace("{max_pages}", str(SECTION_MAX_PAGES)))
        out = await llm.chat_json(llm.cfg.model_writer, prompt, system=llm.system)
        return {"kind": _flat(out.get("kind", ""))[:20], "subject": _flat(out.get("subject", ""))[:40],
                "language": _flat(out.get("language", ""))[:20], "summary": _flat(out.get("summary", ""))[:200],
                "sections": out.get("sections") if isinstance(out.get("sections"), list) else []}
    return await run.cached("outline", run.key("outline"), work)


def apply_outline(outline: dict, verified: list[dict], reads: dict) -> tuple[list[dict], str]:
    """제안된 목차를 코드가 검사해서 단원으로 만든다. 쓸 수 없으면 구분 페이지 기준으로 나눈다.

    제안에서 믿는 것은 '단원이 시작하는 쪽'뿐이다. 단원의 끝은 다음 단원의 시작 바로 앞으로 코드가 정하므로,
    페이지가 겹치거나 빠지는 일이 생기지 않는다.
    """
    page_nos = {v["page"] for v in verified}
    starts = {}
    for s in outline.get("sections", []):
        if not isinstance(s, dict):
            continue
        try:
            start = int(s.get("start"))
        except (TypeError, ValueError):
            continue
        title = _flat(s.get("title", ""))
        if start in page_nos and title and start not in starts:
            starts[start] = title[:60]
    if not starts:
        return split_sections(verified, reads), "구분 페이지 기준"

    cuts = sorted(starts)
    sections = [{"title": starts[c], "pages": []} for c in cuts]
    for v in verified:
        if reads[v["page"]]["page_type"] in SKIP_TYPES:
            continue
        idx = max(0, sum(c <= v["page"] for c in cuts) - 1)   # 첫 단원보다 앞에 있는 페이지는 첫 단원에 넣는다
        sections[idx]["pages"].append(v)
    return _chunk([s for s in sections if s["pages"]]), "목차 담당의 제안"


def split_sections(verified: list[dict], reads: dict) -> list[dict]:
    """divider 페이지를 기준으로 단원을 나눈다 (목차 제안을 쓸 수 없을 때의 대체 방법)."""
    sections, current = [], {"title": "개요", "pages": []}
    for v in verified:
        r = reads[v["page"]]
        if r["page_type"] == "divider":
            if current["pages"]:
                sections.append(current)
            current = {"title": _flat(r["title"] or v["markdown"][:40]), "pages": []}
            continue
        if r["page_type"] in SKIP_TYPES:
            continue
        current["pages"].append(v)
    if current["pages"]:
        sections.append(current)
    return _chunk(sections)


def _chunk(sections: list[dict], max_pages: int = SECTION_MAX_PAGES) -> list[dict]:
    """단원이 너무 길면 max_pages씩 자르고, 단원마다 ID를 붙인다."""
    out = []
    for s in sections:
        chunks = [s["pages"][i:i + max_pages] for i in range(0, len(s["pages"]), max_pages)]
        for i, chunk in enumerate(chunks):
            title = s["title"] if len(chunks) == 1 else f"{s['title']} ({i + 1}/{len(chunks)})"
            out.append({"id": f"s{len(out) + 1:02d}", "title": title, "pages": chunk})
    return out


def slides_block(section: dict) -> str:
    return "\n\n".join(f"[p.{v['page']}]\n{v['markdown']}" for v in section["pages"])


async def summarize(llm: LLM, run: Run, section: dict, figures: list[dict]) -> dict:
    async def work():
        page_set = {v["page"] for v in section["pages"]}
        figs = [f for f in figures if f["page"] in page_set]
        fig_list = "\n".join(f"- {f['id']} (p.{f['page']}): {f['caption']}" for f in figs) or "(없음)"
        prompt = (prompts.SUMMARIZE.replace("{slides}", slides_block(section))
                  .replace("{figures}", fig_list).replace("{section_title}", section["title"]))
        md = await llm.chat(llm.cfg.model_writer, prompt, system=llm.system)
        return {"id": section["id"], "title": section["title"], "markdown": md.strip()}
    return await run.cached("sections", run.key(section["id"]), work)


async def make_quiz(llm: LLM, run: Run, section: dict, n_mc: int, n_sa: int) -> dict:
    """문제를 만들고, 근거 인용문이 실제로 그 페이지에 있는지 코드로 확인한다(근거 없는 문제는 버린다)."""
    async def work():
        prompt = (prompts.QUIZ.replace("{slides}", slides_block(section))
                  .replace("{n_mc}", str(n_mc)).replace("{n_sa}", str(n_sa)))
        out = await llm.chat_json(llm.cfg.model_writer, prompt, system=llm.system)
        by_page = {v["page"]: v["markdown"] for v in section["pages"]}
        kept, dropped = [], []
        for q in out.get("questions", []):
            reason = check_question(q, by_page)
            (dropped if reason else kept).append({**q, **({"dropped": reason} if reason else {})})
        return {"id": section["id"], "title": section["title"], "questions": kept, "dropped": dropped}
    return await run.cached("quiz", run.key(section["id"]), work)


def check_question(q: dict, by_page: dict) -> str:
    """통과하면 빈 문자열, 아니면 버리는 이유를 돌려준다."""
    if q.get("type") == "객관식":
        if len(q.get("options", [])) != 4 or q.get("answer") not in (1, 2, 3, 4):
            return "객관식 형식 오류"
    try:
        page = int(q.get("page"))
    except (TypeError, ValueError):
        return "근거 페이지 없음"
    if page not in by_page:
        return "근거 페이지가 이 단원에 없음"
    evidence = str(q.get("evidence", ""))
    if len(norm(evidence)) < 6:
        return "근거 인용문 없음"
    if word_recall(evidence, by_page[page]) < 0.8:
        return "근거 인용문이 해당 페이지에 없음"
    return ""
