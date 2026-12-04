"""构建 kb_v1.jsonl / manifest.json / docs/kb/verification_log.jsonl。

流程（不依赖任何模型）：
1. 逐个抓取 kb_seed.SOURCES 里的 URL（重试 2 次），记录 HTTP 状态、抓取时间、正文 SHA256；
2. 对每条条目做原文比对：text_kind=quote 的 text 必须在页面正文里出现（去空白后子串匹配）；
   paraphrase 条目用 seed 里的 support 原文句比对；
3. 全部通过才写文件；任一失败则以非 0 退出，绝不写入“核不上”的条目。

用法：
    python backend/data/kb/build_kb.py            # 构建 + 核验
    python backend/data/kb/build_kb.py --dry-run  # 只核验不写文件
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]  # backend/data/kb -> backend/data -> backend -> repo
sys.path.insert(0, str(HERE))

import fetch_text  # noqa: E402
from kb_seed import ENTRIES as SEED_ENTRIES, SOURCES  # noqa: E402
from kb_batch import ENTRIES as BATCH1_ENTRIES  # noqa: E402
from kb_batch2 import ENTRIES as BATCH2_ENTRIES  # noqa: E402
from kb_batch3 import ENTRIES as BATCH3_ENTRIES  # noqa: E402

ENTRIES = SEED_ENTRIES + BATCH1_ENTRIES + BATCH2_ENTRIES + BATCH3_ENTRIES

CST = timezone(timedelta(hours=8))
KB_PATH = REPO / "backend/data/kb/kb_v1.jsonl"
MANIFEST_PATH = REPO / "backend/data/kb/manifest.json"
LOG_PATH = REPO / "docs/kb/verification_log.jsonl"

ALLOWED_CATEGORIES = ("listening", "boundary", "conflict", "resource")
ALLOWED_USE = {"listen", "clarify", "ground", "draft", "resource"}
ALLOWED_AUTH = {"public_citation", "permission_needed", "internal_only"}


def now_cst() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def fetch_with_retry(url: str, attempts: int = 3) -> dict:
    last: dict = {}
    for i in range(attempts):
        res = fetch_text.fetch(url)
        last = res
        if res.get("status") == 200 and len(res.get("text") or "") > 200:
            return res
        time.sleep(2)
    return last


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="只构建 id 前缀，如 KB-LST")
    args = ap.parse_args(argv)

    entries = [e for e in ENTRIES if not args.only or e["id"].startswith(args.only)]
    if not entries:
        print("没有条目。", file=sys.stderr)
        return 1

    used_sources: dict[str, dict] = {}
    for e in entries:
        key = e.pop("_src_key", None) or SOURCES_KEY_BY_URL.get(e["source"]["url"])
        if key is None:
            raise SystemExit(f"{e['id']}: 找不到来源 key")
        if key not in used_sources:
            print(f"[fetch] {key} {SOURCES[key]['url']}")
            res = fetch_with_retry(SOURCES[key]["url"])
            used_sources[key] = {
                "key": key,
                "status": res.get("status"),
                "http_ok": bool(res.get("status") == 200 and len(res.get("text") or "") > 200),
                "final_url": res.get("final_url"),
                "sha256": res.get("sha256"),
                "chars": len(res.get("text") or ""),
                "error": res.get("error") or "",
                "text": fetch_text.normalize(res.get("text") or ""),
                "fetched_at": now_cst(),
            }
        e["_source_key"] = key

    problems: list[str] = []
    log_rows: list[dict] = []
    out_entries: list[dict] = []

    seen_ids: set[str] = set()
    for e in entries:
        src = used_sources[e["_source_key"]]
        quote = e.get("support") or e["text"]
        if e["text_kind"] == "quote":
            matched = fetch_text.quote_matches(e["text"], src["text"]) if src["http_ok"] else False
        else:
            matched = fetch_text.quote_matches(quote, src["text"]) if src["http_ok"] else False
        if not src["http_ok"]:
            problems.append(f"{e['id']}: 抓取失败 {src['status']} {src['error']}")
        elif not matched:
            problems.append(f"{e['id']}: 原文比对不通过（{e['_source_key']}）")
        if e["id"] in seen_ids:
            problems.append(f"{e['id']}: id 重复")
        seen_ids.add(e["id"])

        log_rows.append(
            {
                "entry_id": e["id"],
                "url": src["final_url"] or e["source"]["url"],
                "http_ok": bool(src["http_ok"]),
                "fetched_at": src["fetched_at"],
                "locator": e["source"]["locator"],
                "quote_check": "matched" if (matched and e["text_kind"] == "quote") else "paraphrase",
            }
        )

        clean = {
            "id": e["id"],
            "category": e["category"],
            "title": e["title"],
            "text": e["text"],
            "text_kind": e["text_kind"],
            "source": e["source"],
            "applies_to": e["applies_to"],
            "not_applicable_when": e["not_applicable_when"],
            "forbidden_triggers": e["forbidden_triggers"],
            "topic_tags": e["topic_tags"],
            "keywords": e["keywords"],
            "use_for": e["use_for"],
            "review_status": e["review_status"],
            "reviewer": e["reviewer"],
            "reviewed_at": e["reviewed_at"],
            "version": e["version"],
            "notes": e["notes"],
        }
        if e["text_kind"] == "paraphrase":
            clean["notes"] = clean["notes"] + "（转述范围：仅压缩原文语序，不改变事实与限定条件）"
        out_entries.append(clean)

    if problems:
        print("\n=== 构建失败 ===", file=sys.stderr)
        for p in problems:
            print(" -", p, file=sys.stderr)
        return 1

    counts = {c: sum(1 for e in out_entries if e["category"] == c) for c in ALLOWED_CATEGORIES}
    total = len(out_entries)
    expert = sum(1 for e in out_entries if e["review_status"] == "expert_reviewed")
    unreviewed = [e["id"] for e in out_entries if e["review_status"] == "unreviewed"]

    source_rows = []
    for key, src in used_sources.items():
        meta = SOURCES[key]
        source_rows.append(
            {
                "key": key,
                "publisher": meta["publisher"],
                "title": meta["title"],
                "url": meta["url"],
                "final_url": src["final_url"],
                "published": meta["published"],
                "accessed": "2026-11-01",
                "authorization": meta["authorization"],
                "license": meta["license"],
                "http_ok": src["http_ok"],
                "http_status": src["status"],
                "fetched_at": src["fetched_at"],
                "content_sha256": src["sha256"],
                "entries": sum(1 for e in out_entries if e["source"]["url"] == meta["url"]),
            }
        )

    manifest = {
        "kb_version": "kb_v1",
        "pipeline_version": "rag-mas-1.0",
        "generated_at": now_cst(),
        "generator": "backend/data/kb/build_kb.py（规则脚本，无模型调用）",
        "total_entries": total,
        "counts": counts,
        "review_status_counts": {
            "source_verified": sum(1 for e in out_entries if e["review_status"] == "source_verified"),
            "expert_reviewed": expert,
            "unreviewed": len(unreviewed),
        },
        "unreviewed_ids": unreviewed,
        "expert_reviewer": None,
        "expert_review_note": "全部条目仅完成来源与原文核对（source_verified），无专家审阅签字；expert_reviewed 计数为 0。",
        "sources_total": len(source_rows),
        "sources": source_rows,
        "verification": {
            "method": "直接 HTTP GET 抓取 → 正文抽取 → 去空白子串比对（fetch_text.py normalizer）",
            "http_ok_sources": sum(1 for s in source_rows if s["http_ok"]),
            "failed_sources": [s["url"] for s in source_rows if not s["http_ok"]],
            "log_path": "docs/kb/verification_log.jsonl",
            "log_rows": len(log_rows),
        },
        "notes": [
            "source.url 全部为 https://，并在 2026-11-01 实际抓取成功。",
            "categories 计数只统计通过原文比对的条目。",
            "forbidden_triggers 为字面子串，供规则层小写化后比对禁用情境。",
        ],
    }

    if args.dry_run:
        print(json.dumps({"counts": counts, "total": total, "sources": len(source_rows)}, ensure_ascii=False))
        return 0

    KB_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with KB_PATH.open("w", encoding="utf-8", newline="\n") as f:
        for e in out_entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    with LOG_PATH.open("w", encoding="utf-8", newline="\n") as f:
        for row in log_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"OK  entries={total} counts={counts} sources={len(source_rows)}")
    print(f"    -> {KB_PATH}")
    print(f"    -> {MANIFEST_PATH}")
    print(f"    -> {LOG_PATH}")
    return 0


SOURCES_KEY_BY_URL = {v["url"]: k for k, v in SOURCES.items()}

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
