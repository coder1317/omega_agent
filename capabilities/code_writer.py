"""CodeWritingCapability — produces clean, production-quality code."""

import re

from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability

_CODE_BLOCK = re.compile(r"```[a-zA-Z0-9_+\-]*\s*\n[\s\S]*?\n```")


class CodeWritingCapability(StreamCapability):
    name = "code_write"
    description = "Write clean, production-ready code."
    prompt_key = "code_writer"
    temperature = 0.4
    max_tokens = 1200

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            text = self._chat(
                self.system_prompt(), task, history=history,
                temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
            )
            if not text:
                return self._fail(error="Empty response from model")
            has_code = bool(_CODE_BLOCK.search(text))
            if not has_code:
                text = (
                    text
                    + "\n\n> Note: No fenced code block was detected in the response. "
                    "The model may not have followed the required output format."
                )
            return Result(True, text, sources=[],
                          metadata={"capability": self.name, "has_code_block": has_code})
        except Exception as e:
            return self._fail(error=str(e))