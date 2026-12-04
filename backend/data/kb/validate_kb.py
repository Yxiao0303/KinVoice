"""kb_v1 校验器：schema / 计数 / id / 禁用情境 / 核验日志 / manifest 一致性。

离线校验（默认）：
    python backend/data/kb/validate_kb.py
重新联网复核（把每个 url 重新抓一遍，逐条比对原文）：
    python backend/data/kb/validate_kb.py --refetch

退出码 0 = 全部通过；1 = 有硬错误。警告不计入退出码。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))

import fetch_text  # noqa: E402

KB_PATH = REPO / "backend/data/kb/kb_v1.jsonl"
MANIFEST_PATH = REPO / "backend/data/kb/manifest.json"
LOG_PATH = REPO / "docs/kb/verification_log.jsonl"

CATEGORIES = ("listening", "boundary", "conflict", "resource")
PREFIX = {"listening": "KB-LST", "boundary": "KB-BND", "conflict": "KB-CNF", "resource": "KB-RES"}
USE_FOR = {"listen", "clarify", "ground", "draft", "resource"}
AUTH = {"public_citation", "permission_needed", "internal_only"}
REVIEW = {"unreviewed", "source_verified", "expert_reviewed"}
TEXT_KINDS = {"quote", "paraphrase"}

ENTRY_FIELDS = {
    "id", "category", "title", "text", "text_kind", "source", "applies_to",
    "not_applicable_when", "forbidden_triggers", "topic_tags", "keywords",
    "use_for", "review_status", "reviewer", "reviewed_at", "version", "notes",
}
SOURCE_FIELDS = {
    "publisher", "title", "url", "published", "accessed", "locator", "license", "authorization",
}
LOG_FIELDS = {"entry_id", "url", "http_ok", "fetched_at", "locator", "quote_check"}


class Checker:
    def __init__(self, allow_partial: bool, refetch: bool) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.allow_partial = allow_partial
        self.refetch = refetch

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    # -- 单条 ---------------------------------------------------------------
    def check_entry(self, e: dict, lineno: int, seen_ids: set[str]) -> None:
        tag = f"L{lineno} {e.get('id', '?')}"
        extra = set(e) - ENTRY_FIELDS
        missing = ENTRY_FIELDS - set(e)
        if extra:
            self.err(f"{tag}: 多余字段 {sorted(extra)}")
        if missing:
            self.err(f"{tag}: 缺字段 {sorted(missing)}")
            return

        eid, cat = e["id"], e["category"]
        if cat not in CATEGORIES:
            self.err(f"{tag}: category 非法 {cat!r}")
        if eid in seen_ids:
            self.err(f"{tag}: id 重复")
        seen_ids.add(eid)
        if not re.fullmatch(r"KB-(LST|BND|CNF|RES)-\d{3}", eid):
            self.err(f"{tag}: id 格式不符 KB-XXX-000")
        elif not eid.startswith(PREFIX[cat]):
            self.err(f"{tag}: id 前缀与 category 不一致")

        if not isinstance(e["title"], str) or not e["title"].strip():
            self.err(f"{tag}: title 为空")
        if not isinstance(e["text"], str) or not e["text"].strip():
            self.err(f"{tag}: text 为空")
        elif len(e["text"]) > 300:
            self.err(f"{tag}: text 超过 300 字（{len(e['text'])}）")
        if e["text_kind"] not in TEXT_KINDS:
            self.err(f"{tag}: text_kind 非法")

        src = e["source"]
        if not isinstance(src, dict):
            self.err(f"{tag}: source 不是对象")
            return
        if set(src) != SOURCE_FIELDS:
            self.err(f"{tag}: source 字段不符（多 {sorted(set(src) - SOURCE_FIELDS)}，缺 {sorted(SOURCE_FIELDS - set(src))}）")
        url = src.get("url", "")
        if not str(url).startswith("https://"):
            self.err(f"{tag}: url 必须是 https://，实际 {url!r}")
        if src.get("authorization") not in AUTH:
            self.err(f"{tag}: authorization 非法 {src.get('authorization')!r}")
        if src.get("authorization") == "internal_only":
            self.warn(f"{tag}: internal_only 条目不得进入可引用集，需检索层过滤")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(src.get("accessed", ""))):
            self.err(f"{tag}: accessed 不是 YYYY-MM-DD")
        for k in ("publisher", "title", "locator", "license", "published"):
            if not isinstance(src.get(k), str) or not src[k].strip():
                self.err(f"{tag}: source.{k} 为空")

        fi = e["forbidden_triggers"]
        if not isinstance(fi, list) or not fi:
            self.err(f"{tag}: forbidden_triggers 必须是非空列表")
        else:
            for t in fi:
                if not isinstance(t, str) or not t.strip():
                    self.err(f"{tag}: forbidden_triggers 含空值/非字符串")
                elif t != t.lower():
                    self.warn(f"{tag}: trigger {t!r} 非小写（比对前统一小写化，建议保持小写）")

        if not isinstance(e["not_applicable_when"], list) or not e["not_applicable_when"]:
            self.err(f"{tag}: not_applicable_when 必须是非空列表")

        uf = e["use_for"]
        if not isinstance(uf, list) or not uf:
            self.err(f"{tag}: use_for 必须非空")
        elif not set(uf) <= USE_FOR:
            self.err(f"{tag}: use_for 含非法值 {sorted(set(uf) - USE_FOR)}")

        if e["review_status"] not in REVIEW:
            self.err(f"{tag}: review_status 非法")
        if not str(e["reviewer"]).strip() or not str(e["notes"]).strip():
            self.err(f"{tag}: reviewer/notes 为空")
        if e["version"] != 1:
            self.warn(f"{tag}: version={e['version']}")

        for k in ("applies_to", "topic_tags", "keywords"):
            if not isinstance(e[k], list):
                self.err(f"{tag}: {k} 必须是列表")


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{i} JSON 解析失败：{exc}") from exc
    return rows


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--allow-partial", action="store_true", help="样板阶段：跳过硬性 80/20 数量要求")
    ap.add_argument("--refetch", action="store_true", help="重新抓取每个 URL 并比对原文")
    args = ap.parse_args(argv)
    c = Checker(args.allow_partial, args.refetch)

    if not KB_PATH.exists():
        print(f"FAIL: 找不到 {KB_PATH}")
        return 1
    entries = load_jsonl(KB_PATH)
    seen_ids: set[str] = set()
    for i, e in enumerate(entries, 1):
        c.check_entry(e, i, seen_ids)

    # 计数
    counts = Counter(e.get("category") for e in entries)
    total = len(entries)
    print(f"entries={total} counts={dict(counts)}")
    if args.allow_partial:
        c.warn("--allow-partial：跳过总量 80–150 与四类各 ≥20 的硬性检查")
    else:
        if not 80 <= total <= 150:
            c.err(f"总量 {total} 不在 80–150")
        for cat in CATEGORIES:
            if counts.get(cat, 0) < 20:
                c.err(f"{cat} 只有 {counts.get(cat, 0)} 条，需 ≥20")

    expert = sum(1 for e in entries if e.get("review_status") == "expert_reviewed")
    if expert != 0:
        c.err(f"expert_reviewed 计数为 {expert}，本库要求为 0（无专家签字）")
    unreviewed = [e["id"] for e in entries if e.get("review_status") == "unreviewed"]
    if unreviewed:
        c.warn(f"未审阅条目 {len(unreviewed)} 条：{unreviewed[:5]}...")

    # 核验日志
    log_rows: list[dict] = []
    if not LOG_PATH.exists():
        c.err(f"找不到核验日志 {LOG_PATH}")
    else:
        log_rows = load_jsonl(LOG_PATH)
        for r in log_rows:
            if set(r) != LOG_FIELDS:
                c.err(f"日志行字段不符：{sorted(set(r) ^ LOG_FIELDS)}")
                break
        by_entry = {r["entry_id"]: r for r in log_rows}
        for e in entries:
            r = by_entry.get(e["id"])
            if not r:
                c.err(f"{e['id']}: 核验日志缺少记录")
                continue
            if not r["http_ok"]:
                c.err(f"{e['id']}: 日志 http_ok=false")
            if r["url"] and not str(r["url"]).startswith("https://"):
                c.err(f"{e['id']}: 日志 url 非 https")
            expect = "matched" if e["text_kind"] == "quote" else "paraphrase"
            if r["quote_check"] != expect:
                c.err(f"{e['id']}: quote_check={r['quote_check']!r} 与 text_kind={e['text_kind']} 不符")
            if r["locator"] != e["source"]["locator"]:
                c.warn(f"{e['id']}: 日志 locator 与条目 source.locator 不一致")
        if len(log_rows) != len(entries):
            c.err(f"日志行数 {len(log_rows)} 与条目数 {len(entries)} 不一致")

    # manifest 一致性
    if not MANIFEST_PATH.exists():
        c.err(f"找不到 {MANIFEST_PATH}")
    else:
        m = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if m.get("total_entries") != total:
            c.err(f"manifest.total_entries={m.get('total_entries')} 与实际 {total} 不一致")
        if m.get("counts") != {k: counts.get(k, 0) for k in CATEGORIES}:
            c.err(f"manifest.counts={m.get('counts')} 与实际 {dict(counts)} 不一致")
        rs = m.get("review_status_counts", {})
        if rs.get("expert_reviewed") != 0:
            c.err("manifest.expert_reviewed 不为 0")
        if rs.get("source_verified") != sum(1 for e in entries if e["review_status"] == "source_verified"):
            c.err("manifest.source_verified 计数与实际不一致")
        srcs = m.get("sources", [])
        urls_in_kb = {e["source"]["url"] for e in entries}
        urls_in_manifest = {s.get("url") for s in srcs}
        if urls_in_kb - urls_in_manifest:
            c.err(f"manifest 缺来源：{sorted(urls_in_kb - urls_in_manifest)}")
        if urls_in_manifest - urls_in_kb:
            c.warn(f"manifest 有未使用来源：{sorted(urls_in_manifest - urls_in_kb)}")
        s_entries = sum(s.get("entries", 0) for s in srcs)
        if s_entries != total:
            c.err(f"manifest 各来源条目数之和 {s_entries} ≠ 总数 {total}")

    # 重新抓取复核
    if args.refetch:
        cache: dict[str, str] = {}
        for e in entries:
            url = e["source"]["url"]
            if url not in cache:
                res = {}
                for _ in range(3):
                    res = fetch_text.fetch(url)
                    if res.get("status") == 200 and len(res.get("text") or "") > 200:
                        break
                ok = res.get("status") == 200 and len(res.get("text") or "") > 200
                print(f"[refetch] {res.get('status')} {len(res.get('text') or '')}ch {url}")
                if not ok:
                    c.err(f"{e['id']}: 重新抓取失败 {res.get('status')} {res.get('error')}")
                    cache[url] = ""
                    continue
                cache[url] = fetch_text.normalize(res["text"])
            page = cache[url]
            if not page:
                continue
            if not fetch_text.quote_matches(e["text"], page):
                c.err(f"{e['id']}: 重新抓取后原文比对失败")

    print()
    for w in c.warnings:
        print("WARN:", w)
    if c.errors:
        print()
        for err in c.errors:
            print("FAIL:", err)
        print(f"\n结果：失败（{len(c.errors)} 个错误，{len(c.warnings)} 个警告）")
        return 1
    print(f"\n结果：通过（0 个错误，{len(c.warnings)} 个警告）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
