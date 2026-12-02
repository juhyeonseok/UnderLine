"""설정: .env 파일에서 API 주소, 키, 역할별 모델, 호출 한도를 읽는다."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]          # 저장소 최상위 폴더
ENV_FILE = ROOT / ".env"
load_dotenv(ENV_FILE)

# 올린 PDF, 실행 중간 결과, DB를 두는 곳. 저작권이 있는 자료가 들어가므로 저장소에는 올리지 않는다.
STORAGE = Path(os.environ.get("STORAGE_DIR") or ROOT / "storage")
UPLOADS = STORAGE / "uploads"
RUNS = STORAGE / "runs"


@dataclass(frozen=True)
class Config:
    base_url: str
    api_key: str
    model_reader: str      # 페이지 읽기, 그림 선별 (호출이 많으므로 저렴한 모델)
    model_verifier: str    # 읽기 결과 검증 (읽기 담당과 다른 모델로 교차 확인)
    model_writer: str      # 목차 파악, 정리, 문제 출제 (호출이 적고 품질이 중요)
    model_fallback: str    # 위 모델이 계속 막힐 때 대신 쓸 예비 모델 (빈 값이면 사용 안 함)
    max_concurrency: int   # 동시에 실행할 하위 작업자 수
    max_rpm: int           # 분당 요청 수 상한
    reasoning_effort: str  # 추론 모델의 effort (빈 값이면 보내지 않음)
    mineru_cmd: str        # MinerU 실행 명령 (빈 값이면 그림 잘라 내기를 건너뜀)


def load() -> Config:
    env = os.environ.get
    return Config(
        base_url=env("OPENAI_BASE_URL", "http://localhost:11434/v1"),
        api_key=env("OPENAI_API_KEY", "ollama"),
        model_reader=env("MODEL_READER") or "gemma4:26b",
        model_verifier=env("MODEL_VERIFIER") or env("MODEL_READER") or "gemma4:26b",
        model_writer=env("MODEL_WRITER") or env("MODEL_READER") or "gemma4:26b",
        model_fallback=env("MODEL_FALLBACK", ""),
        max_concurrency=int(env("MAX_CONCURRENCY") or 6),
        max_rpm=int(env("MAX_REQUESTS_PER_MIN") or 45),
        reasoning_effort=env("REASONING_EFFORT", ""),
        mineru_cmd=env("MINERU_CMD", ""),
    )
