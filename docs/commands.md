# Choose an Antigravity command

Type `/` in the Antigravity page, not the main Hermes composer. The picker reflects this session. Check the workspace, model, scope and quota before confirming. A command confirmation does not approve later tool requests.

| Need | Command | What to ask for | What to check in Desktop |
|---|---|---|---|
| Clarify requirements | `/grill-me` | Ask one question at a time about the import format. | Answer the question before starting implementation. |
| Agree on a change | `/plan` | Propose a migration with rollback and tests. Do not edit yet. | Review plan steps and wait for explicit approval. |
| Investigate one difficult bug | `/boost` | Compare competing explanations for a flaky test. | Ask for evidence that rules out each alternative. |
| Split independent tasks | `/swarm` | Give each worker separate files or a read-only question. Name the combined check. | Inspect worker actions and the coordinator's verified result. Launch success is not completion. |
| Coordinate milestones | `/teamwork` | Define decision points and acceptance criteria. | Inspect each milestone. Do not rely on a Desktop turn for unattended work. |
| Repeat a staged process | `/run-workflow` | Describe inputs, limits and a stop condition. | Review the proposed script before execution. If review is unavailable, stop. |
| Check a page | `/browser` | Give an authorized test URL and observable outcome. | Check the reported result. Do not assume an embedded browser or access to a signed-in profile. |
| Check allowance | `/usage` | Inspect the model group and both quota windows. | Distinguish subscription quota from credits. `/quota` is a CLI alias, not necessarily advertised. |
| Shorten context | `/compact` | Retain decisions, unresolved questions and next checks. | Check the summary before continuing. |
| Reuse a correction | `/learn` | Propose a workspace rule. | Check scope and text before saving. |
| Learn the product | `/antigravity-guide` | Ask about a specific feature and version. | Follow the documentation link. |
| Configure the agent | `/agy-customizations` | Ask for a proposed change to a skill or hook. | Read the proposed change before granting access. |

## Example: a read-only swarm

> /swarm Have one worker compare the README install steps with the manifest and another compare the test instructions with CI. Do not edit files. Report discrepancies with file references and verify them against the source.

Use a normal message for one straightforward question. A swarm consumes extra quota. Avoid nested fan-out. If the task involves edits, give workers disjoint ownership and verify the combined change. Keep the session open during the turn.

## What the page can show

The [Desktop SDK](https://hermes-agent.nousresearch.com/docs/developer-guide/desktop-plugin-sdk) hosts a separate Antigravity page. Use the model and effort selectors rather than `/model` and `/effort`. Resume reopens the last session in its original workspace. Search output for a tool result, plan, worker action or diff. Quote only the relevant excerpt into the draft, redact private text, then send. Output is a bounded view of ACP events, not a recording of the terminal.

The [ACP command list](https://agentclientprotocol.com/protocol/v1/slash-commands) can change mid-session and includes skills. A listed name is not proof of full UI support. Do not infer a live `/swarm board` from `/swarm`. `/agents`, `/tasks`, `/artifact`, `/diff`, `/context`, `/permissions` and `/config` are native views, not interchangeable with an event feed. Use the native client for those views, account changes or unattended `/goal` and `/schedule`. `/automation` and `/generative_ui` are not CLI commands.

See Google's [workflow guide](https://antigravity.google/docs/slash-commands), [CLI reference](https://antigravity.google/docs/cli/reference) and [swarm guide](https://antigravity.google/docs/swarm). Availability varies by plan, workspace and CLI version.
