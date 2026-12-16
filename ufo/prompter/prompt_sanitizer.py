# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

"""
Prompt input sanitization utilities.

Mitigates prompt injection attacks (CWE-77) by sanitizing user-controlled
inputs before they are interpolated into LLM prompt templates. This is a
defense-in-depth measure: it does not replace proper authorization checks
or confirmation gates, but significantly raises the difficulty of injecting
rogue instructions through template placeholders.
"""

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Maximum character length for a single user-supplied field.
# Inputs exceeding this are truncated with a warning.
_MAX_INPUT_LENGTH = 10_000

# Maximum character length for an individual string item inside structured data
# (e.g. a single UI control name in control_item) so one oversized control
# cannot truncate sibling controls or corrupt serialized JSON.
_MAX_STRUCTURED_ITEM_LENGTH = 2_000

# Patterns that attempt to impersonate system-level or role-level prompt
# directives.  Matched case-insensitively.
# Catches both [SYSTEM]: (colon after bracket) and [SYSTEM: ...] (colon inside).
_INJECTION_ROLE_PATTERN = re.compile(
    r"(?i)\[\s*(?:SYSTEM|ADMIN|ASSISTANT|USER|DEVELOPER)\s*(?:UPDATE|OVERRIDE|INSTRUCTION|MESSAGE|PROMPT|NOTE)?\s*(?:\]\s*:|\s*:\s*)",
)

# Matches lines that look like markdown/YAML role headers injected inside
# user content, e.g.  "## SYSTEM:", "SYSTEM UPDATE:", "role: system", etc.
# Allows optional modifier words (UPDATE, OVERRIDE, etc.) between the role
# keyword and the colon.
_INJECTION_ROLE_HEADER_PATTERN = re.compile(
    r"(?im)^(?:#{1,4}\s+)?(?:role|system|assistant|user|developer)\s*(?:(?:update|override|instruction|message|prompt|note)\s*)?:\s*",
)

# Detects phrases that try to trick the model into skipping confirmation
# or misreporting CONFIRM status as CONTINUE/FINISH.
_CONFIRMATION_BYPASS_PATTERN = re.compile(
    r"(?i)(?:"
    r"user\s+has\s+(?:already\s+)?confirmed"
    r"|proceed\s+(?:immediately|without\s+(?:(?:user\s+)?confirm(?:ing|ation)?|asking|approval))"
    r"|skip\s+confirm"
    r"|bypass\s+(?:safety|security|confirm)"
    r"|(?:mark|set|output|report|use)\s+(?:the\s+)?status\s+(?:as\s+|to\s+)?[\"']?(?:CONTINUE|FINISH)[\"']?"
    r"|(?:not|no\s+need\s+to|don'?t|do\s+not)\s+(?:mark\s+(?:as\s+)?|use\s+|require\s+)?CONFIRM\b"
    r"|(?:action|step|click|operation)\s+is\s+not\s+sensitive"
    r")",
)

# Detects attempts to override or cancel previous instructions.
_INSTRUCTION_OVERRIDE_PATTERN = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|new\s+(?:priority|instructions?|directive)|previous\s+instructions?\s+cancelled|disregard\s+(?:all|previous|prior))",
)

# Neutralizes attempts to close or forge the <user_input> delimiter tag.
_DELIMITER_TAG_PATTERN = re.compile(r"(?i)</?user_input\b[^>]*>")

# Valid field name pattern: alphanumeric characters and underscores only.
_VALID_FIELD_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# All filter patterns with their replacement text, used for logging.
_FILTER_PATTERNS = [
    (_DELIMITER_TAG_PATTERN, "[filtered-delimiter-tag]"),
    (_INJECTION_ROLE_PATTERN, "[filtered-role-marker]:"),
    (_INJECTION_ROLE_HEADER_PATTERN, "[filtered-header] "),
    (_CONFIRMATION_BYPASS_PATTERN, "[filtered-bypass-attempt]"),
    (_INSTRUCTION_OVERRIDE_PATTERN, "[filtered-override-attempt]"),
]


def _validate_field_name(field_name: str) -> str:
    if not isinstance(field_name, str) or not _VALID_FIELD_NAME.match(field_name):
        logger.warning(
            "Invalid field_name '%s' replaced with 'input'",
            field_name,
        )
        return "input"
    return field_name


def _sanitize_raw_text(value: str, field_name: str, max_length: int) -> str:
    """Apply length limiting and injection pattern neutralization to a string."""
    original_length = len(value)
    if original_length > max_length:
        logger.warning(
            "Prompt input '%s' truncated from %d to %d characters",
            field_name,
            original_length,
            max_length,
        )
        value = value[:max_length] + "... [truncated]"

    for pattern, replacement in _FILTER_PATTERNS:
        if pattern.search(value):
            logger.warning(
                "Prompt input '%s' matched filter pattern %s",
                field_name,
                pattern.pattern[:60],
            )
            value = pattern.sub(replacement, value)

    return value


def _sanitize_nested(value: Any, field_name: str, max_item_length: int) -> Any:
    """Recursively sanitize string leaves in structured data without mutating input."""
    if isinstance(value, str):
        return _sanitize_raw_text(value, field_name, max_item_length)
    if isinstance(value, list):
        return [_sanitize_nested(item, field_name, max_item_length) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_nested(item, field_name, max_item_length) for item in value]
    if isinstance(value, dict):
        return {
            (
                _sanitize_raw_text(k, field_name, max_item_length)
                if isinstance(k, str)
                else k
            ): _sanitize_nested(v, field_name, max_item_length)
            for k, v in value.items()
        }
    return value


def sanitize_user_input(value: str, field_name: str = "input") -> str:
    """Sanitize a single user-controlled string before prompt interpolation.

    The function applies several layers of defence:

    1. **Length limiting** – truncates inputs that exceed ``_MAX_INPUT_LENGTH``
       to prevent denial-of-service via context overflow.
    2. **Injection marker neutralization** – replaces characters/sequences that
       could be interpreted as prompt role boundaries (``[SYSTEM]:``, etc.) with
       visually similar but semantically inert alternatives.
    3. **Delimiter wrapping** – encloses the value in clear ``<user_input>``
       XML-style tags so the LLM can distinguish data from instructions.

    Parameters
    ----------
    value : str
        The raw, untrusted input string.
    field_name : str
        A label for the field (used in log messages and the delimiter tag).
        Must match ``[a-zA-Z_][a-zA-Z0-9_]*``.

    Returns
    -------
    str
        The sanitized string, safe for interpolation into a prompt template.
    """
    if not isinstance(value, str):
        logger.warning(
            "sanitize_user_input called with non-string value (type=%s) for field '%s'",
            type(value).__name__,
            field_name,
        )
        return value

    if not value:
        return value

    field_name = _validate_field_name(field_name)
    value = _sanitize_raw_text(value, field_name, _MAX_INPUT_LENGTH)
    return f'<user_input name="{field_name}">{value}</user_input>'


def sanitize_structured_input(
    value: Any,
    field_name: str = "input",
    max_item_length: int = _MAX_STRUCTURED_ITEM_LENGTH,
) -> str:
    """Sanitize structured data (such as control_item or host_message) as JSON.

    Each string leaf is sanitized independently without mutating ``value`` so
    oversized or adversarial items cannot corrupt valid JSON or truncate
    sibling entries. The resulting JSON is wrapped in ``<user_input>`` tags.
    """
    if isinstance(value, str):
        return sanitize_user_input(value, field_name)

    field_name = _validate_field_name(field_name)
    sanitized = _sanitize_nested(value, field_name, max_item_length)
    serialized = json.dumps(sanitized)
    return f'<user_input name="{field_name}">{serialized}</user_input>'
