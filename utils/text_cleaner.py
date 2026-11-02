"""Small, conservative cleanup helpers for generated report commentary."""

import re
from typing import Any


# Retrieval artefacts that must never reach a client-facing report: OpenAI file
# IDs, file_search citation markers and "Searches: ..." query traces.
_INTERNAL_ARTIFACT_PATTERNS = (
    re.compile(r"\b(?:Search(?:es| queries| query)?|Queries)\s*:\s*(?:[\"“][^\"”]*[\"”][\s,;]*)+", re.IGNORECASE),
    re.compile(r"【[^】]*】"),
    re.compile(r"?filecite\S*"),
    re.compile(r"\bfile-(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{16,}\b"),
)

_IRRELEVANT_COMMENT_PATTERNS = (
    re.compile(r"\bas an ai(?: language model)?\b", re.IGNORECASE),
    re.compile(r"\bi am an ai(?: language model)?\b", re.IGNORECASE),
)


def clean_text_artifacts(value: Any) -> str:
    """Remove common model-output artifacts without changing report meaning."""
    if value is None:
        return ""

    text = str(value).strip()
    if not text:
        return ""

    # Colon is required: an optional colon also stripped "Main" from "Maintain".
    text = re.sub(r"^MAIN\s*:\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\.\s*,", ".", text)
    text = re.sub(r"([.!?])(?=[A-Z])", r"\1 ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def filter_irrelevant_comments(value: Any) -> str:
    """Drop explicit AI self-commentary while preserving assessment statements."""
    text = clean_text_artifacts(value)
    if not text:
        return ""

    sentences = re.split(r"(?<=[.!?])\s+", text)
    relevant = [
        sentence
        for sentence in sentences
        if sentence and not any(pattern.search(sentence) for pattern in _IRRELEVANT_COMMENT_PATTERNS)
    ]
    return clean_text_artifacts(" ".join(relevant))


def strip_internal_artifacts(value: Any) -> Any:
    """Remove retrieval artefacts from a string, or from every string in a list/dict."""
    if isinstance(value, str):
        text = value
        for pattern in _INTERNAL_ARTIFACT_PATTERNS:
            text = pattern.sub("", text)
        if text == value:
            return value
        text = re.sub(r"[(\[]\s*[,;]?\s*[)\]]", "", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"[ \t]+([,.;:])", r"\1", text)
        return text.strip()
    if isinstance(value, list):
        return [strip_internal_artifacts(v) for v in value]
    if isinstance(value, dict):
        return {k: strip_internal_artifacts(v) for k, v in value.items()}
    return value
