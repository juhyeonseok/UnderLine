"""출력 단계: 정리와 문제를 마크다운 한 파일로 합치고, HTML을 거쳐 PDF로 만든다."""
import re
import shutil
import subprocess
from pathlib import Path

import markdown
import pymupdf
from latex2mathml.converter import convert as tex2mml

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "google-chrome", "chromium", "chromium-browser",
]

CSS = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm;
  @bottom-center { content: counter(page) " / " counter(pages); font-size: 8.5pt; color: #888; } }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Malgun Gothic", "Noto Sans KR", sans-serif; font-size: 10pt; line-height: 1.62;
  color: #1d1d1f; word-break: keep-all; overflow-wrap: anywhere; }
h1 { font-size: 22pt; color: #12355b; border-bottom: 3px solid #12355b; padding-bottom: 6pt; margin: 0 0 6pt; }
h2 { font-size: 15pt; color: #fff; background: #12355b; padding: 5pt 10pt; border-radius: 4px;
  margin: 22pt 0 10pt; break-before: page; break-after: avoid; }
h2.first { break-before: auto; }
h3 { font-size: 12pt; color: #12355b; border-left: 4px solid #2f7dd1; padding-left: 7pt;
  margin: 16pt 0 6pt; break-after: avoid; }
p { margin: 4pt 0 6pt; } ul, ol { margin: 3pt 0 6pt; padding-left: 18pt; }
strong { color: #0b2d55; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9pt; }
tr { break-inside: avoid; } th { background: #e6eef8; color: #12355b; }
th, td { border: 1px solid #b9c7d8; padding: 3.5pt 6pt; vertical-align: top; text-align: left; }
code { font-family: Consolas, monospace; font-size: 8.8pt; background: #eef1f5; padding: 0.5pt 3pt; border-radius: 3px; }
pre { background: #f4f6f9; border: 1px solid #d5dce6; border-radius: 5px; padding: 7pt 9pt; font-size: 8.6pt;
  white-space: pre-wrap; break-inside: avoid; } pre code { background: none; padding: 0; }
blockquote { margin: 8pt 0; padding: 6pt 10pt; background: #f2f6fb; border-left: 4px solid #2f7dd1; }
p.fig { text-align: center; margin: 8pt 0 10pt; break-inside: avoid; }
p.fig img { max-width: 100%; max-height: 105mm; border: 1px solid #cfd8e3; border-radius: 4px; }
p.fig em { display: block; font-size: 8.5pt; color: #666; font-style: normal; margin-top: 2pt; }
.admonition { border-radius: 5px; padding: 6pt 10pt; margin: 6pt 0 10pt; break-inside: avoid;
  border-left: 5px solid #2f9e57; background: #eaf7ee; }
.admonition-title { font-weight: 700; color: #1f7a40; margin: 0 0 3pt; }
math[display="block"] { display: block math; margin: 6pt auto; }
"""

IMG_MAX_WIDTH = 1400   # 출력용 그림의 최대 가로 픽셀 (원본 크기로 넣으면 PDF가 수십 MB가 된다)
CODE = re.compile(r"(^```.*?^```|`[^`\n]+`)", re.S | re.M)


def _math_to_mathml(text: str):
    """코드 바깥의 $...$ 수식을 MathML로 바꾼다. 변환에 실패한 수식은 원문 그대로 둔다."""
    store = []

    def keep(tex, display):
        try:
            html = tex2mml(tex.strip(), display=display)
        except Exception:
            return None
        store.append(html)
        return f"\x00M{len(store) - 1}\x00"

    parts = CODE.split(text)
    for i in range(0, len(parts), 2):
        # 모델이 \( ... \) 나 \[ ... \] 로 쓴 수식도 같은 방식으로 처리한다
        parts[i] = re.sub(r"\\\[(.+?)\\\]", lambda m: f"$${m.group(1)}$$", parts[i], flags=re.S)
        parts[i] = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m.group(1)}$", parts[i])
        parts[i] = re.sub(r"\$\$(.+?)\$\$", lambda m: keep(m.group(1), "block") or m.group(0), parts[i], flags=re.S)
        parts[i] = re.sub(r"(?<![\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)",
                          lambda m: keep(m.group(1), "inline") or m.group(0), parts[i])
    return "".join(parts), store


def to_html(md_text: str, title: str) -> str:
    text, store = _math_to_mathml(md_text)
    html = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "admonition"])
    html = re.sub(r"\x00M(\d+)\x00", lambda m: store[int(m.group(1))], html)
    html = re.sub(r'<p>(<img alt="([^"]*)"[^>]*>)</p>',
                  lambda m: f'<p class="fig">{m.group(1)}<em>{m.group(2)}</em></p>', html)
    html = html.replace("<h2>", '<h2 class="first">', 1)
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{CSS}</style></head><body>{html}</body></html>")


def to_pdf(html_path: Path, pdf_path: Path) -> bool:
    """Chrome 또는 Edge의 인쇄 기능으로 PDF를 만든다. 브라우저가 없으면 False를 돌려준다."""
    browser = next((b for b in BROWSERS if Path(b).exists() or shutil.which(b)), None)
    if not browser:
        return False
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()],
                   check=True, capture_output=True, timeout=180)
    return pdf_path.exists()


def _output_image(src: Path, dst: Path) -> None:
    """그림을 출력용 크기의 JPEG로 저장한다. 원본 PNG를 그대로 넣으면 PDF가 수십 MB가 된다."""
    pix = pymupdf.Pixmap(str(src))
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.width > IMG_MAX_WIDTH:
        pix = pymupdf.Pixmap(pix, IMG_MAX_WIDTH, round(pix.height * IMG_MAX_WIDTH / pix.width), None)
    pix.save(str(dst), jpg_quality=88)


def _one_line(text) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def build_notes(title: str, overview: list[str], summaries: list[dict], quizzes: list[dict],
                figures: list[dict], out_dir: Path) -> str:
    """단원별 정리, 예상 문제, 정답과 해설을 하나의 마크다운으로 합친다."""
    fig_by_id = {f["id"]: f for f in figures}
    img_dir = out_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    used = set()

    def place_figure(m):
        f = fig_by_id.get(m.group(1).strip())
        if not f or f["id"] in used:
            return ""  # 목록에 없는 그림 ID를 지어냈거나 이미 넣은 그림이면 지운다
        used.add(f["id"])
        _output_image(Path(f["image"]), img_dir / f"{f['id']}.jpg")
        caption = _one_line(f["caption"]).replace('"', "'").replace("]", ")").replace("[", "(")
        return f"\n\n![{caption} (p.{f['page']})](img/{f['id']}.jpg)\n\n"

    parts = [f"# {title}", "", "> 입력한 자료만 근거로 자동 생성한 시험 대비 자료입니다.", ""]
    parts += ["## 생성 정보", "", "| 항목 | 값 |", "|---|---|"] + overview + [""]
    for s in summaries:
        body = re.sub(r"\{\{FIG:([^}]+)\}\}", place_figure, s["markdown"])
        # 그림 자리 뒤에 페이지 표기만 홀로 남은 줄은 지운다 (그림 설명에 이미 페이지가 들어간다)
        parts.append(re.sub(r"(?m)^\(p\.[\d,~\-p. ]+\)[ \t]*\n", "", body))
        parts.append("")

    questions = [q for z in quizzes for q in z["questions"]]
    if questions:
        parts += ["## 예상 문제", ""]
        for i, q in enumerate(questions, 1):
            parts.append(f"**Q{i}.** ({q['type']}) {q['question']}")
            parts.append("")
            if q["type"] == "객관식":
                parts.append("<br>\n".join(f"{'①②③④'[k]} {o}" for k, o in enumerate(q["options"])))
                parts.append("")
        parts += ["## 정답 및 해설", ""]
        for i, q in enumerate(questions, 1):
            answer = "①②③④"[q["answer"] - 1] if q["type"] == "객관식" else _one_line(q["answer"])
            parts.append(f'!!! tip "Q{i}. 정답 · 근거 p.{q["page"]}"')
            parts.append(f"    **정답:** {answer}")
            parts.append("")
            parts.append(f"    **풀이:** {_one_line(q.get('explanation', ''))}")
            parts.append("")
            parts.append(f"    **근거 문장:** \"{_one_line(q.get('evidence', ''))}\"")
            parts.append("")
    return "\n".join(parts)
