# Native ACP sessions

`desktop/plugin.js` owns the Desktop page. `dashboard/plugin_api.py` owns one sandboxed CLI process per session. Keep authentication and tool execution in agy. Never translate model output into Hermes tool calls or automatically grant permissions.

From the repository root run `python -m unittest discover -s tests`, `node tests/ui.mjs` and `hermes plugins validate . --install-deps`. See [setup and releases](CONTRIBUTING.md). Keep account data and transcripts out of tests.
