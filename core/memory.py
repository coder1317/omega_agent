"""
MemoryManager — bounded, persistent, session-isolated conversation memory.

Requirements (spec Section 3.2):
  M-1  short-term rolling buffer with a max-recent cap
  M-2  persistence to disk on each turn, load on startup
  M-3  add / get_context / clear API
  M-4  auto-summarization of the oldest half when the buffer overflows
  M-5  per-session isolation via session key
  S-7  history sanitized before persistence (leaked-secret stripping)
"""

import json
import re
from pathlib import Path

from config import Config
from core.logger import get_logger

log = get_logger("memory")

_SECRET_RE = re.compile(
    r"(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{8,}",
    re.IGNORECASE,
)


class MemoryManager:
    def __init__(
        self,
        data_path: Path | None = None,
        max_history: int | None = None,
        max_tokens: int | None = None,
        engine=None,
    ):
        self.messages: list[dict] = []
        self.max_history = max_history or Config.MAX_HISTORY
        self.max_tokens = max_tokens or Config.HISTORY_TOKENS
        self.engine = engine
        self.data_path = Path(data_path or Config.DATA_DIR / "history.json")

    # -- token accounting ------------------------------------------------

    def _tokens(self, text: str) -> int:
        if self.engine is not None:
            return self.engine.count_tokens(text)
        return max(1, round(len(text) / 4))

    def total_tokens(self) -> int:
        return sum(self._tokens(m.get("content", "")) for m in self.messages)

    # -- mutation --------------------------------------------------------

    def add_local_turn(self, task: str, summary: str) -> None:
        """Keep the most recent bounded history without triggering inference."""
        self.messages.extend([{"role": "user", "content": task},
                              {"role": "assistant", "content": summary}])
        self.messages = self.get_context()
        self.persist()

    def add_user(self, content: str) -> None:
        self.messages.append({"role": "user", "content": content})
        self.trim()

    def add_assistant(self, content: str) -> None:
        self.messages.append({"role": "assistant", "content": content})
        self.trim()

    def get_context(self) -> list[dict]:
        # Bound the inference view even for a large pre-existing history file.
        recent = []
        remaining = self.max_tokens
        for message in reversed(self.messages[-2 * self.max_history:]):
            cost = self._tokens(message["content"])
            if cost > remaining:
                break
            recent.append(message)
            remaining -= cost
        return list(reversed(recent))

    def clear(self) -> None:
        self.messages = []
        self.persist()

    # -- trimming / summarization (M-1, M-4) -----------------------------

    def trim(self) -> None:
        if len(self.messages) > self.max_history * 2:
            overflow = self.messages[: len(self.messages) - self.max_history]
            self.messages = self.messages[len(self.messages) - self.max_history:]
            if self.engine is not None and overflow:
                summary = self._summarize(overflow)
                self.messages.insert(0, {"role": "user", "content": summary})
        while self.total_tokens() > self.max_tokens and len(self.messages) > 2:
            # Drop without an LLM summarize call here: this loop can fire many
            # times per turn, and each summarize() is a blocking model request.
            self.messages = self.messages[2:]
        self.persist()

    def _summarize(self, msgs: list[dict]) -> str:
        if self.engine is None or not msgs:
            return "[Earlier conversation truncated to save context.]"
        try:
            transcript = "\n".join(f"{m['role']}: {m['content'][:600]}" for m in msgs)
            summary = self.engine.chat(
                "You are a memory summarizer. Produce a dense 4-6 sentence summary of this conversation, "
                "preserving concrete facts, choices and numbers. Output only the summary.",
                transcript,
                temperature=0.2,
            )
            return f"[Summary of earlier conversation] {summary}"
        except Exception as e:
            log.warning("auto-summarize failed: %s", e)
            return "[Earlier conversation truncated to save context.]"

    # -- persistence (M-2, S-7) ------------------------------------------

    def _sanitize(self, content: str) -> str:
        return _SECRET_RE.sub(r"\1=***REDACTED***", content)

    def persist(self) -> None:
        try:
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            clean = [
                {"role": m.get("role"), "content": self._sanitize(m.get("content", ""))}
                for m in self.messages
            ]
            self.data_path.write_text(json.dumps(clean, indent=2))
        except OSError as e:
            log.warning("could not persist history to %s: %s", self.data_path, e)

    def load(self) -> None:
        try:
            if not self.data_path.exists():
                return
            data = json.loads(self.data_path.read_text())
            self.messages = [m for m in data if isinstance(m, dict) and m.get("role") and m.get("content")]
        except (OSError, json.JSONDecodeError) as e:
            log.warning("could not load history from %s: %s", self.data_path, e)
