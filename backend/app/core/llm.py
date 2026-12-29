import copy
import json
import logging
import re
import time

from groq import Groq

from backend.app.core.config import (
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    is_valid_key,
)

logger = logging.getLogger(__name__)

EXCLUDED_MODEL_KEYWORDS = (
    "whisper",
    "tts",
    "guard",
    "embed",
    "vision",
    "compound",
    "allam",
    "orpheus",
)

_CACHED_GROQ_MODELS: list[str] | None = None


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end >= start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _prepare_messages(messages: list[dict], json_mode: bool) -> list[dict]:
    msgs = copy.deepcopy(messages)
    if not json_mode:
        return msgs

    has_system = False
    for m in msgs:
        if m.get("role") == "system":
            has_system = True
            if "json" not in m.get("content", "").lower():
                m["content"] = (m.get("content", "") + " Always respond in valid JSON.").strip()
            break

    if not has_system:
        msgs.insert(0, {"role": "system", "content": "Always respond in valid JSON."})
    return msgs


def _is_chat_model(model_id: str) -> bool:
    lower = model_id.lower()
    return not any(kw in lower for kw in EXCLUDED_MODEL_KEYWORDS)


def get_available_groq_models(client: Groq | None = None) -> list[str]:
    global _CACHED_GROQ_MODELS
    if _CACHED_GROQ_MODELS is not None:
        return list(_CACHED_GROQ_MODELS)

    discovered: list[str] = []
    if is_valid_key(GROQ_API_KEY):
        try:
            groq_client = client or Groq(api_key=GROQ_API_KEY, timeout=25.0, max_retries=1)
            models_resp = groq_client.models.list()
            for item in getattr(models_resp, "data", []) or []:
                mid = getattr(item, "id", "")
                if mid and _is_chat_model(mid):
                    discovered.append(mid)
        except Exception:
            discovered = []

    ordered: list[str] = []
    for preferred in (GROQ_MODEL, "openai/gpt-oss-20b"):
        if preferred and preferred not in ordered:
            if not discovered or preferred in discovered or preferred == GROQ_MODEL:
                ordered.append(preferred)

    for mid in discovered:
        if mid not in ordered:
            ordered.append(mid)

    if not ordered and GROQ_MODEL:
        ordered.append(GROQ_MODEL)

    if discovered:
        _CACHED_GROQ_MODELS = list(ordered)
    return ordered


def _is_retryable_status(exc: Exception) -> tuple[bool, bool]:
    """Return (should_fallback, is_rate_limit)."""
    status_code = getattr(exc, "status_code", None)
    err_str = str(exc).lower()
    is_429 = status_code == 429 or "429" in err_str or "rate" in err_str
    is_503 = status_code == 503 or "503" in err_str or "unavailable" in err_str
    is_404 = status_code == 404 or "404" in err_str or "not found" in err_str or "decommissioned" in err_str
    is_json_fail = (status_code == 400 and "json_validate_failed" in err_str) or "json_validate_failed" in err_str
    return (is_429 or is_503 or is_404 or is_json_fail, is_429)


def _try_gemini(
    prepared: list[dict],
    temperature: float,
    json_mode: bool,
) -> tuple[str | None, str | None, Exception | None]:
    """Attempt a single Gemini generation call; returns (content, provider, err)."""
    if not is_valid_key(GEMINI_API_KEY):
        return (None, None, None)
    try:
        from google import genai
        from google.genai import types

        gclient = genai.Client(api_key=GEMINI_API_KEY)
        system_parts = [m["content"] for m in prepared if m.get("role") == "system"]
        user_parts = [
            f"{m.get('role', 'user').upper()}: {m.get('content', '')}"
            for m in prepared
            if m.get("role") != "system"
        ]
        prompt = "\n\n".join(user_parts)
        config_args: dict = {"temperature": temperature}
        if system_parts:
            config_args["system_instruction"] = "\n".join(system_parts)
        if json_mode:
            config_args["response_mime_type"] = "application/json"

        gresp = gclient.models.generate_content(
            model=GEMINI_FALLBACK_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(**config_args),
        )
        gcontent = gresp.text or ""
        if not gcontent.strip():
            logger.warning("Gemini model %s returned empty content.", GEMINI_FALLBACK_MODEL)
            return (None, None, RuntimeError(f"Empty content from {GEMINI_FALLBACK_MODEL}"))
        if json_mode:
            extract_json(gcontent)
        return (gcontent, f"gemini:{GEMINI_FALLBACK_MODEL}", None)
    except Exception as exc:
        logger.warning("Gemini model %s failed (%s).", GEMINI_FALLBACK_MODEL, exc)
        return (None, None, exc)


def call_llm(
    messages: list[dict],
    temperature: float = 0.0,
    json_mode: bool = False,
    prefer_gemini: bool = False,
) -> tuple[str, str]:
    prepared = _prepare_messages(messages, json_mode)
    kwargs: dict = {"temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    last_err: Exception | None = None
    saw_429 = False
    all_429 = True
    tried_groq = False
    tried_gemini = False

    if prefer_gemini and is_valid_key(GEMINI_API_KEY):
        tried_gemini = True
        gcontent, gprovider, gerr = _try_gemini(prepared, temperature, json_mode)
        if gcontent is not None and gprovider is not None:
            return (gcontent, gprovider)
        if gerr is not None:
            last_err = gerr
            logger.warning("Preferred Gemini call failed; falling back to Groq.")

    if is_valid_key(GROQ_API_KEY):
        client = Groq(api_key=GROQ_API_KEY, timeout=25.0, max_retries=1)
        models = get_available_groq_models(client)
        for attempt in range(2):
            for idx, model_name in enumerate(models):
                tried_groq = True
                try:
                    resp = client.chat.completions.create(
                        model=model_name,
                        messages=prepared,
                        **kwargs,
                    )
                    content = resp.choices[0].message.content or ""
                    if not content.strip():
                        logger.warning("Groq model %s returned empty content; trying fallback.", model_name)
                        last_err = RuntimeError(f"Empty content from {model_name}")
                        all_429 = False
                        if idx < len(models) - 1:
                            time.sleep(0.5)
                        continue
                    if json_mode:
                        try:
                            extract_json(content)
                        except Exception as parse_exc:
                            logger.warning(
                                "Groq model %s returned invalid JSON (%s); trying fallback.",
                                model_name,
                                parse_exc,
                            )
                            last_err = parse_exc
                            all_429 = False
                            if idx < len(models) - 1:
                                time.sleep(0.5)
                            continue
                    return (content, f"groq:{model_name}")
                except Exception as exc:
                    last_err = exc
                    should_fallback, is_429 = _is_retryable_status(exc)
                    if is_429:
                        saw_429 = True
                    else:
                        all_429 = False
                    if should_fallback and idx < len(models) - 1:
                        time.sleep(1.5)
                        continue
                    if not should_fallback:
                        break
            if saw_429 and all_429 and attempt == 0 and (tried_gemini or not is_valid_key(GEMINI_API_KEY)):
                time.sleep(8.0)
                continue
            break
    else:
        all_429 = False

    if not tried_gemini and is_valid_key(GEMINI_API_KEY):
        gcontent, gprovider, gerr = _try_gemini(prepared, temperature, json_mode)
        if gcontent is not None and gprovider is not None:
            return (gcontent, gprovider)
        if gerr is not None:
            last_err = gerr

    if tried_groq and saw_429 and all_429:
        raise RuntimeError(
            "Groq API đang tạm chạm giới hạn tốc độ (429). Vui lòng đợi 5-10 giây rồi thử lại."
        ) from last_err

    raise RuntimeError(f"LLM call failed: {last_err}") from last_err
