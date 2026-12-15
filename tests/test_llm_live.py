"""Opt-in smoke test against Turnstile (AI-001)."""

from __future__ import annotations

import os

import pytest

from gamebook.llm.client import ProviderConfig, TurnstileClient
from gamebook.llm.jsonparse import parse_object
from gamebook.llm.templates import CRITIC_SCHEMA

URL = os.environ.get("GAMEBOOK_LIVE_LLM_URL")
MODEL = os.environ.get("GAMEBOOK_LIVE_LLM_MODEL")
TOKEN = os.environ.get("GAMEBOOK_LIVE_LLM_TOKEN")

pytestmark = pytest.mark.skipif(not (URL and MODEL and TOKEN), reason="live Turnstile not configured")


def test_live_completion_and_json() -> None:
    assert URL and MODEL and TOKEN
    client = TurnstileClient(ProviderConfig(id="turnstile", kind="turnstile", base_url=URL, access_token=TOKEN))
    prose = client.complete(
        MODEL,
        [{"role": "user", "content": "Write one sentence about a raven on a gate."}],
        role="writer",
        max_tokens=80,
    )
    assert prose.text.strip()
    report = client.complete(
        MODEL,
        [
            {
                "role": "user",
                "content": 'Rate "The raven waits." Reply with JSON only: '
                '{"scores": {"beat_adherence": n, "continuity": n, "path_validity": n, '
                '"style": n, "choice_setup": n, "prose_quality": n}, "overall": n, "issues": []}',
            }
        ],
        role="critic",
        max_tokens=300,
        json_schema=CRITIC_SCHEMA,
    )
    assert "overall" in parse_object(report.text)
