"""실행 결과 저장소. 작업 하나가 끝날 때마다 JSON 파일로 저장해서, 다시 실행하면 끝난 작업은 건너뛴다."""
import hashlib
import json
from pathlib import Path

from .config import RUNS


def digest(value) -> str:
    """값을 짧은 해시로 바꾼다. 저장 이름에 붙여서, 조건이 달라지면 이전 결과를 재사용하지 않게 한다."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


class Run:
    def __init__(self, pdf: Path, name: str | None = None):
        self.pdf = pdf
        self.dir = RUNS / (name or pdf.stem)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.page_key = ""   # 처리할 페이지 범위의 해시 (그림 후보처럼 범위에 따라 달라지는 결과에 쓴다)
        self.scope = ""      # 페이지 범위와 옵션의 해시 (목차, 정리, 문제처럼 옵션에 따라 달라지는 결과에 쓴다)

    def key(self, name: str) -> str:
        return f"{self.scope}_{name}" if self.scope else name

    def path(self, stage: str, name: str) -> Path:
        p = self.dir / stage / name
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def load(self, stage: str, name: str):
        p = self.path(stage, name + ".json")
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def save(self, stage: str, name: str, data) -> None:
        self.path(stage, name + ".json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    async def cached(self, stage: str, name: str, work):
        """저장된 결과가 있으면 그대로 쓰고, 없으면 work()를 실행해서 저장한다."""
        data = self.load(stage, name)
        if data is None:
            data = await work()
            self.save(stage, name, data)
        return data
