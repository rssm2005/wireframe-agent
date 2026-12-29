"""Unit tests for LLM provider key validation and fallback chain ordering."""

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from clients import llm_client


def test_is_valid_api_key_rejects_empty_and_placeholders():
    assert llm_client._is_valid_api_key(None) is False
    assert llm_client._is_valid_api_key("") is False
    assert llm_client._is_valid_api_key("   ") is False
    assert llm_client._is_valid_api_key("your_api_key") is False
    assert llm_client._is_valid_api_key("your_gemini_api_key") is False
    assert llm_client._is_valid_api_key("optional_secondary_gemini_api_key") is False
    assert llm_client._is_valid_api_key("your_groq_api_key") is False
    assert llm_client._is_valid_api_key("YOUR_OPENROUTER_API_KEY") is False
    assert llm_client._is_valid_api_key("valid-key-123") is True


def test_legacy_override_fallback_order_and_shared_gemini_key(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", "optional_secondary_gemini_api_key")
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")

    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append((provider, model, api_key))
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503")
        if model == "gemini-3.1-flash-lite":
            raise RuntimeError("404")
        return '{"ok": true}'

    with patch.object(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0), patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation("sys", "usr")

    assert res == '{"ok": true}'
    # Transient 503 triggers 1 retry on primary before falling back; non-transient 404 does not retry
    assert calls == [
        ("gemini", "gemini-3.5-flash-lite", "test-gemini-key"),
        ("gemini", "gemini-3.5-flash-lite", "test-gemini-key"),
        ("gemini", "gemini-3.1-flash-lite", "test-gemini-key"),
        ("groq", "llama-3.3-70b-versatile", "test-groq-key"),
    ]


def test_placeholder_keys_are_skipped_without_http_calls(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "your_gemini_api_key")
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")

    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append((provider, model, api_key))
        return '{"ok": true}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation("sys", "usr")

    assert res == '{"ok": true}'
    assert calls == [("groq", "llama-3.3-70b-versatile", "test-groq-key")]
