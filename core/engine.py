"""
OllamaEngine — the single transport layer for all LLM traffic.

Requirements covered (see project spec Section 3.1):
  E-1  chat() convenience API
  E-2  chat_stream() streaming iterator
  E-3  retry with exponential backoff on connection errors
  E-4  is_healthy() health check via GET /api/tags
  E-5  hard timeout per request
  E-6  count_tokens()
  E-8  structured logging (model, latency, tokens)
  E-9  typed exceptions
  E-10 base URL and model come from configuration
"""

import json
import re
import time
from collections.abc import Iterator
from typing import Any, Callable

import requests

from config import Config
from core.logger import EngineLog, get_logger

log = EngineLog(get_logger("engine"))


def _strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks that some models output despite think=False."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


class OllamaError(Exception):
    """Base for all engine errors."""


class OllamaConnectionError(OllamaError):
    pass


class OllamaTimeoutError(OllamaError):
    pass


class OllamaResponseError(OllamaError):
    """Server responded with a non-2xx status (e.g. model not pulled)."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        hint = ""
        if status_code == 404:
            hint = " Model not pulled? Try: ollama pull <model>"
        elif status_code == 400:
            hint = " Bad request payload."
        super().__init__(f"Ollama HTTP {status_code}: {detail}{hint}")


def _estimate_tokens(text: str) -> int:
    return max(1, round(len(text) / 4))


class OllamaEngine:
    """Thin, hardened wrapper around the Ollama HTTP chat API."""

    def __init__(
        self,
        model: str | None = None,
        url: str | None = None,
        timeout: int | None = None,
        max_retries: int | None = None,
    ):
        self.model = model or Config.MODEL
        self.provider = Config.PROVIDER
        self.base_url = (url or Config.OLLAMA_URL).rstrip("/")
        self.chat_url = f"{self.base_url}/api/chat"
        self.tags_url = f"{self.base_url}/api/tags"
        self.embed_url = f"{self.base_url}/api/embed"
        self.openai_base = Config.OPENAI_BASE_URL
        self.openai_key = Config.OPENAI_API_KEY
        self.timeout = timeout or Config.TIMEOUT
        self.max_retries = max_retries if max_retries is not None else Config.MAX_RETRIES
        self._log = get_logger("engine")
        self._last_done: str | None = None

    def count_tokens(self, text: str) -> int:
        return _estimate_tokens(text)

    def _thinks_natively(self) -> bool:
        return self.model.strip().lower() in Config.THINKING_NATIVE_MODELS

    def is_healthy(self) -> bool:
        url = f"{self.openai_base}/models" if self.provider == "openai" else self.tags_url
        try:
            resp = self._http_get(url, timeout=5)
            return resp.status_code == 200
        except Exception:  # network down = unhealthy, never raise
            return False

    def list_models(self) -> list[str]:
        if self.provider == "openai":
            try:
                resp = self._http_get(f"{self.openai_base}/models", timeout=5)
                resp.raise_for_status()
                return [m["id"] for m in resp.json().get("data", []) if m.get("id")]
            except Exception:
                return []
        try:
            resp = self._http_get(self.tags_url, timeout=5)
            resp.raise_for_status()
            return [n for n in (m.get("name") for m in resp.json().get("models", [])) if n]
        except Exception:
            return []

    def model_exists(self, name: str) -> bool:
        return name in self.list_models()

    def _candidates(self) -> list[str]:
        """Primary model first, then configured fallbacks (deduped)."""
        seen: set[str] = set()
        out = []
        for m in [self.model, *Config.FALLBACK_MODELS]:
            if m and m not in seen:
                out.append(m)
                seen.add(m)
        return out

    def build_payload(
        self,
        messages: list[dict[str, Any]],
        temperature: float,
        tools: list[dict] | None = None,
        stream: bool = False,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model or self.model,
            "stream": stream,
            "messages": messages,
        }
        if Config.DISABLE_THINKING and self._thinks_natively():
            # These models ignore think=False and emit <think> blocks inline in
            # content, which corrupts structured output (e.g. JSON sub-questions).
            # They stream reasoning in a separate `thinking` field instead, which
            # we already discard, so leave the parameter off entirely.
            pass
        else:
            payload["think"] = False
        if tools is not None:
            payload["tools"] = tools
        options: dict[str, Any] = {"temperature": temperature}
        limit = max_tokens if max_tokens is not None else Config.MAX_TOKENS
        if limit:
            options["num_predict"] = limit
        payload["options"] = options
        return payload

    # -- transport seams (monkeypatched in tests) --------------------------

    def _http_get(self, url: str, timeout: int) -> requests.Response:
        return requests.get(url, timeout=timeout)

    def _http_post(self, url: str, json: dict, timeout: int) -> requests.Response:
        return requests.post(url, json=json, timeout=timeout)

    def _http_post_stream(self, url: str, json: dict, timeout: int) -> requests.Response:
        return requests.post(url, json=json, timeout=timeout, stream=True)

    # -- core calls --------------------------------------------------------

    def _request(self, messages: list[dict], temperature: float, tools=None,
                 max_tokens: int | None = None, model: str | None = None) -> dict:
        """Non-streaming request with model fallback + retry. Returns normalized JSON.

        Tries the primary model first, then OMEGA_FALLBACK_MODELS on
        connection errors or model-level HTTP failures (404 = not pulled,
        5xx = server overloaded). A request that reaches a working model
        without transport errors is final.
        """
        candidates = [m for m in [model or self.model, *Config.FALLBACK_MODELS] if m]
        candidates = list(dict.fromkeys(candidates))
        last_error: Exception | None = None
        retried: set[str] = set()
        i = 0
        while i < len(candidates):
            model = candidates[i]
            try:
                return self._request_once(messages, temperature, tools, max_tokens, model)
            except (OllamaConnectionError, OllamaResponseError, OllamaTimeoutError) as e:
                last_error = e
                # a cloud-model stall is transient: one retry before degrading
                if isinstance(e, OllamaTimeoutError) and model not in retried:
                    retried.add(model)
                    self._log.warning("model %s timed out; retrying once before fallback", model)
                    continue
                if i == len(candidates) - 1:
                    raise
                self._log.warning("model %s failed (%s); falling back to %s",
                                  model, type(e).__name__, candidates[i + 1])
            i += 1
        raise last_error  # pragma: no cover - unreachable

    def _request_once(self, messages: list[dict], temperature: float,
                      tools, max_tokens: int | None, model: str) -> dict:
        if self.provider == "openai":
            url = f"{self.openai_base}/chat/completions"
            payload = self._openai_payload(messages, temperature, tools, max_tokens, model)
            kwargs: dict = {}
            if self.openai_key:
                kwargs["headers"] = {"Authorization": f"Bearer {self.openai_key}"}
        else:
            url = self.chat_url
            payload = self.build_payload(messages, temperature=temperature, tools=tools,
                                         max_tokens=max_tokens, model=model)
            kwargs = {}
        started = time.perf_counter()
        attempt = 0
        backoff = 1.0
        while True:
            try:
                resp = self._http_post(url, payload, self.timeout, **kwargs)
                try:
                    resp.raise_for_status()
                except requests.exceptions.HTTPError as e:
                    status = getattr(e.response, "status_code", -1)
                    raise OllamaResponseError(status, str(e)[:300]) from e
            except requests.exceptions.Timeout:
                self._log.error("timeout model=%s", model)
                raise OllamaTimeoutError(f"Model took longer than {self.timeout}s. Try a smaller model.") from None
            except requests.exceptions.ConnectionError:
                attempt += 1
                if attempt >= self.max_retries:
                    raise OllamaConnectionError(
                        "Cannot reach the model server. Is it running?"
                    ) from None
                self._log.warning("retry %d/%d after connection error", attempt, self.max_retries)
                time.sleep(backoff)
                backoff *= 2
                continue
            except requests.exceptions.RequestException as e:
                raise OllamaResponseError(-1, str(e)) from e
            try:
                data = resp.json()
            except json.JSONDecodeError as e:
                raise OllamaResponseError(resp.status_code, "invalid JSON in response") from e
            if resp.status_code != 200:
                raise OllamaResponseError(resp.status_code, str(data)[:500])
            if self.provider == "openai":
                data = self._normalize_openai(data)
            latency = int((time.perf_counter() - started) * 1000)
            text = ""
            if data.get("message", {}).get("content"):
                text = data["message"]["content"]
            self._last_done = data.get("done_reason") or ""
            self._log.info("response model=%s latency_ms=%d est_tokens=%d",
                           model, latency, _estimate_tokens(text))
            return data

    # -- OpenAI-compatible provider ----------------------------------------

    def _openai_messages(self, messages: list[dict]) -> list[dict]:
        """Convert to OpenAI wire format: tool messages need tool_call_id."""
        out: list[dict] = []
        pending_ids: list[str] = []
        for m in messages:
            role = m.get("role")
            if role == "assistant" and m.get("tool_calls"):
                calls = []
                for i, c in enumerate(m["tool_calls"]):
                    call = dict(c)
                    call.setdefault("id", f"call_{i}")
                    calls.append(call)
                pending_ids = [c["id"] for c in calls]
                out.append({**m, "tool_calls": calls})
            elif role == "tool":
                tool_id = pending_ids.pop(0) if pending_ids else "call_0"
                out.append({"role": "tool", "content": m.get("content", ""), "tool_call_id": tool_id})
            else:
                out.append(m)
        return out

    def _openai_payload(self, messages: list[dict], temperature: float,
                        tools, max_tokens: int | None, model: str) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "messages": self._openai_messages(messages),
            "temperature": temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools  # registry.schemas() already uses OpenAI shape
        return payload

    def _normalize_openai(self, data: dict) -> dict:
        """Map an OpenAI-compatible response onto the internal Ollama shape."""
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise OllamaResponseError(0, f"malformed OpenAI-compatible response: {e}") from e
        for call in msg.get("tool_calls") or []:
            fn = call.get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    fn["arguments"] = json.loads(args) if args.strip() else {}
                except json.JSONDecodeError:
                    fn["arguments"] = {}
        return {"message": msg, "done_reason": choice.get("finish_reason") or ""}

    def _openai_headers(self) -> dict:
        return {"Authorization": f"Bearer {self.openai_key}"} if self.openai_key else {}

    def chat(
        self,
        system: str,
        message: str,
        history: list[dict] | None = None,
        temperature: float | None = None,
        tools: list[dict] | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> str:
        """Non-streaming chat. Returns the assistant text (may be empty if a tool call was issued)."""
        temp = Config.TEMPERATURE if temperature is None else temperature
        messages = self._compose(system, message, history)
        self._log.debug("chat model=%s messages=%d temp=%s", model or self.model, len(messages), temp)
        data = self._request(messages, temp, tools=tools, max_tokens=max_tokens, model=model)
        return _strip_thinking((data.get("message", {}).get("content") or ""))

    def chat_stream(
        self,
        system: str,
        message: str,
        history: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> Iterator[str]:
        """Streaming chat. Yields text deltas as they arrive."""
        temp = Config.TEMPERATURE if temperature is None else temperature
        if self.provider == "openai":
            yield from self._chat_stream_openai(system, message, history, temp, max_tokens, model)
            return
        messages = self._compose(system, message, history)
        payload = self.build_payload(messages, temp, stream=True, max_tokens=max_tokens, model=model)
        try:
            resp = self._http_post_stream(self.chat_url, payload, self.timeout)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError as e:
            raise OllamaConnectionError("Cannot reach Ollama. Is it running? Try: `ollama serve`") from e
        except requests.exceptions.Timeout as e:
            raise OllamaTimeoutError(f"Model took longer than {self.timeout}s.") from e
        except requests.exceptions.RequestException as e:
            raise OllamaResponseError(-1, str(e)) from e
        try:
            in_thinking = False
            pending: list[str] = []
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    raise OllamaResponseError(0, str(chunk["error"]))
                if chunk.get("done"):
                    self._last_done = chunk.get("done_reason") or ""
                    if in_thinking and pending:
                        # Response was cut off inside the reasoning block. Surface
                        # the tail rather than silently discarding the whole reply.
                        tail = "".join(pending)[-Config.FINDING_MAX_CHARS:]
                        yield tail
                    pending.clear()
                    break
                msg = chunk.get("message") or {}
                delta = msg.get("content") or ""
                if not delta:
                    continue
                if in_thinking:
                    if "</think>" in delta:
                        in_thinking = False
                        delta = delta.split("</think>", 1)[-1]
                    else:
                        pending.append(delta)
                        continue
                while "<think>" in delta:
                    before, rest = delta.split("<think>", 1)
                    if "</think>" in rest:
                        delta = before + rest.split("</think>", 1)[1]
                    else:
                        delta = before
                        pending.append(rest)
                        in_thinking = True
                        break
                if delta:
                    yield delta
        except KeyboardInterrupt:
            resp.close()
            return

    def _chat_stream_openai(self, system, message, history, temp, max_tokens, model=None) -> Iterator[str]:
        """SSE streaming for OpenAI-compatible providers."""
        messages = self._compose(system, message, history)
        payload = self._openai_payload(messages, temp, None, max_tokens, model or self.model)
        payload["stream"] = True
        kwargs: dict = {}
        if self.openai_key:
            kwargs["headers"] = {"Authorization": f"Bearer {self.openai_key}"}
        try:
            resp = self._http_post_stream(f"{self.openai_base}/chat/completions", payload, self.timeout, **kwargs)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError as e:
            raise OllamaConnectionError("Cannot reach the model server.") from e
        except requests.exceptions.Timeout as e:
            raise OllamaTimeoutError(f"Model took longer than {self.timeout}s.") from e
        except requests.exceptions.RequestException as e:
            raise OllamaResponseError(-1, str(e)) from e
        try:
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                if line == "[DONE]":
                    break
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    raise OllamaResponseError(0, str(chunk["error"]))
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if delta:
                    yield delta
        except KeyboardInterrupt:
            resp.close()
            return

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            if self.provider == "openai":
                kwargs: dict = {}
                if self.openai_key:
                    kwargs["headers"] = {"Authorization": f"Bearer {self.openai_key}"}
                resp = self._http_post(
                    f"{self.openai_base}/embeddings",
                    {"model": Config.EMBED_MODEL, "input": texts},
                    self.timeout,
                    **kwargs,
                )
                resp.raise_for_status()
                return [d["embedding"] for d in resp.json()["data"]]
            resp = self._http_post(self.embed_url, {"model": Config.EMBED_MODEL, "input": texts}, self.timeout)
            resp.raise_for_status()
            return resp.json()["embeddings"]
        except Exception as e:
            raise OllamaError(f"Embedding failed: {e}") from e

    def tool_response(self, data: dict) -> list[dict] | None:
        """Extract tool_calls from a non-streaming response, if any."""
        if not data.get("message"):
            return None
        calls = data["message"].get("tool_calls") or []
        return [c["function"] for c in calls if "function" in c]

    def _compose(self, system: str, message: str, history: list[dict] | None) -> list[dict]:
        messages: list[dict] = [{"role": "system", "content": system}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": message})
        return messages