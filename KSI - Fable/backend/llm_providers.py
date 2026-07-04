"""
Provider-agnostic LLM layer.
Internal message history format (list[dict]) used by the agent loop:
    {"role": "user", "content": "..."}
    {"role": "assistant", "content": "...", "tool_calls": [
        {"id": "call_1", "name": "tcp_port_scan", "args": {...}}
    ]}
    {"role": "tool", "tool_call_id": "call_1", "name": "tcp_port_scan", "content": "<json result>"}
Each provider adapter converts this to its own wire format right before the
request, and normalizes its response back into:
    {"content": str | None, "tool_calls": [{"id", "name", "args"}]}
"""
from __future__ import annotations
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any
import requests
class ProviderError(Exception):
    pass
@dataclass
class ChatResult:
    content: str | None
    tool_calls: list[dict[str, Any]]
def _new_call_id() -> str:
    return "call_" + uuid.uuid4().hex[:10]
def _post_with_retry(url: str, **kwargs) -> requests.Response:
    max_retries = 3
    delay = 2.0
    for attempt in range(max_retries):
        try:
            resp = requests.post(url, **kwargs)
            if resp.status_code == 429:
                sleep_time = delay
                # Extract retry-after header
                retry_after = resp.headers.get("retry-after")
                if retry_after:
                    try:
                        sleep_time = float(retry_after)
                    except ValueError:
                        pass
                else:
                    # Parse Groq/Gemini error message for wait time
                    try:
                        err_data = resp.json()
                        msg = err_data.get("error", {}).get("message", "")
                        match = re.search(r"try again in ([\d\.]+)s", msg)
                        if match:
                            sleep_time = float(match.group(1)) + 0.5
                    except Exception:
                        pass
                time.sleep(sleep_time)
                delay *= 2
                continue
            return resp
        except requests.RequestException:
            if attempt == max_retries - 1:
                raise
            time.sleep(delay)
            delay *= 2
    return requests.post(url, **kwargs)
# --------------------------------------------------------------------------
# Groq (OpenAI-compatible chat completions API)
# --------------------------------------------------------------------------
class GroqProvider:
    BASE_URL = "https://api.groq.com/openai/v1/chat/completions"
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
    def _to_openai_tools(self, tool_specs: list[dict]) -> list[dict]:
        return [
            {"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                "parameters": t["parameters"]}}
            for t in tool_specs
        ]
    def _to_openai_messages(self, system_prompt: str, history: list[dict]) -> list[dict]:
        messages = [{"role": "system", "content": system_prompt}]
        for turn in history:
            role = turn["role"]
            if role == "user":
                messages.append({"role": "user", "content": turn["content"]})
            elif role == "assistant":
                msg: dict[str, Any] = {"role": "assistant",
                                        "content": turn.get("content") or None}
                if turn.get("tool_calls"):
                    msg["tool_calls"] = [
                        {"id": tc["id"], "type": "function",
                         "function": {"name": tc["name"],
                                      "arguments": json.dumps(tc["args"])}}
                        for tc in turn["tool_calls"]
                    ]
                messages.append(msg)
            elif role == "tool":
                messages.append({"role": "tool", "tool_call_id": turn["tool_call_id"],
                                  "content": turn["content"]})
        return messages
    def chat(self, system_prompt: str, history: list[dict],
              tool_specs: list[dict]) -> ChatResult:
        payload = {
            "model": self.model,
            "messages": self._to_openai_messages(system_prompt, history),
            "tools": self._to_openai_tools(tool_specs),
            "tool_choice": "auto",
            "temperature": 0.2,
        }
        resp = _post_with_retry(
            self.BASE_URL,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            json=payload, timeout=60,
        )
        if resp.status_code != 200:
            raise ProviderError(f"Groq API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        choice = data["choices"][0]["message"]
        tool_calls = []
        for tc in choice.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            tool_calls.append({"id": tc["id"], "name": tc["function"]["name"], "args": args})
        return ChatResult(content=choice.get("content"), tool_calls=tool_calls)
# --------------------------------------------------------------------------
# Google AI Studio (Gemini) — generateContent REST API
# --------------------------------------------------------------------------
class GeminiProvider:
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
    def _to_gemini_tools(self, tool_specs: list[dict]) -> list[dict]:
        return [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"],
             "parameters": t["parameters"]}
            for t in tool_specs
        ]}]
    def _to_gemini_contents(self, history: list[dict]) -> list[dict]:
        contents = []
        for turn in history:
            role = turn["role"]
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": turn["content"]}]})
            elif role == "assistant":
                parts = []
                if turn.get("content"):
                    parts.append({"text": turn["content"]})
                for tc in turn.get("tool_calls") or []:
                    parts.append({"functionCall": {"name": tc["name"], "args": tc["args"]}})
                contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                contents.append({"role": "function", "parts": [{
                    "functionResponse": {
                        "name": turn["name"],
                        "response": {"result": _safe_json_loads(turn["content"])},
                    }
                }]})
        return contents
    def chat(self, system_prompt: str, history: list[dict],
              tool_specs: list[dict]) -> ChatResult:
        url = self.BASE_URL.format(model=self.model)
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": self._to_gemini_contents(history),
            "tools": self._to_gemini_tools(tool_specs),
            "generationConfig": {"temperature": 0.2},
            "safetySettings": [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_CIVIC_INTEGRITY", "threshold": "BLOCK_NONE"},
            ]
        }
        resp = _post_with_retry(
            url, params={"key": self.api_key},
            headers={"Content-Type": "application/json"},
            json=payload, timeout=60,
        )
        if resp.status_code != 200:
            raise ProviderError(f"Gemini API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            block_reason = data.get("promptFeedback", {}).get("blockReason")
            raise ProviderError(f"Gemini returned no candidates (blockReason={block_reason})")
        parts = candidates[0].get("content", {}).get("parts", [])
        text_chunks = []
        tool_calls = []
        for part in parts:
            if "text" in part:
                text_chunks.append(part["text"])
            elif "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append({"id": _new_call_id(), "name": fc["name"],
                                    "args": fc.get("args", {})})
        return ChatResult(content="\n".join(text_chunks) or None, tool_calls=tool_calls)
def _safe_json_loads(text: str):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {"raw": text}
def get_provider(name: str, api_key: str, model: str):
    name = name.lower().strip()
    if name == "groq":
        return GroqProvider(api_key, model)
    if name == "gemini":
        return GeminiProvider(api_key, model)
    raise ProviderError(f"unknown provider '{name}' (expected 'gemini' or 'groq')")