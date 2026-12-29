import os
import random
import re
import threading
import time
from contextvars import ContextVar
import requests
from typing import Optional, List, Dict, Any, Tuple
from pydantic import BaseModel
from rich.console import Console

import config
from clients.gemini_discovery import get_top_gemini_models

console = Console()


class LLMGenerationResult(BaseModel):
    """Structured result from LLM invocation with true winning provider/model attribution."""
    generated_text: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    success: bool = False
    attempts: int = 0
    fallback_used: bool = False
    error_category: Optional[str] = None
    http_status: Optional[int] = None
    error_summary: Optional[str] = None
    retried: bool = False
    circuit_opened: bool = False
    skipped_due_to_circuit: bool = False
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: float = 0.0
    stage_deadline_seconds: Optional[float] = None
    stage_elapsed_ms: float = 0.0
    remaining_budget_ms: Optional[float] = None
    semaphore_wait_ms: float = 0.0
    provider_request_ms: float = 0.0
    retry_delay_ms: float = 0.0
    provider_attempt_count: int = 0


class AIExecutionTraceEntry(BaseModel):
    """Centralized execution trace record for each AI-assisted component."""
    component_name: str
    provider: Optional[str] = None
    model: Optional[str] = None
    status: str = "fallback"  # success | fallback | error | skipped_circuit_open
    latency_ms: float = 0.0
    attempts: int = 0
    fallback_used: bool = False
    skipped_due_to_circuit: bool = False
    error_category: Optional[str] = None
    http_status: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    stage_deadline_seconds: Optional[float] = None
    stage_elapsed_ms: float = 0.0
    remaining_budget_ms: Optional[float] = None
    semaphore_wait_ms: float = 0.0
    provider_request_ms: float = 0.0
    retry_delay_ms: float = 0.0
    provider_attempt_count: int = 0


def _call_gemini_with_usage(
    model: str,
    system_prompt: str,
    user_prompt: str,
    api_key: Optional[str] = None,
    timeout_override: Optional[float] = None,
) -> Tuple[str, Optional[int], Optional[int]]:
    """Calls Google Gemini REST API and extracts actual provider-reported token usage."""
    key_to_use = api_key or config.GEMINI_API_KEY
    if not key_to_use:
        raise ValueError("GEMINI_API_KEY is missing.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key_to_use}"

    payload = {
        "system_instruction": {
            "parts": [{"text": system_prompt}]
        },
        "contents": [{
            "parts": [{"text": user_prompt}]
        }],
        "generationConfig": {
            "responseMimeType": "application/json"
        }
    }

    default_timeout = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "20"))
    timeout = max(1.0, min(default_timeout, timeout_override)) if timeout_override is not None else default_timeout
    response = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=timeout)
    response.raise_for_status()

    data = response.json()
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected non-object response from Gemini: {type(data).__name__}")

    prompt_fb = data.get("promptFeedback")
    if isinstance(prompt_fb, dict) and prompt_fb.get("blockReason"):
        raise ValueError(f"Gemini prompt blocked: {prompt_fb.get('blockReason')}")

    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("Gemini returned empty candidates list.")

    cand0 = candidates[0] if isinstance(candidates[0], dict) else {}
    finish_reason = str(cand0.get("finishReason") or "").upper()
    if finish_reason == "SAFETY":
        raise ValueError("Gemini response blocked by SAFETY filter.")

    usage = data.get("usageMetadata")
    in_tok = int(usage["promptTokenCount"]) if isinstance(usage, dict) and usage.get("promptTokenCount") is not None else None
    out_tok = int(usage["candidatesTokenCount"]) if isinstance(usage, dict) and usage.get("candidatesTokenCount") is not None else None
    try:
        parts = cand0.get("content", {}).get("parts", [])
        if not parts or not isinstance(parts[0], dict):
            raise ValueError(f"No text parts returned in Gemini candidate (finishReason={finish_reason or 'unknown'}).")
        text = parts[0].get("text")
        if text:
            cleaned = text.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]
            elif cleaned.startswith("```"):
                cleaned = cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            return cleaned.strip(), in_tok, out_tok
        raise ValueError(f"No text content returned in Gemini candidate (finishReason={finish_reason or 'unknown'}).")
    except (KeyError, IndexError, TypeError) as e:
        raise ValueError(f"Unexpected response format from Gemini: {type(e).__name__}") from e


def _call_gemini(model: str, system_prompt: str, user_prompt: str, api_key: Optional[str] = None) -> str:
    """Calls Google Gemini REST API (text-only backward-compatible wrapper)."""
    text, _, _ = _call_gemini_with_usage(model, system_prompt, user_prompt, api_key=api_key)
    return text


def _call_openai_compatible_with_usage(
    url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_override: Optional[float] = None,
) -> Tuple[str, Optional[int], Optional[int]]:
    """Calls OpenAI-compatible endpoints like Groq and OpenRouter and extracts actual token usage."""
    if not api_key:
        raise ValueError("API Key is missing for this provider.")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "response_format": {"type": "json_object"}
    }

    default_timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
    timeout = max(1.0, min(default_timeout, timeout_override)) if timeout_override is not None else default_timeout
    response = requests.post(url, headers=headers, json=payload, timeout=timeout)
    response.raise_for_status()

    data = response.json()
    usage = data.get("usage") if isinstance(data, dict) else None
    in_tok = int(usage["prompt_tokens"]) if isinstance(usage, dict) and usage.get("prompt_tokens") is not None else None
    out_tok = int(usage["completion_tokens"]) if isinstance(usage, dict) and usage.get("completion_tokens") is not None else None
    try:
        return data["choices"][0]["message"]["content"], in_tok, out_tok
    except (KeyError, IndexError) as e:
        raise ValueError(f"Unexpected response format: {data}") from e


def _call_openai_compatible(url: str, api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
    """Calls OpenAI-compatible endpoints like Groq and OpenRouter (text-only backward-compatible wrapper)."""
    text, _, _ = _call_openai_compatible_with_usage(url, api_key, model, system_prompt, user_prompt)
    return text


def _route_provider_with_usage(
    provider: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    api_key: Optional[str] = None,
    timeout_override: Optional[float] = None,
) -> Tuple[str, Optional[int], Optional[int]]:
    """Routes the request and returns (text, input_tokens, output_tokens)."""
    def _strip_model(m: str) -> str:
        return (m or "").strip()

    provider_lower = provider.lower().strip()
    model = _strip_model(model)
    if "gemini" in provider_lower:
        return _call_gemini_with_usage(model, system_prompt, user_prompt, api_key=api_key, timeout_override=timeout_override)
    if "groq" in provider_lower:
        return _call_openai_compatible_with_usage(
            url="https://api.groq.com/openai/v1/chat/completions",
            api_key=(api_key or config.GROQ_API_KEY or "").strip(),
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            timeout_override=timeout_override,
        )
    if "openrouter" in provider_lower:
        return _call_openai_compatible_with_usage(
            url="https://openrouter.ai/api/v1/chat/completions",
            api_key=(api_key or config.OPENROUTER_API_KEY or "").strip(),
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            timeout_override=timeout_override,
        )
    raise ValueError(f"Unknown provider configured: {provider}")


def _route_provider(provider: str, model: str, system_prompt: str, user_prompt: str, api_key: Optional[str] = None) -> str:
    """Routes the request to the correct API client implementation."""
    provider_lower = provider.lower()

    if "gemini" in provider_lower:
        return _call_gemini(model, system_prompt, user_prompt, api_key=api_key)

    elif "groq" in provider_lower:
        return _call_openai_compatible(
            url="https://api.groq.com/openai/v1/chat/completions",
            api_key=api_key or config.GROQ_API_KEY,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt
        )

    elif "openrouter" in provider_lower:
        return _call_openai_compatible(
            url="https://openrouter.ai/api/v1/chat/completions",
            api_key=api_key or config.OPENROUTER_API_KEY,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt
        )

    else:
        raise ValueError(f"Unknown provider configured: {provider}")


_ORIG_ROUTE_PROVIDER = _route_provider


_PLACEHOLDER_PREFIXES = ("your_", "optional_", "placeholder", "replace_me", "<your")
_PLACEHOLDER_EXACT = {
    "api_key_here",
    "your_api_key",
    "your_gemini_api_key",
    "optional_secondary_gemini_api_key",
    "your_groq_api_key",
    "your_openrouter_api_key",
}


def _is_valid_api_key(api_key: Optional[str]) -> bool:
    """Return True if api_key is non-empty and not a known placeholder value."""
    if not api_key or not isinstance(api_key, str):
        return False
    cleaned = api_key.strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    if low in _PLACEHOLDER_EXACT:
        return False
    if any(low.startswith(pref) for pref in _PLACEHOLDER_PREFIXES):
        return False
    return True


def _default_key_for_provider(provider: Optional[str]) -> Optional[str]:
    p = (provider or "").lower()
    if "gemini" in p:
        return config.GEMINI_API_KEY
    if "groq" in p:
        return config.GROQ_API_KEY
    if "openrouter" in p:
        return config.OPENROUTER_API_KEY
    return None


_HEALTH_LOCK = threading.Lock()
_PROVIDER_HEALTH: Dict[Tuple[str, str], Dict[str, Any]] = {}
_LAST_WORKING: Dict[str, Any] = {"provider": None, "model": None, "ts": 0.0}

CIRCUIT_BREAKER_THRESHOLD = int(os.getenv("LLM_CIRCUIT_FAILURE_THRESHOLD", "2"))
CIRCUIT_BREAKER_TTL_SECONDS = float(os.getenv("LLM_CIRCUIT_BREAKER_TTL_SECONDS", "60"))
TRANSIENT_CIRCUIT_TTL_SECONDS = float(os.getenv("LLM_TRANSIENT_CIRCUIT_TTL_SECONDS", "20"))
LAST_WORKING_TTL_SECONDS = float(os.getenv("LLM_LAST_WORKING_TTL_SECONDS", "300"))
TRANSIENT_RETRY_LIMIT = int(os.getenv("LLM_TRANSIENT_RETRIES", "1"))
TRANSIENT_BACKOFF_SECONDS = float(os.getenv("LLM_TRANSIENT_BACKOFF_SECONDS", "0.25"))
LLM_REQUEST_DEADLINE_SECONDS = float(os.getenv("LLM_REQUEST_DEADLINE_SECONDS", "45"))


def reset_provider_health() -> None:
    """Clear in-memory provider health & last-working state (useful for tests)."""
    with _HEALTH_LOCK:
        _PROVIDER_HEALTH.clear()
        _LAST_WORKING["provider"] = None
        _LAST_WORKING["model"] = None
        _LAST_WORKING["ts"] = 0.0


def _extract_status_code(exc: Exception) -> Optional[int]:
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) is not None:
        return int(resp.status_code)
    msg = str(exc)
    for code in (400, 401, 403, 404, 429, 500, 502, 503, 504):
        if str(code) in msg:
            return code
    return None


# Shared in-process concurrency limiter for Gemini (note: not distributed across multiple worker processes).
GEMINI_MAX_CONCURRENCY = max(1, int(os.getenv("GEMINI_MAX_CONCURRENCY", "2")))
_GEMINI_SEMAPHORE = threading.BoundedSemaphore(GEMINI_MAX_CONCURRENCY)
_CONCURRENCY_LOCK = threading.Lock()
_ACTIVE_LLM_REQUESTS = 0
_PEAK_LLM_REQUESTS = 0


def get_llm_concurrency_stats() -> Dict[str, int]:
    with _CONCURRENCY_LOCK:
        return {
            "active_requests": _ACTIVE_LLM_REQUESTS,
            "peak_concurrent_requests": _PEAK_LLM_REQUESTS,
            "max_concurrency": GEMINI_MAX_CONCURRENCY,
        }


def _compute_retry_delay(exc: Exception, attempt: int) -> float:
    """Respect Retry-After header when present (capped); otherwise bounded exponential backoff with jitter."""
    resp = getattr(exc, "response", None)
    if resp is not None:
        ra = getattr(resp, "headers", {}).get("Retry-After")
        if ra:
            try:
                return max(0.0, min(3.0, float(ra)))
            except (TypeError, ValueError):
                pass
    base = max(0.0, TRANSIENT_BACKOFF_SECONDS)
    if base == 0.0:
        return 0.0
    exp = base * (2 ** attempt)
    return min(3.0, exp + random.uniform(0.0, 0.35 * exp))


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, (requests.Timeout, requests.ConnectionError)):
        return True
    code = _extract_status_code(exc)
    return code in (429, 500, 502, 503, 504)


def _should_force_open_circuit(exc: Exception) -> bool:
    """Only hard auth/not-found failures should immediately open the circuit breaker.

    HTTP 400 (invalid_request) can be specific to one component's prompt/schema
    and must NOT lock out Chart or Filter requests.
    """
    code = _extract_status_code(exc)
    return code in (401, 403, 404)


def _classify_error_category(exc: Exception) -> Tuple[str, Optional[int]]:
    code = _extract_status_code(exc)
    if code == 400:
        return "invalid_request", code
    if code == 401:
        return "auth_error", code
    if code == 403:
        return "forbidden", code
    if code == 404:
        return "model_or_endpoint_not_found", code
    if code == 429:
        return "rate_limited", code
    if code in (500, 502, 503, 504):
        return "server_error", code
    if isinstance(exc, requests.Timeout):
        return "timeout", code
    if isinstance(exc, requests.ConnectionError):
        return "connection_error", code
    return "unknown", code


def _sanitize_error_summary(exc: Exception) -> str:
    """Strip any API keys, bearer tokens, or query secrets from error messages."""
    raw = f"{type(exc).__name__}: {str(exc)}"
    cleaned = re.sub(r"(key|token|api_key|password)=[^&\s'\"]+", r"\1=REDACTED", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"Bearer\s+[A-Za-z0-9._\-]+", "Bearer REDACTED", cleaned, flags=re.IGNORECASE)
    return cleaned[:240]


_FORBIDDEN_BUSINESS_DATA_KEY_RE = re.compile(
    r'"(?:actual_rows|sample_rows|exploratory_rows|synthetic_rows|synthetic_sample|preloaded_actual_rows|actual_records|actual_records_by_model|business_rows|raw_rows|table_csv)"\s*:\s*(?:\[\s*(?:\{|"|\d|-|true|false)|"[^"]{10,})',
    flags=re.IGNORECASE,
)

_FORBIDDEN_SYNTHETIC_PROMPT_RE = re.compile(
    r'(?:SYNTHETIC SAMPLE RECORDS\s*\(|CSV columns\s*:|/Date\(\s*-?\d+\s*\)/)',
    flags=re.IGNORECASE,
)

_POSTING_DATE_ROW_RE = re.compile(
    r'(?:"(?:posting_?date|document_?date|billing_?date|created_?on|due_?date|actual_?date)"\s*:\s*"(?:19|20)\d{2}[-./]?\d{2}[-./]?\d{2}")',
    flags=re.IGNORECASE,
)


class LLMPrivacyViolationError(ValueError):
    """Raised when an outbound LLM prompt appears to contain raw business-record collections."""


# Record values of the current request. Threads started with asyncio.to_thread inherit it.
_PROTECTED_VALUES: ContextVar[frozenset] = ContextVar("protected_llm_values", default=frozenset())


def protect_record_values(rows: List[Dict[str, Any]], metadata_text: str = "") -> int:
    """
    Block every later LLM request of this task that contains a value from `rows`.

    Covers values of 6+ characters with a digit (dates, amounts, document and customer
    numbers). Values that also occur in `metadata_text` are structural and stay allowed.
    """
    values = {str(v).strip() for r in rows or [] for k, v in r.items() if not str(k).startswith("__") and v is not None}
    protected = frozenset(
        v for v in values if len(v) >= 6 and any(ch.isdigit() for ch in v) and v not in metadata_text
    )
    _PROTECTED_VALUES.set(protected)
    return len(protected)


def assert_no_business_records(system_prompt: str, user_prompt: str) -> None:
    """
    Centralized outbound privacy guard executed before every external LLM request.

    Blocks JSON payloads carrying non-empty business-record arrays/lists/CSV strings
    under forbidden row/record keys, synthetic CSV sample blocks, SAP `/Date(...)/`
    tokens, and actual posting-date values while allowing legitimate structural CDS
    metadata, coarse cardinality buckets, and null-presence flags (including empty
    arrays like `"sample_rows": []`).
    """
    protected = _PROTECTED_VALUES.get()
    for text in (system_prompt or "", user_prompt or ""):
        if protected and (
            any(tok in protected for tok in re.findall(r"[^\s\"',;:=()\[\]{}<>|]{6,}", text))
            or any(v in text for v in protected if re.search(r"[\s\"',;:=()\[\]{}<>|]", v))
        ):
            raise LLMPrivacyViolationError(
                "Outbound LLM request blocked by privacy guard: prompt contains a value from the SAP records."
            )
        if _FORBIDDEN_BUSINESS_DATA_KEY_RE.search(text):
            raise LLMPrivacyViolationError(
                "Outbound LLM request blocked by privacy guard: prompt contains forbidden business-record payload."
            )
        if _FORBIDDEN_SYNTHETIC_PROMPT_RE.search(text):
            raise LLMPrivacyViolationError(
                "Outbound LLM request blocked by privacy guard: prompt contains synthetic/CSV records or SAP date tokens."
            )
        if _POSTING_DATE_ROW_RE.search(text):
            raise LLMPrivacyViolationError(
                "Outbound LLM request blocked by privacy guard: prompt contains actual posting-date value."
            )


def _is_circuit_open(provider: str, model: str, now: Optional[float] = None) -> bool:
    t = now if now is not None else time.monotonic()
    with _HEALTH_LOCK:
        rec = _PROVIDER_HEALTH.get((provider.lower(), model))
        if not rec:
            return False
        open_until = rec.get("open_until", 0.0)
        if open_until > t:
            return True
        if open_until > 0.0 and open_until <= t:
            rec["open_until"] = 0.0
            rec["failures"] = 0
        return False


def _get_open_circuit_info(provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Return preserved failure metadata if a circuit breaker is currently open."""
    with _HEALTH_LOCK:
        rec = _PROVIDER_HEALTH.get((provider.lower(), model))
        if not rec:
            return None
        return {
            "error_category": rec.get("last_error_category"),
            "http_status": rec.get("last_http_status"),
            "error_summary": rec.get("last_error_summary"),
        }


def _record_success(provider: str, model: str) -> None:
    now = time.monotonic()
    with _HEALTH_LOCK:
        _PROVIDER_HEALTH[(provider.lower(), model)] = {
            "failures": 0,
            "open_until": 0.0,
            "last_ok": now,
            "last_error_category": None,
            "last_http_status": None,
            "last_error_summary": None,
        }
        _LAST_WORKING["provider"] = provider.lower()
        _LAST_WORKING["model"] = model
        _LAST_WORKING["ts"] = now


def _record_failure(
    provider: str,
    model: str,
    force_open: bool = False,
    transient: bool = False,
    error_category: Optional[str] = None,
    http_status: Optional[int] = None,
    error_summary: Optional[str] = None,
) -> None:
    now = time.monotonic()
    ttl = TRANSIENT_CIRCUIT_TTL_SECONDS if (transient and not force_open) else CIRCUIT_BREAKER_TTL_SECONDS
    with _HEALTH_LOCK:
        rec = _PROVIDER_HEALTH.setdefault((provider.lower(), model), {"failures": 0, "open_until": 0.0, "last_ok": 0.0})
        rec["failures"] = rec.get("failures", 0) + 1
        rec["last_error_category"] = error_category
        rec["last_http_status"] = http_status
        rec["last_error_summary"] = error_summary
        if force_open or rec["failures"] >= CIRCUIT_BREAKER_THRESHOLD:
            rec["open_until"] = now + ttl


def _prioritize_last_working(chain: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep the explicitly configured PRIMARY step first; never let a fallback silently replace it."""
    if not chain:
        return chain
    primary_model = getattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    if chain[0].get("provider", "").lower() == "gemini" and chain[0].get("model") == primary_model:
        return chain
    now = time.monotonic()
    with _HEALTH_LOCK:
        lw_prov = _LAST_WORKING.get("provider")
        lw_mod = _LAST_WORKING.get("model")
        lw_ts = _LAST_WORKING.get("ts", 0.0)
    if not lw_prov or not lw_mod or (now - lw_ts) > LAST_WORKING_TTL_SECONDS:
        return chain
    idx = next(
        (i for i, s in enumerate(chain) if s["provider"].lower() == lw_prov and s["model"] == lw_mod),
        None,
    )
    if idx is None or idx == 0:
        return chain
    return [chain[idx], *chain[:idx], *chain[idx + 1 :]]


def build_effective_llm_chain() -> List[Dict[str, Any]]:
    """Build the ordered, deduplicated LLM fallback chain:
    1. PRIMARY: gemini / GEMINI_PRIMARY_MODEL (gemini-3.5-flash-lite)
    2. SECONDARY: gemini / GEMINI_SECONDARY_MODEL (gemini-3.1-flash-lite)
    3. FALLBACK: groq
    4. FALLBACK: openrouter
    """
    chain: List[Dict[str, Any]] = []
    seen_entries: set[Tuple[str, str, str]] = set()

    def _append_unique(entry: Dict[str, Any]) -> None:
        sig = (entry["provider"].lower(), entry["model"], entry.get("api_key") or "")
        if sig in seen_entries:
            return
        seen_entries.add(sig)
        chain.append(entry)

    gemini_keys = []
    if _is_valid_api_key(config.GEMINI_API_KEY):
        gemini_keys.append({"id": "Key 1", "key": config.GEMINI_API_KEY.strip()})
    if _is_valid_api_key(config.GEMINI_API_KEY_2):
        gemini_keys.append({"id": "Key 2", "key": config.GEMINI_API_KEY_2.strip()})

    has_legacy_override = bool(config.PRIMARY_PROVIDER and config.PRIMARY_MODEL)
    configured_primary = getattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    configured_secondary = getattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")

    if has_legacy_override:
        allow_override = os.getenv("ALLOW_LEGACY_MODEL_OVERRIDE", "false").strip().lower() in ("1", "true", "yes")
        allow_legacy_25 = os.getenv("ALLOW_LEGACY_GEMINI_25", "false").strip().lower() in ("1", "true", "yes")
        legacy_steps = [
            ("PRIMARY", config.PRIMARY_PROVIDER, config.PRIMARY_MODEL),
            ("SECONDARY", config.SECONDARY_PROVIDER, config.SECONDARY_MODEL),
            ("THIRD", config.THIRD_PROVIDER, config.THIRD_MODEL),
            ("FOURTH", config.FOURTH_PROVIDER, config.FOURTH_MODEL),
        ]
        for tier, prov, mod in legacy_steps:
            prov_clean = (prov or "").strip()
            mod_clean = (mod or "").strip()
            if prov_clean and mod_clean:
                if "gemini" in prov_clean.lower():
                    if tier == "PRIMARY" and mod_clean != configured_primary and not (allow_override or (mod_clean.startswith("gemini-2.5") and allow_legacy_25)):
                        console.print(
                            f"[yellow][Prescriptive Agent] Ignoring legacy PRIMARY override {mod_clean}; "
                            f"using primary model {configured_primary} instead.[/yellow]"
                        )
                        mod_clean = configured_primary
                    elif mod_clean.startswith("gemini-2.5") and not allow_legacy_25:
                        console.print(
                            f"[yellow][Prescriptive Agent] Ignoring legacy override {mod_clean}; "
                            f"using secondary model {configured_secondary} instead.[/yellow]"
                        )
                        mod_clean = configured_secondary
                api_key = _default_key_for_provider(prov_clean)
                if not _is_valid_api_key(api_key):
                    continue
                _append_unique({
                    "tier": tier,
                    "provider": prov_clean,
                    "model": mod_clean,
                    "api_key": api_key.strip(),
                    "label": f"{prov_clean.upper()} ({mod_clean})",
                })
        # Guarantee configured_secondary (gemini-3.1-flash-lite) is present before non-Gemini fallbacks
        has_secondary = any(
            e["provider"].lower() == "gemini" and e["model"] == configured_secondary
            for e in chain
        )
        if gemini_keys and configured_secondary and configured_secondary != configured_primary and not has_secondary:
            insert_at = next(
                (idx for idx, e in enumerate(chain) if e["provider"].lower() != "gemini"),
                len(chain),
            )
            sec_entry = {
                "tier": "SECONDARY",
                "provider": "gemini",
                "model": configured_secondary,
                "api_key": gemini_keys[0]["key"],
                "label": f"GEMINI ({configured_secondary})",
            }
            sig = ("gemini", configured_secondary, gemini_keys[0]["key"])
            if sig not in seen_entries:
                seen_entries.add(sig)
                chain.insert(insert_at, sec_entry)
    else:
        if gemini_keys:
            tier_models = [configured_primary]
            if configured_secondary and configured_secondary != configured_primary:
                tier_models.append(configured_secondary)
            tier_names = ["PRIMARY", "SECONDARY", "THIRD", "FOURTH"]
            for i, model in enumerate(tier_models):
                tier_label = tier_names[i] if i < len(tier_names) else f"TIER-{i+1}"
                for k_info in gemini_keys:
                    _append_unique({
                        "tier": tier_label,
                        "provider": "gemini",
                        "model": model,
                        "api_key": k_info["key"],
                        "label": f"GEMINI ({k_info['id']} - {model})",
                    })

        if _is_valid_api_key(config.GROQ_API_KEY):
            groq_model = (config.GROQ_MODEL or "llama-3.3-70b-versatile").strip()
            _append_unique({
                "tier": "FALLBACK-GROQ",
                "provider": "groq",
                "model": groq_model,
                "api_key": config.GROQ_API_KEY.strip(),
                "label": f"GROQ ({groq_model})",
            })

        if _is_valid_api_key(config.OPENROUTER_API_KEY):
            or_model = (config.OPENROUTER_MODEL or "meta-llama/llama-3.3-70b-instruct:free").strip()
            _append_unique({
                "tier": "FALLBACK-OPENROUTER",
                "provider": "openrouter",
                "model": or_model,
                "api_key": config.OPENROUTER_API_KEY.strip(),
                "label": f"OPENROUTER ({or_model})",
            })

    return chain


def log_effective_llm_chain() -> List[Dict[str, str]]:
    """Log the effective provider/model chain at startup without exposing any API keys."""
    chain = build_effective_llm_chain()
    summary = [
        {"tier": s["tier"], "provider": s["provider"], "model": s["model"]}
        for s in chain
    ]
    if summary:
        chain_str = " -> ".join(f"{x['tier']}:{x['provider']}/{x['model']}" for x in summary)
        console.print(f"[bold cyan][LLM Chain][/bold cyan] {chain_str}")
    else:
        console.print("[bold yellow][LLM Chain][/bold yellow] No valid LLM provider keys configured.")
    return summary


def generate_recommendation_with_meta(
    system_prompt: str,
    user_prompt: str,
    deadline_monotonic: Optional[float] = None,
) -> LLMGenerationResult:
    """
    Attempts to generate a response iterating through the multi-key dynamic fallback chain,
    returning structured provider/model attribution and attempt telemetry.
    When `deadline_monotonic` is supplied, uses the caller's remaining execution budget
    instead of starting a fresh deadline window.
    """
    t0 = time.perf_counter()
    assert_no_business_records(system_prompt, user_prompt)
    chain = build_effective_llm_chain()

    primary_step = chain[0] if chain else None
    ordered_chain = _prioritize_last_working(chain)
    if not ordered_chain:
        return LLMGenerationResult(
            generated_text=None,
            provider=None,
            model=None,
            success=False,
            attempts=0,
            fallback_used=False,
            error_category="no_valid_keys",
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
        )

    deadline_start_mono = time.monotonic()
    deadline = (
        deadline_monotonic
        if deadline_monotonic is not None
        else (deadline_start_mono + max(1.0, LLM_REQUEST_DEADLINE_SECONDS))
    )
    stage_deadline_seconds = round(max(0.0, deadline - deadline_start_mono), 3)
    min_req_timeout = max(0.5, float(getattr(config, "MIN_LLM_REQUEST_TIMEOUT_SECONDS", 5.0)))
    total_attempts = 0
    last_error_category: Optional[str] = None
    last_http_status: Optional[int] = None
    last_error_summary: Optional[str] = None
    last_provider: Optional[str] = None
    last_model: Optional[str] = None
    any_retried = False
    any_circuit_opened = False
    skipped_circuit_count = 0
    attempt_errors: List[str] = []
    agg_in_tokens: Optional[int] = None
    agg_out_tokens: Optional[int] = None
    deadline_hit = False
    total_semaphore_wait_ms = 0.0
    total_provider_request_ms = 0.0
    total_retry_delay_ms = 0.0

    for step_idx, step in enumerate(ordered_chain):
        remaining = deadline - time.monotonic()
        if remaining < min_req_timeout or remaining <= 0.5:
            deadline_hit = True
            last_error_category = "deadline_exceeded"
            attempt_errors.append(f"deadline_exceeded (remaining={remaining:.2f}s < min={min_req_timeout:.1f}s)")
            break
        tier = step["tier"]
        provider = step["provider"]
        model = step["model"]
        api_key = step.get("api_key")
        label = step.get("label", f"{provider.upper()} ({model})")

        if _is_circuit_open(provider, model):
            skipped_circuit_count += 1
            open_info = _get_open_circuit_info(provider, model) or {}
            if open_info.get("error_category") and not last_error_category:
                last_error_category = open_info["error_category"]
                last_http_status = open_info.get("http_status")
                last_error_summary = open_info.get("error_summary")
            attempt_errors.append(
                f"{provider}/{model}: circuit_open({open_info.get('error_category') or 'previous_failure'})"
            )
            console.print(f"[dim][Prescriptive Agent] Skipping {label} (circuit breaker open).[/dim]")
            continue

        attempts = 1 + max(0, TRANSIENT_RETRY_LIMIT)
        has_later_step = step_idx < (len(ordered_chain) - 1)
        for attempt in range(attempts):
            remaining = deadline - time.monotonic()
            if remaining < min_req_timeout or remaining <= 0.5:
                deadline_hit = True
                last_error_category = "deadline_exceeded"
                attempt_errors.append(f"deadline_exceeded (remaining={remaining:.2f}s < min={min_req_timeout:.1f}s)")
                break
            console.print(f"[bold cyan][Prescriptive Agent][/bold cyan] Attempting {tier} LLM: [bold white]{label}[/bold white]")
            try:
                global _ACTIVE_LLM_REQUESTS, _PEAK_LLM_REQUESTS
                sem = _GEMINI_SEMAPHORE if "gemini" in provider.lower() else None
                acquired = True
                if sem is not None:
                    sem_t0 = time.perf_counter()
                    # Bound semaphore wait so waiting never silently consumes the entire provider budget
                    max_sem_wait = max(0.05, remaining - min_req_timeout)
                    acquired = sem.acquire(timeout=max_sem_wait)
                    total_semaphore_wait_ms += (time.perf_counter() - sem_t0) * 1000.0
                    if not acquired:
                        last_error_category = "semaphore_timeout"
                        attempt_errors.append(f"{provider}/{model}: semaphore_timeout")
                        console.print(f"[bold yellow][Prescriptive Agent] [WARN] Semaphore wait timed out for {label}; falling back...[/bold yellow]")
                        break
                remaining_after_sem = deadline - time.monotonic()
                if remaining_after_sem < min_req_timeout or remaining_after_sem <= 0.5:
                    if sem is not None and acquired:
                        sem.release()
                        acquired = False
                    deadline_hit = True
                    last_error_category = "deadline_exceeded"
                    attempt_errors.append(f"{provider}/{model}: deadline_exceeded_after_sem_wait ({remaining_after_sem:.2f}s < min={min_req_timeout:.1f}s)")
                    break
                # Count attempt ONLY once we actually proceed to invoke the provider HTTP call
                total_attempts += 1
                # Reserve a slice for secondary/Groq fallback when another provider follows
                call_budget = remaining_after_sem
                if has_later_step and remaining_after_sem > (min_req_timeout * 2.2):
                    call_budget = max(min_req_timeout, remaining_after_sem - min_req_timeout)
                req_t0 = time.perf_counter()
                with _CONCURRENCY_LOCK:
                    _ACTIVE_LLM_REQUESTS += 1
                    if _ACTIVE_LLM_REQUESTS > _PEAK_LLM_REQUESTS:
                        _PEAK_LLM_REQUESTS = _ACTIVE_LLM_REQUESTS
                try:
                    if _route_provider is not _ORIG_ROUTE_PROVIDER:
                        routed_raw = _route_provider(
                            provider, model, system_prompt, user_prompt, api_key=api_key
                        )
                        if isinstance(routed_raw, tuple) and len(routed_raw) == 3:
                            result, in_tok, out_tok = routed_raw
                        else:
                            result, in_tok, out_tok = routed_raw, None, None
                    else:
                        result, in_tok, out_tok = _route_provider_with_usage(
                            provider, model, system_prompt, user_prompt,
                            api_key=api_key, timeout_override=call_budget,
                        )
                    if in_tok is not None:
                        agg_in_tokens = (agg_in_tokens or 0) + in_tok
                    if out_tok is not None:
                        agg_out_tokens = (agg_out_tokens or 0) + out_tok
                finally:
                    total_provider_request_ms += (time.perf_counter() - req_t0) * 1000.0
                    with _CONCURRENCY_LOCK:
                        _ACTIVE_LLM_REQUESTS = max(0, _ACTIVE_LLM_REQUESTS - 1)
                    if sem is not None and acquired:
                        sem.release()
                _record_success(provider, model)
                console.print(f"[bold green][Prescriptive Agent] Successfully generated JSON response using {label} (Model: {model})![/bold green]")
                is_fallback_provider = bool(
                    primary_step
                    and (provider.lower(), model) != (primary_step["provider"].lower(), primary_step["model"])
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                return LLMGenerationResult(
                    generated_text=result,
                    provider=provider.lower(),
                    model=model,
                    success=bool(result),
                    attempts=total_attempts,
                    fallback_used=is_fallback_provider,
                    error_category=last_error_category if is_fallback_provider else None,
                    http_status=last_http_status if is_fallback_provider else None,
                    error_summary=last_error_summary if is_fallback_provider else None,
                    retried=(attempt > 0),
                    input_tokens=agg_in_tokens,
                    output_tokens=agg_out_tokens,
                    latency_ms=elapsed_ms,
                    stage_deadline_seconds=stage_deadline_seconds,
                    stage_elapsed_ms=elapsed_ms,
                    remaining_budget_ms=round(max(0.0, (deadline - time.monotonic()) * 1000.0), 1),
                    semaphore_wait_ms=round(total_semaphore_wait_ms, 1),
                    provider_request_ms=round(total_provider_request_ms, 1),
                    retry_delay_ms=round(total_retry_delay_ms, 1),
                    provider_attempt_count=total_attempts,
                )
            except Exception as e:
                force_open = _should_force_open_circuit(e)
                transient = _is_transient_error(e)
                detailed_cat, http_code = _classify_error_category(e)
                last_error_category = detailed_cat
                last_http_status = http_code
                last_error_summary = _sanitize_error_summary(e)
                last_provider = provider.lower()
                last_model = model
                if transient and attempt < attempts - 1:
                    delay = _compute_retry_delay(e, attempt)
                    rem_after = deadline - time.monotonic()
                    # Do NOT retry if insufficient budget remains (especially when a fallback provider awaits)
                    min_needed_for_retry = delay + (min_req_timeout * 2.0 if has_later_step else min_req_timeout)
                    if rem_after < min_needed_for_retry and stage_deadline_seconds >= min_req_timeout:
                        attempt_errors.append(f"{provider}/{model}: skipped_retry_insufficient_budget({rem_after:.1f}s)")
                        console.print(f"[bold yellow][Prescriptive Agent] Skipping retry on {label} to preserve budget for fallback ({rem_after:.1f}s left).[/bold yellow]")
                    else:
                        any_retried = True
                        total_retry_delay_ms += delay * 1000.0
                        console.print(f"[bold yellow][Prescriptive Agent] [RETRY] Transient error on {label} (sleep {delay:.2f}s): {last_error_summary}[/bold yellow]")
                        if delay > 0:
                            time.sleep(delay)
                        continue
                _record_failure(
                    provider,
                    model,
                    force_open=force_open,
                    transient=transient,
                    error_category=detailed_cat,
                    http_status=http_code,
                    error_summary=last_error_summary,
                )
                if force_open:
                    any_circuit_opened = True
                attempt_errors.append(f"{provider}/{model}: {detailed_cat}{f' HTTP {http_code}' if http_code else ''}")
                console.print(f"[bold yellow][Prescriptive Agent] [WARN] Failed using {label}. Reason: {last_error_summary}[/bold yellow]")
                console.print("[dim]Falling back to next provider in chain...[/dim]")
                break
        if deadline_hit:
            break

    console.print("[bold red][Prescriptive Agent] [ERROR] ALL LLM PROVIDERS IN THE FALLBACK CHAIN FAILED.[/bold red]")
    combined_summary = "; ".join(attempt_errors) if attempt_errors else last_error_summary
    if combined_summary and last_error_summary and combined_summary != last_error_summary:
        combined_summary = f"{combined_summary} | last={last_error_summary}"[:420]
    all_skipped_due_to_circuit = (total_attempts == 0 and skipped_circuit_count > 0)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    return LLMGenerationResult(
        generated_text=None,
        provider=None,
        model=None,
        success=False,
        attempts=total_attempts,
        fallback_used=(len(ordered_chain) > 1),
        error_category="deadline_exceeded" if deadline_hit else (last_error_category or "all_failed"),
        http_status=last_http_status,
        error_summary=combined_summary,
        retried=any_retried,
        circuit_opened=any_circuit_opened,
        skipped_due_to_circuit=all_skipped_due_to_circuit,
        input_tokens=agg_in_tokens,
        output_tokens=agg_out_tokens,
        latency_ms=elapsed_ms,
        stage_deadline_seconds=stage_deadline_seconds,
        stage_elapsed_ms=elapsed_ms,
        remaining_budget_ms=round(max(0.0, (deadline - time.monotonic()) * 1000.0), 1),
        semaphore_wait_ms=round(total_semaphore_wait_ms, 1),
        provider_request_ms=round(total_provider_request_ms, 1),
        retry_delay_ms=round(total_retry_delay_ms, 1),
        provider_attempt_count=total_attempts,
    )


def generate_recommendation(system_prompt: str, user_prompt: str) -> Optional[str]:
    """Backward-compatible wrapper returning only the generated text string."""
    return generate_recommendation_with_meta(system_prompt, user_prompt).generated_text
