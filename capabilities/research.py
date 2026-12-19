"""ResearchCapability — quick, single-pass research with optional web grounding."""

from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability


class ResearchCapability(StreamCapability):
    name = "research"
    description = "Quick research: summaries, explanations, fact-finding."
    prompt_key = "research"
    temperature = 0.7
    max_tokens = 700
    uses_search = True

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            message, sources = self._grounded_message(task)
            text = self._chat(
                self.system_prompt(), message, history=history,
                temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
            )
            if not text:
                return self._fail(error="Empty response from model")
            return Result(True, text, sources=sources, metadata={"capability": self.name})
        except Exception as e:
            return self._fail(error=str(e))