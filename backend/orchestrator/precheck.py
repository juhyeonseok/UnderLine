"""PDF를 올리자마자 코드만으로 살펴본다. LLM을 부르지 않으므로 바로 끝난다.

화면은 이 결과로 "어떤 자료인지, 호출이 몇 건쯤 필요한지"를 실행 전에 보여 준다.
"""
from pathlib import Path

import pymupdf

TEXT_LAYER_MIN = 30   # 이 글자 수 이상이면 'PDF에 글자 정보가 있는 페이지'로 본다
SAMPLE_MAX = 80       # 큰 파일은 이 수만큼만 고르게 뽑아서 본다


def inspect_pdf(pdf: Path) -> dict:
    doc = pymupdf.open(pdf)
    if doc.needs_pass:
        raise ValueError("암호가 걸린 PDF는 처리할 수 없습니다.")
    n = doc.page_count
    if n == 0:
        raise ValueError("페이지가 없는 PDF입니다.")
    step = max(1, n // SAMPLE_MAX)
    sample = [doc[i] for i in range(0, n, step)]
    chars = [len(p.get_text().strip()) for p in sample]
    landscape = sum(p.rect.width > p.rect.height for p in sample) / len(sample)
    image_only = sum(c < TEXT_LAYER_MIN for c in chars) / len(sample)
    avg_chars = round(sum(chars) / len(sample))

    if landscape >= 0.6:
        layout = "슬라이드형"
    elif image_only >= 0.8:
        layout = "스캔 문서"
    else:
        layout = "문서형"

    # 호출 수 추정: 읽기는 쪽마다 1건, 검증은 글자 정보가 없는 쪽과 일부 불일치 쪽, 그림 선별은 쪽당 약 0.6건(슬라이드 기준),
    # 정리와 출제는 단원(약 8쪽)마다 2건, 목차 파악 1건과 보완 라운드 약 15건.
    verify = n * (image_only + 0.3 * (1 - image_only))
    figures = n * (0.6 if layout == "슬라이드형" else 0.25)
    sections = max(1, round(n / 8))
    calls = round(n + verify + figures + sections * 2 + 16)
    return {
        "pages": n,
        "layout": layout,
        "landscape_ratio": round(landscape, 2),
        "image_only_ratio": round(image_only, 2),
        "avg_chars_per_page": avg_chars,
        "meta_title": (doc.metadata or {}).get("title", "") or "",
        "estimate": {"llm_calls": calls, "minutes": max(1, round((60 + n * 10) / 60))},
    }
