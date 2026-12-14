#!/usr/bin/env python3
"""Export anonymized Beta validation & startup telemetry metrics from Harmony Auralis.

Combines:
1. Cover Studio SQLite usage database (`.usage.db`): wallets, GPU usage & COGS,
   AI Piano Coach practice sessions, public shares, PayOS/VietQR revenue & refunds.
2. Optional Django Accounts SQLite database (`db.sqlite3`): registered & verified users.
3. Optional Google Form Beta survey CSV (`sus_1..sus_10`, `nps`, `wtp_choice`, `wtp_max_vnd`).

Zero third-party dependencies — runs inside the `studio` container, WSL, or local Python.
Never outputs raw user email addresses to preserve tester privacy.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VND_PER_USD = 25_500.0


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def _parse_number(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").replace(".", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def compute_sus_score(answers: list[float]) -> float:
    """Compute Brooke (1996) System Usability Scale score (0..100) from 10 items (1..5)."""
    if len(answers) != 10:
        raise ValueError("SUS requires exactly 10 item scores.")
    total = 0.0
    for idx, val in enumerate(answers, start=1):
        clamped = max(1.0, min(5.0, float(val)))
        total += (clamped - 1.0) if (idx % 2 == 1) else (5.0 - clamped)
    return round(total * 2.5, 2)


def sus_grade(score: float | None) -> str:
    if score is None:
        return "N/A"
    if score >= 80.3:
        return "A (Xuất sắc · Top 10%)"
    if score >= 68.0:
        return "B (Tốt · Trên chuẩn ngành 68)"
    if score >= 51.0:
        return "C (Trung bình · Cần tinh chỉnh UX)"
    return "D/F (Cần cải thiện gấp)"


def _open_metrics_db(sqlite_path: Path | None, database_url: str | None):
    """Open either a PostgreSQL URL (via cover_studio.db) or read-only SQLite file."""
    if database_url and database_url.strip():
        apps_dir = Path(__file__).resolve().parents[1] / "apps"
        import sys

        if str(apps_dir) not in sys.path:
            sys.path.insert(0, str(apps_dir))
        from cover_studio.db import Database

        db = Database(database_url=database_url.strip())
        return db, None

    if sqlite_path is None or not sqlite_path.is_file():
        raise FileNotFoundError(f"Usage DB not found: {sqlite_path}")
    conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return None, conn


def _conn_table_exists(conn: Any, table: str) -> bool:
    if hasattr(conn, "table_exists"):
        return bool(conn.table_exists(table))
    return _table_exists(conn, table)


def read_usage_metrics(usage_db: Path | None, *, database_url: str | None = None) -> dict[str, Any]:
    pg_db, raw_sq = _open_metrics_db(usage_db, database_url)

    def _collect(conn: Any) -> dict[str, Any]:
        data: dict[str, Any] = {
            "wallets": {"total": 0, "by_plan": {}, "total_credits_used": 0, "total_credits_balance": 0},
            "jobs": {
                "total": 0,
                "done": 0,
                "error": 0,
                "cancelled": 0,
                "success_rate_pct": 0.0,
                "total_gpu_sec": 0.0,
                "total_cogs_usd": 0.0,
                "total_cogs_vnd": 0,
                "credits_net_charged": 0,
                "avg_duration_tier": 1.0,
                "by_kind": {},
                "by_backend": {},
            },
            "practice": {
                "total_sessions": 0,
                "active_learners": 0,
                "total_practice_min": 0.0,
                "avg_score": None,
                "median_score": None,
                "avg_pitch_accuracy": None,
                "avg_timing_accuracy": None,
                "by_mode": {},
            },
            "shares": {"total_shares": 0, "total_views": 0, "by_difficulty": {}, "by_hand_size": {}},
            "billing": {
                "paid_orders": 0,
                "paying_users": 0,
                "gross_revenue_vnd": 0,
                "refunded_orders": 0,
                "refunded_vnd": 0,
                "net_revenue_vnd": 0,
                "gross_margin_pct": None,
                "by_kind": {},
            },
        }

        if _conn_table_exists(conn, "user_wallets"):
            rows = conn.execute("SELECT plan, credits_balance, credits_used FROM user_wallets").fetchall()
            plan_counts = Counter((r["plan"] or "free").lower() for r in rows)
            data["wallets"] = {
                "total": len(rows),
                "by_plan": dict(plan_counts),
                "total_credits_used": sum(int(r["credits_used"] or 0) for r in rows),
                "total_credits_balance": sum(int(r["credits_balance"] or 0) for r in rows),
            }

        if _conn_table_exists(conn, "gpu_usage_logs"):
            rows = conn.execute(
                """
                SELECT job_kind, compute_backend, status, credits_charged, credits_refunded,
                       duration_sec, duration_tier, estimated_cost_usd
                FROM gpu_usage_logs
                """
            ).fetchall()
            total = len(rows)
            done = sum(1 for r in rows if r["status"] == "done")
            err = sum(1 for r in rows if r["status"] == "error")
            cancelled = sum(1 for r in rows if r["status"] == "cancelled")
            finished = done + err
            total_sec = sum(float(r["duration_sec"] or 0.0) for r in rows)
            cogs_usd = sum(float(r["estimated_cost_usd"] or 0.0) for r in rows)
            net_cr = sum(int(r["credits_charged"] or 0) - int(r["credits_refunded"] or 0) for r in rows)
            tiers = [int(r["duration_tier"] or 1) for r in rows]
            by_kind = Counter(str(r["job_kind"] or "unknown") for r in rows)
            by_backend = Counter(str(r["compute_backend"] or "unknown") for r in rows)
            data["jobs"] = {
                "total": total,
                "done": done,
                "error": err,
                "cancelled": cancelled,
                "success_rate_pct": round((done / finished) * 100.0, 1) if finished else 0.0,
                "total_gpu_sec": round(total_sec, 1),
                "total_cogs_usd": round(cogs_usd, 4),
                "total_cogs_vnd": int(round(cogs_usd * VND_PER_USD)),
                "credits_net_charged": net_cr,
                "avg_duration_tier": round(statistics.mean(tiers), 2) if tiers else 1.0,
                "by_kind": dict(by_kind),
                "by_backend": dict(by_backend),
            }

        if _conn_table_exists(conn, "practice_sessions"):
            rows = conn.execute(
                """
                SELECT user_id, mode, score_total, pitch_accuracy, timing_accuracy, duration_sec
                FROM practice_sessions
                """
            ).fetchall()
            if rows:
                learners = {r["user_id"] for r in rows if r["user_id"] is not None}
                scores = [float(r["score_total"] or 0) for r in rows]
                pitches = [float(r["pitch_accuracy"] or 0) for r in rows]
                timings = [float(r["timing_accuracy"] or 0) for r in rows]
                total_min = sum(float(r["duration_sec"] or 0.0) for r in rows) / 60.0
                by_mode = Counter(str(r["mode"] or "wait") for r in rows)
                data["practice"] = {
                    "total_sessions": len(rows),
                    "active_learners": len(learners),
                    "total_practice_min": round(total_min, 1),
                    "avg_score": round(statistics.mean(scores), 1),
                    "median_score": round(statistics.median(scores), 1),
                    "avg_pitch_accuracy": round(statistics.mean(pitches), 1),
                    "avg_timing_accuracy": round(statistics.mean(timings), 1),
                    "by_mode": dict(by_mode),
                }

        if _conn_table_exists(conn, "public_shares"):
            rows = conn.execute(
                "SELECT difficulty_level, hand_size, views FROM public_shares"
            ).fetchall()
            data["shares"] = {
                "total_shares": len(rows),
                "total_views": sum(int(r["views"] or 0) for r in rows),
                "by_difficulty": dict(Counter(str(r["difficulty_level"] or "original") for r in rows)),
                "by_hand_size": dict(Counter(str(r["hand_size"] or "medium") for r in rows)),
            }

        if _conn_table_exists(conn, "payment_orders"):
            rows = conn.execute(
                "SELECT user_id, item_kind, amount_vnd, status FROM payment_orders"
            ).fetchall()
            paid = [r for r in rows if r["status"] in {"paid", "refunded"}]
            refunded = [r for r in rows if r["status"] == "refunded"]
            gross_vnd = sum(int(r["amount_vnd"] or 0) for r in paid)
            refunded_vnd = sum(int(r["amount_vnd"] or 0) for r in refunded)
            net_vnd = max(0, gross_vnd - refunded_vnd)
            paying_users = {r["user_id"] for r in paid if r["status"] == "paid"}
            by_kind = Counter(str(r["item_kind"] or "pack") for r in paid if r["status"] == "paid")
            cogs_vnd = int(data["jobs"]["total_cogs_vnd"])
            margin_pct = round(((net_vnd - cogs_vnd) / net_vnd) * 100.0, 1) if net_vnd > 0 else None
            data["billing"] = {
                "paid_orders": sum(1 for r in paid if r["status"] == "paid"),
                "paying_users": len(paying_users),
                "gross_revenue_vnd": gross_vnd,
                "refunded_orders": len(refunded),
                "refunded_vnd": refunded_vnd,
                "net_revenue_vnd": net_vnd,
                "gross_margin_pct": margin_pct,
                "by_kind": dict(by_kind),
            }

        return data

    if pg_db is not None:
        try:
            with pg_db.connect() as conn:
                return _collect(conn)
        finally:
            pg_db.close()

    assert raw_sq is not None
    try:
        return _collect(raw_sq)
    finally:
        raw_sq.close()


def read_accounts_metrics(
    accounts_db: Path | None,
    *,
    database_url: str | None = None,
) -> dict[str, Any] | None:
    if database_url and database_url.strip():
        pg_db, _ = _open_metrics_db(None, database_url)
        assert pg_db is not None
        try:
            with pg_db.connect() as conn:
                if conn.table_exists("account"):
                    total = int(conn.execute("SELECT COUNT(*) FROM account").fetchone()[0])
                    verified = None
                    if conn.table_exists("verify_account"):
                        verified = int(
                            conn.execute(
                                "SELECT COUNT(DISTINCT user_id) FROM verify_account WHERE UPPER(verify_status) = 'VERIFIED'"
                            ).fetchone()[0]
                        )
                    return {"total_accounts": total, "verified_accounts": verified}
            return None
        finally:
            pg_db.close()

    if accounts_db is None or not accounts_db.is_file():
        return None
    conn = sqlite3.connect(f"file:{accounts_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if _table_exists(conn, "account"):
            total = int(conn.execute("SELECT COUNT(*) FROM account").fetchone()[0])
            verified = None
            if _table_exists(conn, "verify_account"):
                verified = int(
                    conn.execute(
                        "SELECT COUNT(DISTINCT user_id) FROM verify_account WHERE UPPER(verify_status) = 'VERIFIED'"
                    ).fetchone()[0]
                )
            return {"total_accounts": total, "verified_accounts": verified}

        for table in ("accounts_account", "accounts_user", "accounts"):
            if _table_exists(conn, table):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                total = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                verified = None
                if "verify_status" in cols:
                    verified = int(
                        conn.execute(
                            f"SELECT COUNT(*) FROM {table} WHERE UPPER(verify_status) = 'VERIFIED'"
                        ).fetchone()[0]
                    )
                return {"total_accounts": total, "verified_accounts": verified}
        return None
    finally:
        conn.close()


def read_survey_metrics(survey_csv: Path | None) -> dict[str, Any] | None:
    if survey_csv is None or not survey_csv.is_file():
        return None
    with survey_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return None

    sus_scores: list[float] = []
    nps_scores: list[int] = []
    tasks_done: list[float] = []
    wtp_amounts: list[int] = []
    segments: Counter[str] = Counter()
    wtp_choices: Counter[str] = Counter()

    for row in rows:
        seg = (row.get("segment") or "Chưa phân loại").strip()
        segments[seg] += 1

        t_val = _parse_float(row.get("tasks_completed"))
        if t_val is not None:
            tasks_done.append(t_val)

        sus_vals = [_parse_float(row.get(f"sus_{i}")) for i in range(1, 11)]
        if all(v is not None for v in sus_vals):
            sus_scores.append(compute_sus_score([float(v) for v in sus_vals if v is not None]))

        nps_val = _parse_float(row.get("nps"))
        if nps_val is not None and 0 <= nps_val <= 10:
            nps_scores.append(int(round(nps_val)))

        choice = (row.get("wtp_choice") or "").strip()
        if choice:
            wtp_choices[choice] += 1

        wtp_num = _parse_number(row.get("wtp_max_vnd"))
        if wtp_num is not None and wtp_num >= 0:
            wtp_amounts.append(int(round(wtp_num)))

    promoters = sum(1 for n in nps_scores if n >= 9)
    passives = sum(1 for n in nps_scores if 7 <= n <= 8)
    detractors = sum(1 for n in nps_scores if n <= 6)
    nps_index = (
        round(((promoters - detractors) / len(nps_scores)) * 100.0, 1)
        if nps_scores
        else None
    )

    willing_count = sum(
        cnt
        for label, cnt in wtp_choices.items()
        if "miễn phí" not in label.lower() and "free" not in label.lower()
    )
    total_wtp_votes = sum(wtp_choices.values())

    avg_sus = round(statistics.mean(sus_scores), 1) if sus_scores else None
    return {
        "respondents": len(rows),
        "by_segment": dict(segments),
        "avg_tasks_completed": round(statistics.mean(tasks_done), 2) if tasks_done else None,
        "sus": {
            "count": len(sus_scores),
            "avg": avg_sus,
            "median": round(statistics.median(sus_scores), 1) if sus_scores else None,
            "min": round(min(sus_scores), 1) if sus_scores else None,
            "max": round(max(sus_scores), 1) if sus_scores else None,
            "grade": sus_grade(avg_sus),
        },
        "nps": {
            "count": len(nps_scores),
            "score": nps_index,
            "promoters": promoters,
            "passives": passives,
            "detractors": detractors,
        },
        "wtp": {
            "choices": dict(wtp_choices),
            "willing_to_pay_pct": round((willing_count / total_wtp_votes) * 100.0, 1)
            if total_wtp_votes
            else None,
            "median_max_vnd": int(round(statistics.median(wtp_amounts))) if wtp_amounts else None,
            "avg_max_vnd": int(round(statistics.mean(wtp_amounts))) if wtp_amounts else None,
        },
    }


def _fmt_vnd(amount: int) -> str:
    return f"{int(amount):,}".replace(",", ".") + " đ"


def render_markdown_report(payload: dict[str, Any]) -> str:
    usage = payload["usage"]
    accounts = payload.get("accounts")
    survey = payload.get("survey")
    ts = payload["generated_at"]

    lines: list[str] = [
        "# Báo cáo Số liệu Kiểm chứng Thực tế (Beta Telemetry Snapshot)",
        f"*(Xuất tự động ngày {ts} · Đã ẩn danh hoàn toàn thông tin cá nhân người thử nghiệm)*",
        "",
        "## 1. Dữ liệu Hành vi Hệ thống (Từ Cơ sở dữ liệu Thực tế)",
        "",
        "| Nhóm chỉ số | Chỉ tiêu | Giá trị thực tế |",
        "| :--- | :--- | :---: |",
    ]

    if accounts:
        lines.append(f"| **Tài khoản** | Tổng tài khoản đăng ký | {accounts['total_accounts']} |")
        if accounts.get("verified_accounts") is not None:
            lines.append(f"| **Tài khoản** | Tài khoản đã xác thực OTP | {accounts['verified_accounts']} |")

    w = usage["wallets"]
    j = usage["jobs"]
    p = usage["practice"]
    s = usage["shares"]
    b = usage["billing"]

    margin_text = (
        f"{b['gross_margin_pct']}%"
        if b["gross_margin_pct"] is not None
        else "Chưa phát sinh doanh thu thật"
    )
    lines.extend(
        [
            f"| **Ví & Gói** | Tổng số ví hoạt động | {w['total']} (`{json.dumps(w['by_plan'], ensure_ascii=False)}`) |",
            f"| **Ví & Gói** | Tổng credit đã sử dụng | {w['total_credits_used']} credit |",
            f"| **Xử lý AI / GPU** | Tổng tác vụ AI (Hoàn tất / Lỗi / Hủy) | {j['total']} ({j['done']} / {j['error']} / {j['cancelled']} · Tỷ lệ đạt {j['success_rate_pct']}%) |",
            f"| **Xử lý AI / GPU** | Tổng thời gian GPU & COGS thực tế | {j['total_gpu_sec']}s · `${j['total_cogs_usd']:.4f}` (~{_fmt_vnd(j['total_cogs_vnd'])}) |",
            f"| **Luyện đàn 88 phím** | Tổng phiên `AI Piano Coach` | {p['total_sessions']} phiên ({p['active_learners']} người luyện · {p['total_practice_min']} phút) |",
            f"| **Luyện đàn 88 phím** | Điểm trung bình / Trung vị | {p['avg_score'] if p['avg_score'] is not None else '—'} / {p['median_score'] if p['median_score'] is not None else '—'} (Cao độ: {p['avg_pitch_accuracy'] if p['avg_pitch_accuracy'] is not None else '—'}% · Nhịp: {p['avg_timing_accuracy'] if p['avg_timing_accuracy'] is not None else '—'}%) |",
            f"| **Lan truyền (Viral)** | Liên kết chia sẻ công khai & Lượt xem | {s['total_shares']} liên kết · {s['total_views']} lượt mở |",
            f"| **Thanh toán (PayOS)** | Đơn thanh toán thành công / Khách trả phí | {b['paid_orders']} đơn · {b['paying_users']} khách |",
            f"| **Thanh toán (PayOS)** | Doanh thu ròng (sau hoàn tiền) | {_fmt_vnd(b['net_revenue_vnd'])} (Hoàn tiền: {_fmt_vnd(b['refunded_vnd'])}) |",
            f"| **Unit Economics** | Biên lợi nhuận gộp thực đo | {margin_text} |",
            "",
        ]
    )

    if survey:
        sus = survey["sus"]
        nps = survey["nps"]
        wtp = survey["wtp"]
        lines.extend(
            [
                "## 2. Kết quả Khảo sát Người dùng Beta (SUS · NPS · WTP)",
                "",
                "| Chỉ tiêu khảo sát | Kết quả đo được |",
                "| :--- | :---: |",
                f"| Tổng số người hoàn thành khảo sát | **{survey['respondents']}** (`{json.dumps(survey['by_segment'], ensure_ascii=False)}`) |",
                f"| Số nhiệm vụ hoàn thành trung bình (/5) | **{survey['avg_tasks_completed'] if survey['avg_tasks_completed'] is not None else '—'}** |",
                f"| **Điểm Khả dụng SUS (Chuẩn ≥ 68)** | **{sus['avg']}** (Trung vị {sus['median']} · Min {sus['min']} / Max {sus['max']}) — {sus['grade']} |",
                f"| **Net Promoter Score (NPS)** | **{nps['score']}** (Promoters: {nps['promoters']} · Passives: {nps['passives']} · Detractors: {nps['detractors']}) |",
                f"| **Tỷ lệ sẵn sàng trả tiền (WTP)** | **{wtp['willing_to_pay_pct']}%** (`{json.dumps(wtp['choices'], ensure_ascii=False)}`) |",
                f"| Mức giá sẵn sàng trả trung vị / trung bình | {_fmt_vnd(wtp['median_max_vnd']) if wtp['median_max_vnd'] is not None else '—'} / {_fmt_vnd(wtp['avg_max_vnd']) if wtp['avg_max_vnd'] is not None else '—'} |",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## 2. Kết quả Khảo sát Người dùng Beta (SUS · NPS · WTP)",
                "",
                "_Chưa đính kèm file `--survey-csv`. Sau khi thu thập đủ 15–30 phản hồi Google Form theo mẫu trong `docs/startup/04-beta-validation-kit.md`, chạy lại script kèm `--survey-csv` để tự động tổng hợp điểm SUS, NPS và WTP._",
                "",
            ]
        )

    return "\n".join(lines)


def build_report(
    usage_db: Path | None = None,
    accounts_db: Path | None = None,
    survey_csv: Path | None = None,
    *,
    database_url: str | None = None,
) -> tuple[dict[str, Any], str]:
    payload: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "usage": read_usage_metrics(usage_db, database_url=database_url),
        "accounts": read_accounts_metrics(accounts_db, database_url=database_url),
        "survey": read_survey_metrics(survey_csv),
    }
    return payload, render_markdown_report(payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export anonymized Harmony Auralis Beta validation report.")
    parser.add_argument("--usage-db", default=None, type=Path, help="Path to Cover Studio .usage.db SQLite file")
    parser.add_argument("--accounts-db", default=None, type=Path, help="Optional path to Django db.sqlite3")
    parser.add_argument("--database-url", default=None, help="Optional unified PostgreSQL DATABASE_URL (replaces SQLite paths)")
    parser.add_argument("--survey-csv", default=None, type=Path, help="Optional path to Google Form survey CSV")
    parser.add_argument("--out-md", default=None, type=Path, help="Optional Markdown report output path")
    parser.add_argument("--out-json", default=None, type=Path, help="Optional JSON report output path")
    args = parser.parse_args()

    if not args.database_url and args.usage_db is None:
        parser.error("Provide either --usage-db or --database-url.")

    payload, markdown = build_report(
        usage_db=args.usage_db,
        accounts_db=args.accounts_db,
        survey_csv=args.survey_csv,
        database_url=args.database_url,
    )

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(markdown, encoding="utf-8")
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
