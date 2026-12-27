#!/usr/bin/env python3
"""
Antigravity Token Tracker — Incremental Transcript Collector & Analytics Engine.

Scans Antigravity conversation transcripts (`transcript.jsonl`), deduplicates every
PLANNER_RESPONSE step into a local SQLite database, and computes rich analytics
grouped by model, day, week, hour, conversation, and subagent activity.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys
import urllib.parse
from pathlib import Path
from typing import Any

DEFAULT_BRAIN_ROOTS = [
    os.path.expanduser("~/.gemini/antigravity/brain"),
    os.path.expanduser("~/.gemini/antigravity-cli/brain"),
    os.path.expanduser("~/.gemini/antigravity-ide/brain"),
]

# Human-friendly display names & accent colors for known models
MODEL_PALETTE = [
    "#0A84FF",  # Apple Blue
    "#30D158",  # Apple Green
    "#BF5AF2",  # Apple Purple
    "#FF9F0A",  # Apple Orange
    "#FF375F",  # Apple Pink/Red
    "#64D2FF",  # Apple Cyan
    "#5E5CE6",  # Apple Indigo
    "#FFD60A",  # Apple Yellow
    "#AC8E68",  # Warm Sand
    "#8E8E93",  # Neutral Gray
]


def format_model_name(raw_model: str | None) -> str:
    if not raw_model or raw_model.strip() in ("", "unknown", "none", "None"):
        return "Unspecified (Legacy)"
    m = raw_model.strip()
    # Beautify common patterns like gemini-4-neon-medium -> Gemini 4 Neon (Medium)
    parts = m.split("-")
    if len(parts) >= 2 and parts[0].lower() in ("gemini", "claude", "gpt", "o1", "o3"):
        pretty = []
        tier_words = {"low", "medium", "high", "xhigh", "fast", "mini", "lite", "flash", "pro"}
        suffix = None
        if parts[-1].lower() in tier_words and len(parts) >= 3:
            suffix = parts[-1].capitalize()
            if suffix.lower() == "xhigh":
                suffix = "XHigh"
            parts = parts[:-1]
        for p in parts:
            if p.lower() == "gpt":
                pretty.append("GPT")
            else:
                pretty.append(p.capitalize())
        label = " ".join(pretty)
        if suffix:
            label = f"{label} ({suffix})"
        return label
    return m


def get_default_data_dir() -> Path:
    env_dir = os.environ.get("PLUGIN_DATA") or os.environ.get("TOKEN_TRACKER_DATA_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".gemini" / "config" / "plugins" / "token-tracker" / "data"


def get_db_path(data_dir: str | Path | None = None) -> Path:
    base = Path(data_dir) if data_dir else get_default_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "usage.db"


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS file_state (
            file_path TEXT PRIMARY KEY,
            mtime REAL NOT NULL,
            size INTEGER NOT NULL,
            conversation_id TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS steps (
            conversation_id TEXT NOT NULL,
            step_index INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            local_date TEXT NOT NULL,
            local_hour INTEGER NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            cache_read_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            tool_calls_count INTEGER NOT NULL DEFAULT 0,
            subagent_calls_count INTEGER NOT NULL DEFAULT 0,
            has_error INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (conversation_id, step_index)
        );

        CREATE INDEX IF NOT EXISTS idx_steps_date ON steps(local_date);
        CREATE INDEX IF NOT EXISTS idx_steps_model ON steps(model);
        CREATE INDEX IF NOT EXISTS idx_steps_conv ON steps(conversation_id);

        CREATE TABLE IF NOT EXISTS conversations (
            conversation_id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            workspace_path TEXT NOT NULL DEFAULT '',
            first_seen TEXT NOT NULL DEFAULT '',
            last_seen TEXT NOT NULL DEFAULT '',
            user_turns INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    # Safe migration for existing databases without workspace_path
    cols = {r[1] for r in conn.execute("PRAGMA table_info(conversations)").fetchall()}
    if "workspace_path" not in cols:
        conn.execute("ALTER TABLE conversations ADD COLUMN workspace_path TEXT NOT NULL DEFAULT ''")
    conn.commit()


def parse_iso_to_local(ts: str) -> tuple[str, int]:
    if not ts:
        now = dt.datetime.now().astimezone()
        return now.strftime("%Y-%m-%d"), now.hour
    try:
        clean = ts.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(clean)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        local_dt = parsed.astimezone()
        return local_dt.strftime("%Y-%m-%d"), local_dt.hour
    except Exception:
        return ts[:10] if len(ts) >= 10 else "1970-01-01", 0


def extract_title_from_user_input(content: str) -> str:
    if not content:
        return ""
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
    text = m.group(1) if m else content
    # Strip any remaining XML-like metadata tags
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 90:
        text = text[:87].rstrip() + "…"
    return text


def infer_conversation_id(file_path: str) -> str:
    # Typical path: ~/.gemini/antigravity/brain/<conv-id>/.system_generated/logs/transcript.jsonl
    p = Path(file_path)
    parts = p.parts
    for i, part in enumerate(parts):
        if part == "brain" and i + 1 < len(parts):
            return parts[i + 1]
    return p.parent.parent.name or p.stem


def discover_transcript_files(extra_paths: list[str] | None = None) -> list[str]:
    found: set[str] = set()
    for root in DEFAULT_BRAIN_ROOTS:
        if os.path.isdir(root):
            pattern = os.path.join(root, "*", ".system_generated", "logs", "transcript.jsonl")
            for f in glob.glob(pattern):
                if os.path.isfile(f):
                    found.add(os.path.abspath(f))
    if extra_paths:
        for p in extra_paths:
            if p and os.path.isfile(p):
                found.add(os.path.abspath(p))
    return sorted(found)


HOME_DIR = os.path.expanduser("~")
HOME_PATH_RE = re.compile(
    re.escape(HOME_DIR) + r"/([^/\"'\s<>\\,;:)(\]`]+(?:/[^/\"'\s<>\\,;:)(\]`]+){0,4})"
)
CONTAINER_DIRS = {
    "Documents", "Desktop", "Projects", "projects", "Downloads", "Developer",
    "Code", "Work", "Repos", "Sites", "workspace", "workspaces", "telegram",
}


def normalize_workspace_path(raw_path: str | None) -> str:
    if not raw_path:
        return ""
    p = urllib.parse.unquote(raw_path.strip()).rstrip("/\\`'\".")
    if not p:
        return ""
    if os.path.isfile(p):
        p = os.path.dirname(p)
    return p


def detect_workspace_from_line(line: str, counts: collections.Counter) -> None:
    for m in HOME_PATH_RE.findall(line):
        decoded = urllib.parse.unquote(m)
        parts = [seg.strip("`'\"") for seg in decoded.split("/") if seg.strip("`'\"")]
        if not parts or parts[0].startswith(".") or parts[0] in ("Library", "Applications"):
            continue
        # Walk past container directories (e.g. Documents -> projects -> <actual-project>)
        idx = 0
        while idx < len(parts) - 1 and parts[idx] in CONTAINER_DIRS:
            idx += 1
        leaf = parts[idx].rstrip(".")
        if not leaf or leaf.startswith("."):
            continue
        chosen_parts = parts[:idx] + [leaf]
        cand = os.path.join(HOME_DIR, *chosen_parts)
        if os.path.isfile(cand):
            cand = os.path.dirname(cand)
        # Do not collapse down to a bare container dir if we can avoid it
        if os.path.basename(cand) in CONTAINER_DIRS and len(parts) > idx + 1:
            continue
        counts[cand] += 1


def format_folder_display(folder_path: str) -> tuple[str, str]:
    if not folder_path:
        return "General (No Project)", ""
    short = folder_path.replace(HOME_DIR, "~", 1) if folder_path.startswith(HOME_DIR) else folder_path
    name = os.path.basename(folder_path.rstrip("/")) or short
    return name, short


def sync_transcript_file(
    conn: sqlite3.Connection,
    file_path: str,
    conversation_id: str | None = None,
    workspace_path: str | None = None,
    force: bool = False,
) -> int:
    if not os.path.isfile(file_path):
        return 0
    st = os.stat(file_path)
    conv_id = conversation_id or infer_conversation_id(file_path)
    explicit_ws = normalize_workspace_path(workspace_path)

    if not force:
        row = conn.execute(
            "SELECT mtime, size FROM file_state WHERE file_path = ?", (file_path,)
        ).fetchone()
        if row and abs(row[0] - st.st_mtime) < 1e-6 and row[1] == st.st_size:
            if explicit_ws:
                conn.execute(
                    "UPDATE conversations SET workspace_path = ? WHERE conversation_id = ? AND workspace_path = ''",
                    (explicit_ws, conv_id),
                )
            return 0

    step_rows: list[tuple[Any, ...]] = []
    title = ""
    first_seen = ""
    last_seen = ""
    user_turns = 0
    ws_counts: collections.Counter = collections.Counter()

    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                if not explicit_ws and HOME_DIR in line:
                    detect_workspace_from_line(line, ws_counts)
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue

                created_at = str(obj.get("created_at") or "")
                if created_at:
                    if not first_seen or created_at < first_seen:
                        first_seen = created_at
                    if not last_seen or created_at > last_seen:
                        last_seen = created_at

                step_type = obj.get("type")
                if step_type == "USER_INPUT":
                    user_turns += 1
                    if not title:
                        title = extract_title_from_user_input(str(obj.get("content") or ""))
                elif step_type == "PLANNER_RESPONSE":
                    step_idx = obj.get("step_index")
                    if step_idx is None:
                        continue
                    in_tok = int(obj.get("input_tokens") or 0)
                    cache_tok = int(obj.get("cache_read_tokens") or 0)
                    out_tok = int(obj.get("output_tokens") or 0)
                    raw_model = obj.get("model")
                    model = str(raw_model).strip() if raw_model else "unknown"
                    tool_calls = obj.get("tool_calls") or []
                    tc_count = len(tool_calls) if isinstance(tool_calls, list) else 0
                    sub_count = 0
                    if isinstance(tool_calls, list):
                        for tc in tool_calls:
                            if isinstance(tc, dict) and tc.get("name") == "invoke_subagent":
                                sub_count += 1
                    has_err = 1 if obj.get("error") or obj.get("error_code") else 0
                    local_date, local_hour = parse_iso_to_local(created_at)

                    # Skip completely empty placeholder rows with zero tokens and no tool calls
                    if in_tok == 0 and cache_tok == 0 and out_tok == 0 and tc_count == 0 and model == "unknown":
                        continue

                    step_rows.append(
                        (
                            conv_id,
                            int(step_idx),
                            created_at,
                            local_date,
                            local_hour,
                            model,
                            in_tok,
                            cache_tok,
                            out_tok,
                            tc_count,
                            sub_count,
                            has_err,
                        )
                    )
    except Exception:
        return 0

    if step_rows:
        conn.executemany(
            """
            INSERT INTO steps (
                conversation_id, step_index, created_at, local_date, local_hour,
                model, input_tokens, cache_read_tokens, output_tokens,
                tool_calls_count, subagent_calls_count, has_error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(conversation_id, step_index) DO UPDATE SET
                created_at = excluded.created_at,
                local_date = excluded.local_date,
                local_hour = excluded.local_hour,
                model = excluded.model,
                input_tokens = excluded.input_tokens,
                cache_read_tokens = excluded.cache_read_tokens,
                output_tokens = excluded.output_tokens,
                tool_calls_count = excluded.tool_calls_count,
                subagent_calls_count = excluded.subagent_calls_count,
                has_error = excluded.has_error
            """,
            step_rows,
        )

    detected_ws = explicit_ws or (ws_counts.most_common(1)[0][0] if ws_counts else "")

    conn.execute(
        """
        INSERT INTO conversations (conversation_id, title, workspace_path, first_seen, last_seen, user_turns)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(conversation_id) DO UPDATE SET
            title = CASE WHEN excluded.title != '' THEN excluded.title ELSE conversations.title END,
            workspace_path = CASE WHEN excluded.workspace_path != '' THEN excluded.workspace_path ELSE conversations.workspace_path END,
            first_seen = CASE WHEN conversations.first_seen = '' OR (excluded.first_seen != '' AND excluded.first_seen < conversations.first_seen) THEN excluded.first_seen ELSE conversations.first_seen END,
            last_seen = CASE WHEN excluded.last_seen > conversations.last_seen THEN excluded.last_seen ELSE conversations.last_seen END,
            user_turns = MAX(conversations.user_turns, excluded.user_turns)
        """,
        (conv_id, title, detected_ws, first_seen, last_seen, user_turns),
    )

    conn.execute(
        """
        INSERT INTO file_state (file_path, mtime, size, conversation_id)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(file_path) DO UPDATE SET
            mtime = excluded.mtime,
            size = excluded.size,
            conversation_id = excluded.conversation_id
        """,
        (file_path, st.st_mtime, st.st_size, conv_id),
    )
    return len(step_rows)


def sync_all(
    data_dir: str | Path | None = None,
    extra_paths: list[str] | None = None,
    force: bool = False,
) -> dict[str, int]:
    db_path = get_db_path(data_dir)
    conn = sqlite3.connect(str(db_path), timeout=15)
    try:
        init_db(conn)
        files = discover_transcript_files(extra_paths)
        updated_files = 0
        updated_steps = 0
        for f in files:
            n = sync_transcript_file(conn, f, force=force)
            if n > 0:
                updated_files += 1
                updated_steps += n
        conn.commit()
        return {
            "total_files": len(files),
            "updated_files": updated_files,
            "updated_steps": updated_steps,
        }
    finally:
        conn.close()


def compute_streaks(active_dates: set[str], today: dt.date) -> tuple[int, int]:
    if not active_dates:
        return 0, 0
    sorted_dates = sorted(dt.date.fromisoformat(d) for d in active_dates if len(d) == 10)
    if not sorted_dates:
        return 0, 0

    longest = 1
    run = 1
    for i in range(1, len(sorted_dates)):
        if (sorted_dates[i] - sorted_dates[i - 1]).days == 1:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1

    # Current streak: up to today or yesterday
    current = 0
    cursor = today if today.isoformat() in active_dates else (today - dt.timedelta(days=1))
    while cursor.isoformat() in active_dates:
        current += 1
        cursor -= dt.timedelta(days=1)

    return current, longest


def get_dashboard_data(
    data_dir: str | Path | None = None,
    range_key: str = "all",
    model_filter: str | None = None,
    auto_sync: bool = True,
) -> dict[str, Any]:
    if auto_sync:
        sync_all(data_dir=data_dir)

    db_path = get_db_path(data_dir)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        today = dt.datetime.now().astimezone().date()
        today_str = today.isoformat()
        week_start = (today - dt.timedelta(days=6)).isoformat()
        prev_week_start = (today - dt.timedelta(days=13)).isoformat()
        prev_week_end = (today - dt.timedelta(days=7)).isoformat()

        # Optional range filter for KPIs & charts
        start_date = None
        if range_key == "7d":
            start_date = (today - dt.timedelta(days=6)).isoformat()
        elif range_key == "30d":
            start_date = (today - dt.timedelta(days=29)).isoformat()
        elif range_key == "90d":
            start_date = (today - dt.timedelta(days=89)).isoformat()
        elif range_key == "180d":
            start_date = (today - dt.timedelta(days=179)).isoformat()

        where_clauses = []
        params: list[Any] = []
        if start_date:
            where_clauses.append("local_date >= ?")
            params.append(start_date)
        if model_filter and model_filter != "all":
            where_clauses.append("model = ?")
            params.append(model_filter)
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        # Overall KPIs (filtered)
        kpi_row = conn.execute(
            f"""
            SELECT
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COUNT(*) AS invocations,
                COALESCE(SUM(tool_calls_count), 0) AS tool_calls,
                COALESCE(SUM(subagent_calls_count), 0) AS subagents,
                COUNT(DISTINCT conversation_id) AS conversations,
                COUNT(DISTINCT local_date) AS active_days,
                COUNT(DISTINCT model) AS models_count
            FROM steps
            {where_sql}
            """,
            params,
        ).fetchone()

        input_tok = int(kpi_row["input_tokens"])
        cache_tok = int(kpi_row["cache_read_tokens"])
        output_tok = int(kpi_row["output_tokens"])
        total_tok = input_tok + cache_tok + output_tok
        cache_denom = input_tok + cache_tok
        cache_hit_rate = round((cache_tok / cache_denom) * 100, 1) if cache_denom > 0 else 0.0

        # Today, This Week, Previous Week (respecting model_filter only so week comparison stays meaningful)
        m_where = "AND model = ?" if (model_filter and model_filter != "all") else ""
        m_params = [model_filter] if (model_filter and model_filter != "all") else []

        def sum_window(d_from: str, d_to: str) -> dict[str, int]:
            r = conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(input_tokens + cache_read_tokens + output_tokens), 0) AS total,
                    COALESCE(SUM(input_tokens), 0) AS inp,
                    COALESCE(SUM(cache_read_tokens), 0) AS cache,
                    COALESCE(SUM(output_tokens), 0) AS outp,
                    COUNT(*) AS calls,
                    COALESCE(SUM(subagent_calls_count), 0) AS subs
                FROM steps
                WHERE local_date >= ? AND local_date <= ? {m_where}
                """,
                [d_from, d_to, *m_params],
            ).fetchone()
            return {
                "total": int(r["total"]),
                "input": int(r["inp"]),
                "cache_read": int(r["cache"]),
                "output": int(r["outp"]),
                "invocations": int(r["calls"]),
                "subagents": int(r["subs"]),
            }

        today_stats = sum_window(today_str, today_str)
        this_week_stats = sum_window(week_start, today_str)
        prev_week_stats = sum_window(prev_week_start, prev_week_end)

        if prev_week_stats["total"] > 0:
            week_delta_pct = round(
                ((this_week_stats["total"] - prev_week_stats["total"]) / prev_week_stats["total"]) * 100,
                1,
            )
        else:
            week_delta_pct = 100.0 if this_week_stats["total"] > 0 else 0.0

        # All active dates for streaks (respecting model_filter)
        date_rows = conn.execute(
            f"SELECT DISTINCT local_date FROM steps WHERE 1=1 {m_where}",
            m_params,
        ).fetchall()
        all_active_dates = {r["local_date"] for r in date_rows}
        current_streak, longest_streak = compute_streaks(all_active_dates, today)

        # Breakdown by Model
        model_rows = conn.execute(
            f"""
            SELECT
                model,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COUNT(*) AS invocations,
                COUNT(DISTINCT conversation_id) AS conversations,
                COALESCE(SUM(tool_calls_count), 0) AS tool_calls,
                COALESCE(SUM(subagent_calls_count), 0) AS subagents,
                MAX(local_date) AS last_used
            FROM steps
            {where_sql}
            GROUP BY model
            ORDER BY (SUM(input_tokens) + SUM(cache_read_tokens) + SUM(output_tokens)) DESC
            """,
            params,
        ).fetchall()

        models_list = []
        for idx, r in enumerate(model_rows):
            m_in = int(r["input_tokens"])
            m_cache = int(r["cache_read_tokens"])
            m_out = int(r["output_tokens"])
            m_tot = m_in + m_cache + m_out
            m_calls = int(r["invocations"])
            m_cden = m_in + m_cache
            models_list.append(
                {
                    "model": r["model"],
                    "display_name": format_model_name(r["model"]),
                    "color": MODEL_PALETTE[idx % len(MODEL_PALETTE)],
                    "input_tokens": m_in,
                    "cache_read_tokens": m_cache,
                    "output_tokens": m_out,
                    "total_tokens": m_tot,
                    "share_pct": round((m_tot / total_tok) * 100, 1) if total_tok > 0 else 0.0,
                    "invocations": m_calls,
                    "conversations": int(r["conversations"]),
                    "tool_calls": int(r["tool_calls"]),
                    "subagents": int(r["subagents"]),
                    "cache_hit_rate": round((m_cache / m_cden) * 100, 1) if m_cden > 0 else 0.0,
                    "avg_output": round(m_out / m_calls, 1) if m_calls > 0 else 0.0,
                    "last_used": r["last_used"],
                }
            )

        # Available models (unfiltered, for filter pills)
        all_models_rows = conn.execute(
            """
            SELECT model, SUM(input_tokens + cache_read_tokens + output_tokens) AS tot
            FROM steps GROUP BY model ORDER BY tot DESC
            """
        ).fetchall()
        available_models = [
            {"model": r["model"], "display_name": format_model_name(r["model"])}
            for r in all_models_rows
        ]

        # Daily series (continuous dates for curve chart)
        daily_rows = conn.execute(
            f"""
            SELECT
                local_date,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COUNT(*) AS invocations,
                COALESCE(SUM(subagent_calls_count), 0) AS subagents,
                COUNT(DISTINCT conversation_id) AS conversations
            FROM steps
            {where_sql}
            GROUP BY local_date
            ORDER BY local_date ASC
            """,
            params,
        ).fetchall()
        daily_map = {
            r["local_date"]: {
                "date": r["local_date"],
                "input_tokens": int(r["input_tokens"]),
                "cache_read_tokens": int(r["cache_read_tokens"]),
                "output_tokens": int(r["output_tokens"]),
                "total_tokens": int(r["input_tokens"]) + int(r["cache_read_tokens"]) + int(r["output_tokens"]),
                "invocations": int(r["invocations"]),
                "subagents": int(r["subagents"]),
                "conversations": int(r["conversations"]),
            }
            for r in daily_rows
        }

        # Build continuous daily array for smooth curve chart
        if start_date:
            series_start = dt.date.fromisoformat(start_date)
        elif daily_map:
            first_d = dt.date.fromisoformat(min(daily_map.keys()))
            # Cap default curve window to 90 days if span is huge, or show all if <= 120d
            series_start = max(first_d, today - dt.timedelta(days=119))
        else:
            series_start = today - dt.timedelta(days=29)

        daily_series = []
        cur = series_start
        while cur <= today:
            ds = cur.isoformat()
            daily_series.append(
                daily_map.get(
                    ds,
                    {
                        "date": ds,
                        "input_tokens": 0,
                        "cache_read_tokens": 0,
                        "output_tokens": 0,
                        "total_tokens": 0,
                        "invocations": 0,
                        "subagents": 0,
                        "conversations": 0,
                    },
                )
            )
            cur += dt.timedelta(days=1)

        # Heatmap Calendar (last 182 days = 26 weeks aligned to Sunday/Saturday)
        hm_start = today - dt.timedelta(days=181)
        hm_rows = conn.execute(
            f"""
            SELECT
                local_date,
                COALESCE(SUM(input_tokens + cache_read_tokens + output_tokens), 0) AS total_tokens,
                COUNT(*) AS invocations,
                COALESCE(SUM(subagent_calls_count), 0) AS subagents
            FROM steps
            WHERE local_date >= ? {m_where}
            GROUP BY local_date
            """,
            [hm_start.isoformat(), *m_params],
        ).fetchall()
        hm_map = {r["local_date"]: dict(r) for r in hm_rows}
        non_zero = sorted(v["total_tokens"] for v in hm_map.values() if v["total_tokens"] > 0)

        def hm_level(val: int) -> int:
            if val <= 0 or not non_zero:
                return 0
            n = len(non_zero)
            q1 = non_zero[int(n * 0.25)]
            q2 = non_zero[int(n * 0.50)]
            q3 = non_zero[int(n * 0.75)]
            if val <= q1:
                return 1
            if val <= q2:
                return 2
            if val <= q3:
                return 3
            return 4

        heatmap = []
        cur = hm_start
        while cur <= today:
            ds = cur.isoformat()
            entry = hm_map.get(ds)
            tot = int(entry["total_tokens"]) if entry else 0
            heatmap.append(
                {
                    "date": ds,
                    "weekday": cur.weekday(),  # 0=Mon..6=Sun
                    "total_tokens": tot,
                    "invocations": int(entry["invocations"]) if entry else 0,
                    "subagents": int(entry["subagents"]) if entry else 0,
                    "level": hm_level(tot),
                }
            )
            cur += dt.timedelta(days=1)

        # Hourly profile (0..23)
        hourly_rows = conn.execute(
            f"""
            SELECT
                local_hour,
                COALESCE(SUM(input_tokens + cache_read_tokens + output_tokens), 0) AS total_tokens,
                COUNT(*) AS invocations
            FROM steps
            {where_sql}
            GROUP BY local_hour
            """,
            params,
        ).fetchall()
        h_map = {int(r["local_hour"]): dict(r) for r in hourly_rows}
        hourly = [
            {
                "hour": h,
                "total_tokens": int(h_map[h]["total_tokens"]) if h in h_map else 0,
                "invocations": int(h_map[h]["invocations"]) if h in h_map else 0,
            }
            for h in range(24)
        ]

        # All Conversations (for recent list + folder hierarchy)
        all_conv_rows = conn.execute(
            f"""
            SELECT
                s.conversation_id,
                COALESCE(c.title, '') AS title,
                COALESCE(c.workspace_path, '') AS workspace_path,
                MAX(s.local_date) AS last_date,
                MAX(s.created_at) AS last_at,
                GROUP_CONCAT(DISTINCT s.model) AS models,
                COALESCE(SUM(s.input_tokens), 0) AS input_tokens,
                COALESCE(SUM(s.cache_read_tokens), 0) AS cache_read_tokens,
                COALESCE(SUM(s.output_tokens), 0) AS output_tokens,
                COUNT(*) AS invocations,
                COALESCE(SUM(s.tool_calls_count), 0) AS tool_calls,
                COALESCE(SUM(s.subagent_calls_count), 0) AS subagents
            FROM steps s
            LEFT JOIN conversations c ON c.conversation_id = s.conversation_id
            {where_sql.replace('local_date', 's.local_date').replace('model', 's.model') if where_sql else ''}
            GROUP BY s.conversation_id
            ORDER BY last_at DESC
            """,
            params,
        ).fetchall()

        all_conversations_list = []
        folder_buckets: dict[str, dict[str, Any]] = {}
        for r in all_conv_rows:
            m_raw = [x for x in (r["models"] or "").split(",") if x]
            m_pretty = [format_model_name(m) for m in m_raw]
            c_in = int(r["input_tokens"])
            c_cache = int(r["cache_read_tokens"])
            c_out = int(r["output_tokens"])
            c_tot = c_in + c_cache + c_out
            ws_path = r["workspace_path"] or ""
            folder_name, short_path = format_folder_display(ws_path)
            chat_obj = {
                "conversation_id": r["conversation_id"],
                "short_id": r["conversation_id"][:8],
                "title": r["title"] or f"Conversation {r['conversation_id'][:8]}",
                "workspace_path": ws_path,
                "folder_name": folder_name,
                "last_date": r["last_date"],
                "models": m_pretty,
                "input_tokens": c_in,
                "cache_read_tokens": c_cache,
                "output_tokens": c_out,
                "total_tokens": c_tot,
                "invocations": int(r["invocations"]),
                "tool_calls": int(r["tool_calls"]),
                "subagents": int(r["subagents"]),
            }
            all_conversations_list.append(chat_obj)

            fkey = ws_path or "__general__"
            if fkey not in folder_buckets:
                folder_buckets[fkey] = {
                    "folder_key": fkey,
                    "folder_path": ws_path,
                    "folder_name": folder_name,
                    "short_path": short_path or "—",
                    "input_tokens": 0,
                    "cache_read_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "invocations": 0,
                    "tool_calls": 0,
                    "subagents": 0,
                    "chat_count": 0,
                    "last_date": r["last_date"] or "",
                    "models_set": set(),
                    "chats": [],
                }
            fb = folder_buckets[fkey]
            fb["input_tokens"] += c_in
            fb["cache_read_tokens"] += c_cache
            fb["output_tokens"] += c_out
            fb["total_tokens"] += c_tot
            fb["invocations"] += int(r["invocations"])
            fb["tool_calls"] += int(r["tool_calls"])
            fb["subagents"] += int(r["subagents"])
            fb["chat_count"] += 1
            if (r["last_date"] or "") > fb["last_date"]:
                fb["last_date"] = r["last_date"] or ""
            fb["models_set"].update(m_pretty)
            fb["chats"].append(chat_obj)

        folders_list = []
        for fb in sorted(folder_buckets.values(), key=lambda x: x["total_tokens"], reverse=True):
            f_cden = fb["input_tokens"] + fb["cache_read_tokens"]
            folders_list.append(
                {
                    "folder_key": fb["folder_key"],
                    "folder_path": fb["folder_path"],
                    "folder_name": fb["folder_name"],
                    "short_path": fb["short_path"],
                    "input_tokens": fb["input_tokens"],
                    "cache_read_tokens": fb["cache_read_tokens"],
                    "output_tokens": fb["output_tokens"],
                    "total_tokens": fb["total_tokens"],
                    "share_pct": round((fb["total_tokens"] / total_tok) * 100, 1) if total_tok > 0 else 0.0,
                    "cache_hit_rate": round((fb["cache_read_tokens"] / f_cden) * 100, 1) if f_cden > 0 else 0.0,
                    "invocations": fb["invocations"],
                    "tool_calls": fb["tool_calls"],
                    "subagents": fb["subagents"],
                    "chat_count": fb["chat_count"],
                    "last_date": fb["last_date"],
                    "models": sorted(fb["models_set"]),
                    "chats": fb["chats"],
                }
            )

        conversations_list = all_conversations_list[:25]

        return {
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "range": range_key,
            "model_filter": model_filter or "all",
            "kpis": {
                "total_tokens": total_tok,
                "input_tokens": input_tok,
                "cache_read_tokens": cache_tok,
                "output_tokens": output_tok,
                "cache_hit_rate": cache_hit_rate,
                "today_tokens": today_stats["total"],
                "today_invocations": today_stats["invocations"],
                "this_week_tokens": this_week_stats["total"],
                "this_week_invocations": this_week_stats["invocations"],
                "prev_week_tokens": prev_week_stats["total"],
                "prev_week_invocations": prev_week_stats["invocations"],
                "week_delta_pct": week_delta_pct,
                "active_days": int(kpi_row["active_days"]),
                "conversations": int(kpi_row["conversations"]),
                "folders_count": len(folders_list),
                "models_count": int(kpi_row["models_count"]),
                "invocations": int(kpi_row["invocations"]),
                "tool_calls": int(kpi_row["tool_calls"]),
                "subagents": int(kpi_row["subagents"]),
                "current_streak_days": current_streak,
                "longest_streak_days": longest_streak,
            },
            "models": models_list,
            "available_models": available_models,
            "folders": folders_list,
            "all_conversations": all_conversations_list,
            "daily": daily_series,
            "heatmap": heatmap,
            "hourly": hourly,
            "conversations": conversations_list,
        }
    finally:
        conn.close()


def write_summary_files(data_dir: str | Path | None = None) -> dict[str, Any]:
    base = Path(data_dir) if data_dir else get_default_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    data = get_dashboard_data(data_dir=base, range_key="all", auto_sync=False)

    (base / "summary.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    k = data["kpis"]
    lines = [
        "# Antigravity Token Usage Report",
        "",
        f"- **Updated**: `{data['generated_at']}`",
        f"- **Total Tokens**: `{k['total_tokens']:,}` (Input: `{k['input_tokens']:,}` | Cache Read: `{k['cache_read_tokens']:,}` | Output: `{k['output_tokens']:,}`)",
        f"- **Today**: `{k['today_tokens']:,}` tokens (`{k['today_invocations']}` calls)",
        f"- **Last 7 Days**: `{k['this_week_tokens']:,}` tokens vs Previous Week: `{k['prev_week_tokens']:,}` ({k['week_delta_pct']:+.1f}%)",
        f"- **Active Days**: `{k['active_days']}` (Streak: `{k['current_streak_days']}`d / Best: `{k['longest_streak_days']}`d)",
        f"- **Conversations**: `{k['conversations']}` | **Models**: `{k['models_count']}` | **Subagents**: `{k['subagents']}` | **Tool Calls**: `{k['tool_calls']:,}`",
        "",
        "## Usage by Model",
        "",
        "| Model | Total Tokens | Input | Cache Read | Output | Calls | Share |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in data["models"]:
        lines.append(
            f"| {m['display_name']} | {m['total_tokens']:,} | {m['input_tokens']:,} | "
            f"{m['cache_read_tokens']:,} | {m['output_tokens']:,} | {m['invocations']:,} | {m['share_pct']}% |"
        )
    lines.extend([
        "",
        "## Usage by Folder",
        "",
        "| Folder | Chats | Total Tokens | Input | Cache Read | Output | Calls | Subagents | Share |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for f in data.get("folders", []):
        lines.append(
            f"| {f['folder_name']} (`{f['short_path']}`) | {f['chat_count']} | {f['total_tokens']:,} | "
            f"{f['input_tokens']:,} | {f['cache_read_tokens']:,} | {f['output_tokens']:,} | "
            f"{f['invocations']:,} | {f['subagents']} | {f['share_pct']}% |"
        )
    (base / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Antigravity Token Tracker Collector")
    parser.add_argument("--data-dir", default=None, help="Persistent data directory")
    parser.add_argument("--sync", action="store_true", help="Sync all transcripts")
    parser.add_argument("--force", action="store_true", help="Force full rescan")
    parser.add_argument("--json", action="store_true", help="Print dashboard JSON")
    parser.add_argument("--range", default="all", choices=["7d", "30d", "90d", "180d", "all"])
    parser.add_argument("--model", default="all")
    args = parser.parse_args()

    if args.sync or args.force:
        res = sync_all(data_dir=args.data_dir, force=args.force)
        write_summary_files(data_dir=args.data_dir)
        if not args.json:
            print(json.dumps(res, ensure_ascii=False))
            return

    if args.json:
        data = get_dashboard_data(
            data_dir=args.data_dir, range_key=args.range, model_filter=args.model
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        res = sync_all(data_dir=args.data_dir)
        write_summary_files(data_dir=args.data_dir)
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
