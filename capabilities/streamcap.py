"""
Capability base helpers shared by all skills: streaming-safe chat wrapper
and grounding utilities for search/RAG injection.
"""

from collections.abc import Callable

from capabilities.base import BaseCapability, ProgressFn


class StreamCapability(BaseCapability):
    """Adds a chunk-aware chat helper on top of BaseCapability."""

    def _chat(
        self,
        system: str,
        message: str,
        history: list[dict] | None = None,
        temperature: float | None = None,
        stream: bool = False,
        on_chunk: Callable[[str], None] | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> str:
        model = model or self.model
        limit = max_tokens if max_tokens is not None else self.max_tokens
        if stream and on_chunk is not None:
            parts = []
            for delta in self.engine.chat_stream(
                system, message, history=history, temperature=temperature, max_tokens=limit, model=model
            ):
                parts.append(delta)
                on_chunk(delta)
            text = "".join(parts)
        else:
            text = self.engine.chat(
                system, message, history=history, temperature=temperature, max_tokens=limit, model=model
            )
        if getattr(self.engine, "_last_done", "") == "length":
            text += "\n\n*[Response truncated by the token limit — the answer may be incomplete. Try a more specific or smaller request.]*"
        return text

    def _search_note(self) -> str:
        if self.search is not None and self.search.enabled:
            return ""
        return (
            "\n\n[Note: live web search is disabled — data may be outdated relative to your "
            "training cutoff. Flag anything time-sensitive as potentially stale.]"
        )

    def _grounded_message(self, task: str, depth: int = 3, extra_note: str = "") -> tuple[str, list[str]]:
        context, sources = self._ground(task, depth=depth)
        msg = f"## Task\n{task}{extra_note}{self._search_note()}"
        if context:
            msg += f"\n\n## Web search results (ground your answer here, cite URLs)\n{context}"
        return msg, sources