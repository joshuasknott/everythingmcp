# Agent usage, limits and routing

Open **Agents → Usage and limits** beside a profile. The settings apply across apps on this Hitch installation. Review changes before saving. Existing profiles start with no added limits and routing off. Nothing here grants access to an agent, a model or a tool.

## Set a monthly limit

- **Monthly task limit** sets a hard cap on launches from Hitch. Enter `0` to pause a profile or clear the field to remove this cap. Each task counts once at dispatch. Declining an approval uses no capacity. A task stopped after dispatch still counts. One ACP turn can itself involve multiple provider calls.
- **Estimates and monthly budgets** appears on paid API profiles, including OpenAI Responses, Claude Messages and the [hosted model providers](providers.md#hosted-providers). Enter your input and output rates in USD per million tokens. Use the highest applicable rates across the models allowed on this profile. Check current rates for your own provider plan. Hitch does not fetch prices.
- **Profile budget** covers that one profile. The **All profiles** amount for the selected API shares a ceiling across profiles of that connector type, including different API keys. For example, two OpenAI-compatible profiles can share one ceiling even if they use different gateways. A provider reached through different connector types has separate totals. A shared budget blocks profiles without rates. Removing a profile never refunds its estimated spend to the provider pool. Clearing the shared field removes the shared ceiling for everyone using that API in this installation.

Limits reset on the first day of each month at midnight UTC. Set them before use. Task history starts when you upgrade. Estimates start once you configure rates. Previous unpriced calls stay unpriced. Later changes leave past estimates intact. Edits can invalidate pending jobs. A request already running may finish under the original settings.

**Keep billing controls with the provider.** Hitch enforces its own dispatch counts and estimated spend. A provider invoice can differ. The estimates exclude ACP and A2A activity, other apps’ direct API use, native agent tools, separate MCP tools, taxes, variable pricing and any provider-specific charges. Local model profiles support task caps and reported usage. Clear any uncertainty with the provider before authorizing a retry.

### How the estimate works

Before a call, Hitch counts the UTF-8 bytes of the final prompt including excerpts and prior results, adds 128 for framing, and treats that as an estimated input token count. It includes the entire configured output allowance, applies the rates and rounds up to a millionth of a dollar. This calculation runs locally without sending a prompt to candidate providers.

Hitch checks the limits again and records the reservation in a single database transaction immediately before running the task. A concurrent call cannot reserve the same remaining capacity. A complete positive token report replaces the reservation with the estimate based on those counts. Missing usage, cancellation or a failed connection can leave the full amount reserved for the rest of the UTC month.

Open **Monthly history** to see up to six months of usage, reported tokens, estimates and unresolved reservations. The local database retains numeric usage, timestamps, provider type and opaque task and connection IDs separately from conversation contents. Keep the database private. Revoking an app removes its task access while retaining this accounting. Restoring an older backup can roll back these totals, so check spending with the provider before resuming.

## Ask the app to select a profile

1. Share your preferred agent and a second profile with one app. Give each only the tools it needs.
2. In each profile’s **Usage and limits**, select **Review** under **Route by task**. Choose **Preferred** for the first and **Backup** for the second.
3. In the app, ask “Use my Hitch review route to compare these two findings. Show me the chosen agent before sharing.” The app can call `discover` to see its eligible roles. For a route, pass `route` in place of `agent_id` and `model` in `start_agent`.

```json
{
  "route": "review",
  "prompt": "Compare the two completed findings. Identify any disagreement.",
  "from_tasks": ["first-task-id", "second-task-id"],
  "request_id": "checkout-review-1"
}
```

Use real completed task IDs from this grant. Available roles are `research`, `coding`, `browser`, `review`, `writing` and `general`. Each profile can opt into one role. The owner chooses the role. Hitch does not infer it from your text.

Hitch filters to shared candidates that can use all requested tools and fit within the configured limits. It skips profiles whose latest completed, failed or interrupted task for this app ended in failure or interruption in the last five minutes. It does no speculative sign-in checks. Preferred profiles come first, followed by backups. Within each priority, lower estimated cost wins, then unpriced candidates. Ties use profile labels.

**Every routed task requires owner review**, even on a profile usually set to Allow. Check the selected agent, model, tools, available cost estimate and prompt under **Activity**. The original app can check `task_status` for the result. Once selected, the target stays fixed. A failure never forwards the prompt to a different provider. Only a fresh, explicitly routed request can pick another profile.

Calls without a route retain their existing defaults. You can still choose an exact profile and allowed model when you need a specific identity. See the [MCP interface](protocol.md) and [agent setup](agents.md).
