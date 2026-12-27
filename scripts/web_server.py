#!/usr/bin/env python3
"""
Antigravity Token Tracker — Standalone Local Web Server.

Serves the Apple Liquid Glass × Google Material dashboard at http://127.0.0.1:4747
with live /api/stats, /api/refresh, /api/export.csv, and /api/export.json endpoints.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent
UI_HTML_PATH = PLUGIN_ROOT / "ui" / "dashboard.html"

sys.path.insert(0, str(SCRIPT_DIR))
import collector  # noqa: E402


def make_handler(data_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            # Keep stdout/stderr quiet unless debugging
            pass

        def _send_bytes(self, status: int, content_type: str, body: bytes, extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path in ("/", "/index.html", "/dashboard"):
                html = UI_HTML_PATH.read_bytes()
                self._send_bytes(200, "text/html; charset=utf-8", html)
                return

            if path == "/api/stats":
                rng = (qs.get("range") or ["all"])[0]
                if rng not in ("7d", "30d", "90d", "180d", "all"):
                    rng = "all"
                model = (qs.get("model") or ["all"])[0]
                force = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                if force:
                    collector.sync_all(data_dir=data_dir, force=False)
                    collector.write_summary_files(data_dir=data_dir)
                data = collector.get_dashboard_data(
                    data_dir=data_dir, range_key=rng, model_filter=model, auto_sync=True
                )
                payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, "application/json; charset=utf-8", payload)
                return

            if path == "/api/export.json":
                data = collector.get_dashboard_data(data_dir=data_dir, range_key="all", auto_sync=True)
                payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
                self._send_bytes(
                    200,
                    "application/json; charset=utf-8",
                    payload,
                    {"Content-Disposition": 'attachment; filename="antigravity-token-usage.json"'},
                )
                return

            if path == "/api/export.csv":
                data = collector.get_dashboard_data(data_dir=data_dir, range_key="all", auto_sync=True)
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow(
                    ["model", "display_name", "total_tokens", "input_tokens", "cache_read_tokens", "output_tokens", "cache_hit_rate_pct", "invocations", "conversations", "subagents", "last_used"]
                )
                for m in data["models"]:
                    writer.writerow([
                        m["model"], m["display_name"], m["total_tokens"], m["input_tokens"],
                        m["cache_read_tokens"], m["output_tokens"], m["cache_hit_rate"],
                        m["invocations"], m["conversations"], m["subagents"], m["last_used"],
                    ])
                self._send_bytes(
                    200,
                    "text/csv; charset=utf-8",
                    buf.getvalue().encode("utf-8-sig"),
                    {"Content-Disposition": 'attachment; filename="antigravity-token-usage.csv"'},
                )
                return

            if path in ("/api/export/folders.csv", "/api/export/folders.json", "/api/export/folders.md"):
                rng = (qs.get("range") or ["all"])[0]
                if rng not in ("7d", "30d", "90d", "180d", "all"):
                    rng = "all"
                model = (qs.get("model") or ["all"])[0]
                folder_key = (qs.get("folder") or [""])[0]
                data = collector.get_dashboard_data(
                    data_dir=data_dir, range_key=rng, model_filter=model, auto_sync=True
                )
                folders = data.get("folders", [])
                if folder_key:
                    folders = [f for f in folders if f["folder_key"] == folder_key]

                slug = "folders"
                if folder_key and folders:
                    safe = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in folders[0]["folder_name"]).strip("-")
                    slug = f"folder-{safe or 'selected'}"

                if path.endswith(".json"):
                    payload = json.dumps(
                        {"generated_at": data["generated_at"], "range": rng, "model_filter": model, "folders": folders},
                        ensure_ascii=False,
                        indent=2,
                    ).encode("utf-8")
                    self._send_bytes(
                        200,
                        "application/json; charset=utf-8",
                        payload,
                        {"Content-Disposition": f'attachment; filename="antigravity-{slug}.json"'},
                    )
                    return

                if path.endswith(".md"):
                    lines = [f"# Antigravity Token Usage by Folder ({rng})", "", f"- Generated: `{data['generated_at']}`", ""]
                    for f in folders:
                        lines.append(f"## {f['folder_name']} (`{f['short_path']}`)")
                        lines.append(
                            f"- **Total**: `{f['total_tokens']:,}` | **Input**: `{f['input_tokens']:,}` | "
                            f"**Cache**: `{f['cache_read_tokens']:,}` | **Output**: `{f['output_tokens']:,}` | "
                            f"**Chats**: `{f['chat_count']}` | **Subagents**: `{f['subagents']}`"
                        )
                        lines.append("")
                        lines.append("| Chat | Date | Models | Calls | Subagents | Total Tokens |")
                        lines.append("| :--- | :---: | :--- | ---: | ---: | ---: |")
                        for c in f["chats"]:
                            lines.append(
                                f"| {c['title'].replace('|', '/')} (`{c['short_id']}`) | {c['last_date']} | "
                                f"{', '.join(c['models'])} | {c['invocations']:,} | {c['subagents']} | {c['total_tokens']:,} |"
                            )
                        lines.append("")
                    self._send_bytes(
                        200,
                        "text/markdown; charset=utf-8",
                        ("\n".join(lines)).encode("utf-8"),
                        {"Content-Disposition": f'attachment; filename="antigravity-{slug}.md"'},
                    )
                    return

                # Default: folders.csv (hierarchical folder + chat rows)
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow([
                    "folder_name", "folder_path", "chat_id", "chat_title", "last_date",
                    "models", "total_tokens", "input_tokens", "cache_read_tokens",
                    "output_tokens", "invocations", "tool_calls", "subagents",
                ])
                for f in folders:
                    for c in f["chats"]:
                        writer.writerow([
                            f["folder_name"], f["short_path"], c["conversation_id"], c["title"],
                            c["last_date"], " | ".join(c["models"]), c["total_tokens"],
                            c["input_tokens"], c["cache_read_tokens"], c["output_tokens"],
                            c["invocations"], c["tool_calls"], c["subagents"],
                        ])
                self._send_bytes(
                    200,
                    "text/csv; charset=utf-8",
                    buf.getvalue().encode("utf-8-sig"),
                    {"Content-Disposition": f'attachment; filename="antigravity-{slug}.csv"'},
                )
                return

            if path == "/healthz":
                self._send_bytes(200, "application/json", b'{"ok":true}')
                return

            self._send_bytes(404, "text/plain; charset=utf-8", b"Not Found")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/refresh":
                res = collector.sync_all(data_dir=data_dir)
                collector.write_summary_files(data_dir=data_dir)
                self._send_bytes(200, "application/json; charset=utf-8", json.dumps(res).encode("utf-8"))
                return
            self._send_bytes(404, "text/plain; charset=utf-8", b"Not Found")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Antigravity Token Tracker Web Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4747)
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    data_dir = Path(args.data_dir) if args.data_dir else collector.get_default_data_dir()
    # Initial quick sync on boot
    collector.sync_all(data_dir=data_dir)
    collector.write_summary_files(data_dir=data_dir)

    server = ThreadingHTTPServer((args.host, args.port), make_handler(data_dir))
    print(f"Antigravity Token Tracker Web Dashboard running at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
