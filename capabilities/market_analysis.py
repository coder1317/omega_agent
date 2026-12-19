"""MarketAnalysisCapability — market/SWOT/competitor analysis with grounded sections."""

from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability


class MarketAnalysisCapability(StreamCapability):
    name = "market_analysis"
    description = "Market analysis: competitors, trends, SWOT, sizing, recommendations."
    prompt_key = "market_analysis"
    temperature = 0.5
    max_tokens = 1400
    uses_search = True

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            force_sections = (
                "\n\nStructure your answer with exactly: Market Overview, Trends, Competitors, "
                "SWOT, Target Segments, Risks, Strategic Recommendations."
            )
            message, sources = self._grounded_message(task, depth=3, extra_note=force_sections)
            text = self._chat(
                self.system_prompt(), message, history=history,
                temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
            )
            if not text:
                return self._fail(error="Empty response from model")
            return Result(True, text, sources=sources, metadata={"capability": self.name})
        except Exception as e:
            return self._fail(error=str(e))