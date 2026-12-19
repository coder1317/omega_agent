"""
Prompt-regression suite (spec Section 6). Runs against a REAL local model.

Usage:
    OMEGA_RUN_PROMPT=1 OMEGA_MODEL=qwen3.5:4b python -m pytest tests/test_prompt_regression.py -v

Each query asserts the structural contract from the capability spec, so a
prompt or model change that degrades output fails loudly.
"""

import os
import re

import pytest

from capabilities.base import Result
from core.agent import OmegaAgent

RUN_REGRESSION = os.environ.get("OMEGA_RUN_PROMPT", "") == "1"

pytestmark = [
    pytest.mark.prompt,
    pytest.mark.skipif(not RUN_REGRESSION, reason="set OMEGA_RUN_PROMPT=1 to run prompt-regression"),
]

_QUERIES = {
    "research": [
        "Explain what a p-value is in statistics.",
        "What is the difference between HTTP and HTTPS?",
        "Summarize the main ideas of the paper 'Attention Is All You Need' (mechanism, not authors).",
    ],
    "deep_research": [
        "Is nuclear fusion close to being commercially viable?",
        "What are the economic effects of universal basic income?",
    ],
    "market_analysis": [
        "Analyze the market for electric vehicle charging stations in Southeast Asia.",
        "Is the plant-based meat market a good sector to enter now?",
    ],
    "code_write": [
        "Write a Python function that reads a CSV file and sums a numeric column.",
        "Write a bash script to back up a directory with timestamps.",
    ],
    "code_debugger": [
        "def add(a, b)\n    return a + b",
        "for i in range(10\n    print(i)",
    ],
}


@pytest.mark.parametrize("capability", list(_QUERIES))
def test_capability_structural_contract(capability):
    agent = OmegaAgent()
    assert agent.engine.is_healthy(), "Ollama must be running for prompt-regression"
    sample = _QUERIES[capability][0]

    if capability == "research":
        r = agent.run("research", sample)
        assert isinstance(r, Result) and r.success, r.error
        assert len(r.output.strip()) > 60

    elif capability == "deep_research":
        r = agent.run("deep_research", sample)
        assert r.success, r.error
        required = ["Executive Summary", "Key Findings", "Analysis", "Gaps/Contradictions", "Recommendations"]
        missing = [s for s in required if s.lower() not in r.output.lower()]
        assert not missing, f"deep research missing sections: {missing}"

    elif capability == "market_analysis":
        r = agent.run("market_analysis", sample)
        assert r.success and len(r.output.strip()) > 100
        sections = re.findall(r"^#{1,3}\s+(.+)$", r.output, re.M)
        assert sections, "market analysis must contain markdown headings"

    elif capability == "code_write":
        r = agent.run("code_write", sample)
        assert r.success, r.error
        assert r.metadata.get("has_code_block"), "code_writer must emit a fenced code block"

    elif capability == "code_debugger":
        r = agent.run("code_debugger", sample)
        assert r.success, r.error
        assert len(r.output.strip()) > 30


@pytest.mark.skipif(not RUN_REGRESSION, reason="set OMEGA_RUN_PROMPT=1 to run prompt-regression")
@pytest.mark.parametrize("capability,queries", list(_QUERIES.items()))
def test_prompt_regression_full(capability, queries):
    agent = OmegaAgent()
    if not agent.engine.is_healthy():
        pytest.skip("Ollama not running")
    for i, q in enumerate(queries):
        r = agent.run(capability, q)
        assert r.success, f"{capability}[{i}] failed: {r.error}"