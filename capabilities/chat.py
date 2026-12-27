"""ChatCapability — general conversational chat (default mode)."""

from config import Config
from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability


class ChatCapability(StreamCapability):
    name = "chat"
    description = "General conversational chat."
    prompt_key = "chat"
    temperature = 0.7
    max_tokens = Config.MAX_TOKENS

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        if reply := self.identity_reply(task):
            return reply
        try:
            text = self._chat(
                self.system_prompt(), task, history=history,
                temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
            )
            if not text:
                return self._fail(error="Empty response from model")
            return Result(True, text, sources=[], metadata={"capability": self.name})
        except Exception as e:
            return self._fail(error=str(e))
