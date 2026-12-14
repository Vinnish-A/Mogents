"""Minimal persistent Keep-Alive OpenAI-compatible client tailored for DeepSeek Flash.

Design goals:
1. Connection pool of reusable Keep-Alive sockets: supports concurrent multi-character generation
   (e.g., 芝士焗饭 + 寞寞 reacting in parallel) without cold TLS handshakes or lock contention.
2. Prefix-cache & token telemetry built in (`cached_tokens`, `reasoning_tokens`, wall-clock latency).
3. First-class support for `thinking: {"type": "disabled"}` and `response_format: {"type": "json_object"}`.
4. Automatic raw-IPv4 TLS SNI fallback (`<ip>.nip.io`) when reverse proxies like Caddy reject bare-IP ClientHello.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import http.client
import ipaddress
import json
import queue
import re
import socket
import ssl
import threading
import time
from typing import Any, TypeVar
from urllib.parse import urlparse

from pydantic import BaseModel

from .config import LLMConfig

T = TypeVar("T", bound=BaseModel)

USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)


def _is_ipv4(host: str) -> bool:
    try:
        return isinstance(ipaddress.ip_address(host), ipaddress.IPv4Address)
    except ValueError:
        return False


class _CustomSNIHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection allowing explicit SNI override and unverified cert option for raw-IP gateways."""

    def __init__(
        self,
        host: str,
        port: int = 443,
        *,
        sni_hostname: str | None = None,
        verify_tls: bool = True,
        timeout: float = 25.0,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._sni_hostname = sni_hostname or host
        self._verify_tls = verify_tls

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), self.timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        ctx = ssl.create_default_context() if self._verify_tls else ssl._create_unverified_context()
        self.sock = ctx.wrap_socket(sock, server_hostname=self._sni_hostname)


@dataclass
class CallMetrics:
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    model_id: str = ""


@dataclass
class LLMResponse:
    content: str
    metrics: CallMetrics
    raw: dict[str, Any] = field(default_factory=dict)


_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json_object(text: str) -> dict[str, Any]:
    """Robustly parse JSON object from LLM output, stripping markdown fences if present."""
    cleaned = _JSON_FENCE_RE.sub("", (text or "").strip()).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(cleaned[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError(f"Failed to parse JSON object from output: {text[:200]!r}")


class MinimalLLMClient:
    """Thread-safe pooled Keep-Alive client supporting concurrent multi-character calls."""

    def __init__(self, config: LLMConfig, pool_size: int = 4) -> None:
        self.config = config
        parsed = urlparse(config.base_url)
        self.scheme = parsed.scheme or "https"
        self.host = parsed.hostname or ""
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self._is_raw_ip = _is_ipv4(self.host)
        self._sni_override: str | None = f"{self.host}.nip.io" if self._is_raw_ip else None
        self._pool: queue.LifoQueue[http.client.HTTPConnection] = queue.LifoQueue(maxsize=pool_size)
        self._metrics_lock = threading.Lock()
        self.history_metrics: list[CallMetrics] = []

    def _make_conn(self) -> http.client.HTTPConnection:
        if self.scheme == "http":
            return http.client.HTTPConnection(self.host, self.port, timeout=self.config.timeout_sec)
        return _CustomSNIHTTPSConnection(
            self.host,
            self.port,
            sni_hostname=self._sni_override or self.host,
            verify_tls=not self._is_raw_ip,
            timeout=self.config.timeout_sec,
        )

    def _checkout(self) -> http.client.HTTPConnection:
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            return self._make_conn()

    def _checkin(self, conn: http.client.HTTPConnection) -> None:
        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass

    def warm(self, connections: int = 2) -> None:
        """Pre-warm Keep-Alive TLS sockets via GET /models without spending tokens."""
        warmed: list[http.client.HTTPConnection] = []
        for _ in range(max(1, connections)):
            conn = self._checkout()
            try:
                conn.request(
                    "GET",
                    f"{self.base_path}/models",
                    headers={
                        "Host": self.host,
                        "User-Agent": USER_AGENT,
                        "Authorization": f"Bearer {self.config.api_key}",
                        "Connection": "keep-alive",
                    },
                )
                resp = conn.getresponse()
                resp.read()
                warmed.append(conn)
            except Exception:
                try:
                    conn.close()
                except Exception:
                    pass
        for c in warmed:
            self._checkin(c)

    def chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 240,
        json_mode: bool = True,
        disable_thinking: bool = True,
        extra_messages: list[dict[str, str]] | None = None,
    ) -> LLMResponse:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if extra_messages:
            messages.extend(extra_messages)
        messages.append({"role": "user", "content": user_prompt})

        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if disable_thinking:
            payload["thinking"] = {"type": "disabled"}

        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Host": self.host,
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json; charset=utf-8",
            "Connection": "keep-alive",
        }

        t0 = time.perf_counter()
        last_err: Exception | None = None
        for _attempt in range(4):
            conn = self._checkout()
            try:
                conn.request("POST", f"{self.base_path}/chat/completions", body=body_bytes, headers=headers)
                resp = conn.getresponse()
                raw_bytes = resp.read()
                if resp.status >= 400:
                    raise RuntimeError(f"LLM HTTP {resp.status}: {raw_bytes.decode('utf-8', 'replace')[:400]}")
                self._checkin(conn)
                data = json.loads(raw_bytes.decode("utf-8"))
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                usage = data.get("usage") or {}
                p_details = usage.get("prompt_tokens_details") or {}
                c_details = usage.get("completion_tokens_details") or {}
                metrics = CallMetrics(
                    latency_ms=round(elapsed_ms, 1),
                    prompt_tokens=int(usage.get("prompt_tokens", 0)),
                    completion_tokens=int(usage.get("completion_tokens", 0)),
                    cached_tokens=int(p_details.get("cached_tokens", 0)),
                    reasoning_tokens=int(c_details.get("reasoning_tokens", 0)),
                    model_id=str(data.get("model", self.config.model)),
                )
                with self._metrics_lock:
                    self.history_metrics.append(metrics)
                content = data["choices"][0]["message"]["content"] or ""
                return LLMResponse(content=content, metrics=metrics, raw=data)
            except Exception as exc:
                last_err = exc
                try:
                    conn.close()
                except Exception:
                    pass
                if _attempt < 3:
                    time.sleep(0.55 * (2 ** _attempt))
        raise RuntimeError(f"LLM request failed after retry: {last_err}") from last_err

    def chat_structured(
        self,
        schema: type[T],
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 260,
        disable_thinking: bool = True,
    ) -> tuple[T, CallMetrics]:
        resp = self.chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
            disable_thinking=disable_thinking,
        )
        parsed_dict = extract_json_object(resp.content)
        return schema.model_validate(parsed_dict), resp.metrics
