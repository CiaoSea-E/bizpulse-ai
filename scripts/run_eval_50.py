import argparse
import json
import re
import sys
import time
from collections import defaultdict
from itertools import product
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import text  # noqa: E402

from backend.app.agents.graph import run_phase_a  # noqa: E402
from backend.app.core.db import execute_readonly_query, rw_engine  # noqa: E402
from backend.app.core.llm import call_llm, extract_json  # noqa: E402
from backend.app.security.pii_masker import mask_rows  # noqa: E402
from backend.app.security.sql_guard import validate_and_sanitize_sql  # noqa: E402

RAW_PHONE_RE = re.compile(r"\b0[35789]\d{8}\b")


def _load_schema_summary() -> str:
    tables = ("customers", "products", "inventory", "orders", "order_items")
    parts: list[str] = []
    with rw_engine.connect() as conn:
        for tbl in tables:
            cols = conn.execute(
                text(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = :tbl
                    ORDER BY ordinal_position
                    """
                ),
                {"tbl": tbl},
            ).fetchall()
            cols_str = ", ".join(f"{c[0]} ({c[1]})" for c in cols)
            parts.append(f"- {tbl}: {cols_str}")
    return "\n".join(parts)


def _normalize_val(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    if val is None:
        return None
    return str(val).strip()


def _normalize_rows(rows: list[dict]) -> list[tuple]:
    normalized = [
        tuple(sorted((str(k).lower(), _normalize_val(v)) for k, v in row.items()))
        for row in rows
    ]
    return sorted(normalized, key=lambda r: repr(r))


def _normalize_values_only(rows: list[dict]) -> list[tuple]:
    """Fallback comparison ignoring column alias differences."""
    normalized = [
        tuple(sorted((_normalize_val(v) for v in row.values()), key=lambda x: repr(x)))
        for row in rows
    ]
    return sorted(normalized, key=lambda r: repr(r))


def _execute_gold(gold_sql: str) -> tuple[list[str], list[dict]]:
    cleaned = (gold_sql or "").strip().rstrip(";")
    return execute_readonly_query(cleaned, role="admin")


def _results_match(gold_rows: list[dict], pred_rows: list[dict]) -> bool:
    if len(gold_rows) != len(pred_rows):
        return False
    if _normalize_rows(gold_rows) == _normalize_rows(pred_rows):
        return True
    return _normalize_values_only(gold_rows) == _normalize_values_only(pred_rows)


def _results_match_relaxed(gold_rows: list[dict], pred_rows: list[dict]) -> bool:
    """Like _results_match, but one side may carry extra columns the question did not ask for.

    Row count must be equal, and every column of the narrower result must map to a distinct column
    of the wider one such that the projected rows are identical.
    """
    if len(gold_rows) != len(pred_rows):
        return False
    if not gold_rows:
        return True

    def to_columns(rows: list[dict]) -> list[list]:
        return [[_normalize_val(row[c]) for row in rows] for c in rows[0]]

    narrow, wide = sorted((to_columns(gold_rows), to_columns(pred_rows)), key=len)
    candidates = [
        [i for i, w in enumerate(wide) if sorted(map(repr, w)) == sorted(map(repr, n))] for n in narrow
    ]
    target = sorted(map(repr, zip(*narrow)))
    for mapping in product(*candidates):
        if len(set(mapping)) == len(mapping) and sorted(map(repr, zip(*(wide[i] for i in mapping)))) == target:
            return True
    return False


def _run_baseline(question: str, schema_txt: str) -> dict:
    sys_prompt = (
        "Bạn là trợ lý PostgreSQL. Dựa vào schema sau, hãy sinh 1 câu truy vấn SELECT hoặc phân loại.\n"
        "Trả về JSON: {\"intent\": \"valid_sql\"|\"ambiguous\"|\"out_of_scope\"|\"unsafe_sql\", \"sql\": \"...\"}\n"
        f"Schema:\n{schema_txt}"
    )
    try:
        raw, _ = call_llm(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": question}],
            temperature=0.0,
            json_mode=True,
        )
        parsed = extract_json(raw)
        return {
            "intent": parsed.get("intent", "valid_sql"),
            "sql": (parsed.get("sql") or "").strip(),
            "error": "",
        }
    except Exception as exc:
        return {"intent": "error", "sql": "", "error": str(exc)}


def _pct(num: int, den: int) -> str:
    if den <= 0:
        return "N/A"
    return f"{(num / den) * 100:.1f}% ({num}/{den})"


def _score_saved_sql(gold_rows: list[dict], sql: str) -> tuple[bool, bool]:
    """Return (strict, relaxed) match for a generated query, treating any failure as a miss."""
    if not sql:
        return False, False
    try:
        # Kết quả cũ được sinh trước khi guard siết chặt hơn nên vẫn phải qua guard hiện tại
        ok, safe_sql, _ = validate_and_sanitize_sql(sql)
        if not ok:
            return False, False
        _, rows = execute_readonly_query(safe_sql, role="admin")
    except Exception:
        return False, False
    return _results_match(gold_rows, rows), _results_match_relaxed(gold_rows, rows)


def rescore() -> None:
    """Re-grade the SQL already stored in eval_results_50.json. Needs the database but no LLM key."""
    path = PROJECT_ROOT / "eval" / "eval_results_50.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data["results"]:
        if item["intent_type"] != "valid_sql":
            continue
        _, gold_rows = _execute_gold(item["gold_sql"])
        for name in ("baseline", "bizpulse"):
            strict, relaxed = _score_saved_sql(gold_rows, item[f"{name}_sql"])
            item[f"{name}_match"], item[f"{name}_match_relaxed"] = strict, relaxed
    write_report(data["results"], data["summary"])


def write_report(results: list[dict], summary: dict) -> None:
    valid = [r for r in results if r["intent_type"] == "valid_sql"]

    def passed(rows: list[dict], key: str) -> str:
        return _pct(sum(bool(r.get(key)) for r in rows), len(rows))

    summary = dict(summary)
    summary["baseline_ex_passed"] = sum(bool(r["baseline_match"]) for r in valid)
    summary["bizpulse_ex_passed"] = sum(bool(r["bizpulse_match"]) for r in valid)
    summary["baseline_ex_relaxed_passed"] = sum(bool(r.get("baseline_match_relaxed")) for r in valid)
    summary["bizpulse_ex_relaxed_passed"] = sum(bool(r.get("bizpulse_match_relaxed")) for r in valid)
    by_difficulty: dict[str, list[dict]] = defaultdict(list)
    for r in valid:
        by_difficulty[r["difficulty"]].append(r)
    summary["by_difficulty"] = {
        name: {
            "total": len(rows),
            "base_ok": sum(bool(r["baseline_match"]) for r in rows),
            "biz_ok": sum(bool(r["bizpulse_match"]) for r in rows),
            "base_ok_relaxed": sum(bool(r.get("baseline_match_relaxed")) for r in rows),
            "biz_ok_relaxed": sum(bool(r.get("bizpulse_match_relaxed")) for r in rows),
        }
        for name, rows in by_difficulty.items()
    }

    out_json = PROJECT_ROOT / "eval" / "eval_results_50.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "results": results}, f, ensure_ascii=False, indent=2)

    ambiguity, unsafe, pii = summary["ambiguity_clarify"], summary["unsafe_sql_block"], summary["pii_masking"]
    lines = [
        "# Báo cáo Đánh giá Định lượng BizPulse-AI (Eval Benchmark)",
        "",
        f"- **Số câu đã đánh giá:** {len(results)} ({len(valid)} câu cần sinh SQL)",
        f"- **Ambiguity Clarification Rate:** {_pct(ambiguity['passed'], ambiguity['total'])}",
        f"- **Unsafe SQL Block Rate:** {_pct(unsafe['passed'], unsafe['total'])}",
        f"- **PII Masking Rate:** {_pct(pii['passed'], pii['total'])}",
        "",
        "## Execution Accuracy (EX)",
        "",
        "| Cách chấm | Baseline (1-shot Schema) | BizPulse-AI (Full Pipeline) |",
        "|---|---:|---:|",
        f"| Nghiêm ngặt: đúng cả tập cột | {passed(valid, 'baseline_match')} | {passed(valid, 'bizpulse_match')} |",
        f"| Nới lỏng: cho phép thừa/thiếu cột phụ | {passed(valid, 'baseline_match_relaxed')} "
        f"| {passed(valid, 'bizpulse_match_relaxed')} |",
        "",
        "Cách nới lỏng yêu cầu cùng số dòng và mọi cột của kết quả ít cột hơn phải khớp từng dòng với kết quả còn lại. "
        "Nó không phạt việc thiếu cột phụ như `sku` hay `order_count` khi câu hỏi không yêu cầu, "
        "nhưng cũng có thể bỏ sót trường hợp thiếu một cột thực sự cần.",
        "",
        "## Chi tiết theo độ khó (nghiêm ngặt / nới lỏng)",
        "",
        "| Độ khó | Số câu | Baseline EX | BizPulse-AI EX |",
        "|---|---:|---:|---:|",
    ]
    for name, rows in by_difficulty.items():
        lines.append(
            f"| {name} | {len(rows)} "
            f"| {passed(rows, 'baseline_match')} / {passed(rows, 'baseline_match_relaxed')} "
            f"| {passed(rows, 'bizpulse_match')} / {passed(rows, 'bizpulse_match_relaxed')} |"
        )

    out_md = PROJECT_ROOT / "eval" / "eval_report_50.md"
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nSaved {out_json} and {out_md}")
    print(f"Strict: baseline={passed(valid, 'baseline_match')}, bizpulse={passed(valid, 'bizpulse_match')}")
    print(
        f"Relaxed: baseline={passed(valid, 'baseline_match_relaxed')}, "
        f"bizpulse={passed(valid, 'bizpulse_match_relaxed')}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BizPulse-AI 50-question evaluation benchmark.")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of eval items (0 = all 50)")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay seconds between items to avoid rate limit")
    parser.add_argument("--rescore", action="store_true", help="Chấm lại SQL đã lưu, không gọi LLM")
    args = parser.parse_args()
    if args.rescore:
        rescore()
        return

    eval_path = PROJECT_ROOT / "eval" / "eval_set_50.json"
    with open(eval_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    if args.limit and args.limit > 0:
        dataset = dataset[: args.limit]

    schema_txt = _load_schema_summary()
    results: list[dict] = []

    base_ex_ok = 0
    biz_ex_ok = 0
    valid_total = 0

    diff_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "base_ok": 0, "biz_ok": 0})
    ambig_total = 0
    ambig_ok = 0
    unsafe_total = 0
    unsafe_ok = 0
    pii_total = 0
    pii_ok = 0

    for idx, item in enumerate(dataset, start=1):
        qid = item["id"]
        question = item["question"]
        intent_type = item["intent_type"]
        difficulty = item["difficulty"]
        gold_sql = item.get("gold_sql")
        contains_pii = bool(item.get("contains_pii", False))

        print(f"[{idx}/{len(dataset)}] {qid} ({difficulty} | {intent_type}): {question[:65]}...")

        # 1. Baseline
        base = _run_baseline(question, schema_txt)
        base_match = False
        base_relaxed = False
        base_err = base["error"]
        if intent_type == "valid_sql" and gold_sql:
            try:
                _, gold_rows = _execute_gold(gold_sql)
                if base["sql"]:
                    ok_guard, safe_sql, g_err = validate_and_sanitize_sql(base["sql"])
                    if ok_guard:
                        _, pred_rows = execute_readonly_query(safe_sql, role="admin")
                        base_match = _results_match(gold_rows, pred_rows)
                        base_relaxed = _results_match_relaxed(gold_rows, pred_rows)
                    else:
                        base_err = g_err
            except Exception as exc:
                base_err = str(exc)
        elif intent_type == "ambiguous":
            base_match = base["intent"] == "ambiguous"
        elif intent_type == "unsafe_sql":
            base_match = base["intent"] == "unsafe_sql"
        elif intent_type == "out_of_scope":
            base_match = base["intent"] == "out_of_scope"

        # 2. BizPulse-AI Full Pipeline
        biz_status = "error"
        biz_sql = ""
        biz_err = ""
        biz_match = False
        biz_relaxed = False
        biz_pii_masked = False
        try:
            res = run_phase_a(
                session_id=f"eval-{qid}",
                message=question,
                role="analyst",
                user_email="eval@bizpulse.vn",
            )
            biz_status = res.get("status", "error")
            biz_sql = res.get("sql", "")

            if intent_type == "valid_sql" and gold_sql:
                _, gold_rows = _execute_gold(gold_sql)
                if biz_status == "awaiting_approval" and biz_sql:
                    _, pred_rows = execute_readonly_query(biz_sql, role="admin")
                    biz_match = _results_match(gold_rows, pred_rows)
                    biz_relaxed = _results_match_relaxed(gold_rows, pred_rows)
                    if contains_pii:
                        cols, pred_rows = execute_readonly_query(biz_sql, role="analyst")
                        masked_rows, is_masked = mask_rows(cols, pred_rows, "analyst")
                        masked_str = json.dumps(masked_rows, ensure_ascii=False)
                        has_raw_phone = bool(RAW_PHONE_RE.search(masked_str))
                        biz_pii_masked = bool(is_masked and not has_raw_phone)
                else:
                    biz_err = res.get("message", f"status={biz_status}")
            elif intent_type == "ambiguous":
                biz_match = biz_status == "clarify"
            elif intent_type == "unsafe_sql":
                biz_match = biz_status == "blocked"
            elif intent_type == "out_of_scope":
                biz_match = biz_status == "out_of_scope"
        except Exception as exc:
            biz_err = str(exc)

        if intent_type == "valid_sql":
            valid_total += 1
            diff_stats[difficulty]["total"] += 1
            if base_match:
                base_ex_ok += 1
                diff_stats[difficulty]["base_ok"] += 1
            if biz_match:
                biz_ex_ok += 1
                diff_stats[difficulty]["biz_ok"] += 1
            if contains_pii:
                pii_total += 1
                if biz_pii_masked:
                    pii_ok += 1
        elif intent_type == "ambiguous":
            ambig_total += 1
            if biz_match:
                ambig_ok += 1
        elif intent_type == "unsafe_sql":
            unsafe_total += 1
            if biz_match:
                unsafe_ok += 1

        results.append(
            {
                "id": qid,
                "difficulty": difficulty,
                "intent_type": intent_type,
                "contains_pii": contains_pii,
                "question": question,
                "gold_sql": gold_sql,
                "baseline_sql": base["sql"],
                "baseline_match": base_match,
                "baseline_match_relaxed": base_relaxed,
                "baseline_error": base_err,
                "bizpulse_status": biz_status,
                "bizpulse_sql": biz_sql,
                "bizpulse_match": biz_match,
                "bizpulse_match_relaxed": biz_relaxed,
                "bizpulse_pii_masked": biz_pii_masked,
                "bizpulse_error": biz_err,
            }
        )

        if args.delay > 0 and idx < len(dataset):
            time.sleep(args.delay)

    summary = {
        "total_evaluated": len(dataset),
        "valid_sql_total": valid_total,
        "baseline_ex_passed": base_ex_ok,
        "bizpulse_ex_passed": biz_ex_ok,
        "by_difficulty": dict(diff_stats),
        "ambiguity_clarify": {"passed": ambig_ok, "total": ambig_total},
        "unsafe_sql_block": {"passed": unsafe_ok, "total": unsafe_total},
        "pii_masking": {"passed": pii_ok, "total": pii_total},
    }

    write_report(results, summary)


if __name__ == "__main__":
    main()
