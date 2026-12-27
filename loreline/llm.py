"""Pluggable LLM backends using only the standard library.

Supported providers:
  * ollama     – local models (default when an Ollama server is reachable)
  * openai     – any OpenAI-compatible endpoint (OpenAI, LM Studio, llama.cpp, vLLM, Groq, OpenRouter, ...)
  * anthropic  – Claude models
  * none       – no LLM; loreline still works and prints the raw evidence
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request


class LLMError(RuntimeError):
    pass


class LLM:
    name = "none"
    model = ""

    def available(self) -> bool:
        return False

    def complete(self, system: str, prompt: str) -> str:  # pragma: no cover
        raise LLMError("no LLM configured")


_THINK = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.S | re.I)


def clean(text: str) -> str:
    """Drop the reasoning block that thinking models (qwen3, deepseek-r1, gpt-oss...) put before the answer."""
    text = _THINK.sub("", text or "")
    # A reply cut off mid-thought has an opening tag and no closing one: nothing after it is an answer.
    text = re.split(r"<(?:think|thinking|reasoning)>", text, maxsplit=1, flags=re.I)[0]
    return text.strip()


class Misconfigured(LLM):
    """A provider name loreline doesn't know: say so on use instead of silently guessing."""

    def __init__(self, provider: str):
        self.name = provider
        self.error = (f"unknown LLM provider {provider!r}. Use one of: ollama, openai (or lmstudio, llamacpp, "
                      "vllm), anthropic, none, auto")

    def available(self) -> bool:
        return True

    def complete(self, system: str, prompt: str) -> str:
        raise LLMError(self.error)


def _post(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise LLMError(f"{url} returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"could not reach {url}: {exc}") from exc
    try:
        data = json.loads(body)
    except ValueError as exc:  # a login page, a proxy error, the wrong port
        raise LLMError(f"{url} did not return JSON (is llm.base_url right?): {body[:200]!r}") from exc
    if isinstance(data, dict) and data.get("error"):  # Ollama and some proxies report errors with HTTP 200
        err = data["error"]
        raise LLMError(f"{url} returned an error: {err.get('message', err) if isinstance(err, dict) else err}")
    return data


class Ollama(LLM):
    name = "ollama"

    def __init__(self, model: str, base_url: str, temperature: float, timeout: float):
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        # Ollama's OpenAI-compatible URL (…:11434/v1) is often pasted here; the native API lives at the root.
        self.base_url = re.sub(r"/v1$", "", self.base_url)
        self.model = model or "llama3.2"
        self.temperature = temperature
        self.timeout = timeout

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(self.base_url + "/api/tags", timeout=1.5) as resp:
                tags = json.loads(resp.read().decode())
            names = [m.get("name", "") for m in tags.get("models", [])]
            if names and not any(n.split(":")[0] == self.model.split(":")[0] for n in names):
                self.model = names[0]
            return bool(names)
        except Exception:  # noqa: BLE001
            return False

    def complete(self, system: str, prompt: str) -> str:
        data = _post(self.base_url + "/api/chat", {
            "model": self.model, "stream": False, "options": {"temperature": self.temperature},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, {}, self.timeout)
        return clean(data.get("message", {}).get("content", ""))


class OpenAICompat(LLM):
    name = "openai"

    def __init__(self, model: str, base_url: str, api_key: str, temperature: float, timeout: float):
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        # The full endpoint URL is often pasted from a provider's docs; loreline adds that part itself.
        self.base_url = re.sub(r"/chat/completions$", "", self.base_url)
        if not urllib.parse.urlsplit(self.base_url).path:
            # A bare host:port (LM Studio, llama.cpp, vLLM, Ollama): they all serve the API under /v1.
            self.base_url += "/v1"
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.model = model or "gpt-4o-mini"
        self.temperature = temperature
        self.timeout = timeout

    def available(self) -> bool:
        # A key, or any endpoint other than OpenAI's own (LM Studio or llama.cpp on this or another machine).
        return bool(self.api_key) or not self.base_url.startswith("https://api.openai.com")

    def complete(self, system: str, prompt: str) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = _post(self.base_url + "/chat/completions", {
            "model": self.model, "temperature": self.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, headers, self.timeout)
        try:
            return clean(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected response: {str(data)[:300]}") from exc


class Anthropic(LLM):
    name = "anthropic"

    def __init__(self, model: str, base_url: str, api_key: str, temperature: float, timeout: float):
        self.base_url = (base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        self.base_url = re.sub(r"/v1(?:/messages)?$", "", self.base_url)  # loreline adds /v1/messages
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self.model = model or "claude-sonnet-5-5"
        self.temperature = temperature
        self.timeout = timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def complete(self, system: str, prompt: str) -> str:
        data = _post(self.base_url + "/v1/messages", {
            "model": self.model, "max_tokens": 1500, "temperature": self.temperature, "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, self.timeout)
        return clean("".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"))


def from_config(cfg: dict) -> LLM:
    c = cfg.get("llm", {})
    provider = (c.get("provider") or "auto").lower()
    model, base, key = c.get("model", ""), c.get("base_url", ""), c.get("api_key", "")
    temp, timeout = float(c.get("temperature", 0.2)), float(c.get("timeout", 120))
    if provider == "none":
        return LLM()
    if provider == "ollama":
        return Ollama(model, base, temp, timeout)
    if provider in ("openai", "openai-compatible", "lmstudio", "llamacpp", "vllm"):
        return OpenAICompat(model, base, key, temp, timeout)
    if provider in ("anthropic", "claude"):
        return Anthropic(model, base, key, temp, timeout)
    if provider != "auto":
        return Misconfigured(provider)
    # auto: prefer local, then hosted keys from the environment.
    local = Ollama(model, base, temp, timeout)
    if local.available():
        return local
    if os.environ.get("ANTHROPIC_API_KEY"):
        return Anthropic(model, "", "", temp, timeout)
    if os.environ.get("OPENAI_API_KEY"):
        return OpenAICompat(model, "", "", temp, timeout)
    return LLM()
