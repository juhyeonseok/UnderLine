"""읽기 담당 모델 비교 시험.

PDF에 글자 정보가 들어 있는 페이지를 골라, 그 글자를 정답으로 삼는다.
각 모델에게는 이미지로만 읽게 하고(힌트 없음), 정답 단어를 얼마나 맞게 옮겼는지 잰다.

사용법: python scripts/compare_models.py <pdf> [모델1 모델2 ...]
"""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator import config, prompts  # noqa: E402
from orchestrator.llm import LLM  # noqa: E402

DEFAULT_MODELS = ["gpt-5-nano", "gpt-5-mini", "gpt-5.4-nano", "gpt-5.4-mini", "gpt-5.6-luna", "gpt-6-luna"]
N_PAGES = 5


def norm(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()


def word_recall(truth: str, transcript: str) -> float:
    """정답의 단어 중 옮겨 적은 글에 그대로 들어 있는 단어의 비율."""
    words = [norm(w) for w in truth.split()]
    words = [w for w in words if len(w) >= 2]
    target = norm(transcript)
    return sum(w in target for w in words) / max(len(words), 1)


async def run_model(llm: LLM, model: str, pages: list) -> dict:
    async def one(img, truth):
        t = time.time()
        try:
            out = await llm.chat_json(model, prompts.READ.replace("{hint}", ""), [img], prompts.SYSTEM)
            return word_recall(truth, out.get("markdown", "")), time.time() - t, None
        except Exception as e:  # 모델마다 지원 범위가 달라서 실패도 결과로 기록한다
            return 0.0, time.time() - t, f"{type(e).__name__}: {str(e)[:120]}"

    results = await asyncio.gather(*(one(img, truth) for img, truth in pages))
    u = llm.usage[model]
    errors = [r[2] for r in results if r[2]]
    ok = [r for r in results if not r[2]]
    return {
        "model": model,
        "recall": sum(r[0] for r in ok) / max(len(ok), 1),
        "min_recall": min((r[0] for r in ok), default=0.0),
        "avg_seconds": sum(r[1] for r in ok) / max(len(ok), 1),
        "output_tokens_per_page": u["output_tokens"] / max(u["requests"], 1),
        "input_tokens_per_page": u["input_tokens"] / max(u["requests"], 1),
        "failed": len(errors),
        "error": errors[0] if errors else "",
    }


async def main():
    pdf = Path(sys.argv[1])
    models = sys.argv[2:] or DEFAULT_MODELS
    out_dir = config.ROOT / "runs" / "compare_models"
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(pdf)
    ranked = sorted(range(doc.page_count), key=lambda i: -len(doc[i].get_text()))[:N_PAGES]
    pages = []
    for i in sorted(ranked):
        img = out_dir / f"p{i + 1:03d}.jpg"
        doc[i].get_pixmap().save(img, jpg_quality=85)
        pages.append((img, doc[i].get_text()))
    print("시험 페이지:", [i + 1 for i in sorted(ranked)])

    llm = LLM(config.load())
    rows = []
    for model in models:
        row = await run_model(llm, model, pages)
        rows.append(row)
        print(f"{model:16s} 정확도 {row['recall']:.3f} (최저 {row['min_recall']:.3f}) | "
              f"{row['avg_seconds']:.1f}초/장 | 출력 {row['output_tokens_per_page']:.0f}토큰/장 | "
              f"실패 {row['failed']} {row['error']}")
    (out_dir / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
