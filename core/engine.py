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
import time
from threading import BoundedSemaphore
from collections.abc import Iterator
from typing import Any, Callable

import requests

from config import Config, cloud_tag
from core.logger import get_logger
from core.response import AnswerFilter, public_event, public_text as _strip_thinking

_inference_slots = BoundedSemaphore(Config.MAX_CONCURRENT)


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
        self.provider = "openai" if Config.PROVIDER == "openai" else "ollama"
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
        self.thinking = Config.THINKING
        self.last_stats = {}

    def think_parameter(self, model: str | None = None) -> bool | None:
        """Resolve separately for each routed model and fallback."""
        name = (model or self.model).lower()
        if (self.provider != "ollama" or name in Config.THINKING_NATIVE_MODELS
                or name.split(":")[0].split("/")[-1] == "hermes3"):
            return None
        if self.thinking is None:
            return False if Config.DISABLE_THINKING else None
        if self.thinking and name not in Config.THINKING_MODELS:
            return None
        return self.thinking

    def thinking_status(self) -> str:
        requested = self.thinking
        if requested is None and Config.DISABLE_THINKING:
            requested = False
        state = "server default" if requested is None else ("on" if requested else "off")
        note = ""
        if self.think_parameter() is None:
            note = " (think omitted for selected model)"
        if any(self.think_parameter(model) != self.think_parameter()
               for model in Config.MODEL_ROUTING.values() if not cloud_tag(model)):
            note += " (model routes may differ)"
        return f"Thinking: {state}{note}"

    def generation_status(self) -> str:
        stats = self.last_stats
        if not stats:
            return "No generation recorded this session."
        return (f"Last generation: {stats.get('prompt_eval_count', '?')} input tokens, "
                f"{stats.get('eval_count', '?')} generated, {stats['elapsed_ms']} ms, "
                f"stop reason {stats.get('done_reason', 'unknown')}.")

    def _record(self, event, payload, started):
        self._last_done = event.get("done_reason", "")
        self.last_stats = {k: v for k, v in event.items() if k != "message"}
        self.last_stats.update(elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
                               think=payload.get("think"),
                               limit=payload.get("options", {}).get("num_predict", payload.get("max_tokens")))
        self._log.debug("generation %s", self.last_stats)

    def count_tokens(self, text: str) -> int:
        return _estimate_tokens(text)

    def loaded_models(self) -> list[str]:
        """Read residency without starting any runners."""
        resp = self._http_get(f"{self.base_url}/api/ps", timeout=3)
        resp.raise_for_status()
        return [m["name"] for m in resp.json()["models"] if m.get("name")]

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
            return [
                m["name"] for m in resp.json().get("models", [])
                if m.get("name") and not cloud_tag(m["name"])
                and not m.get("remote_host") and not m.get("remote_model")
            ]
        except Exception:
            return []

    def model_exists(self, name: str) -> bool:
        models = self.list_models()
        return name in models or (self.provider == "ollama" and f"{name}:latest" in models)

    def _candidates(self, model: str | None = None) -> list[str]:
        primary = model or self.model
        if self.provider == "openai":
            return [primary]  # explicit provider and model only
        return list(dict.fromkeys(
            m for m in [primary, *Config.FALLBACK_MODELS] if m and not cloud_tag(m)
        ))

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
        payload["keep_alive"] = Config.KEEP_ALIVE
        think = self.think_parameter(payload["model"])
        if think is not None:
            payload["think"] = think
        if tools is not None:
            payload["tools"] = tools
        options = {"temperature": temperature, "num_ctx": Config.NUM_CTX,
                   "num_thread": Config.NUM_THREAD}
        limit = max_tokens if max_tokens is not None else Config.MAX_TOKENS
        if limit:
            options["num_predict"] = limit
        payload["options"] = options
        return payload

    # -- transport seams (monkeypatched in tests) --------------------------

    def _http_get(self, url: str, timeout: int) -> requests.Response:
        headers = self._openai_headers() if self.provider == "openai" else {}
        return requests.get(url, timeout=timeout, headers=headers, allow_redirects=False)

    def _post(self, url, payload, timeout, **kwargs):
        # Check the local inventory at the transport boundary for every Ollama
        # operation, including renamed remote models, embeddings and retries.
        if self.provider == "ollama" and not self.model_exists(payload["model"]):
            raise OllamaResponseError(404, "Model unavailable in local inventory")
        return requests.post(url, json=payload, timeout=timeout, allow_redirects=False, **kwargs)

    def _http_post(self, url: str, json: dict, timeout: int, **kwargs) -> requests.Response:
        return self._post(url, json, timeout, **kwargs)

    def _http_post_stream(self, url: str, json: dict, timeout: int, **kwargs) -> requests.Response:
        return self._post(url, json, timeout, stream=True, **kwargs)

    # -- core calls --------------------------------------------------------

    def _request(self, messages: list[dict], temperature: float, tools=None,
                 max_tokens: int | None = None, model: str | None = None, schema=None) -> dict:
        """Non-streaming request with model fallback + retry. Returns normalized JSON.

        Tries the primary model first, then OMEGA_FALLBACK_MODELS on
        connection errors or model-level HTTP failures (404 = not pulled,
        5xx = server overloaded). A request that reaches a working model
        without transport errors is final.
        """
        self._last_done, self.last_stats = None, {}
        candidates = self._candidates(model)
        if not candidates:
            raise OllamaError("No eligible local model")
        last_error: Exception | None = None
        retried: set[str] = set()
        i = 0
        while i < len(candidates):
            model = candidates[i]
            try:
                with _inference_slots:
                    return self._request_once(messages, temperature, tools, max_tokens, model, schema)
            except (OllamaConnectionError, OllamaResponseError, OllamaTimeoutError) as e:
                last_error = e
                # a model stall can be transient: one retry before degrading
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
                      tools, max_tokens: int | None, model: str, schema=None) -> dict:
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
            if schema:
                payload["format"] = schema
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
                raise OllamaResponseError(resp.status_code, "Provider request failed")
            if self.provider == "openai":
                data = self._normalize_openai(data)
            event = public_event(data, AnswerFilter())
            self._record(event, payload, started)
            return event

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
        *, schema: dict | None = None,
    ) -> str:
        """Non-streaming chat. Returns the assistant text (may be empty if a tool call was issued)."""
        temp = Config.TEMPERATURE if temperature is None else temperature
        messages = self._compose(system, message, history)
        self._log.debug("chat model=%s messages=%d temp=%s", model or self.model, len(messages), temp)
        self._last_done = None
        options = {"schema": schema} if schema else {}
        data = self._request(messages, temp, tools=tools, max_tokens=max_tokens, model=model, **options)
        return (data.get("message", {}).get("content") or "").strip()

    def chat_stream(
        self,
        system: str,
        message: str,
        history: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        *,
        tools: list[dict] | None = None,
        json_mode: bool | dict = False,
        on_event: Callable[[dict], None] | None = None,
    ) -> Iterator[str]:
        """Stream text, optionally observing Ollama events for diagnostics."""
        with _inference_slots:
            self._last_done, self.last_stats = None, {}
            yield from self._stream(system, message, history, temperature, max_tokens, model,
                                    tools, json_mode, on_event)

    def _stream(self, system, message, history, temperature, max_tokens, model,
                tools, json_mode, on_event):
        temp = Config.TEMPERATURE if temperature is None else temperature
        if self.provider == "openai":
            yield from self._chat_stream_openai(system, message, history, temp, max_tokens, model)
            return
        messages = self._compose(system, message, history)
        if cloud_tag(model or self.model):
            raise OllamaError("Cloud models are disabled for Ollama")
        payload = self.build_payload(messages, temp, tools=tools, stream=True, max_tokens=max_tokens, model=model)
        if json_mode:
            payload["format"] = json_mode if isinstance(json_mode, dict) else "json"
        started = time.perf_counter()
        answers = AnswerFilter()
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
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    raise OllamaResponseError(0, "Malformed stream event") from None
                if chunk.get("error"):
                    raise OllamaResponseError(0, "Provider stream failed")
                event = public_event(chunk, answers)
                if event.get("done"):
                    self._record(event, payload, started)
                if on_event:
                    on_event(event)
                if event["message"]["content"]:
                    yield event["message"]["content"]
                if event.get("done"):
                    break
        finally:
            if hasattr(resp, "close"):
                resp.close()

    def _chat_stream_openai(self, system, message, history, temp, max_tokens, model=None) -> Iterator[str]:
        """SSE streaming for OpenAI-compatible providers."""
        messages = self._compose(system, message, history)
        payload = self._openai_payload(messages, temp, None, max_tokens, model or self.model)
        payload["stream"] = True
        kwargs: dict = {}
        if self.openai_key:
            kwargs["headers"] = {"Authorization": f"Bearer {self.openai_key}"}
        started = time.perf_counter()
        answers = AnswerFilter()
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
                    raise OllamaResponseError(0, "Provider stream failed")
                choice = (chunk.get("choices") or [{}])[0]
                event = public_event({"message": choice.get("delta"),
                                      "done_reason": choice.get("finish_reason")}, answers)
                if event.get("done_reason"):
                    self._record(event, payload, started)
                if event["message"]["content"]:
                    yield event["message"]["content"]
        finally:
            if hasattr(resp, "close"):
                resp.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with _inference_slots:
            return self._embed(texts)

    def _embed(self, texts):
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
            resp = self._http_post(self.embed_url, {
                "model": Config.EMBED_MODEL, "input": texts, "keep_alive": Config.KEEP_ALIVE,
                "options": {"num_ctx": Config.NUM_CTX, "num_thread": Config.NUM_THREAD},
            }, self.timeout)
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
