# Antigravity for Hermes Desktop

Open a Google Antigravity conversation alongside your Hermes chats. Choose a workspace and a model, follow tool activity, and resume the last session. Antigravity runs the agent. This plugin does not add a model to the Hermes provider picker or change your fallback settings.

## Start a session

Use Linux, Hermes Desktop 1.0.8 or newer with the local default profile, and a signed-in [Antigravity CLI](https://antigravity.google/docs/acp) at `/usr/bin/agy`. The ACP backend was tested with agy 1.6.1. Check your account, data settings and credit overages in Antigravity first.

```sh
/usr/bin/agy models
hermes plugins install willbohn/hermes-agy-native --enable
```

Enable **Antigravity** in Desktop's Plugins settings too. Restart Desktop if it was open during installation. Choose **Open Antigravity** in the command palette, enter an absolute path to a trusted folder and confirm it. Choose **New session** or resume the last conversation in the same folder. Send a plain text message. Neon defaults to High when available. See the [command guide](docs/commands.md) for examples and limits. Type `/` to find commands offered by this session. Select a command, add instructions and check the full request before confirming. `/swarm` can consume substantially more quota than a normal turn. Start with a small, independent task for each worker.

## Refer to output without a terminal

Search the session output for a tool result, plan, diff or worker action and quote it into a follow-up. Check the draft for private data before sending. Quoting does not run a command. The plugin uses structured ACP events, not terminal capture. A successful worker launch does not mean the worker finished. The native board, terminal-only controls, attachments and commands that run unattended are not reproduced here.

Stay on the page during a turn. Leaving closes the session or, if the connection drops, stops active work after about 20 seconds without updates. This does not undo completed changes. If startup fails, check the CLI path, native sign-in and default permission mode. No automatic model fallback occurs.

## What runs and what leaves the machine

```text
Desktop page → Hermes plugin API → local agy acp process → Google Antigravity
                                    ↳ files and tools under native permissions
```

Each open session launches a persistent `agy acp` child with terminal sandboxing, telemetry disabled and default customizations disabled. The sandbox is not a filesystem boundary. The agent may read files outside the selected directory, edit files or run commands. For requests that need permission, inspect the details before choosing **Allow once** or **Deny**. Native tools may also run without a prompt under the CLI's own rules. Use only on a private, single-user local gateway, not a shared or proxied deployment.

Google receives prompts and context such as file contents and tool results under your [Antigravity terms](https://antigravity.google/terms?lang=en). Usage counts against your account and may incur overages. The plugin does not forward Hermes chat history, copy credentials, or pass API keys. Antigravity owns sign-in and transcript storage. Desktop stores the last workspace and session ID locally. The backend keeps a bounded event history in memory. Closing a session does not delete native history.

Independent community plugin. Not affiliated with Google or Nous Research. [Contribute](CONTRIBUTING.md) · [Report a security issue](SECURITY.md) · [MIT](LICENSE)
