"""Anthropic Messages API(/v1/messages) 형식의 호출.

학교 게이트웨이는 Claude 모델을 OpenAI 호환 주소가 아니라 이 형식으로만 내준다.
API 주소와 키는 설정에 적은 것을 그대로 쓰고, 주소 끝의 /v1만 떼어서 쓴다.
어느 모델을 이 형식으로 보낼지는 LLM.send가 실제 응답을 보고 정한다.
"""
import base64
import re
from pathlib import Path

import anthropic

from .config import Config

MAX_TOKENS = 16000     # 응답 하나의 상한 (생각에 쓴 토큰도 여기에 포함된다)
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
RETRYABLE = (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.APITimeoutError,
             anthropic.InternalServerError)


class Refused(RuntimeError):
    """모델이 요청을 거절했다. 같은 모델에 다시 보내도 결과가 같으므로 재시도하지 않는다."""


StatusError = anthropic.APIStatusError


def protocol_order(model: str) -> list[str]:
    """먼저 시도할 형식의 순서. 이름은 순서를 정하는 데에만 쓰고, 실제 판별은 응답으로 한다."""
    return ["anthropic", "openai"] if model.lower().startswith("claude") else ["openai", "anthropic"]


def try_other(error: Exception) -> bool:
    """다른 형식으로 보내 볼 만한 응답인지 본다.

    404, 405: 이 형식의 주소가 없거나, 이 형식으로는 그 모델을 내주지 않는다.
    401, 403: 한쪽 형식만 받는 서버는 다른 형식의 요청을 인증 실패로 답하기도 한다.
    """
    return getattr(error, "status_code", None) in (401, 403, 404, 405)


def root_url(base_url: str) -> str:
    """https://host/v1 형태의 주소에서 /v1을 뗀다. SDK가 /v1/messages를 직접 붙이기 때문이다."""
    return re.sub(r"/v1/?$", "", base_url.strip())


def image_block(path: Path) -> dict:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


class Claude:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        # 재시도와 예비 모델 전환은 LLM.chat이 맡으므로 SDK의 재시도는 끈다
        self.client = anthropic.AsyncAnthropic(base_url=root_url(cfg.base_url), api_key=cfg.api_key,
                                               max_retries=0, timeout=300)

    async def chat(self, model: str, prompt: str, images=(), system: str = "") -> tuple[str, int, int]:
        """(답, 입력 토큰 수, 출력 토큰 수)를 돌려준다. JSON이 필요한 요청은 프롬프트의 지시만으로 받는다."""
        content = [image_block(Path(p)) for p in images] + [{"type": "text", "text": prompt}]
        kwargs = {"model": model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": content}]}
        if system:
            kwargs["system"] = system
        if self.cfg.reasoning_effort in EFFORTS:
            kwargs["output_config"] = {"effort": self.cfg.reasoning_effort}
        # 게이트웨이가 긴 응답에는 스트리밍을 요구하므로, 스트리밍으로 받아서 완성된 응답만 꺼낸다
        async with self.client.messages.stream(**kwargs) as stream:
            resp = await stream.get_final_message()
        if resp.stop_reason == "refusal":
            category = getattr(resp.stop_details, "category", None) or "분류 없음"
            raise Refused(f"{model}이(가) 이 요청을 거절했습니다 ({category}).")
        text = "".join(block.text for block in resp.content if block.type == "text")
        return text, resp.usage.input_tokens or 0, resp.usage.output_tokens or 0
