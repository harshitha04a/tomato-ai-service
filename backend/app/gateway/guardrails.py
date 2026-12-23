import json
import re
from typing import Any

from jsonschema import ValidationError, validate


PII_PATTERNS = [
    (
        "AADHAAR",
        re.compile(r"(?<!\d)(?:\d{4}[\s-]?){2}\d{4}(?!\d)"),
    ),
    (
        "PAN",
        re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE),
    ),
    (
        "EMAIL",
        re.compile(
            r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
        ),
    ),
    (
        "PHONE",
        re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"),
    ),
]

_DEVANAGARI_DIGITS = str.maketrans(
    "०१२३४५६७८९",
    "0123456789",
)


def redact_text(value: str) -> str:
    """Replace supported PII patterns without retaining the original values."""

    for label, pattern in PII_PATTERNS:
        normalized = value.translate(_DEVANAGARI_DIGITS)
        matches = list(pattern.finditer(normalized))
        for match in reversed(matches):
            value = (
                value[:match.start()]
                + f"[REDACTED_{label}]"
                + value[match.end():]
            )

    return value


def redact_content(content: Any) -> Any:
    """Recursively redact textual leaves, including tool-call arguments."""

    if isinstance(content, str):
        return redact_text(content)

    if isinstance(content, list):
        return [redact_content(item) for item in content]

    if isinstance(content, dict):
        return {
            key: redact_content(value)
            for key, value in content.items()
        }

    return content


def _collect_text(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [
            text
            for child in value.values()
            for text in _collect_text(child)
        ]
    if isinstance(value, list):
        return [
            text
            for child in value
            for text in _collect_text(child)
        ]
    return []


def prepare_messages(
    messages: list[dict[str, Any]],
    blocked_topics: list[str] | None,
    redact_pii: bool = True,
) -> list[dict[str, Any]]:
    """Reject blocked topics and return sanitized messages."""

    blocked = [
        topic.strip().casefold()
        for topic in (blocked_topics or [])
        if isinstance(topic, str) and topic.strip()
    ]

    prepared = []

    for message in messages:
        updated = dict(message)
        content = updated.get("content")

        # Check the original text before redaction so a blocked term
        # cannot be hidden by a redaction operation.
        searchable_fields = [
            content,
            updated.get("tool_calls"),
            updated.get("function_call"),
        ]
        searchable_text = " ".join(
            text
            for field in searchable_fields
            for text in _collect_text(field)
        )

        normalized = searchable_text.casefold()

        for topic in blocked:
            if topic in normalized:
                raise ValueError(
                    f"Request rejected because it contains a blocked topic: {topic}"
                )

        if redact_pii:
            for field_name in ("content", "tool_calls", "function_call"):
                if field_name in updated:
                    updated[field_name] = redact_content(
                        updated[field_name]
                    )

        prepared.append(updated)

    return prepared


def get_json_schema(response_format: dict[str, Any] | None):
    """Return the JSON Schema only for OpenAI json_schema response format."""

    if not isinstance(response_format, dict):
        return None

    if response_format.get("type") != "json_schema":
        return None

    schema_config = response_format.get("json_schema", {})

    if not isinstance(schema_config, dict):
        raise ValueError("Invalid response_format.json_schema configuration.")

    schema = schema_config.get("schema")

    if not isinstance(schema, dict):
        raise ValueError(
            "response_format.json_schema.schema must be a JSON object."
        )

    return schema


def extract_json_content(content: Any) -> Any:
    """Parse JSON model output, including a basic fenced JSON response."""

    if not isinstance(content, str):
        raise ValueError("Model response content is not a JSON string.")

    candidate = content.strip()

    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate)
        candidate = re.sub(r"\s*```$", "", candidate)

    return json.loads(candidate)


def validate_json_response(
    content: Any,
    schema: dict[str, Any],
) -> Any:
    parsed = extract_json_content(content)
    validate(instance=parsed, schema=schema)
    return parsed


__all__ = [
    "ValidationError",
    "get_json_schema",
    "prepare_messages",
    "validate_json_response",
]