"""Prompt templates: built-in defaults loaded from prompts/<role>.md (AI-002) and sandboxed Jinja2.

Templates receive ``ctx`` (the assembled node context, see ``services/writing_context.py``) plus
role extras: ``draft``, ``issues``, ``notes`` and ``text``. Rendering is strict: an unknown
variable is an error, so a typo in an edited template fails loudly instead of silently dropping
context.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment
from suite_common.prompts import load as load_prompt


def _find_prompts_dir() -> Path:
    for candidate in (
        Path(__file__).resolve().parents[2] / "prompts",
        Path.cwd() / "prompts",
        Path("/srv/prompts"),
    ):
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parents[2] / "prompts"


PROMPTS_DIR = _find_prompts_dir()

ROLES = (
    "writer",
    "critic",
    "editor",
    "summarizer",
    "consistency",
    "suggester",
    "lore_extractor",
    "player",
)

RUBRIC = (
    "beat_adherence",
    "continuity",
    "path_validity",
    "style",
    "choice_setup",
    "prose_quality",
)

#: JSON schema for the critic's report (sent as response_format when supported).
CRITIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "object",
            "properties": {k: {"type": "number", "minimum": 0, "maximum": 10} for k in RUBRIC},
            "required": list(RUBRIC),
        },
        "overall": {"type": "number", "minimum": 0, "maximum": 10},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string"},
                    "problem": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": ["problem"],
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["scores", "overall", "issues"],
}

CONSISTENCY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["warning", "info"]},
                    "kind": {
                        "type": "string",
                        "enum": ["path_validity", "lore", "continuity", "mechanics", "other"],
                    },
                    "quote": {"type": "string"},
                    "problem": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": ["problem"],
            },
        }
    },
    "required": ["issues"],
}

SUGGESTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string"},
                    "title": {"type": "string"},
                    "beat_notes": {"type": "string"},
                    "beat": {"type": "string"},
                },
                "required": ["ref", "title"],
            },
        },
        "choices": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "label": {"type": "string"},
                },
                "required": ["from", "to"],
            },
        },
    },
    "required": ["nodes", "choices"],
}

LORE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "existing_key": {"type": ["string", "null"]},
                    "role": {"type": "string"},
                    "appearance": {"type": "string"},
                    "voice": {"type": "string"},
                    "motivations": {"type": "string"},
                    "notes": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["name"],
            },
        },
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "existing_key": {"type": ["string", "null"]},
                    "type": {
                        "type": "string",
                        "enum": ["location", "faction", "history", "glossary", "other"],
                    },
                    "body": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    "required": ["characters", "entries"],
}

PLAYER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "choice": {"type": "integer", "minimum": 1},
        "reasoning": {"type": "string"},
        "memory": {"type": "string"},
        "confused": {"type": "boolean"},
        "confusion": {"type": "string"},
    },
    "required": ["choice", "reasoning", "memory"],
}

#: How each persona plays (the player's system prompt includes one).
PERSONAS: dict[str, str] = {
    "cautious": "You play carefully: you avoid fights and gambles when there's another way, "
    "keep your health up, and value survival over treasure.",
    "reckless": "You play boldly: you take fights, gambles and risky shortcuts, and you rarely back down.",
    "completionist": "You want to see everything: you pick up every item, explore side paths "
    "and try options you haven't tried before.",
    "role-player": "You play as the hero of the story: you choose what the character would "
    "most plausibly do given the story so far, not what is mechanically best.",
}


def _load_role_prompt(role: str) -> tuple[str, str, str, str]:
    p = load_prompt(role, directory=PROMPTS_DIR)
    body = p.template
    marker_sys = "<!-- SYSTEM -->\n"
    marker_usr = "\n<!-- USER -->\n"
    if not body.startswith(marker_sys) or marker_usr not in body:
        raise ValueError(f"prompts/{role}.md must contain <!-- SYSTEM --> and <!-- USER --> sections")
    sys_part, usr_part = body[len(marker_sys) :].split(marker_usr, 1)
    return p.id, p.version, sys_part.strip(), usr_part.strip()


PROMPT_META: dict[str, tuple[str, str]] = {}
DEFAULTS: dict[str, tuple[str, str]] = {}
for _role in ROLES:
    _pid, _pver, _sys, _usr = _load_role_prompt(_role)
    PROMPT_META[_role] = (_pid, _pver)
    DEFAULTS[_role] = (_sys, _usr)

_env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=True)


def render(source: str, **variables: Any) -> str:
    """Render a template; raises ``TemplateError`` (with a readable message) on mistakes."""
    return _env.from_string(source).render(**variables).strip()


def check(source: str) -> str | None:
    """Syntax check for the editor: None if it parses, else the error."""
    try:
        _env.parse(source)
    except TemplateError as exc:
        return str(exc)
    return None
