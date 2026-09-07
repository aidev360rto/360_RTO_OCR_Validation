"""Small, conservative cleanup helpers for generated report commentary."""

import re
from typing import Any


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

    text = re.sub(r"^MAIN\s*:?\s*", "", text, flags=re.IGNORECASE)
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
