"""Unit tests for OpenAI parameter forwarding into UvA's payload.

Covers:
  - `max_tokens` is forwarded as `maxTokens` (only OpenAI inference param UvA honors)
  - Other OpenAI params are accepted by the request schema but never appear in
    the outgoing UvA `overrides` (UvA drops them upstream — see probe results)
  - `stream_options.include_usage` injects a usage chunk before `[DONE]`
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Allow `import uva_server` from the repo root regardless of where pytest runs.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SESSION_TOKEN", "test-token")

import uva_server  # noqa: E402


# ── _uva_payload ──────────────────────────────────────────────────────────────


def test_uva_payload_forwards_max_tokens_as_camel_case():
    payload = uva_server._uva_payload(
        thread_id="t",
        text="hi",
        is_new_chat=True,
        system_prompt=None,
        model="gpt-4o",
        max_tokens=200,
    )
    assert payload["overrides"]["maxTokens"] == 200


def test_uva_payload_omits_max_tokens_when_unset():
    payload = uva_server._uva_payload(
        thread_id="t",
        text="hi",
        is_new_chat=True,
        system_prompt=None,
        model="gpt-4o",
    )
    assert "maxTokens" not in payload["overrides"]


def test_uva_payload_only_forwards_known_keys():
    """UvA's overrides should only contain model / systemPrompt / maxTokens —
    no leakage of OpenAI fields we don't forward (temperature, seed, etc.)."""
    payload = uva_server._uva_payload(
        thread_id="t",
        text="hi",
        is_new_chat=True,
        system_prompt="be concise",
        model="gpt-4o",
        max_tokens=50,
    )
    assert set(payload["overrides"].keys()) <= {"model", "systemPrompt", "maxTokens"}


# ── ChatCompletionRequest schema ──────────────────────────────────────────────


def test_request_accepts_typed_openai_fields():
    req = uva_server.ChatCompletionRequest.model_validate({
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.7,
        "top_p": 0.9,
        "max_tokens": 200,
        "seed": 42,
        "stop": ["\n\n"],
        "presence_penalty": 0.1,
        "frequency_penalty": 0.2,
        "response_format": {"type": "json_object"},
        "stream_options": {"include_usage": True},
    })
    assert req.max_tokens == 200
    assert req.temperature == 0.7
    assert req.stream_options == {"include_usage": True}


def test_request_tolerates_unknown_fields():
    req = uva_server.ChatCompletionRequest.model_validate({
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hi"}],
        "tools": [{"type": "function"}],   # not in our typed schema
        "user": "alice",
    })
    assert req.model == "gpt-4o"


# ── extract_text_from_sse: tolerates truncated bodies ────────────────────────


def test_extract_text_from_sse_handles_complete_body():
    body = (
        'data: {"type":"start","messageId":"x"}\n\n'
        'data: {"type":"text-delta","delta":"hello "}\n\n'
        'data: {"type":"text-delta","delta":"world"}\n\n'
        'data: {"type":"finish","messageMetadata":{"model":"gpt-4o"}}\n\n'
    )
    deltas, model = uva_server.extract_text_from_sse(body)
    assert deltas == ["hello ", "world"]
    assert model == "gpt-4o"


def test_extract_text_from_sse_handles_truncated_body():
    """Simulates UvA closing the chunked stream mid-event (the bug we're guarding
    against in send_message). What was already received must still parse."""
    body = (
        'data: {"type":"text-delta","delta":"partial "}\n\n'
        'data: {"type":"text-delta","delta":"output"}\n\n'
        'data: {"type":"text-del'  # truncated — incomplete JSON, no trailing \n\n
    )
    deltas, model = uva_server.extract_text_from_sse(body)
    assert deltas == ["partial ", "output"]
    assert model is None  # no finish event arrived


# ── _generate_stream usage emission ───────────────────────────────────────────


def _collect(gen):
    return list(gen)


def test_generate_stream_omits_usage_chunk_by_default():
    chunks = _collect(uva_server._generate_stream(
        deltas=["hello", " world"],
        completion_id="chatcmpl-x",
        model="gpt-4o",
    ))
    assert chunks[-1] == "data: [DONE]\n\n"
    # No chunk should carry a top-level "usage" key.
    for c in chunks[:-1]:
        if c.startswith("data: "):
            data = json.loads(c[len("data: "):])
            assert "usage" not in data


def test_generate_stream_emits_usage_chunk_before_done():
    usage = {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}
    chunks = _collect(uva_server._generate_stream(
        deltas=["hi"],
        completion_id="chatcmpl-y",
        model="gpt-4o",
        usage=usage,
    ))
    assert chunks[-1] == "data: [DONE]\n\n"
    # Penultimate chunk should be the usage chunk (empty choices, populated usage).
    penultimate = json.loads(chunks[-2][len("data: "):])
    assert penultimate["usage"] == usage
    assert penultimate["choices"] == []
