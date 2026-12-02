"""LLM 연결 설정. 값은 .env 파일에 저장하고, API 키는 화면으로 다시 내보내지 않는다."""
import base64
import os
import re
from concurrent.futures import ThreadPoolExecutor

import anthropic
import openai
import pymupdf
from dotenv import set_key

from orchestrator import claude, config

# (설정 이름, 화면에 보이는 이름, 페이지 이미지를 받는지). 이미지를 받는 역할의 모델은 이미지를 읽을 수 있어야 한다.
ROLES = (("model_reader", "읽기 담당", True), ("model_verifier", "검증 담당", True),
         ("model_writer", "정리·출제 담당", False))


class SettingsError(ValueError):
    pass


def is_local(base_url: str) -> bool:
    return bool(re.search(r"//(localhost|127\.0\.0\.1|\[::1\])[:/]", base_url))


def save_env(values: dict) -> None:
    """설정을 .env 파일과 현재 프로세스에 함께 반영한다."""
    config.ENV_FILE.touch(exist_ok=True)
    for key, value in values.items():
        set_key(str(config.ENV_FILE), key, str(value), quote_mode="never")
        os.environ[key] = str(value)


def current() -> dict:
    """화면에 보여 줄 설정. 키 자체는 넣지 않고 '설정되어 있는지'만 알린다."""
    cfg = config.load()
    has_key = bool(os.environ.get("OPENAI_API_KEY"))
    return {"base_url": cfg.base_url, "has_key": has_key,
            "model_reader": cfg.model_reader, "model_verifier": cfg.model_verifier,
            "model_writer": cfg.model_writer, "model_fallback": cfg.model_fallback,
            "max_concurrency": cfg.max_concurrency, "has_mineru": bool(cfg.mineru_cmd),
            "is_local": is_local(cfg.base_url), "ready": has_key or is_local(cfg.base_url)}


def suggest_roles(models: list[str], base_url: str) -> dict:
    """사용할 수 있는 모델 목록을 보고 역할별 모델을 정한다.

    원격 API: 호출이 가장 많은 읽기 담당은 두 모델에 나눠 보내고, 검증 담당은 읽기 담당과 다른 모델로 둔다.
    로컬(Ollama): GPU 하나를 나눠 쓰므로 모델 하나로 통일하고 동시 실행을 1로 둔다.
    """
    def pick(preferred: list[str], exclude=()) -> list[str]:
        return [m for m in preferred if m in models and m not in exclude]

    if is_local(base_url):
        vision = [m for m in models if re.search(r"gemma|llava|vision|qwen.*vl|minicpm|pixtral", m, re.I)]
        one = (vision or models or [""])[0]
        return {"model_reader": one, "model_verifier": one, "model_writer": one, "model_fallback": "",
                "max_concurrency": 1, "note": "로컬 서버이므로 모델 하나로 통일하고 동시 실행을 1로 정했습니다."}

    readers = pick(["gpt-5.4-mini", "gpt-6-luna", "gpt-5.6-luna", "gpt-5-mini"])[:2]
    verifier = pick(["gpt-5.6-luna", "gpt-6-luna", "gpt-5.4-mini", "gpt-5-mini"], exclude=readers)
    writer = pick(["gpt-5.6-terra", "gpt-6-terra", "gpt-5.6-sol", "gpt-6-sol", "gpt-5.5", "gpt-5.4", "gpt-6-luna"])
    if not readers:  # 처음 보는 API: 이름에 mini가 들어간 모델을 읽기 담당으로, 없으면 첫 모델로 통일한다
        minis = [m for m in models if "mini" in m.lower()]
        readers = (minis or models)[:1]
    first = readers[0] if readers else ""
    return {"model_reader": ",".join(readers), "model_verifier": (verifier or readers[-1:] or [""])[0],
            "model_writer": (writer or [first])[0], "model_fallback": first, "max_concurrency": 6,
            "note": "읽기 담당은 두 모델에 요청을 나눠 보내고, 검증 담당은 읽기 담당과 다른 모델로 정했습니다."}


def resolve_key(base_url: str, api_key: str) -> str:
    key = api_key or os.environ.get("OPENAI_API_KEY") or ("ollama" if is_local(base_url) else "")
    if not key:
        raise SettingsError("API 키를 입력해 주세요.")
    return key


def list_models(base_url: str, key: str) -> list[dict]:
    """모델 목록. vision은 이미지를 읽을 수 있는지이고, API가 알려 주지 않으면 None이다.

    목록을 내주지 않는 API도 있으므로, 서버에 닿기만 하면 빈 목록을 돌려준다 (모델 이름은 화면에서 직접 입력한다).
    """
    auth_failed = False
    try:
        listed = openai.OpenAI(base_url=base_url, api_key=key, timeout=20, max_retries=1).models.list()
        models = []
        for m in listed.data:
            modalities = m.to_dict().get("input_modalities")
            models.append({"id": m.id, "vision": ("image" in modalities) if isinstance(modalities, list) else None})
        if models:
            return sorted(models, key=lambda m: m["id"])
    except openai.APIConnectionError:
        raise SettingsError("서버에 연결하지 못했습니다. API 주소를 확인해 주세요.")
    except openai.AuthenticationError:
        auth_failed = True
    except Exception:
        pass
    try:   # Anthropic 형식의 목록. 주소는 같고 요청 헤더와 응답의 모양이 다르다.
        client = anthropic.Anthropic(base_url=claude.root_url(base_url), api_key=key, timeout=20, max_retries=1)
        return sorted(({"id": m.id, "vision": None} for m in client.models.list(limit=1000)), key=lambda m: m["id"])
    except anthropic.AuthenticationError:
        auth_failed = True
    except Exception:
        pass
    if auth_failed:
        raise SettingsError("키가 올바르지 않습니다. (인증 실패)")
    return []


def connect(base_url: str, api_key: str) -> dict:
    """주소와 키로 모델 목록을 불러와서 연결을 확인하고, 역할별 모델을 제안한다. 저장은 하지 않는다."""
    if not re.match(r"https?://", base_url):
        raise SettingsError("API 주소는 http:// 또는 https:// 로 시작해야 합니다.")
    models = list_models(base_url, resolve_key(base_url, api_key))
    return {"models": models, "suggestion": suggest_roles([m["id"] for m in models], base_url)}


def white_png() -> str:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 64), False)
    pix.clear_with(255)
    return base64.standard_b64encode(pix.tobytes("png")).decode()


def ask_once(protocol: str, base_url: str, key: str, model: str, png: str | None) -> None:
    """확인 요청 하나를 보낸다. png를 주면 그 이미지를 함께 보낸다. 실패하면 SDK의 예외가 그대로 나온다."""
    ask = "ok라고만 답하세요."
    timeout = 120 if is_local(base_url) else 60
    if protocol == "anthropic":
        image = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png}}] if png else []
        client = anthropic.Anthropic(base_url=claude.root_url(base_url), api_key=key, timeout=timeout, max_retries=1)
        client.messages.create(model=model, max_tokens=1024,
                               messages=[{"role": "user", "content": image + [{"type": "text", "text": ask}]}])
    else:
        image = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}] if png else []
        client = openai.OpenAI(base_url=base_url, api_key=key, timeout=timeout, max_retries=1)
        client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": [{"type": "text", "text": ask}] + image}])


def probe(base_url: str, key: str, model: str, role: str, with_image: bool, key_ok: bool) -> str | None:
    """모델에 작은 요청을 실제로 보내서 쓸 수 있는지 확인한다. 문제가 있으면 화면에 보여 줄 문장을 돌려준다.

    실행할 때와 같은 순서로 두 형식(OpenAI 호환, Anthropic)을 차례로 시도한다.
    key_ok는 모델 목록을 받아서 키가 맞다는 것을 이미 확인했는지이다.
    """
    png = white_png() if with_image else None
    auth_failed = missing = False
    for protocol in claude.protocol_order(model):
        try:
            ask_once(protocol, base_url, key, model, png)
            return None
        except (openai.BadRequestError, anthropic.BadRequestError) as e:
            if with_image and re.search(r"image|vision|multimodal", str(e), re.I):
                return f"{model}: 이미지를 읽지 못하는 모델입니다. {role}은 이미지를 읽을 수 있는 모델로 바꿔 주세요."
            return f"{model}: 이 모델로 보낸 확인 요청이 거부되었습니다. 다른 모델로 바꿔 주세요. ({str(e)[:120]})"
        except (openai.APIStatusError, anthropic.APIStatusError) as e:
            if not claude.try_other(e):
                return None   # 한도 초과나 서버 오류처럼 모델의 능력과 무관한 실패는 저장을 막지 않는다
            if e.status_code in (401, 403):
                auth_failed = True
            else:
                missing = True
        except Exception:
            return None       # 연결 문제나 시간 초과도 저장을 막지 않는다
    if key_ok or not auth_failed:
        return f"{model}: 이 API에서 찾을 수 없는 모델입니다. 이름을 확인하거나 다른 모델로 바꿔 주세요."
    if missing:   # 목록이 없는 API라서 키와 모델 이름 중 어느 쪽이 틀렸는지 가릴 수 없다
        return f"{model}: 모델을 찾지 못했거나 키가 올바르지 않습니다. 모델 이름과 API 키를 확인해 주세요."
    raise SettingsError("키가 올바르지 않습니다. (인증 실패)")


def check_roles(base_url: str, key: str, values: dict) -> list[str]:
    """역할에 배정된 모델을 쓸 수 있는지 확인하고, 문제를 문장으로 돌려준다.

    API가 목록으로 알려 주는 정보는 그대로 쓰고, 목록으로 알 수 없는 것만 실제로 요청을 보내서 확인한다.
    - 이미지를 받는 역할: 이미지를 읽는지 모르는 모델에는 작은 이미지를 한 장 보내 본다.
    - 그 밖의 역할: 목록에 없는 모델(직접 입력한 모델)에는 짧은 글을 보내 본다.
    """
    known = {m["id"]: m["vision"] for m in list_models(base_url, key)}
    targets: dict[str, tuple[str, bool]] = {}   # 모델 → (역할 이름, 이미지를 받는지)
    for field, role, with_image in ROLES:
        for model in str(values.get(field, "")).split(","):
            if model.strip():
                targets.setdefault(model.strip(), (role, with_image))
    problems, to_probe = [], []
    for model, (role, with_image) in targets.items():
        if with_image and known.get(model) is False:
            problems.append(f"{model}: 이미지를 읽지 못하는 모델입니다. {role}은 이미지를 읽을 수 있는 모델로 바꿔 주세요.")
        elif (with_image and known.get(model) is None) or (not with_image and model not in known):
            to_probe.append((model, role, with_image))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda t: probe(base_url, key, *t, key_ok=bool(known)), to_probe))
    return problems + [r for r in results if r]


def save(data: dict) -> dict:
    base_url = str(data.get("base_url", "")).strip()
    reader = str(data.get("model_reader", "")).strip()
    if not re.match(r"https?://", base_url):
        raise SettingsError("API 주소는 http:// 또는 https:// 로 시작해야 합니다.")
    if not reader:
        raise SettingsError("읽기 담당 모델을 정해 주세요.")
    try:
        concurrency = max(1, min(8, int(data.get("max_concurrency") or 6)))
    except (TypeError, ValueError):
        concurrency = 6
    values = {"OPENAI_BASE_URL": base_url, "MODEL_READER": reader,
              "MODEL_VERIFIER": str(data.get("model_verifier", "")).strip() or reader,
              "MODEL_WRITER": str(data.get("model_writer", "")).strip() or reader,
              "MODEL_FALLBACK": str(data.get("model_fallback", "")).strip(),
              "MAX_CONCURRENCY": concurrency}
    api_key = str(data.get("api_key", "")).strip()
    if data.get("check"):   # 화면에서 저장할 때: 문제가 있으면 아무것도 저장하지 않는다
        problems = check_roles(base_url, resolve_key(base_url, api_key), {
            "model_reader": values["MODEL_READER"], "model_verifier": values["MODEL_VERIFIER"],
            "model_writer": values["MODEL_WRITER"]})
        if problems:
            raise SettingsError(" ".join(problems))
    if api_key:
        values["OPENAI_API_KEY"] = api_key
    elif is_local(base_url) and not os.environ.get("OPENAI_API_KEY"):
        values["OPENAI_API_KEY"] = "ollama"
    save_env(values)
    return current()
