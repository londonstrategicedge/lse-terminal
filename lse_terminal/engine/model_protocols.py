"""Translate personal model requests and streams at the provider boundary."""
import json
import re


_EFFORTS = {"minimal", "low", "medium", "high", "xhigh", "max"}


def _provider_effort(payload, preset):
    """Translate the UI's effort scale into the selected provider's native API fields.

    Provider APIs do not share one scale. Where a model offers fewer tiers, map
    adjacent UI levels to the nearest supported level rather than sending an
    unsupported value. An empty/default selection leaves provider defaults intact.
    """
    body = dict(payload)
    effort = body.pop("effort", None)
    if effort not in _EFFORTS:
        return body
    model = str(body.get("model") or "").lower()

    if preset == "anthropic":
        version = re.search(r"claude-(?:opus|sonnet|haiku|fable|mythos)-(\d+)[.-](\d+)", model)
        if not version:
            version = re.search(r"claude-(\d+)-(\d+)-", model)
        if version:
            major, minor = map(int, version.groups())
            if major >= 5 or (major == 4 and minor >= 6):
                # Adaptive thinking is the current Claude API control surface.
                body["thinking"] = {"type": "adaptive"}
                body["output_config"] = {
                    **(body.get("output_config") or {}),
                    "effort": {"minimal": "low", "low": "low", "medium": "medium",
                               "high": "high", "xhigh": "xhigh", "max": "max"}[effort],
                }
                body["_terminal_max_tokens"] = {
                    "minimal": 8192, "low": 8192, "medium": 16384,
                    "high": 32768, "xhigh": 65536, "max": 65536,
                }[effort]
            elif major == 3 and minor >= 7 or major == 4:
                # Older Claude reasoning models use a manually bounded budget.
                if effort == "minimal":
                    body["thinking"] = {"type": "disabled"}
                    body["_terminal_max_tokens"] = 8192
                else:
                    budget = {"low": 1024, "medium": 2048, "high": 4096,
                              "xhigh": 8192, "max": 12288}[effort]
                    body["thinking"] = {"type": "enabled", "budget_tokens": budget}
                    body["_terminal_max_tokens"] = budget + 4096
        return body

    if preset in {"openai", "azure"}:
        # The API rejects reasoning_effort on ordinary non-reasoning models.
        if re.search(r"(?:^|[/_-])(?:gpt-[56]|o[134])(?:[-./]|$)", model):
            body["reasoning_effort"] = "xhigh" if effort == "max" else effort
        return body

    if preset == "gemini":
        mapped = effort
        if "gemini-4-" in model:
            if effort == "minimal" and not any(x in model for x in ("helium",)):
                mapped = "low"
            if effort in {"xhigh", "max"}:
                mapped = "xhigh" if any(x in model for x in ("neon", "helium", "hydrogen")) else "high"
        elif "gemini-3-pro" in model or "gemini-3.1-pro" in model:
            if effort == "minimal":
                mapped = "low"
            elif effort in {"xhigh", "max"}:
                mapped = "high"
        elif effort in {"xhigh", "max"}:
            mapped = "high"
        body["reasoning_effort"] = mapped
        return body

    if preset == "deepseek":
        body["thinking"] = {"type": "enabled"}
        body["reasoning_effort"] = {
            "minimal": "low", "low": "low", "medium": "high",
            "high": "high", "xhigh": "high", "max": "max",
        }[effort]
        return body

    if preset == "glm":
        body["thinking"] = {"type": "enabled"}
        body["reasoning_effort"] = {
            "minimal": "low", "low": "low", "medium": "high",
            "high": "high", "xhigh": "max", "max": "max",
        }[effort]
        return body

    if preset == "kimi":
        if "k3" in model or "k2.8" in model:
            body["reasoning_effort"] = {
                "minimal": "low", "low": "low", "medium": "high",
                "high": "high", "xhigh": "max", "max": "max",
            }[effort]
        elif "k2.7" in model and "code" in model:
            # K2.7 Code is a thinking-only model: it cannot turn thinking off.
            body["thinking"] = {"type": "enabled", "keep": "all"}
        else:
            # K2.5/K2.6 expose Instant versus Thinking, not a continuous scale.
            body["thinking"] = {"type": "disabled" if effort == "minimal" else "enabled"}
            if effort != "minimal":
                body["thinking"]["keep"] = "all"
        return body

    if preset == "groq":
        if "qwen" in model:
            body["reasoning_effort"] = {
                "minimal": "none", "low": "low", "medium": "medium",
                "high": "high", "xhigh": "high", "max": "high",
            }[effort]
        elif "muse" in model:
            body["reasoning_effort"] = {
                "minimal": "low", "low": "low", "medium": "medium",
                "high": "high", "xhigh": "xhigh", "max": "xhigh",
            }[effort]
        elif "gpt-oss" in model:
            body["reasoning_effort"] = {
                "minimal": "low", "low": "low", "medium": "medium",
                "high": "high", "xhigh": "high", "max": "high",
            }[effort]
        elif "deepseek" in model:
            body["reasoning_effort"] = {
                "minimal": "low", "low": "low", "medium": "high",
                "high": "high", "xhigh": "high", "max": "max",
            }[effort]
        return body

    if preset == "openrouter":
        body["reasoning"] = {
            **(body.get("reasoning") or {}),
            "effort": "xhigh" if effort == "max" else effort,
        }
        return body

    if preset == "ollama":
        # Ollama resolves named levels from model metadata and documents these aliases.
        body["reasoning_effort"] = {
            "minimal": "low", "low": "low", "medium": "medium",
            "high": "high", "xhigh": "ultra", "max": "ultra",
        }[effort]
        return body

    if preset == "lmstudio":
        if any(x in model for x in ("gpt-oss", "qwen", "deepseek", "qwq")):
            body["reasoning_effort"] = {
                "minimal": "low", "low": "low", "medium": "medium",
                "high": "high", "xhigh": "high", "max": "high",
            }[effort]
        return body

    return body


def claude_headers(secret):
    return {"x-api-key": secret, "anthropic-version": "2023-06-01"}


def claude_payload(payload):
    """Translate the terminal conversation, including parallel tool results, to Messages."""
    system, messages = [], []
    for message in payload["messages"]:
        role, content = message["role"], message.get("content")
        if role == "system":
            system.append(content)
            continue
        if role == "tool":
            role = "user"
            blocks = [{"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": content}]
        else:
            blocks = list(message.get("claude_thinking", ()))
            if content:
                blocks.append({"type": "text", "text": content})
            for call in message.get("tool_calls", ()):
                function = call["function"]
                blocks.append({"type": "tool_use", "id": call["id"], "name": function["name"],
                               "input": json.loads(function["arguments"] or "{}")})
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})
    body = {"model": payload["model"], "max_tokens": payload.get("_terminal_max_tokens", 4096),
            "messages": messages, "stream": True}
    for key in ("thinking", "output_config"):
        if key in payload:
            body[key] = payload[key]
    if system:
        body["system"] = "\n\n".join(system)
    if payload.get("tools"):
        body["tools"] = [{"name": f["name"], "description": f.get("description", ""),
                          "input_schema": f["parameters"]} for f in (t["function"] for t in payload["tools"])]
    return body


def chat_request(profile, payload, *, probe=False):
    preset, base, secret = profile.get("preset"), profile["base"], profile["secret"]
    if not probe:
        payload = _provider_effort(payload, preset)
    if preset == "anthropic":
        body = claude_payload(payload)
        if probe:
            body["max_tokens"] = 1024
        return base + "/messages", claude_headers(secret), body
    headers = {"Authorization": "Bearer " + secret} if secret else {}
    if preset == "azure":
        headers = {"api-key": secret}
    if probe and preset in {"azure", "openai"}:
        payload = {**payload, "max_completion_tokens": 1024}
    elif probe and preset in {"deepseek", "gemini", "glm", "kimi", "groq", "openrouter"}:
        payload = {**payload, "max_tokens": 1024}
    return base + "/chat/completions", headers, payload


async def stream_choices(response, *, claude):
    """Emit chat deltas and a terminal finish reason from a provider's SSE stream."""
    size = 0
    stop_reason = None
    tool_indices = {}
    thinking = {}
    async for line in response.aiter_lines():
        size += len(line)
        if size > 4_000_000:
            raise ValueError("Oversized stream")
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        frame = json.loads(data)
        if frame.get("error") or frame.get("type") == "error":
            raise ValueError("Provider stream error")
        if not claude:
            choices = frame.get("choices") or []
            if choices:
                yield choices[0]
            continue
        kind = frame.get("type")
        if kind == "content_block_start":
            block = frame["content_block"]
            if block["type"] == "tool_use":
                slot = len(tool_indices)
                tool_indices[frame["index"]] = slot
                yield {"delta": {"tool_calls": [{"index": slot, "id": block["id"],
                             "function": {"name": block["name"], "arguments": ""}}]}}
            elif block["type"] == "text" and block.get("text"):
                yield {"delta": {"content": block["text"]}}
            elif block["type"] in ("thinking", "redacted_thinking"):
                thinking[frame["index"]] = dict(block)
        elif kind == "content_block_delta":
            delta = frame["delta"]
            if delta["type"] == "text_delta":
                yield {"delta": {"content": delta["text"]}}
            elif delta["type"] == "input_json_delta":
                slot = tool_indices[frame["index"]]
                yield {"delta": {"tool_calls": [{"index": slot, "function": {"arguments": delta["partial_json"]}}]}}
            elif delta["type"] in ("thinking_delta", "signature_delta"):
                field = "thinking" if delta["type"] == "thinking_delta" else "signature"
                block = thinking[frame["index"]]
                block[field] = block.get(field, "") + delta[field]
        elif kind == "message_delta":
            stop_reason = frame["delta"].get("stop_reason") or stop_reason
        elif kind == "message_stop":
            finish = {"end_turn": "stop", "stop_sequence": "stop", "tool_use": "tool_calls"}.get(stop_reason, stop_reason)
            yield {"delta": {}, "finish_reason": finish, "claude_thinking": list(thinking.values())}
            return
