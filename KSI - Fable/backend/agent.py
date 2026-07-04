"""Agent loop that drives the plan -> act -> observe -> answer cycle and
emits real-time events for the frontend via an async callback."""
from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable

from .config import settings
from .llm_providers import ChatResult, ProviderError, get_provider
from .prompts import SYSTEM_PROMPT
from .tools import TOOL_SPECS, TOOL_REGISTRY, execute_tool

EventSink = Callable[[dict], Awaitable[None]]


def compress_tool_result(val, max_str_len=1500, max_list_len=20):
    """Recursively compress tool outputs to prevent token bloat in conversation history.
    Limits string length to max_str_len and list items to max_list_len.
    """
    if isinstance(val, dict):
        return {k: compress_tool_result(v, max_str_len, max_list_len) for k, v in val.items()}
    elif isinstance(val, list):
        if len(val) > max_list_len:
            truncated_list = [compress_tool_result(v, max_str_len, max_list_len) for v in val[:max_list_len]]
            truncated_list.append(f"... ({len(val) - max_list_len} more items truncated to save tokens)")
            return truncated_list
        else:
            return [compress_tool_result(v, max_str_len, max_list_len) for v in val]
    elif isinstance(val, str):
        if len(val) > max_str_len:
            return val[:max_str_len] + f"... [truncated {len(val) - max_str_len} chars to save tokens]"
        return val
    else:
        return val


class Agent:
    """One Agent instance == one chat session's worth of state."""

    def __init__(self, provider_name: str, api_key: str, model: str):
        self.provider = get_provider(provider_name, api_key, model)
        self.history: list[dict] = []
        self.tool_specs = list(TOOL_SPECS)
        self.tool_registry = dict(TOOL_REGISTRY)

    def _create_and_register_tool(self, name: str, description: str, parameters: dict, code: str) -> dict:
        try:
            # Compile tool function in a prepared namespace
            namespace = {}
            import socket, ssl, json, requests, re, urllib, sys, io
            namespace.update({
                "socket": socket,
                "ssl": ssl,
                "json": json,
                "requests": requests,
                "re": re,
                "urllib": urllib,
                "sys": sys,
                "io": io,
            })
            exec(code, namespace, namespace)

            if name not in namespace:
                return {"ok": False, "error": f"Function '{name}' was not defined in the code."}

            func = namespace[name]
            if not callable(func):
                return {"ok": False, "error": f"'{name}' is defined but is not callable."}

            # Register in session registry
            self.tool_registry[name] = func

            # Update session specs
            new_spec = {
                "name": name,
                "description": description,
                "parameters": parameters
            }
            self.tool_specs = [s for s in self.tool_specs if s["name"] != name]
            self.tool_specs.append(new_spec)

            return {"ok": True, "message": f"Successfully registered tool '{name}'."}
        except Exception as e:
            import traceback
            return {"ok": False, "error": f"Failed to register tool: {e}\n{traceback.format_exc()}"}

    def execute_tool(self, name: str, args: dict) -> dict:
        if name == "create_and_register_tool":
            return self._create_and_register_tool(**args)

        fn = self.tool_registry.get(name)
        if fn is None:
            return {"ok": False, "error": f"unknown tool '{name}'"}
        try:
            return fn(**args)
        except TypeError as exc:
            return {"ok": False, "error": f"bad arguments for '{name}': {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"tool '{name}' raised: {exc}"}

    async def handle_user_message(self, user_text: str, emit: EventSink) -> None:
        self.history.append({"role": "user", "content": user_text})

        for step in range(settings.max_agent_steps):
            try:
                # Emit thinking event to signal that the AI is reasoning
                await emit({"type": "thinking"})
                result: ChatResult = await asyncio.to_thread(
                    self.provider.chat, SYSTEM_PROMPT, self.history, self.tool_specs)
            except ProviderError as exc:
                await emit({"type": "error", "message": str(exc)})
                return

            if result.tool_calls:
                self.history.append({
                    "role": "assistant",
                    "content": result.content,
                    "tool_calls": result.tool_calls,
                })
                if result.content:
                    await emit({"type": "thought", "content": result.content})

                for tc in result.tool_calls:
                    await emit({"type": "tool_call", "id": tc["id"],
                                "name": tc["name"], "args": tc["args"]})
                
                async def run_tool(tc):
                    # For tools that are genuinely async (like playwrigth or aiohttp search),
                    # we should probably run them differently, but execute_tool is currently sync.
                    # Wait, if we added async tools, we'd need execute_tool to handle async. 
                    # For now, asyncio.to_thread works if tools are synchronous.
                    # Let's change this to check if it's a coroutine.
                    import inspect
                    fn = self.tool_registry.get(tc["name"])
                    
                    try:
                        if fn and inspect.iscoroutinefunction(fn):
                            tool_result = await fn(**tc["args"])
                        else:
                            tool_result = await asyncio.to_thread(self.execute_tool, tc["name"], tc["args"])
                    except Exception as e:
                        tool_result = {"ok": False, "error": str(e)}

                    await emit({"type": "tool_result", "id": tc["id"],
                                "name": tc["name"], "result": tool_result})
                    compressed_result = compress_tool_result(tool_result)
                    return {
                        "role": "tool", "tool_call_id": tc["id"],
                        "name": tc["name"], "content": json.dumps(compressed_result),
                    }
                
                tool_history_items = await asyncio.gather(*(run_tool(tc) for tc in result.tool_calls))
                self.history.extend(tool_history_items)
                continue  # let the model see tool results and keep going

            # No tool calls -> this is the final answer for this turn.
            final_text = result.content or "(no response)"
            self.history.append({"role": "assistant", "content": final_text,
                                  "tool_calls": []})
            await emit({"type": "final_answer", "content": final_text})
            return

        await emit({"type": "error",
                     "message": f"Stopped after {settings.max_agent_steps} steps "
                                 "without a final answer — try narrowing the request."})