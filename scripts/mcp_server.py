#!/usr/bin/env python3
"""
Antigravity Token Tracker — Zero-Dependency MCP Server & MCP App Host.

Exposes:
- Resource `ui://token-tracker/dashboard.html` (MIME: text/html;profile=mcp-app)
- Tool `open_dashboard` (sidebar global + side-pane aux_pane + inline MCP App)
- Tool `get_token_stats` (model + app visibility)
- Tool `sync_transcripts` (model + app visibility)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent
UI_HTML_PATH = PLUGIN_ROOT / "ui" / "dashboard.html"
APP_URI = "ui://token-tracker/dashboard.html"

sys.path.insert(0, str(SCRIPT_DIR))
import collector  # noqa: E402

DATA_DIR: Path = collector.get_default_data_dir()


def format_text_summary(data: dict[str, Any]) -> str:
    k = data["kpis"]
    lines = [
        f"Antigravity Token Usage Summary (range={data['range']}, model={data['model_filter']}):",
        f"- Total Tokens: {k['total_tokens']:,} (Input: {k['input_tokens']:,} | Cache Read: {k['cache_read_tokens']:,} | Output: {k['output_tokens']:,} | Cache Hit: {k['cache_hit_rate']}%)",
        f"- Today: {k['today_tokens']:,} tokens ({k['today_invocations']:,} calls)",
        f"- Last 7 Days: {k['this_week_tokens']:,} tokens vs Previous Week: {k['prev_week_tokens']:,} ({k['week_delta_pct']:+.1f}%)",
        f"- Active Days: {k['active_days']} (Current Streak: {k['current_streak_days']}d, Best: {k['longest_streak_days']}d)",
        f"- Conversations: {k['conversations']} | Models: {k['models_count']} | Subagents: {k['subagents']} | Tool Calls: {k['tool_calls']:,}",
        "",
        "Top Models:",
    ]
    for m in data["models"][:8]:
        lines.append(
            f"  * {m['display_name']}: {m['total_tokens']:,} tokens ({m['share_pct']}%) — In {m['input_tokens']:,} / Cache {m['cache_read_tokens']:,} / Out {m['output_tokens']:,} ({m['invocations']:,} calls)"
        )
    if data.get("folders"):
        lines.append("")
        lines.append("Top Folders:")
        for f in data["folders"][:8]:
            lines.append(
                f"  * {f['folder_name']} ({f['short_path']}): {f['total_tokens']:,} tokens ({f['share_pct']}%) across {f['chat_count']} chats, {f['subagents']} subagents"
            )
    return "\n".join(lines)


TOOLS = [
    {
        "name": "open_dashboard",
        "title": "Token Tracker",
        "description": "Open the interactive Apple Liquid Glass Token Tracker dashboard showing token usage by model, daily curves, activity heatmap, weekly comparison, and subagent counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "range": {
                    "type": "string",
                    "enum": ["7d", "30d", "90d", "180d", "all"],
                    "description": "Optional time range filter (default: all).",
                },
                "model": {
                    "type": "string",
                    "description": "Optional model ID filter (default: all).",
                },
            },
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "ui/resourceUri": APP_URI,
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "Token Tracker"},
                    {"type": "global", "title": "Token Tracker"},
                ]
            },
        },
    },
    {
        "name": "get_token_stats",
        "title": "Get Token Stats",
        "description": "Return exact Antigravity token usage statistics grouped by model, day, week, hour, and conversation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "range": {
                    "type": "string",
                    "enum": ["7d", "30d", "90d", "180d", "all"],
                    "description": "Time range filter.",
                },
                "model": {
                    "type": "string",
                    "description": "Model ID filter or 'all'.",
                },
            },
        },
        "_meta": {
            "ui": {"visibility": ["model", "app"]},
        },
    },
    {
        "name": "sync_transcripts",
        "title": "Sync Transcripts",
        "description": "Force a fresh incremental scan of all Antigravity conversation transcripts and return updated token usage statistics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "range": {
                    "type": "string",
                    "enum": ["7d", "30d", "90d", "180d", "all"],
                },
                "model": {"type": "string"},
            },
        },
        "_meta": {
            "ui": {"visibility": ["model", "app"]},
        },
    },
]

RESOURCES = [
    {
        "uri": APP_URI,
        "name": "Token Tracker Dashboard",
        "description": "Interactive Liquid Glass Token Usage Dashboard",
        "mimeType": "text/html;profile=mcp-app",
        "_meta": {
            "ui": {"prefersBorder": False},
            "com.google.antigravity/ui": {"scrollable": False},
        },
    }
]


def send_response(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_request(req: dict[str, Any]) -> None:
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    # Notifications have no id and need no reply
    if req_id is None:
        return

    try:
        if method == "initialize":
            proto = params.get("protocolVersion") or "2024-11-05"
            send_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": proto,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": {
                            "name": "token-tracker",
                            "version": "1.0.0",
                        },
                    },
                }
            )
            return

        if method == "ping":
            send_response({"jsonrpc": "2.0", "id": req_id, "result": {}})
            return

        if method == "tools/list":
            send_response({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            return

        if method == "resources/list":
            send_response({"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES}})
            return

        if method == "resources/read":
            uri = params.get("uri")
            if uri != APP_URI:
                send_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
                    }
                )
                return
            html = UI_HTML_PATH.read_text(encoding="utf-8")
            send_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "contents": [
                            {
                                "uri": APP_URI,
                                "mimeType": "text/html;profile=mcp-app",
                                "text": html,
                                "_meta": {
                                    "ui": {"prefersBorder": False},
                                    "com.google.antigravity/ui": {"scrollable": False},
                                },
                            }
                        ]
                    },
                }
            )
            return

        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            rng = args.get("range") or "all"
            if rng not in ("7d", "30d", "90d", "180d", "all"):
                rng = "all"
            model = args.get("model") or "all"

            if name == "sync_transcripts":
                sync_res = collector.sync_all(data_dir=DATA_DIR)
                collector.write_summary_files(data_dir=DATA_DIR)
                data = collector.get_dashboard_data(
                    data_dir=DATA_DIR, range_key=rng, model_filter=model, auto_sync=False
                )
                data["sync"] = sync_res
                send_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": format_text_summary(data)}],
                            "structuredContent": data,
                        },
                    }
                )
                return

            if name in ("open_dashboard", "get_token_stats"):
                data = collector.get_dashboard_data(
                    data_dir=DATA_DIR, range_key=rng, model_filter=model, auto_sync=True
                )
                send_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": format_text_summary(data)}],
                            "structuredContent": data,
                        },
                    }
                )
                return

            send_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            )
            return

        send_response(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        )
    except Exception as exc:
        send_response(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            }
        )


def main() -> None:
    global DATA_DIR
    parser = argparse.ArgumentParser(description="Antigravity Token Tracker MCP Server")
    parser.add_argument("--data-dir", default=None)
    args, _ = parser.parse_known_args()
    if args.data_dir:
        DATA_DIR = Path(args.data_dir)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        if isinstance(req, dict):
            handle_request(req)


if __name__ == "__main__":
    main()
