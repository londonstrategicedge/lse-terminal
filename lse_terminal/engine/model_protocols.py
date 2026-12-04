"""Translate personal model requests and streams at the provider boundary."""
import json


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
    body = {"model": payload["model"], "max_tokens": 4096,
            "messages": messages, "stream": True}
    if system:
        body["system"] = "\n\n".join(system)
    if payload.get("tools"):
        body["tools"] = [{"name": f["name"], "description": f.get("description", ""),
                          "input_schema": f["parameters"]} for f in (t["function"] for t in payload["tools"])]
    return body


def chat_request(profile, payload, *, probe=False):
    preset, base, secret = profile.get("preset"), profile["base"], profile["secret"]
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
