"""
DeepResearchCapability — multi-pass: sub-questions -> per-pass research
(optionally web-grounded) -> single synthesized report (spec Section 3.5).
"""

import json
import re
import string

from capabilities.base import ProgressFn, Result
from capabilities.prompts import PROMPTS
from capabilities.streamcap import StreamCapability
from config import Config


class DeepResearchCapability(StreamCapability):
    name = "deep_research"
    description = "Multi-pass deep research with sub-questions and synthesis."
    prompt_key = "deep_research"
    temperature = 0.4
    max_tokens = 500
    uses_search = True

    def _generate_subquestions(self, topic: str, on_progress: ProgressFn | None = None) -> list[str]:
        if on_progress:
            on_progress("Designing research plan...")

        sq_prompt = PROMPTS["subquestion_generator"]["v1"]
        prompt = (
            f"Break this research topic into 3 focused sub-questions that together cover it fully. "
            f"Return ONLY a JSON array of strings, e.g. [\"q1\", \"q2\", \"q3\"].\n\n"
            f"Topic: {topic}"
        )
        raw = self.engine.chat(sq_prompt, prompt, temperature=0.3, max_tokens=200)

        match = re.search(r"\[.*?\]", raw, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group())
                if isinstance(parsed, list) and parsed:
                    subs = [str(q) for q in parsed][:5]
                    topic_words = {
                        w.lower().strip(string.punctuation)
                        for w in topic.split()
                        if len(w.strip(string.punctuation)) > 3
                    }
                    relevant = sum(
                        1 for q in subs
                        if any(w in q.lower() for w in topic_words if w)
                    )
                    if relevant >= min(2, len(subs)):
                        return subs
            except json.JSONDecodeError:
                pass

        return [
            f"What is {topic} and how does it work?",
            f"What are the current challenges and limitations of {topic}?",
            f"What are the latest developments and future prospects for {topic}?",
        ]

    def _research_pass(self, q: str, on_chunk=None) -> tuple[str, list[str]]:
        msg, sources = self._grounded_message(q, depth=2)
        text = self._chat(self.system_prompt(), msg, temperature=self.temperature,
                          stream=on_chunk is not None, on_chunk=on_chunk)
        return text, sources

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            subs = self._generate_subquestions(task, on_progress=on_progress)
            findings: list[str] = []
            sources: list[str] = []
            seen_sources: set[str] = set()
            for i, q in enumerate(subs, 1):
                if on_progress:
                    on_progress(f"Pass {i}/{len(subs)}: {q}")
                text, pass_sources = self._research_pass(q, on_chunk=on_chunk)
                for s in pass_sources:
                    if s not in seen_sources:
                        sources.append(s)
                        seen_sources.add(s)
                findings.append(f"## Sub-question {i}: {q}\n{text}")

            if on_progress:
                on_progress("Synthesizing final report...")
            budget = Config.FINDING_MAX_CHARS * 3
            trimmed: list[str] = []
            for block in findings:
                if len(block) > Config.FINDING_MAX_CHARS:
                    block = block[: Config.FINDING_MAX_CHARS] + "\n[...trimmed]"
                trimmed.append(block)
            joined = "\n\n".join(trimmed)
            if len(joined) > budget:
                joined = joined[:budget] + "\n\n[Earlier findings were trimmed to fit the context window.]"
            synthesis = (
                f"Topic: {task}\n\nFindings from passes:\n\n" +
                joined +
                "\n\nWrite the final deep research report with EXACTLY these sections: "
                "Executive Summary, Key Findings, Analysis, Gaps/Contradictions, Recommendations. "
                "Ground every claim that came from a source, citing its URL."
            )
            text = self._chat(self.system_prompt(), synthesis, temperature=self.temperature,
                              stream=on_chunk is not None, on_chunk=on_chunk, max_tokens=1000)
            if not text:
                return self._fail(error="Empty response from model")
            return Result(True, text, sources=sources,
                          metadata={"capability": self.name, "passes": len(subs), "subquestions": subs})
        except Exception as e:
            return self._fail(error=str(e))
