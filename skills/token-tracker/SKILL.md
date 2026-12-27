---
name: token-tracker
description: Show exact Antigravity token usage by model, daily/weekly trends, activity heatmap, subagent counts, or launch the Liquid Glass Web Dashboard. Use whenever the user asks about token consumption, model usage, weekly comparison, or opening the Token Tracker dashboard.
---

# Token Tracker

This plugin automatically tracks exact Antigravity token usage (`input_tokens`, `cache_read_tokens`, `output_tokens`, `model`, `subagents`, `tool_calls`) via a `Stop` hook and exposes both an **in-app MCP App dashboard** and a **standalone Web UI**.

## When the user asks about token usage

1. **In-app visual dashboard**: Call the `open_dashboard` tool on the `token-tracker_dashboard` MCP server (or tell the user they can open **Token Tracker** anytime from the left sidebar or the `+` side-pane menu without spending tokens).
2. **Quick text breakdown**: Call `get_token_stats` (or `sync_transcripts` to force a fresh scan) and summarize the totals by model, today's usage, and 7-day vs previous-week comparison.
3. **Standalone Web Dashboard**: Run the local web server as a daemon:
   ```bash
   python3 ~/.gemini/config/plugins/token-tracker/scripts/web_server.py --port 4747
   ```
   Then open `http://127.0.0.1:4747` in the browser.

## Data Files

- SQLite DB: `~/.gemini/config/plugins/token-tracker/data/usage.db` (or `${PLUGIN_DATA}/usage.db`)
- JSON Summary: `summary.json`
- Markdown Report: `report.md`
