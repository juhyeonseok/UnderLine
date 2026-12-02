"""LLM 호출 담당. OpenAI 호환 형식과 Anthropic 형식(claude.py)을 지원한다.
어느 형식으로 보낼지는 모델마다 실제로 보내 보고 정한다 (한 형식에서 404가 오면 다른 형식으로 보낸다).

하위 작업자(worker)는 모두 이 클래스의 chat()을 호출한다. 여기서 세 가지를 책임진다.
1. 동시 실행 수 제한 (Semaphore)
2. 분당 요청 수 제한 (RateLimiter)
3. 한도 초과(429)나 서버 오류가 나면 기다렸다가 재시도
4. 모델 이름을 쉼표로 여러 개 적으면 요청을 번갈아 나눠 보낸다 (한도가 모델별로 따로 걸리기 때문)
5. 같은 모델이 계속 막히면 다른 모델로 바꾼다
"""
import asyncio
import base64
import itertools
import json
import random
import re
import time
from collections import defaultdict, deque
from pathlib import Path

import openai

from . import claude, prompts
from .config import Config

MAX_ATTEMPTS = 10      # 요청 하나를 최대 몇 번까지 시도할지
FALLBACK_AFTER = 3     # 이 횟수만큼 실패하면 예비 모델로 바꾼다
RETRYABLE = (openai.RateLimitError, openai.APIConnectionError, openai.APITimeoutError,
             openai.InternalServerError) + claude.RETRYABLE


class RateLimiter:
    """최근 60초 동안 보낸 요청 수가 상한을 넘지 않도록 기다리게 한다."""

    def __init__(self, max_per_min: int):
        self.max = max_per_min
        self.sent = deque()
        self.lock = asyncio.Lock()

    async def wait(self):
        async with self.lock:
            while True:
                now = time.monotonic()
                while self.sent and now - self.sent[0] > 60:
                    self.sent.popleft()
                if len(self.sent) < self.max:
                    self.sent.append(now)
                    return
                await asyncio.sleep(60 - (now - self.sent[0]) + 0.05)


def image_part(path: Path) -> dict:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def parse_json(text: str) -> dict:
    """모델이 코드 블록이나 앞뒤 설명을 붙여도 JSON 객체만 꺼낸다."""
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


class LLM:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = openai.AsyncOpenAI(base_url=cfg.base_url, api_key=cfg.api_key,
                                         max_retries=0, timeout=300)
        self.claude = None               # Anthropic 형식으로 처음 보낼 때 만든다
        self.protocol = {}               # 모델 → 실제로 통한 형식 ("openai" 또는 "anthropic")
        self.plain_json = set()          # JSON 모드 옵션을 거부해서, 옵션 없이 보내는 모델
        self.sem = asyncio.Semaphore(cfg.max_concurrency)
        self.limiter = RateLimiter(cfg.max_rpm)
        self.system = prompts.SYSTEM     # 작업자 공통의 역할 설명. 자료의 종류와 주제를 알아낸 뒤에 보강된다
        self.turn = itertools.count()   # 여러 모델에 요청을 번갈아 배정할 때 쓰는 순번
        self.usage = defaultdict(lambda: {"requests": 0, "input_tokens": 0, "output_tokens": 0,
                                          "retries": 0})

    async def send(self, model: str, prompt: str, images, system: str, json_mode: bool) -> tuple[str, int, int]:
        """요청 하나를 보내고 (답, 입력 토큰 수, 출력 토큰 수)를 돌려준다.

        모델이 어느 형식으로 제공되는지는 이름만으로 알 수 없으므로, 한 형식에서 "없는 모델"이라고 하면
        다른 형식으로 한 번 더 보낸다. 통한 형식은 기억해 두고 다음부터는 그 형식으로만 보낸다.
        """
        known = self.protocol.get(model)
        first_error = None
        for protocol in ([known] if known else claude.protocol_order(model)):
            try:
                if protocol == "anthropic":
                    if self.claude is None:
                        self.claude = claude.Claude(self.cfg)
                    out = await self.claude.chat(model, prompt, images, system)
                else:
                    out = await self.send_openai(model, prompt, images, system, json_mode)
                self.protocol[model] = protocol
                return out
            except (openai.APIStatusError, claude.StatusError) as e:
                if not claude.try_other(e):
                    raise          # 한도 초과나 잘못된 요청처럼, 이 형식으로 모델에 닿았다는 뜻의 오류
                first_error = first_error or e
        raise first_error          # 두 형식 모두 안 되면 먼저 시도한 형식의 오류를 알린다

    async def send_openai(self, model: str, prompt: str, images, system: str, json_mode: bool) -> tuple[str, int, int]:
        content = [{"type": "text", "text": prompt}] + [image_part(Path(p)) for p in images]
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": content})
        kwargs = {"model": model, "messages": messages}
        if json_mode and model not in self.plain_json:
            kwargs["response_format"] = {"type": "json_object"}
        if self.cfg.reasoning_effort:
            kwargs["reasoning_effort"] = self.cfg.reasoning_effort
        try:
            resp = await self.client.chat.completions.create(**kwargs)
        except openai.BadRequestError:
            # JSON 모드 옵션을 받지 않는 API가 있다. 옵션 없이 한 번 더 보내고, 형식은 프롬프트의 지시에 맡긴다.
            if "response_format" not in kwargs:
                raise
            del kwargs["response_format"]
            resp = await self.client.chat.completions.create(**kwargs)
            self.plain_json.add(model)
        used = resp.usage
        return (resp.choices[0].message.content or "",
                (used.prompt_tokens or 0) if used else 0, (used.completion_tokens or 0) if used else 0)

    async def chat(self, model: str, prompt: str, images=(), system: str = "",
                   json_mode: bool = False) -> str:
        # "모델A,모델B"처럼 여러 개가 주어지면 요청마다 번갈아 고른다
        pool = [m.strip() for m in model.split(",") if m.strip()]
        slot = next(self.turn)
        model = pool[slot % len(pool)]

        async with self.sem:
            for attempt in range(MAX_ATTEMPTS):
                await self.limiter.wait()
                try:
                    text, tokens_in, tokens_out = await self.send(model, prompt, images, system, json_mode)
                    break
                except claude.Refused:
                    # 거절은 같은 모델에 다시 보내도 같으므로, 예비 모델이 있을 때만 한 번 넘긴다
                    fallback = self.cfg.model_fallback
                    if not fallback or fallback == model or attempt == MAX_ATTEMPTS - 1:
                        raise
                    self.usage[model]["fallbacks"] = self.usage[model].get("fallbacks", 0) + 1
                    model = fallback
                except RETRYABLE as e:
                    self.usage[model]["retries"] += 1
                    if attempt == MAX_ATTEMPTS - 1:
                        raise
                    # 막힌 모델을 계속 두드리지 않고 다른 모델로 넘어간다 (모델별 한도가 따로이기 때문).
                    # 여러 모델을 번갈아 쓰는 역할은 바로 다음 모델로, 모델이 하나인 역할은 세 번 실패한 뒤 예비 모델로 간다.
                    fallback = self.cfg.model_fallback
                    if len(pool) > 1:
                        slot += 1
                        fallback = pool[slot % len(pool)]
                    if (len(pool) > 1 or attempt + 1 >= FALLBACK_AFTER) and fallback and model != fallback:
                        self.usage[model]["fallbacks"] = self.usage[model].get("fallbacks", 0) + 1
                        model = fallback
                    retry_after = getattr(getattr(e, "response", None), "headers", {}).get("retry-after")
                    # 대기 시간은 실패할수록 늘린다. 여러 모델을 번갈아 쓸 때는 모든 모델을 한 번씩 시도한 뒤에 늘린다.
                    delay = float(retry_after) if retry_after else min(2 ** (attempt // len(pool) + 1), 30)
                    await asyncio.sleep(delay + random.random())
        u = self.usage[model]
        u["requests"] += 1
        u["input_tokens"] += tokens_in
        u["output_tokens"] += tokens_out
        return text

    async def chat_json(self, model: str, prompt: str, images=(), system: str = "") -> dict:
        """JSON 객체로 답을 받는다. 형식이 깨지면 한 번 더 시킨다."""
        for _ in range(2):
            text = await self.chat(model, prompt, images, system, json_mode=True)
            try:
                return parse_json(text)
            except (json.JSONDecodeError, AttributeError):
                continue
        raise ValueError(f"{model}: JSON 형식이 아닌 응답이 두 번 반환되었습니다.")
