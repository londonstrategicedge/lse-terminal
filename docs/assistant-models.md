# Assistant models and thinking effort

This page describes how the BYOK adapter in LSE Terminal maps its common
thinking-effort selector to provider APIs. It documents the implementation
in this repository; it is not a promise that every model sold by a provider
supports the same controls.

## Inference choices

| Connection | Where inference runs | Billing |
| --- | --- | --- |
| LSE-credit model | LSE's hosted assistant service and hosted IDE environment | LSE account credits |
| BYOK provider connection | The selected provider's API | That provider's API account |
| Local model (Ollama or LM Studio) | The local model server | Local compute / the server's own terms |
| Claude Code or OpenAI Codex | The provider's installed CLI on this computer | The CLI account or configured API billing |

BYOK does not use LSE inference credits. The Terminal stores the BYOK
connection locally and sends its credential to the configured endpoint.
The LSE market-data key is held by the local engine: the engine makes LSE
Data requests and returns the results to the model. The raw LSE key is not
sent to the BYOK provider.

A provider model receives the prompt, the sanitized Terminal context supplied
for the turn, and any tool results or file contents returned to it by local
tools. Turning tools off prevents tool calls, but does not remove the
conversation or the context included with a turn.

## Local capabilities available to BYOK

With terminal tools enabled, the BYOK model receives the Terminal's native
local tool menu. The local engine, rather than the model provider, performs
these operations:

- Inspect, list and read the strategy workspace; edit workspace files with
  approval.
- List MY DATA datasets and retrieve local OHLCV candles.
- Run Python analysis from the strategy workspace, with MY DATA available
  under `LSE_TERMINAL_DATA_DIR` and the workspace under
  `LSE_TERMINAL_WORKSPACE_DIR`.
- Run strategy backtests, walk-forward tests and Monte Carlo tests.
- Build ML datasets, generate and run ML blueprints, and inspect ML jobs.
- Read positions and fills where a supported account connection exposes
  them.
- Query LSE Data using the LSE key held by the local engine.
- Use research, web, guide, Skills, Toolbox and Terminal actions.

Workspace writes and local code execution require the Terminal's Allow/Deny
approval. Broker credentials are not provided to the model. The model sees
only the results the applicable local tools return. Disable tools for a
chat-only endpoint.

## Thinking-effort selector

The selector appears beside the composer only when the selected BYOK model
has a recognized control. It offers **Provider default**, **Minimal**,
**Low**, **Medium**, **High**, **Extra high** and **Max**, with unsupported
choices omitted when a model exposes only a smaller set.

The levels are normalized labels for the user interface, not a common unit
of reasoning compute. The adapter translates them to each provider's native
fields. Several providers expose fewer than six actual levels, so adjacent
choices map to the nearest supported setting. In particular, **Minimal does
not always mean reasoning is disabled**, and **Max** is often an alias for a
provider's highest supported tier.

**Provider default** omits the effort override entirely. This allows the
provider or model default to take effect. When the model ID is not recognized
by the local mapping, the adapter leaves the provider default intact rather
than guessing a parameter that might cause the request to fail.

### Current adapter mappings

| Provider | Recognized model family / control | Mapping |
| --- | --- | --- |
| OpenAI and Azure OpenAI | GPT-5/6 Chat Completions | Native `reasoning_effort`: Minimal/Low → `low`; Medium → `medium`; High → `high`; Extra high/Max → `xhigh`. |
| OpenAI and Azure OpenAI | o1/o3/o4 families | Native `reasoning_effort` supports low/medium/high: Minimal/Low → `low`; Medium → `medium`; High/Extra high/Max → `high`. |
| Anthropic | Newer Claude models (Claude 5+ and Claude 4.6+) | Adaptive thinking with `output_config.effort`. Minimal/Low → `low`; other levels map to the corresponding Claude effort. Claude 4.6 maps Extra high to Max because that model version does not expose a separate xhigh tier. |
| Anthropic | Claude 3.7+ and Claude 4.0–4.5 legacy thinking path | Uses a bounded thinking budget. Minimal disables thinking; Low/Medium/High/Extra high/Max use increasing budgets. |
| Gemini | Gemini 3.1 Pro | Uses low/medium/high. Minimal → low; Medium stays medium; Extra high/Max → high. |
| Gemini | Gemini 3.0 Pro | Uses low/high. Minimal/Low/Medium → low; High/Extra high/Max → high. |
| Gemini | Gemini 3.7/3.8 Flash and the latest Flash alias | Uses low/medium/high. Minimal → low; Extra high/Max → high. |
| Gemini | Gemini 3.5/3.6 Flash and the 3 Flash preview alias | Uses none/low/medium/high. Minimal → `none`; Extra high/Max → high. Here `none` is the API's minimum-thinking setting, not a universal promise of zero internal reasoning. |
| Gemini | Gemini 2.5 Flash/Pro | Uses low/medium/high. Minimal → low; Extra high/Max → high. |
| DeepSeek | Models routed through the DeepSeek Chat Completions adapter | Thinking remains enabled. Minimal/Low → low; Medium/High/Extra high → high; Max → max. Minimal is not a thinking-off switch. |
| Z.AI / GLM | GLM-5.4 and GLM-5.3 | Thinking remains enabled. Minimal/Low → low; Medium/High → high; Extra high/Max → max. |
| Z.AI / GLM | GLM-5.2 | Minimal disables thinking. Low/Medium/High → high; Extra high/Max → max. |
| Z.AI / GLM | Earlier recognized GLM families | The picker exposes a thinking on/off choice: Minimal disables thinking; Max enables it. |
| Kimi | K3 | Thinking remains enabled. Minimal/Low → low; Medium/High → high; Extra high/Max → max. |
| Kimi | K2.6 | The picker exposes Instant versus Thinking: Minimal disables thinking; higher levels enable it. |
| Kimi | K2.7 Code | Requires thinking; the picker does not expose an effort control for this model. |
| Groq | Qwen 3.6 27B | The picker exposes Minimal (reasoning `none`) and Max (provider `default`); there are no intermediate levels in this adapter. |
| Groq | GPT-OSS | Minimal/Low → low; Medium → medium; High/Extra high/Max → high. |
| Groq | Muse | Minimal/Low → low; Medium → medium; High → high; Extra high/Max → xhigh. |
| OpenRouter | Models routed through OpenRouter | Sends `reasoning.effort`; Max is translated to `xhigh`. Actual support depends on the selected upstream model and route. |
| LM Studio | OpenAI-compatible Chat Completions route | No override is sent. LM Studio's documented effort control uses a different API route. |
| Ollama | OpenAI-compatible Chat Completions route | No override is sent. Ollama's `think` control uses its native `/api/chat` route. |
| Custom OpenAI-compatible endpoint | Unclassified endpoint | No provider-specific effort override is sent. |

The table describes the model-name recognition and translation currently in
`lse_terminal/ui/static/app.js` and
`lse_terminal/engine/model_protocols.py`. Provider APIs and available model
IDs change; update both the picker recognition and the server-side adapter
when adding a new model family. The server-side adapter is authoritative:
it validates the selector value and constructs the actual provider request.

### Practical implications

- Use **Provider default** when you want the provider's own setting or when
  a selected model's supported range is unclear.
- For backtest design, code review, statistical analysis and ML work, use a
  higher level when the task benefits from deeper analysis. It can increase
  response time and provider-billed token usage.
- Do not compare "High" across providers as though it represented the same
  amount of compute. Compare the resulting work and the provider's own
  documented model behavior.
- A reasoning-effort setting controls model inference; it does not change
  backtest data, execution semantics, local permissions, risk limits or
  the broker adapter's safeguards.

## Related files

- In-app walkthrough: `lse_terminal/ui/static/guide.md`
- Provider request translation: `lse_terminal/engine/model_protocols.py`
- Thinking-effort choices and model recognition:
  `lse_terminal/ui/static/app.js`
- BYOK routing and local native tool access:
  `lse_terminal/engine/model_connections.py`
