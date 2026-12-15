# Connect a model or remote agent

In **Agents → Add agent**, name the profile after the identity or billing project. Choose a provider, enter a dedicated key and click **Check models**. Review the destination. Hitch asks for a catalogue without sending a prompt. For direct OpenAI or Claude access, see [API profiles](agents.md#direct-model-apis). Keep the host app’s own model settings separate.

Choose **Set default**, then **Also allow** for each other model this profile can use. A catalogue can contain models for other modalities, gated models and aliases. Select a text model that accepts a non-streaming request. Large catalogues show up to 100 choices. You can also enter an exact ID. Hitch checks model availability before generation except where noted below. A successful listing cannot prove inference access, available quota or billing readiness.

Save the profile privately, set [Usage and limits](budgets.md), then share with one app in **App access**. Choose **Ask** for work you want to review first. To compare, tell your app to start a separate task on each profile. Select completed results explicitly for a follow-up. A model API receives the text and selected context only. Hitch sends no shared tools, automatic retries or fallback requests. Provider aliases and gateways can resolve to a different snapshot or backend. Hitch returns the reported model when available.

## Hosted providers

| Profile | What to enter and verify |
| --- | --- |
| [OpenAI-compatible API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | A trusted public HTTPS base, such as `https://api.example.com/v1`, and a dedicated bearer key. Requires `GET models` and `POST chat/completions`. Choose the server’s output parameter, `max_completion_tokens` or `max_tokens`. The returned ID must match. |
| [Google Gemini](https://ai.google.dev/api/models) | A Google AI Studio API key. Hitch lists models with `generateContent` support, checks the advertised output maximum and sends a [text request](https://ai.google.dev/api/generate-content). Reported thought tokens count toward estimated output. |
| [Grok · xAI](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions) | An xAI inference key and a Grok chat model. |
| [DeepSeek](https://api-docs.deepseek.com/api/list-models) | A DeepSeek API key and a [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion) model. |
| [Mistral AI](https://docs.mistral.ai/api/endpoint/chat) | A workspace API key. Models that explicitly disable chat completion are excluded. |
| [Qwen · Alibaba Cloud](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope) | A Model Studio workspace ID and its regional key. The UI offers regions with both the [catalogue](https://docs.modelstudio.console.alibabacloud.com/en/model-studio/list-models) and compatible chat API. |
| [Cohere](https://docs.cohere.com/reference/chat) | A Cohere key with access to Chat v2. The [v1 model list](https://docs.cohere.com/reference/list-models) is filtered for chat. |
| [OpenRouter](https://openrouter.ai/docs/guides/routing/provider-selection) | A key with your preferred routing and privacy rules. OpenRouter chooses an upstream host. Hitch asks it to disable provider fallback and require support for the selected parameters. Use an explicit model ID. |
| [Groq](https://console.groq.com/docs/api-reference) | A GroqCloud key and a model available to the organization. |
| [Together AI](https://docs.together.ai/docs/inference/openai-compatibility) | A key for the standard service and the full provider/model ID. |
| [Fireworks AI](https://docs.fireworks.ai/api-reference/post-chatcompletions) | A key with [model listing](https://docs.fireworks.ai/api-reference/list-models) access. Choose a public Fireworks serverless chat model. |
| [Azure OpenAI](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/switching-endpoints) | Resource name, resource key and exact deployment name. The [v1 model catalogue](https://learn.microsoft.com/en-us/rest/api/microsoft-foundry/azureopenai/models/) cannot confirm your deployment name. Type it manually. The answer can report the underlying model ID. |
| [Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-use.html) | A Bedrock API key scoped to one commercial AWS region with permissions to list foundation models and inference profiles and to [invoke Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html). The regional control plane supplies choices. Prompts go to the regional runtime. Verify each profile’s cross-region routing and Converse support with AWS. |
| [Vertex AI · Gemini](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1/projects.locations.publishers.models/generateContent) | Project ID, location such as `us-central1` or `global`, and a Google Cloud OAuth access token. The [publisher list](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1beta1/publishers.models/list) cannot confirm project access or every deployment ID. Verify the exact model separately. This adapter cannot refresh an expired token. |

For hosted APIs use the highest input and output rates among all allowed models. Each profile has its own hard dispatch limit. Shared estimated budgets group profiles by provider type, including all custom compatible endpoints in one group. A different connector type has its own budget even if billed to the same underlying account. Set billing limits with the provider as well. Incomplete responses and failed or cancelled calls can still incur charges.

For custom servers use a public DNS name and HTTPS on port 443 or a port above 1023. Leave credentials out of URLs. Hitch rejects redirects, private address resolutions, query strings, fragments and escaped paths. A custom server is a trust decision. It sees your key and all prompts sent to it.

## Local models

Start a trusted server yourself. These presets use HTTP on `127.0.0.1`, ports 1024–65535, with an optional dedicated bearer key. The server must list the chosen model and return its ID on a complete text answer.

- [Ollama](https://docs.ollama.com/api/chat) defaults to 11434. Hitch lists downloaded models via [tags](https://docs.ollama.com/api/tags), skips recognised cloud references and sets `num_predict`. Disable [cloud features](https://docs.ollama.com/cloud) in Ollama for strictly local use.
- [LM Studio](https://lmstudio.ai/docs/developer/openai-compat/chat-completions) defaults to 1234. Use the model identifier shown by the server.
- [vLLM](https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/) defaults to 8000. The model needs a chat template.
- [Local model](agents.md) keeps the original llama.cpp workflow.

A local service can forward requests. Verify the process before entering credentials. Local model profiles and remote agents support a monthly task cap. Costs outside Hitch cannot be inferred reliably.

## Remote agents

1. Choose **Remote agent · A2A** and enter the HTTPS service origin. Select **Check agent card** to fetch `/.well-known/agent-card.json` without a token. Use the offered same-origin endpoint and version, or type them exactly. Check the card again after changing settings.
2. If the agent needs HTTP bearer authentication, enter a dedicated token. The card check cannot verify the token. Review the endpoint and save. The agent can use its own permissions, chargeable models and services. Hitch sends no MCP bridge or provider keys other than the configured agent token.
3. Grant an app access to the profile. Start a task with its exact agent ID. Follow progress with `task_status` and stop it with `cancel_task`. Hitch checks the card on every turn, submits once, and accepts a direct agent message or polls the matching task and context. It returns text artifacts or the final status message. Linked files and push notification URLs are never fetched.
4. A cancellation or timeout requests remote cancellation when Hitch has a task ID. An interruption or a lost response may leave work running remotely. Check the service before retrying. Follow-ups via `from_tasks` start a new conversation with explicitly selected text.

Supported bindings are JSON-RPC over public HTTPS for [A2A 1.0](https://a2a-protocol.org/latest/specification/) and [0.3](https://a2a-protocol.org/v0.3.0/specification/). The card must allow text input and output. Cross-origin RPC, private cards, required extensions, push, streaming, remote sign-in challenges and continuing a suspended task are outside this adapter. The remote service chooses its model. A card advertises capabilities and does not independently verify its publisher.

## Reproduce the checks

Run `python -m unittest discover -s tests -p "test_provider_*.py" -v` and `python -m unittest discover -s tests -p "test_a2a_protocol.py" -v`. The tests use synthetic HTTP fixtures and isolated broker storage. The setup tests also use Chromium when available. They do not make live provider calls or establish billing readiness.
