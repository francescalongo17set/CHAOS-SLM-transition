"""Builds the context window handed to the systems."""
from contracts.common import ContextWindow, Turn


def build_context(history=(), selected_policy: str = "", library: str = "", attachments=(), session_id: str = "") -> ContextWindow:
    """history: iterable of {"role": ..., "content": ...}; attachments: iterable of Attachment."""
    return ContextWindow([Turn(t["role"], t["content"]) for t in history], selected_policy, library, list(attachments), session_id)
