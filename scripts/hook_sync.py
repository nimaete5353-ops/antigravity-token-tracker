#!/usr/bin/env python3
"""
Antigravity Stop Hook — incrementally syncs the current conversation transcript
into the Token Tracker SQLite database and refreshes summary files.

Always outputs `{}` to stdout so the agent turn finishes normally.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import collector  # noqa: E402


def main() -> None:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}

    try:
        data_dir = collector.get_default_data_dir()
        db_path = collector.get_db_path(data_dir)
        transcript_path = payload.get("transcriptPath")
        conv_id = payload.get("conversationId")
        ws_paths = payload.get("workspacePaths") or []
        workspace_path = (ws_paths[0] if isinstance(ws_paths, list) and ws_paths else None) or payload.get("cwd")

        conn = sqlite3.connect(str(db_path), timeout=5)
        try:
            collector.init_db(conn)
            count_row = conn.execute("SELECT COUNT(*) FROM file_state").fetchone()
            if not count_row or count_row[0] == 0:
                conn.close()
                collector.sync_all(data_dir=data_dir, extra_paths=[transcript_path] if transcript_path else None)
            elif transcript_path and os.path.isfile(transcript_path):
                collector.sync_transcript_file(
                    conn,
                    transcript_path,
                    conversation_id=conv_id,
                    workspace_path=workspace_path,
                )
                conn.commit()
        finally:
            try:
                conn.close()
            except Exception:
                pass

        collector.write_summary_files(data_dir=data_dir)
    except Exception:
        # Fail open silently so hook never disrupts an agent turn
        pass

    sys.stdout.write("{}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
