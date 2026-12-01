"""Persistent SQLite Token Usage, KV Prefix Cache & Cost Attribution Store.

Records every LLM call (sync / async / stream) from core/llm and modules/llm:
- Prompt / cached prompt / completion / total tokens across OpenAI Chat,
  OpenAI Responses, DeepSeek, Grok, and Gemini Native
- Per-model & per-caller / per-task_type / per-day breakdowns
- Configurable per-1M token pricing (input / cached input / output) with
  estimated cost and KV cache savings calculation
- Model filtering (all models, currently configured models only, or specific model IDs)
"""

from __future__ import annotations

import csv
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from modules.paths import data_path


def _safe_int(value: Any) -> int:
    try:
        if value is None:
            return 0
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _safe_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def _day_for_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


class TokenUsageStore:
    """Thread-safe SQLite ledger for LLM token consumption and cache analytics."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path or data_path("token_usage.sqlite"))
        self._lock = threading.RLock()
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        if self._initialized and self.db_path.exists():
            return
        with self._lock:
            if self._initialized and self.db_path.exists():
                return
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS llm_usage_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        day TEXT NOT NULL,
                        model_key TEXT NOT NULL,
                        model_name TEXT NOT NULL DEFAULT '',
                        transport TEXT NOT NULL DEFAULT '',
                        mode TEXT NOT NULL DEFAULT '',
                        task_type TEXT NOT NULL DEFAULT 'default',
                        caller TEXT NOT NULL DEFAULT 'unknown',
                        success INTEGER NOT NULL DEFAULT 1,
                        duration_ms INTEGER NOT NULL DEFAULT 0,
                        prompt_tokens INTEGER NOT NULL DEFAULT 0,
                        cached_tokens INTEGER NOT NULL DEFAULT 0,
                        reasoning_tokens INTEGER NOT NULL DEFAULT 0,
                        completion_tokens INTEGER NOT NULL DEFAULT 0,
                        total_tokens INTEGER NOT NULL DEFAULT 0,
                        request_id TEXT NOT NULL DEFAULT '',
                        error TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                # Lightweight migration for existing databases created before reasoning_tokens
                cols = {
                    str(r["name"])
                    for r in conn.execute("PRAGMA table_info(llm_usage_events)").fetchall()
                }
                if "reasoning_tokens" not in cols:
                    conn.execute(
                        "ALTER TABLE llm_usage_events ADD COLUMN reasoning_tokens INTEGER NOT NULL DEFAULT 0"
                    )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_llm_usage_day_model ON llm_usage_events(day, model_key)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_llm_usage_ts ON llm_usage_events(ts DESC)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_llm_usage_caller ON llm_usage_events(caller, task_type)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS model_pricing (
                        model_key TEXT PRIMARY KEY,
                        input_per_1m REAL NOT NULL DEFAULT 0.0,
                        cached_input_per_1m REAL NOT NULL DEFAULT 0.0,
                        output_per_1m REAL NOT NULL DEFAULT 0.0,
                        currency TEXT NOT NULL DEFAULT 'CNY',
                        updated_at TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                conn.commit()
                self._initialized = True
            finally:
                conn.close()

    # ------------------------------------------------------------------ Write

    def record_call(
        self,
        *,
        ts: Optional[float] = None,
        model_key: str,
        model_name: str = "",
        transport: str = "",
        mode: str = "",
        task_type: str = "default",
        caller: str = "unknown",
        success: bool = True,
        duration_ms: int = 0,
        prompt_tokens: Any = 0,
        cached_tokens: Any = 0,
        reasoning_tokens: Any = 0,
        completion_tokens: Any = 0,
        total_tokens: Any = 0,
        request_id: str = "",
        error: str = "",
    ) -> None:
        now_ts = time.time() if ts is None else float(ts)
        p_tok = _safe_int(prompt_tokens)
        c_tok = min(p_tok, _safe_int(cached_tokens)) if p_tok > 0 else _safe_int(cached_tokens)
        r_tok = _safe_int(reasoning_tokens)
        comp_tok = _safe_int(completion_tokens)
        tot_tok = _safe_int(total_tokens)
        if tot_tok == 0 and (p_tok > 0 or comp_tok > 0):
            tot_tok = p_tok + comp_tok

        try:
            self._ensure_schema()
            with self._lock:
                conn = self._connect()
                try:
                    conn.execute(
                        """
                        INSERT INTO llm_usage_events (
                            ts, day, model_key, model_name, transport, mode,
                            task_type, caller, success, duration_ms,
                            prompt_tokens, cached_tokens, reasoning_tokens, completion_tokens,
                            total_tokens, request_id, error
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            now_ts,
                            _day_for_ts(now_ts),
                            str(model_key or "unknown").strip() or "unknown",
                            str(model_name or "").strip(),
                            str(transport or "").strip(),
                            str(mode or "").strip(),
                            str(task_type or "default").strip() or "default",
                            str(caller or "unknown").strip() or "unknown",
                            1 if success else 0,
                            _safe_int(duration_ms),
                            p_tok,
                            c_tok,
                            r_tok,
                            comp_tok,
                            tot_tok,
                            str(request_id or "").strip(),
                            str(error or "")[:300],
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            # Telemetry must never break LLM inference
            return

    def record_metric_entry(self, entry: Dict[str, Any]) -> None:
        if not isinstance(entry, dict):
            return
        self.record_call(
            ts=entry.get("ts"),
            model_key=str(entry.get("model_key") or "unknown"),
            model_name=str(entry.get("model_name") or ""),
            transport=str(entry.get("transport") or ""),
            mode=str(entry.get("mode") or ""),
            task_type=str(entry.get("task_type") or "default"),
            caller=str(entry.get("caller") or "unknown"),
            success=bool(entry.get("success", False)),
            duration_ms=entry.get("duration_ms", 0),
            prompt_tokens=entry.get("prompt_tokens", 0),
            cached_tokens=entry.get("cached_tokens", 0),
            reasoning_tokens=entry.get("reasoning_tokens", 0),
            completion_tokens=entry.get("completion_tokens", 0),
            total_tokens=entry.get("total_tokens", 0),
            request_id=str(entry.get("request_id") or ""),
            error=str(entry.get("error") or ""),
        )

    # ------------------------------------------------------------------ Pricing

    def get_pricing(self) -> Dict[str, Dict[str, Any]]:
        self._ensure_schema()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT model_key, input_per_1m, cached_input_per_1m, output_per_1m, currency, updated_at FROM model_pricing"
                ).fetchall()
                return {
                    str(r["model_key"]): {
                        "model_key": str(r["model_key"]),
                        "input_per_1m": float(r["input_per_1m"] or 0.0),
                        "cached_input_per_1m": float(r["cached_input_per_1m"] or 0.0),
                        "output_per_1m": float(r["output_per_1m"] or 0.0),
                        "currency": str(r["currency"] or "CNY"),
                        "updated_at": str(r["updated_at"] or ""),
                    }
                    for r in rows
                }
            finally:
                conn.close()

    def set_model_pricing(
        self,
        model_key: str,
        *,
        input_per_1m: float = 0.0,
        cached_input_per_1m: float = 0.0,
        output_per_1m: float = 0.0,
        currency: str = "CNY",
    ) -> None:
        key = str(model_key or "").strip()
        if not key:
            return
        self._ensure_schema()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO model_pricing (
                        model_key, input_per_1m, cached_input_per_1m, output_per_1m, currency, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(model_key) DO UPDATE SET
                        input_per_1m=excluded.input_per_1m,
                        cached_input_per_1m=excluded.cached_input_per_1m,
                        output_per_1m=excluded.output_per_1m,
                        currency=excluded.currency,
                        updated_at=excluded.updated_at
                    """,
                    (
                        key,
                        _safe_float(input_per_1m),
                        _safe_float(cached_input_per_1m),
                        _safe_float(output_per_1m),
                        str(currency or "CNY").strip().upper() or "CNY",
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def compute_cost(
        *,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
        price: Optional[Dict[str, Any]],
    ) -> Tuple[float, float, str]:
        if not isinstance(price, dict):
            return 0.0, 0.0, "CNY"
        in_price = _safe_float(price.get("input_per_1m"))
        cache_price = _safe_float(price.get("cached_input_per_1m"))
        out_price = _safe_float(price.get("output_per_1m"))
        currency = str(price.get("currency") or "CNY").upper()
        cached = min(max(0, int(prompt_tokens)), max(0, int(cached_tokens)))
        uncached = max(0, int(prompt_tokens) - cached)
        cost = (
            uncached * in_price
            + cached * cache_price
            + max(0, int(completion_tokens)) * out_price
        ) / 1_000_000.0
        savings = (cached * max(0.0, in_price - cache_price)) / 1_000_000.0
        return cost, savings, currency

    # ------------------------------------------------------------------ Query Helpers

    @staticmethod
    def _build_where(
        *,
        days: Optional[int] = None,
        model_keys: Optional[Sequence[str]] = None,
        task_type: Optional[str] = None,
        caller: Optional[str] = None,
        transport: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Tuple[str, List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if days is not None and int(days) > 0:
            ref_dt = now or datetime.now()
            start_day = (ref_dt - timedelta(days=int(days) - 1)).strftime("%Y-%m-%d")
            clauses.append("day >= ?")
            params.append(start_day)
        if model_keys is not None:
            cleaned = [str(k).strip() for k in model_keys if str(k).strip()]
            if not cleaned:
                clauses.append("1 = 0")
            else:
                placeholders = ",".join("?" for _ in cleaned)
                clauses.append(f"model_key IN ({placeholders})")
                params.extend(cleaned)
        if task_type and str(task_type).strip():
            clauses.append("task_type = ?")
            params.append(str(task_type).strip())
        if caller and str(caller).strip():
            clauses.append("caller = ?")
            params.append(str(caller).strip())
        if transport and str(transport).strip():
            clauses.append("transport = ?")
            params.append(str(transport).strip())
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return where_sql, params

    def list_seen_models(self) -> List[str]:
        self._ensure_schema()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT DISTINCT model_key FROM llm_usage_events ORDER BY model_key ASC"
                ).fetchall()
                return [str(r["model_key"]) for r in rows if r["model_key"]]
            finally:
                conn.close()

    def list_seen_task_types(self) -> List[str]:
        self._ensure_schema()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT DISTINCT task_type FROM llm_usage_events ORDER BY task_type ASC"
                ).fetchall()
                return [str(r["task_type"]) for r in rows if r["task_type"]]
            finally:
                conn.close()

    def query_summary(
        self,
        *,
        days: Optional[int] = None,
        model_keys: Optional[Sequence[str]] = None,
        task_type: Optional[str] = None,
        caller: Optional[str] = None,
        transport: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        self._ensure_schema()
        where_sql, params = self._build_where(
            days=days,
            model_keys=model_keys,
            task_type=task_type,
            caller=caller,
            transport=transport,
            now=now,
        )
        pricing_map = self.get_pricing()

        with self._lock:
            conn = self._connect()
            try:
                model_rows = conn.execute(
                    f"""
                    SELECT
                        model_key,
                        COUNT(*) AS calls,
                        SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS ok_calls,
                        SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS fail_calls,
                        SUM(prompt_tokens) AS prompt_tokens,
                        SUM(cached_tokens) AS cached_tokens,
                        SUM(completion_tokens) AS completion_tokens,
                        SUM(total_tokens) AS total_tokens,
                        AVG(duration_ms) AS avg_duration_ms
                    FROM llm_usage_events
                    {where_sql}
                    GROUP BY model_key
                    ORDER BY total_tokens DESC, calls DESC
                    """,
                    params,
                ).fetchall()

                caller_rows = conn.execute(
                    f"""
                    SELECT
                        caller,
                        task_type,
                        COUNT(*) AS calls,
                        SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS ok_calls,
                        SUM(prompt_tokens) AS prompt_tokens,
                        SUM(cached_tokens) AS cached_tokens,
                        SUM(completion_tokens) AS completion_tokens,
                        SUM(total_tokens) AS total_tokens,
                        AVG(duration_ms) AS avg_duration_ms
                    FROM llm_usage_events
                    {where_sql}
                    GROUP BY caller, task_type
                    ORDER BY total_tokens DESC, calls DESC
                    """,
                    params,
                ).fetchall()

                day_model_rows = conn.execute(
                    f"""
                    SELECT
                        day,
                        model_key,
                        COUNT(*) AS calls,
                        SUM(prompt_tokens) AS prompt_tokens,
                        SUM(cached_tokens) AS cached_tokens,
                        SUM(completion_tokens) AS completion_tokens,
                        SUM(total_tokens) AS total_tokens
                    FROM llm_usage_events
                    {where_sql}
                    GROUP BY day, model_key
                    ORDER BY day DESC
                    """,
                    params,
                ).fetchall()
            finally:
                conn.close()

        by_model: List[Dict[str, Any]] = []
        tot_calls = 0
        tot_ok = 0
        tot_fail = 0
        tot_prompt = 0
        tot_cached = 0
        tot_completion = 0
        tot_tokens = 0
        tot_dur_weighted = 0.0
        cost_by_currency: Dict[str, float] = {}
        savings_by_currency: Dict[str, float] = {}

        for row in model_rows:
            mkey = str(row["model_key"])
            calls = int(row["calls"] or 0)
            ok_calls = int(row["ok_calls"] or 0)
            fail_calls = int(row["fail_calls"] or 0)
            p_tok = int(row["prompt_tokens"] or 0)
            c_tok = int(row["cached_tokens"] or 0)
            comp_tok = int(row["completion_tokens"] or 0)
            all_tok = int(row["total_tokens"] or 0)
            avg_ms = int(round(float(row["avg_duration_ms"] or 0.0)))
            hit_rate = (c_tok / p_tok) if p_tok > 0 else 0.0
            cost, savings, currency = self.compute_cost(
                prompt_tokens=p_tok,
                cached_tokens=c_tok,
                completion_tokens=comp_tok,
                price=pricing_map.get(mkey),
            )
            if cost > 0 or mkey in pricing_map:
                cost_by_currency[currency] = cost_by_currency.get(currency, 0.0) + cost
                savings_by_currency[currency] = savings_by_currency.get(currency, 0.0) + savings

            by_model.append(
                {
                    "model_key": mkey,
                    "calls": calls,
                    "ok_calls": ok_calls,
                    "fail_calls": fail_calls,
                    "success_rate": (ok_calls / calls) if calls else 0.0,
                    "prompt_tokens": p_tok,
                    "cached_tokens": c_tok,
                    "uncached_prompt_tokens": max(0, p_tok - c_tok),
                    "completion_tokens": comp_tok,
                    "total_tokens": all_tok,
                    "cache_hit_rate": hit_rate,
                    "avg_duration_ms": avg_ms,
                    "estimated_cost": round(cost, 6),
                    "estimated_cache_savings": round(savings, 6),
                    "currency": currency,
                }
            )
            tot_calls += calls
            tot_ok += ok_calls
            tot_fail += fail_calls
            tot_prompt += p_tok
            tot_cached += c_tok
            tot_completion += comp_tok
            tot_tokens += all_tok
            tot_dur_weighted += float(row["avg_duration_ms"] or 0.0) * calls

        by_caller: List[Dict[str, Any]] = []
        for row in caller_rows:
            p_tok = int(row["prompt_tokens"] or 0)
            c_tok = int(row["cached_tokens"] or 0)
            all_tok = int(row["total_tokens"] or 0)
            by_caller.append(
                {
                    "caller": str(row["caller"] or "unknown"),
                    "task_type": str(row["task_type"] or "default"),
                    "calls": int(row["calls"] or 0),
                    "ok_calls": int(row["ok_calls"] or 0),
                    "prompt_tokens": p_tok,
                    "cached_tokens": c_tok,
                    "completion_tokens": int(row["completion_tokens"] or 0),
                    "total_tokens": all_tok,
                    "cache_hit_rate": (c_tok / p_tok) if p_tok > 0 else 0.0,
                    "token_share": (all_tok / tot_tokens) if tot_tokens > 0 else 0.0,
                    "avg_duration_ms": int(round(float(row["avg_duration_ms"] or 0.0))),
                }
            )

        day_buckets: Dict[str, Dict[str, Any]] = {}
        for row in day_model_rows:
            d = str(row["day"])
            mkey = str(row["model_key"])
            p_tok = int(row["prompt_tokens"] or 0)
            c_tok = int(row["cached_tokens"] or 0)
            comp_tok = int(row["completion_tokens"] or 0)
            all_tok = int(row["total_tokens"] or 0)
            cost, savings, currency = self.compute_cost(
                prompt_tokens=p_tok,
                cached_tokens=c_tok,
                completion_tokens=comp_tok,
                price=pricing_map.get(mkey),
            )
            slot = day_buckets.setdefault(
                d,
                {
                    "day": d,
                    "calls": 0,
                    "prompt_tokens": 0,
                    "cached_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "cost_by_currency": {},
                    "savings_by_currency": {},
                },
            )
            slot["calls"] += int(row["calls"] or 0)
            slot["prompt_tokens"] += p_tok
            slot["cached_tokens"] += c_tok
            slot["completion_tokens"] += comp_tok
            slot["total_tokens"] += all_tok
            if cost > 0 or mkey in pricing_map:
                slot["cost_by_currency"][currency] = (
                    slot["cost_by_currency"].get(currency, 0.0) + cost
                )
                slot["savings_by_currency"][currency] = (
                    slot["savings_by_currency"].get(currency, 0.0) + savings
                )

        by_day: List[Dict[str, Any]] = []
        for d in sorted(day_buckets.keys(), reverse=True):
            slot = day_buckets[d]
            p_tok = slot["prompt_tokens"]
            slot["cache_hit_rate"] = (slot["cached_tokens"] / p_tok) if p_tok > 0 else 0.0
            by_day.append(slot)

        return {
            "totals": {
                "calls": tot_calls,
                "ok_calls": tot_ok,
                "fail_calls": tot_fail,
                "success_rate": (tot_ok / tot_calls) if tot_calls else 0.0,
                "prompt_tokens": tot_prompt,
                "cached_tokens": tot_cached,
                "uncached_prompt_tokens": max(0, tot_prompt - tot_cached),
                "completion_tokens": tot_completion,
                "total_tokens": tot_tokens,
                "cache_hit_rate": (tot_cached / tot_prompt) if tot_prompt > 0 else 0.0,
                "avg_duration_ms": int(round(tot_dur_weighted / tot_calls)) if tot_calls else 0,
                "cost_by_currency": {k: round(v, 6) for k, v in cost_by_currency.items()},
                "savings_by_currency": {k: round(v, 6) for k, v in savings_by_currency.items()},
            },
            "by_model": by_model,
            "by_caller": by_caller,
            "by_day": by_day,
        }

    def query_recent(
        self,
        *,
        limit: int = 100,
        days: Optional[int] = None,
        model_keys: Optional[Sequence[str]] = None,
        task_type: Optional[str] = None,
        caller: Optional[str] = None,
        transport: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        self._ensure_schema()
        where_sql, params = self._build_where(
            days=days,
            model_keys=model_keys,
            task_type=task_type,
            caller=caller,
            transport=transport,
            now=now,
        )
        safe_limit = max(1, min(1000, int(limit or 100)))
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    f"""
                    SELECT
                        id, ts, day, model_key, model_name, transport, mode,
                        task_type, caller, success, duration_ms,
                        prompt_tokens, cached_tokens, reasoning_tokens, completion_tokens,
                        total_tokens, request_id, error
                    FROM llm_usage_events
                    {where_sql}
                    ORDER BY ts DESC, id DESC
                    LIMIT ?
                    """,
                    [*params, safe_limit],
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def query_dashboard_analytics(
        self,
        *,
        days: Optional[int] = 1,
        model_keys: Optional[Sequence[str]] = None,
        task_type: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Rich observability dataset powering the dark WebUI dashboard."""
        self._ensure_schema()
        ref_dt = now or datetime.now()
        ref_ts = ref_dt.timestamp()
        today_str = ref_dt.strftime("%Y-%m-%d")

        summary = self.query_summary(
            days=days,
            model_keys=model_keys,
            task_type=task_type,
            now=ref_dt,
        )
        where_sql, params = self._build_where(
            days=days,
            model_keys=model_keys,
            task_type=task_type,
            now=ref_dt,
        )
        today_where, today_params = self._build_where(
            days=1,
            model_keys=model_keys,
            task_type=task_type,
            now=ref_dt,
        )
        with self._lock:
            conn = self._connect()
            try:
                # 1. Rolling 30-minute RPM / TPM
                win_start = ref_ts - 1800.0
                rpm_where_parts = ["ts >= ?"]
                rpm_params: List[Any] = [win_start]
                if model_keys is not None:
                    cleaned = [str(k).strip() for k in model_keys if str(k).strip()]
                    if not cleaned:
                        rpm_where_parts.append("1 = 0")
                    else:
                        rpm_where_parts.append(
                            f"model_key IN ({','.join('?' for _ in cleaned)})"
                        )
                        rpm_params.extend(cleaned)
                if task_type and str(task_type).strip():
                    rpm_where_parts.append("task_type = ?")
                    rpm_params.append(str(task_type).strip())
                rpm_row = conn.execute(
                    f"""
                    SELECT
                        COUNT(*) AS calls_30m,
                        COALESCE(SUM(total_tokens), 0) AS tokens_30m
                    FROM llm_usage_events
                    WHERE {' AND '.join(rpm_where_parts)}
                    """,
                    rpm_params,
                ).fetchone()

                # 2. Token breakdown (uncached input / reasoning / cached / output) + zero-token count
                brk_row = conn.execute(
                    f"""
                    SELECT
                        COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                        COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
                        COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,
                        COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                        COALESCE(SUM(total_tokens), 0) AS total_tokens,
                        SUM(CASE WHEN total_tokens = 0 THEN 1 ELSE 0 END) AS zero_token_calls
                    FROM llm_usage_events
                    {where_sql}
                    """,
                    params,
                ).fetchone()

                # 3. Traffic trend (hourly when days == 1, daily otherwise)
                events_in_range = conn.execute(
                    f"""
                    SELECT ts, day, success, prompt_tokens, cached_tokens, completion_tokens, total_tokens
                    FROM llm_usage_events
                    {where_sql}
                    ORDER BY ts ASC
                    """,
                    params,
                ).fetchall()

                # 4. Today's 24h x 10-min health timeline matrix (144 cells)
                today_events = conn.execute(
                    f"""
                    SELECT ts, success, model_key, error
                    FROM llm_usage_events
                    {today_where}
                    """,
                    today_params,
                ).fetchall()

                # 5. Recent failed requests
                fail_clause = (
                    f"{where_sql} AND success = 0" if where_sql else "WHERE success = 0"
                )
                fail_rows = conn.execute(
                    f"""
                    SELECT id, ts, day, model_key, transport, task_type, caller, duration_ms, error
                    FROM llm_usage_events
                    {fail_clause}
                    ORDER BY ts DESC, id DESC
                    LIMIT 20
                    """,
                    params,
                ).fetchall()
            finally:
                conn.close()

        calls_30m = int((rpm_row["calls_30m"] if rpm_row else 0) or 0)
        tokens_30m = int((rpm_row["tokens_30m"] if rpm_row else 0) or 0)
        rpm_30m = round(calls_30m / 30.0, 2)
        tpm_30m = int(round(tokens_30m / 30.0))

        p_tok = int((brk_row["prompt_tokens"] if brk_row else 0) or 0)
        c_tok = int((brk_row["cached_tokens"] if brk_row else 0) or 0)
        r_tok = int((brk_row["reasoning_tokens"] if brk_row else 0) or 0)
        comp_tok = int((brk_row["completion_tokens"] if brk_row else 0) or 0)
        tot_tok = int((brk_row["total_tokens"] if brk_row else 0) or 0)
        uncached_input = max(0, p_tok - c_tok)
        visible_output = max(0, comp_tok - r_tok) if comp_tok >= r_tok else comp_tok
        breakdown_denom = max(1, uncached_input + c_tok + r_tok + visible_output)
        token_breakdown = {
            "total": tot_tok,
            "uncached_input": uncached_input,
            "reasoning": r_tok,
            "cached": c_tok,
            "output": visible_output,
            "ratios": {
                "uncached_input": round(uncached_input / breakdown_denom, 4),
                "reasoning": round(r_tok / breakdown_denom, 4),
                "cached": round(c_tok / breakdown_denom, 4),
                "output": round(visible_output / breakdown_denom, 4),
            },
        }

        # Build traffic trend
        traffic_series: List[Dict[str, Any]] = []
        if days == 1:
            hourly = {
                h: {"label": f"{h:02d}:00", "calls": 0, "tokens": 0, "cached": 0}
                for h in range(24)
            }
            for ev in events_in_range:
                try:
                    dt_ev = datetime.fromtimestamp(float(ev["ts"]))
                    slot = hourly[dt_ev.hour]
                    slot["calls"] += 1
                    slot["tokens"] += int(ev["total_tokens"] or 0)
                    slot["cached"] += int(ev["cached_tokens"] or 0)
                except Exception:
                    continue
            # Trim empty tail hours past current hour, keep clean window
            active_hours = [h for h, v in hourly.items() if v["calls"] > 0]
            if active_hours:
                lo = max(0, min(active_hours) - 1)
                hi = min(23, max(max(active_hours), ref_dt.hour))
                traffic_series = [hourly[h] for h in range(lo, hi + 1)]
            else:
                lo = max(0, ref_dt.hour - 5)
                traffic_series = [hourly[h] for h in range(lo, ref_dt.hour + 1)]
        else:
            for d_row in reversed(summary["by_day"]):
                traffic_series.append(
                    {
                        "label": str(d_row["day"])[5:],
                        "calls": int(d_row["calls"] or 0),
                        "tokens": int(d_row["total_tokens"] or 0),
                        "cached": int(d_row["cached_tokens"] or 0),
                    }
                )

        # Build 24h x 10-minute health timeline (row = 0..5 for :00..:50, col = 0..23 hour)
        grid_counts: Dict[Tuple[int, int], List[int]] = {}
        grid_models: Dict[Tuple[int, int], Dict[str, Dict[str, Any]]] = {}
        for ev in today_events:
            try:
                dt_ev = datetime.fromtimestamp(float(ev["ts"]))
                if dt_ev.strftime("%Y-%m-%d") != today_str:
                    continue
                key = (dt_ev.hour, dt_ev.minute // 10)
                pair = grid_counts.setdefault(key, [0, 0])
                mkey = str(ev["model_key"] or "unknown").strip() or "unknown"
                m_bucket = grid_models.setdefault(key, {}).setdefault(
                    mkey, {"model_key": mkey, "ok": 0, "fail": 0, "last_error": ""}
                )
                if int(ev["success"] or 0) == 1:
                    pair[0] += 1
                    m_bucket["ok"] += 1
                else:
                    pair[1] += 1
                    m_bucket["fail"] += 1
                    err_txt = str(ev["error"] or "").strip()
                    if err_txt:
                        m_bucket["last_error"] = err_txt[:180]
            except Exception:
                continue

        cur_hour = ref_dt.hour
        cur_slot = ref_dt.minute // 10
        timeline_cells: List[Dict[str, Any]] = []
        today_ok_total = 0
        today_fail_total = 0
        for slot_idx in range(6):
            for hour in range(24):
                ok_c, fail_c = grid_counts.get((hour, slot_idx), [0, 0])
                today_ok_total += ok_c
                today_fail_total += fail_c
                is_future = (hour > cur_hour) or (hour == cur_hour and slot_idx > cur_slot)
                if ok_c == 0 and fail_c == 0:
                    status = "future" if is_future else "empty"
                elif fail_c == 0:
                    status = "ok"
                elif ok_c == 0:
                    status = "fail"
                else:
                    status = "warn"
                raw_models = list(grid_models.get((hour, slot_idx), {}).values())
                raw_models.sort(
                    key=lambda m: (
                        -int(m["fail"]),
                        -(int(m["ok"]) + int(m["fail"])),
                        str(m["model_key"]),
                    )
                )
                timeline_cells.append(
                    {
                        "hour": hour,
                        "slot": slot_idx,
                        "time_label": f"{hour:02d}:{slot_idx * 10:02d}",
                        "ok": ok_c,
                        "fail": fail_c,
                        "total": ok_c + fail_c,
                        "status": status,
                        "models": raw_models,
                    }
                )

        today_tot = today_ok_total + today_fail_total
        return {
            "summary": summary,
            "kpi": {
                **summary["totals"],
                "rpm_30m": rpm_30m,
                "tpm_30m": tpm_30m,
                "calls_30m": calls_30m,
                "tokens_30m": tokens_30m,
                "zero_token_calls": int((brk_row["zero_token_calls"] if brk_row else 0) or 0),
            },
            "traffic_series": traffic_series,
            "health_timeline": {
                "day": today_str,
                "ok_total": today_ok_total,
                "fail_total": today_fail_total,
                "success_rate": (today_ok_total / today_tot) if today_tot else 1.0,
                "cells": timeline_cells,
            },
            "token_breakdown": token_breakdown,
            "recent_failures": [dict(r) for r in fail_rows],
        }

    def export_csv(
        self,
        out_path: Path | str,
        *,
        days: Optional[int] = None,
        model_keys: Optional[Sequence[str]] = None,
        task_type: Optional[str] = None,
    ) -> int:
        rows = self.query_recent(
            limit=1000,
            days=days,
            model_keys=model_keys,
            task_type=task_type,
        )
        fieldnames = [
            "day",
            "ts",
            "model_key",
            "model_name",
            "transport",
            "mode",
            "task_type",
            "caller",
            "success",
            "duration_ms",
            "prompt_tokens",
            "cached_tokens",
            "completion_tokens",
            "total_tokens",
            "request_id",
            "error",
        ]
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in fieldnames})
        return len(rows)

    def clear_usage(self, *, before_day: Optional[str] = None) -> int:
        self._ensure_schema()
        with self._lock:
            conn = self._connect()
            try:
                if before_day:
                    cur = conn.execute(
                        "DELETE FROM llm_usage_events WHERE day < ?", (str(before_day),)
                    )
                else:
                    cur = conn.execute("DELETE FROM llm_usage_events")
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()


_DEFAULT_USAGE_STORE: Optional[TokenUsageStore] = None
_STORE_LOCK = threading.Lock()


def get_token_usage_store() -> TokenUsageStore:
    global _DEFAULT_USAGE_STORE
    if _DEFAULT_USAGE_STORE is None:
        with _STORE_LOCK:
            if _DEFAULT_USAGE_STORE is None:
                _DEFAULT_USAGE_STORE = TokenUsageStore()
    return _DEFAULT_USAGE_STORE
