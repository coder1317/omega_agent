"""CodeDebuggingCapability — finds and fixes bugs in user-provided code."""

import re

from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability

_CODE_BLOCK = re.compile(r"```[a-zA-Z0-9_+\-]*\s*\n[\s\S]*?\n```")


class CodeDebuggingCapability(StreamCapability):
    name = "code_debugger"
    description = "Debug and fix code with explanations."
    prompt_key = "code_debugger"
    temperature = 0.2
    max_tokens = 1600

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            text = self._chat(
                self.system_prompt(), task, history=history,
                temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
            )
            if not text:
                return self._fail(error="Empty response from model")
            return Result(
                True, text, sources=[],
                metadata={"capability": self.name, "has_code_block": bool(_CODE_BLOCK.search(text))},
            )
        except Exception as e:
            return self._fail(error=str(e))