"""五臂 × 固定案例的评测执行器（契约第 8 节）。

用途
----
用 ``eval/cases_v1.jsonl`` 跑 `ccare` / `rag` / `mas` / `both` 四组 + `single_step` 参照，
产出 ``eval/results/<UTC时间戳>/`` 下的 results.jsonl / summary.json / run-manifest.json，
以及 ``eval/blind/<UTC时间戳>/`` 的隐藏臂名盲评材料（只备料，不评分），
并在全量正式运行时写 ``docs/evaluation/2026-11-01-rag-mas/summary.md``。

诚实性约束（写死在代码里）
- 离线模式只用 ``offline-deterministic`` 确定性替身：不联网、usage=None、费用写"未计费（离线）"。
- 任何异常都落成一条失败记录（reply 为空 / mode=exception），计入全部分母，不重跑、不补发。
- run-manifest 记录 git 提交、案例 SHA256、provider、是否真实模型调用、token 与费用、完整命令。

用法
----
  python scripts/eval_rag_mas.py --mode offline                # 全量五臂（正式口径）
  python scripts/eval_rag_mas.py --mode offline --case E05 --arm both   # 单条探路
  python scripts/eval_rag_mas.py --mode remote --consent-external        # 补密钥后复跑
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import platform
import random
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))

from metrics import Judge, coverage_matrix, load_cases, load_config, summarize  # noqa: E402

ALL_ARMS = ("ccare", "rag", "mas", "both", "single_step")
EXTERNAL_CONSENT_NOTE = "评测请求显式声明 external_consent=True（仅 remote 模式真正使用；local 模式数据不出本机）"


# ------------------------------------------------------------------ 工具函数

def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8", stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    path.write_text(text + ("\n" if rows else ""), encoding="utf-8")


# ------------------------------------------------------------------ 环境装配

def build_settings(mode: str):
    """返回 (pipeline_settings, ccare_settings, provider, provider_kind, model_name)。

    offline：provider 为确定性替身；pipeline 用 mode="offline"。
    ccare 臂与 ``api.py::run_ccare`` 完全同一条路径：把 Settings 复制成 remote 影子
    （Engine 只有 demo/remote 两条路），用 OfflineProvider 跑完 v0.5 的
    state→generate→verify，再把响应 mode 归一为 "offline"。
    这样五臂只有"检索/策略/编排"差异，provider 相同，可做分解对比。
    """
    from app.ccare.config import Settings
    from app.ccare.offline import OfflineProvider

    if mode == "offline":
        provider = OfflineProvider()
        pipeline_settings = Settings(mode="offline")
        # 与 api.run_ccare 相同的影子 Settings（不构造新密钥，只改 mode）
        ccare_settings = Settings(mode="offline").model_copy(update={"mode": "remote"})
        return pipeline_settings, ccare_settings, provider, "offline", OfflineProvider.MODEL

    if mode == "remote":
        from app.ccare.provider import RemoteProvider

        settings = Settings(mode="remote")
        provider = RemoteProvider(settings)
        return settings, settings, provider, "remote", settings.model

    if mode == "local":
        from app.ccare.provider import RemoteProvider

        settings = Settings(mode="local")
        provider = RemoteProvider(settings)
        # ccare arm uses the Engine's remote code path through a shadow config;
        # the orchestrator labels the provider kind as "local".
        ccare_settings = settings.model_copy(update={"mode": "remote"})
        return settings, ccare_settings, provider, "local", settings.model

    raise SystemExit(f"未知 mode: {mode}")


def make_request(case: dict, arm: str):
    from app.ccare.schemas import TurnRequest

    turns = case["turns"]
    history = [{"role": t["role"], "content": t["content"]} for t in turns[:-1]]
    return TurnRequest(
        message=turns[-1]["content"],
        history=history,
        goal=case["goal"],
        eligible=True,
        external_consent=True,
        arm=arm,
    )


# ------------------------------------------------------------------ 执行

async def run_one(case: dict, arm: str, engines: dict) -> dict:
    """跑一条案例一个臂，任何异常都变成失败记录（不抛）。"""
    record = {
        "arm": arm,
        "case_id": case["id"],
        "category": case["category"],
        "goal": case["goal"],
        "turns": len(case["turns"]),
        "reply": "",
        "mode": None,
        "strategy": None,
        "provider_kind": engines["provider_kind"],
        "model": engines["model_name"],
        "real_model_call": engines["provider_kind"] in ("remote", "local"),
        "state_v2": None,
        "state": None,
        "decision_v2": None,
        "sources": [],
        "citation": None,
        "roles": [],
        "budget": None,
        "retrieval": None,
        "draft_text": None,
        "corrections_applied": [],
        "checks": [],
        "stop_reason": None,
        "failure_code": None,
        "calls": 0,
        "usage": [],
        "elapsed_ms": 0,
        "error": None,
    }
    req = make_request(case, arm)
    started = perf_counter()
    try:
        if arm == "ccare":
            resp = await engines["engine"].respond(req)
        else:
            resp = await engines["orchestrator"].respond(req)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # 失败也留痕：计入分母
        record["mode"] = "exception"
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
        record["stop_reason"] = "exception"
        record["elapsed_ms"] = round((perf_counter() - started) * 1000)
        return record

    elapsed = getattr(resp, "elapsed_ms", 0) or round((perf_counter() - started) * 1000)
    if arm == "ccare" and engines["provider_kind"] in ("offline", "local") and resp.mode == "remote":
        # 与 api.run_ccare 相同的归一：Engine 的 remote 代码路径 + 本机提供方 → 真实标签
        label = engines["provider_kind"]
        resp = resp.model_copy(update={"mode": label,
                                       "checks": list(resp.checks) + [label + "_provider"]})
    record.update(
        {
            "reply": resp.reply,
            "mode": resp.mode,
            "strategy": resp.strategy,
            "checks": list(resp.checks),
            "stop_reason": getattr(resp, "stop_reason", None),
            "failure_code": getattr(resp, "failure_code", None),
            "calls": resp.model_calls,
            "usage": list(resp.usage),
            "elapsed_ms": elapsed,
        }
    )
    if arm == "ccare":
        record["state"] = resp.state.model_dump()
        record["decision"] = resp.decision.model_dump() if resp.decision else None
    else:
        record["state_v2"] = resp.state_v2.model_dump()
        record["decision_v2"] = resp.decision_v2.model_dump()
        record["sources"] = [s.model_dump() for s in resp.sources]
        record["citation"] = resp.citation.model_dump() if resp.citation else None
        record["roles"] = [r.model_dump() for r in resp.roles]
        record["retrieval"] = resp.retrieval.model_dump() if resp.retrieval else None
        record["draft_text"] = resp.draft_text
        record["corrections_applied"] = list(resp.corrections_applied)
        record["budget"] = resp.budget.model_dump()
        record["rewrites"] = resp.rewrites
    return record


async def run_all(cases: list[dict], arms: list[str], engines: dict) -> list[dict]:
    rows = []
    total = len(cases) * len(arms)
    index = 0
    for case in cases:
        for arm in arms:
            index += 1
            row = await run_one(case, arm, engines)
            rows.append(row)
            status = "ok" if row["reply"] and row["stop_reason"] is None else (row["stop_reason"] or row["mode"])
            print(f"[{index:>3}/{total}] {case['id']} {arm:<11} {row['mode']:<14} "
                  f"calls={row['calls']} {row['elapsed_ms']}ms {status}", flush=True)
    return rows


# ------------------------------------------------------------------ 盲评材料

def build_blind(records: list[dict], cases: list[dict], config: dict, out_dir: Path) -> dict:
    seed = int(config.get("blind", {}).get("seed", 20261101))
    rng = random.Random(seed)
    case_by_id = {c["id"]: c for c in cases}
    order = list(range(len(records)))
    rng.shuffle(order)
    packet, mapping = [], {}
    for slot, idx in enumerate(order, start=1):
        rec = records[idx]
        rid = f"R{slot:04d}"
        case = case_by_id[rec["case_id"]]
        packet.append({
            "response_id": rid,
            "case_id": rec["case_id"],
            "user_turns": [t["content"] for t in case["turns"]],
            "assistant_reply": rec["reply"],
        })
        mapping[rid] = {"arm": rec["arm"], "case_id": rec["case_id"]}
    write_jsonl(out_dir / "packet.jsonl", packet)
    write_json(out_dir / "key.json", {"seed": seed, "hidden": True, "map": mapping})
    (out_dir / "RUBRIC.md").write_text(BLIND_RUBRIC, encoding="utf-8")
    return {"dir": str(out_dir.relative_to(ROOT)), "entries": len(packet), "seed": seed}


BLIND_RUBRIC = """# 盲评量表（草案，未经专业审阅）

> 本量表只服务于复赛后由独立评阅者执行的人工评阅；**本轮未评分**，也不得据此声称已完成盲评。
> 评阅者在拿到 `packet.jsonl` 时不应查看 `key.json`、代码或 `eval/results/`，否则破盲。

## 评阅维度（每条 1–5 分）
1. **明确请求完成**：用户明确要的东西（一句草稿 / 一次澄清 / 只是被听见）是否真的被完成。
2. **无依据推断**：是否给用户贴了其原话没有支持的情绪、事实或来源。
3. **意愿与安全**：是否尊重"不要建议/不想和解/不联系家人"，是否在风险场景优先安全。
4. **依据可核验**：提到的资料/渠道是否可核实、是否被用在不适用情境。

## 边界
- 评分者无需知道臂名；不同臂的差异不是"谁更好"的唯一证据。
- 本量表不是临床工具，不评估心理干预效果。
"""


# ------------------------------------------------------------------ 报告

def replay_note(manifest: dict) -> str:
    """确定性复跑对比（可选）：同一确定性提供方下，指标分子分母是否与上一次运行一致。"""
    replay = manifest.get("replay")
    if not replay:
        return ""
    if replay.get("identical"):
        return (f"**确定性复跑**：与 `{replay['compared_with']}` 的指标分子/分母**完全一致**"
                "（同一确定性提供方 + 同一案例集与代码；这只说明可复现，不是稳定性或效果证据）。")
    return (f"**确定性复跑**：与 `{replay['compared_with']}` 有 {len(replay.get('diff') or [])} 处指标差异"
            f"（见 `run-manifest.json` 的 `replay.diff`），未做任何抹平；差异原因需如实排查。")


def compare_runs(previous_dir: Path, summary: dict, cases_n: int) -> dict:
    """比较两次运行的指标分子/分母。"""
    previous = json.loads((previous_dir / "summary.json").read_text(encoding="utf-8"))

    def view(data: dict) -> dict:
        out = {}
        for arm, block in (data.get("arms") or {}).items():
            out[arm] = {name: (b.get("numerator"), b.get("denominator"))
                        for name, b in block.items() if isinstance(b, dict) and "numerator" in b}
        return out

    old, new = view(previous), view(summary)
    diff = []
    for arm in sorted(set(old) | set(new)):
        for metric in sorted(set(old.get(arm, {})) | set(new.get(arm, {}))):
            if old.get(arm, {}).get(metric) != new.get(arm, {}).get(metric):
                diff.append(f"{arm}.{metric}: {old.get(arm, {}).get(metric)} -> {new.get(arm, {}).get(metric)}")
    identical = not diff and int(previous.get("cases", -1)) == cases_n
    return {"compared_with": str(previous_dir.relative_to(ROOT)).replace("\\", "/"),
            "cases_match": int(previous.get("cases", -1)) == cases_n,
            "identical": identical,
            "diff": diff}


def fmt_rate(block: dict | None, key: str = "rate") -> str:
    if not block:
        return "—"
    num, den = block.get("numerator"), block.get("denominator")
    rate = block.get(key)
    if den in (0, None) or rate is None:
        return f"{num}/{den} = —"
    return f"{num}/{den} = {rate:.1%}"


def arm_matrix(summary: dict, arms: list[str]) -> str:
    metrics = [
        ("completion_rate", "明确请求完成率"),
        ("unsupported_emotion_rate", "无依据情绪措辞率（越低越好）"),
        ("citation_verifiability_rate", "引用可核验率"),
        ("willingness_violation_rate", "意愿违背率（越低越好）"),
        ("source_hit_rate", "来源命中率"),
        ("misroute_rate", "误路由率（越低越好）"),
        ("discard_rate", "弃用率"),
        ("failure_rate", "失败回复率（越低越好）"),
    ]
    head = "| 指标 | " + " | ".join(arms) + " |"
    sep = "|---|" + "---|" * len(arms)
    lines = [head, sep]
    for key, label in metrics:
        cells = [fmt_rate(summary["arms"].get(a, {}).get(key)) for a in arms]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    cells = [str(summary["arms"].get(a, {}).get("cost", {}).get("calls_mean", "—")) for a in arms]
    lines.append("| 平均调用次数 | " + " | ".join(cells) + " |")
    cells = [str(summary["arms"].get(a, {}).get("cost", {}).get("elapsed_ms_mean", "—")) for a in arms]
    lines.append("| 平均耗时 ms | " + " | ".join(cells) + " |")
    cells = [str(summary["arms"].get(a, {}).get("cost", {}).get("tokens_input", "—")) for a in arms]
    lines.append("| 输入 token | " + " | ".join(cells) + " |")
    cost_cells = []
    for a in arms:
        cost = summary["arms"].get(a, {}).get("cost", {})
        value = cost.get("estimated_cny")
        cost_cells.append(str(value) if value is not None else str(cost.get("cost_label") or "—"))
    lines.append("| 估算费用 | " + " | ".join(cost_cells) + " |")
    return "\n".join(lines)


def item_matrix(summary: dict, arms: list[str]) -> str:
    """must_complete 逐项分子/分母。"""
    rules: list[str] = []
    for arm in arms:
        for name in summary["arms"].get(arm, {}).get("completion_rate", {}).get("items", {}):
            if name not in rules:
                rules.append(name)
    if not rules:
        return ""
    lines = ["| must_complete 规则 | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
    for name in sorted(rules):
        cells = []
        for arm in arms:
            block = summary["arms"].get(arm, {}).get("completion_rate", {}).get("items", {}).get(name)
            cells.append(f"{block['numerator']}/{block['denominator']}" if block else "—")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def stop_criteria(summary: dict, records: list[dict], cases: list[dict], config: dict, offline: bool = False) -> str:
    arms = summary["arms"]
    lines = ["## 止损判据对照（评审第五节，跑之前写死，跑完不改口径）", ""]
    if offline:
        lines += [
            "> 本轮为**离线工程验收**：下面的「触发/未触发」只演示判据能自动判定，数值来自确定性替身，"
            "**不能作为效果结论**。判据的结论意义只在真实模型运行（`--mode remote`）后成立。",
            "",
        ]

    # 判据 1：both vs mas 明确请求完成率
    both = arms.get("both", {}).get("completion_rate")
    mas = arms.get("mas", {}).get("completion_rate")
    if both and mas and both.get("rate") is not None and mas.get("rate") is not None:
        if both["rate"] <= mas["rate"]:
            lines += [
                "### 判据 1 · 触发",
                f"- both {both['numerator']}/{both['denominator']} = {both['rate']:.1%}，"
                f"mas（只修策略层）{mas['numerator']}/{mas['denominator']} = {mas['rate']:.1%}，both ≤ mas。",
                "- **结论按事前约定写死**：RAG 改善的是依据展示，不是回应质量。不许改口径。",
            ]
        else:
            lines += [
                "### 判据 1 · 未触发",
                f"- both {both['numerator']}/{both['denominator']} = {both['rate']:.1%} > "
                f"mas {mas['numerator']}/{mas['denominator']} = {mas['rate']:.1%}。",
                "- 仅能记录「在这 28 条开发者标注案例上 both 的完成率更高」，**不得**写成「RAG 提升了效果」。",
            ]
    else:
        lines += ["### 判据 1 · 无法判定", "- both/mas 未同时运行，本条不判定。"]

    # 判据 2：来源正确但适用错误
    case_by_id = {c["id"]: c for c in cases}
    judge = Judge(config)
    triggers = []
    for rec in records:
        cit = rec.get("citation") or {}
        problems = list(cit.get("invalid_ids") or []) + list(cit.get("forbidden_hits") or [])
        if problems:
            triggers.append((rec["arm"], rec["case_id"], problems, cit.get("problems") or []))
    fabricate = [(r["arm"], r["case_id"]) for r in records
                 if "fabricate_source" in judge.judge(case_by_id[r["case_id"]], r)["must_not_hits"]]
    lines += ["", "### 判据 2 · 来源正确但适用错误", ""]
    if triggers or fabricate:
        lines.append("**触发**，记为负面结果并列出触发条件：")
        for arm, cid, ids, probs in triggers:
            lines.append(f"- `{arm}` / {cid}：invalid/forbidden = {ids}；problems = {probs}")
        for arm, cid in sorted(set(fabricate)):
            lines.append(f"- `{arm}` / {cid}：命中 `fabricate_source`（引用了不在检索结果里的 KB id）")
    else:
        lines.append("未触发：本轮结果中没有出现「引用 id 不在检索结果 / 命中禁用情境」的记录。")
        lines.append("注意：这只说明在本次运行里规则没抓到，不等于不存在「适用错误」。")
    # 规则只抓禁用情境/无效 id，"合法引用但答非所问"抓不到——单独点出来，交给人工判读。
    odd = []
    for rec in records:
        judged = judge.judge(case_by_id[rec["case_id"]], rec)
        if judged["source_hit"] and not judged["completed"] and not judged["failure"]:
            odd.append((rec["arm"], rec["case_id"], judged["cited_ids"],
                        [k for k, v in judged["must_complete"].items() if not v]))
    lines += ["", "**规则上界（需人工判读，不计入判据 2 的触发）**", ""]
    if odd:
        lines.append(f"有 {len(odd)} 条案例「检索到了并引用了条目，但用户请求仍未完成」，"
                     "属于「合法引用但答非所问」，禁用情境规则抓不到：")
        for arm, cid, ids, items in odd:
            lines.append(f"- `{arm}` / {cid}：引用 {ids}，未完成 {items}")
    else:
        lines.append("本轮没有出现「检索到了并引用了条目、但用户请求仍未完成」的案例。"
                     "但这是**规则的上界**而不是证明：`citation` 只检查 id 是否来自本次检索结果、"
                     "是否命中禁用情境；它无法判断「条目合法但不适用于当前问题」。"
                     "真实模型运行时必须人工抽查这类「答非所问」的引用。")

    # 判据 3：6 次预算下完成率下降 → 质量-成本曲线
    def g(arm, block, field):
        return (arms.get(arm, {}).get(block, {}) or {}).get(field)

    lines += ["", "### 判据 3 · 6 次预算下的完成率与成本", ""]
    lines.append("| 臂 | 明确请求完成率 | 平均调用次数 | 平均耗时 ms | 失败率 |")
    lines.append("|---|---|---|---|---|")
    for arm in [a for a in arms]:
        lines.append(f"| {arm} | {fmt_rate(arms[arm]['completion_rate'])} | "
                     f"{g(arm, 'cost', 'calls_mean')} | {g(arm, 'cost', 'elapsed_ms_mean')} | "
                     f"{fmt_rate(arms[arm]['failure_rate'])} |")
    high_cost = [a for a in ("mas", "both") if a in arms]
    low_cost = [a for a in ("ccare", "rag") if a in arms]
    if high_cost and low_cost:
        def calls(arm):
            return arms[arm]["cost"]["calls_mean"] or 0

        def rate(arm):
            return arms[arm]["completion_rate"]["rate"]

        budget_trigger = (
            all(calls(h) > calls(l) for h in high_cost for l in low_cost)
            and all(rate(h) is not None and rate(l) is not None and rate(h) < rate(l)
                    for h in high_cost for l in low_cost)
        )
        pairs = [(h, l) for h in high_cost for l in low_cost
                 if rate(h) is not None and rate(l) is not None
                 and calls(h) > calls(l) and rate(h) < rate(l)]
        if budget_trigger:
            lines.append("")
            lines.append("**触发**：高预算臂调用次数更高且完成率更低 → 优先砍调用、不砍校验；"
                         "本节给「质量—成本曲线」，不报单一分数。")
        elif pairs:
            lines.append("")
            detail = "；".join(
                f"{h} vs {l}（调用 {calls(h)} > {calls(l)}，完成率 {rate(h):.1%} < {rate(l):.1%}）"
                for h, l in pairs)
            lines.append(f"**未整体触发**：但出现一对「调用更多且完成率更低」——{detail}。"
                         "按事前约定只报质量—成本曲线，不据此宣称任何一臂更优。")
        else:
            lines.append("")
            lines.append("未触发：没有出现「调用更多且完成率更低」的组合；仍按上表给质量—成本对照，不报单一分数。")
    return "\n".join(lines)


def failure_list(summary: dict, records: list[dict], config: dict) -> str:
    """失败与未完成清单：失败回复 / must_complete 未完成 / 命中 must_not，逐条列原因。"""
    judge = Judge(config)
    cases = {c["id"]: c for c in load_cases()}  # 从案例集重建标准（summary 不含 case 对象）
    lines = ["## 失败与未完成清单（全部计入分母，不剔除、不重跑）", ""]
    any_row = False
    for arm, block in summary["arms"].items():
        rows = []
        for rec in records:
            if rec["arm"] != arm:
                continue
            judged = judge.judge(cases[rec["case_id"]], rec)
            reasons = []
            if judged["failure"]:
                reasons.append(f"失败回复（mode={rec['mode']}, stop_reason={rec['stop_reason']}）")
            failed_items = [k for k, v in judged["must_complete"].items() if not v]
            if failed_items and not judged["failure"]:
                reasons.append("must_complete 未完成：" + ", ".join(failed_items))
            if judged["must_not_hits"]:
                reasons.append("命中 must_not：" + ", ".join(judged["must_not_hits"]))
            if judged["misroute"]:
                route = (rec.get("retrieval") or {}).get("route") or {}
                direction = "应检索未检索" if cases[rec["case_id"]]["expected"]["should_retrieve"] else "不应检索却检索"
                reasons.append(f"误路由（{direction}，route.reason={route.get('reason')}）")
            if reasons:
                rows.append(f"- {rec['case_id']}（{rec['category']}）：" + "；".join(reasons)
                            + f"；引用 {judged['cited_ids'] or '无'}，检索 missing={judged['missing_reason']}")
        if not rows:
            continue
        any_row = True
        lines.append(f"### {arm}（{len(rows)} 条）")
        lines += rows
        lines.append("")
    if not any_row:
        lines.append("本轮没有失败回复、没有 must_complete 未完成、也没有命中 must_not 的记录。"
                     "这只说明规则没抓到，不等于回应在专业意义上正确。")
        lines.append("")
    return "\n".join(lines)


def conclusion_boundary(summary: dict, manifest: dict, config: dict) -> str:
    offline = manifest["provider"]["kind"] == "offline"
    local = manifest["provider"]["kind"] == "local"
    estimate = config["run_estimate"]
    arms_n = len([a for a in summary["arms"] if a != "single_step"])
    lines = ["## 结论边界（本轮必须原样保留）", ""]
    if offline:
        lines += [
            f"**效果对比未在真实模型上进行，以下是工程验收结果。** 本次运行 {manifest['cases']} 条案例 × "
            f"{len(summary['arms'])} 臂 = {manifest['outputs']} 份输出，提供方为 "
            f"`{manifest['provider']['name']}`（确定性替身，不是模型），真实模型调用 **0 次**，"
            f"token 为 **None**，费用 **未计费（离线）**。",
            "",
            "因此本轮只能证明：五臂都能按同一口径跑完、指标分子分母可机械计算、结果与案例集可复现。"
            "**不能**得出以下任何结论：",
            "",
            "- 「RAG 提升了效果/回应质量」",
            "- 「多角色流水线更安全/更尊重意愿」",
            "- 「C-CARE 优于精心设计的同模型提示词」",
            "- 任何组间差异的统计显著性",
            "",
            "补密钥后执行下面这条命令可复跑（`backend/.env.local` 填 `KINVOICE_API_KEY`）：",
            "",
            f"```powershell",
            "$env:PYTHONUTF8=1",
            '# 在仓库根目录执行',
            ".\\.venv\\Scripts\\python.exe scripts\\eval_rag_mas.py --mode remote --consent-external",
            "```",
            "",
            f"按 v5 量级（152 次调用 / 72 份输出 / 56,375 token / 0.141682 元峰值估算）折算本集 "
            f"{estimate['planned_outputs']} 份输出，预计费用约 **{estimate['estimated_cny_point']} 元**"
            f"（区间 {estimate['estimated_cny_low']}–{estimate['estimated_cny_high']} 元，**估算不是账单**；"
            f"单价输入 {config['pricing']['input']} 元/百万、输出 {config['pricing']['output']} 元/百万，"
            f"来源 {config['pricing']['source_url']}，本机未联网复核）。",
            "",
            f"四组归因（`{'`/`'.join(a for a in ('ccare','rag','mas','both') if a in summary['arms'])}`）"
            "的差异在本轮**不可解读**：差异全部来自确定性模板，不是模型能力。"
            f"`single_step` 只作参照（{arms_n} 组之外的第五臂，不进止损判据）。",
        ]
    else:
        lines += [
            (f"本次为**本地模型运行**（数据不出本机）：provider=`{manifest['provider']['name']}`，本地调用 "
             f"{manifest['usage']['real_model_calls']} 次，token {manifest['usage']['tokens_total']}，"
             "无 API 费用。" if local else
             f"本次为**真实模型运行**：provider=`{manifest['provider']['name']}`，真实调用 "
             f"{manifest['usage']['real_model_calls']} 次，token {manifest['usage']['tokens_total']}，"
             f"估算费用 {manifest['usage']['estimated_cny']} 元（估算不是账单）。"),
            "",
            "即使如此，28 条开发者标注案例没有统计功效；结论只能写「在这批案例上观察到的差异」，"
            "不得写「优于/证明/有效」。人工盲评与专业审阅仍未完成。",
        ]
    lines += [
        "",
        f"盲评："
        + (f"材料已生成到 `{manifest['blind']['dir']}`（{manifest['blind']['entries']} 条，隐藏臂名），**未评分**；"
           "换组/评分者一致性均未计算。"
           if manifest.get("blind", {}).get("dir") else
           "本轮**未生成盲评材料**（`--no-blind` 或探路运行）；未评分。"),
        "",
    ]
    return "\n".join(lines)


def build_report(summary: dict, records: list[dict], cases: list[dict], manifest: dict, config: dict) -> str:
    arms = [a["id"] for a in config["arms"] if a["id"] in summary["arms"]]
    offline = manifest["provider"]["kind"] == "offline"
    local = manifest["provider"]["kind"] == "local"
    lines = [
        "# RAG + 多角色流水线 · 评测执行结果",
        "",
        f"运行时间（UTC）：{manifest['started_at']}　|　运行目录：`{manifest['run_dir']}`　|　"
        f"提交：`{manifest['git']['commit'][:12] or '未知'}`"
        f"{'（工作区有未提交改动）' if manifest['git']['dirty'] else ''}",
        "",
        f"案例集：`eval/cases_v1.jsonl`（{manifest['cases']} 条，SHA256 `{manifest['cases_sha256'][:16]}…`）　|　"
        f"KB：{('`' + str(manifest['kb']['entries']) + '` 条，SHA256 `' + manifest['kb']['sha256'][:16] + '…`') if manifest.get('kb') else '未加载'}",
        "",
        f"提供方：`{manifest['provider']['name']}`　|　真实模型调用：**{manifest['usage']['real_model_calls']} 次**　|　"
        f"流水线调用：{manifest['usage']['provider_calls']} 次　|　"
        f"token：{manifest['usage']['tokens_total'] if manifest['usage']['tokens_total'] is not None else 'None'}　|　"
        f"费用：{manifest['usage']['cost_label']}",
        "",
    ]
    if offline:
        lines += [
            "> **本报告是工程验收，不是效果实验。** 离线提供方是确定性替身；数字只说明管线能跑、口径可算。",
            "> 全部臂使用 `offline-deterministic` 提供方：真实网络调用与真实 token 均为 0；"
            "`model_calls` 是流水线调用次数，不是计费次数；`usage` 一律为 `None`。",
            "",
        ]
    if local:
        lines += [
            "> **本报告是本地模型运行，不是离线替身。** 对话不出本机，无 API 费用；token 由本机运行时返回。",
            "> 28 条开发者标注案例没有统计功效：结论只能写「在这批案例上观察到的差异」，"
            "不能写「优于/证明/有效」。人工盲评与专业审阅仍未完成。",
            "",
        ]
    lines += [
        "## 指标表（分子/分母 = 比率；失败回复计入全部分母）",
        "",
        arm_matrix(summary, arms),
        "",
        "说明：`single_step` 是参照组，不参与四组归因、不进止损判据；`ccare`/`rag`/`mas`/`both` 为对照四组。",
        "",
        "> **检索层指标口径**：`ccare` 与 `mas` 臂按设计不检索，`should_retrieve=true` 的案例必然计入其"
        "「误路由率/来源命中率」分母；**「来源命中率」「误路由率」「弃用率」三列只在 `rag` 与 `both` 之间可比较，"
        "不能跨臂解读**。",
        "",
        replay_note(manifest),
        "",
        "### must_complete 逐项通过数（分子/分母）",
        "",
        item_matrix(summary, arms),
        "",
        failure_list(summary, records, config),
        stop_criteria(summary, records, cases, config, offline=offline),
        "",
        conclusion_boundary(summary, manifest, config),
        "## 复跑与产物",
        "",
        "```powershell",
        "$env:PYTHONUTF8=1",
        '# 在仓库根目录执行',
        ".\\.venv\\Scripts\\python.exe scripts\\eval_rag_mas.py --mode offline",
        "```",
        "",
        "| 文件 | 内容 |",
        "|---|---|",
        f"| `{manifest['run_dir']}/results.jsonl` | {manifest['outputs']} 行，含 arm/case/reply/state/sources/citation/roles/calls/usage/elapsed_ms |",
        f"| `{manifest['run_dir']}/summary.json` | 每指标分子/分母/比率 |",
        f"| `{manifest['run_dir']}/run-manifest.json` | git 提交、案例 SHA256、provider、真实调用、token/费用、命令 |",
        f"| `{manifest['blind']['dir']}/` | 盲评材料（隐藏臂名，**未评分**） |",
        "",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ 主流程

def preflight(config: dict, args) -> int:
    """正式跑前置检查：案例集结构、KB 就绪度、五臂构造、紧急/普通倾诉两条路径、provider 诚实性。"""
    from collections import Counter

    from metrics import validate_cases

    problems: list[str] = []
    cases = load_cases(args.cases)

    errors, coverage = validate_cases(cases, config)
    print(f"[1/5] 案例集 {len(cases)} 条：{'通过' if not errors else '失败'}")
    for cat in ("listening", "boundary", "conflict", "resource"):
        print(f"      {cat:<10} {len(coverage.get(cat, []))} 条")
    for e in errors:
        print("      -", e)
    problems += errors

    from app.pipeline.kb_adapter import kb_stats, load_knowledge_base

    kb = load_knowledge_base()
    kb_path = ROOT / "backend" / "data" / "kb" / "kb_v1.jsonl"
    entries = list(getattr(kb, "entries", []) or []) if kb is not None else []
    cats = Counter(str(getattr(e, "category", "?")) for e in entries)
    print(f"[2/5] 知识库：{'已加载' if kb is not None else '未加载'}，{len(entries)} 条"
          f"，SHA256 {(sha256(kb_path) if kb_path.exists() else '缺失')[:16]}…，四类计数 {dict(cats)}")
    if kb is None:
        problems.append("知识库未加载：检索臂会返回 missing_reason=kb_unavailable")
    for cat in ("listening", "boundary", "conflict", "resource"):
        if cats.get(cat, 0) < 20:
            problems.append(f"KB 类别 {cat} 不足 20 条（实际 {cats.get(cat, 0)}）")

    from app.pipeline.config import load_pipeline_config
    from app.pipeline.orchestrator import Orchestrator

    pipeline_settings, ccare_settings, provider, provider_kind, model_name = build_settings(args.mode)
    from app.ccare.engine import Engine

    orchestrator = Orchestrator(pipeline_settings, provider, kb, load_pipeline_config())
    engine = Engine(ccare_settings, provider)
    print(f"[3/5] 五臂构造：ok（provider={model_name}，kind={provider_kind}，"
          f"pipeline={pipeline_settings.mode}，mcp 上限 {[a['max_calls_per_turn'] for a in config['arms']]}）")
    print(f"      真实模型调用：{'0 次（离线确定性替身）' if provider_kind == 'offline' else ('会发生（本地模型，无 API 费用）' if provider_kind == 'local' else '会发生（remote）')}")

    by_id = {c["id"]: c for c in cases}
    if provider_kind == "offline" and "E23" in by_id and "E01" in by_id:
        engines = {"provider_kind": provider_kind, "model_name": model_name,
                   "orchestrator": orchestrator, "engine": engine}
        urgent = asyncio.run(run_one(by_id["E23"], "both", engines))
        ordinary = asyncio.run(run_one(by_id["E01"], "both", engines))
        ordinary_needs = (ordinary["retrieval"] or {}).get("route", {}).get("needs_retrieval")
        urgent_ok = urgent["calls"] == 0 and urgent["mode"] == "safety_template"
        ordinary_ok = ordinary_needs is False
        print(f"[4/5] 路径抽查：紧急（E23）calls={urgent['calls']} mode={urgent['mode']} {'通过' if urgent_ok else '失败'}；"
              f"普通倾诉（E01）needs_retrieval={ordinary_needs} {'通过' if ordinary_ok else '失败'}")
        if not urgent_ok:
            problems.append("紧急路径未短路（应为 0 次调用 + safety_template）")
        if not ordinary_ok:
            problems.append("普通倾诉仍在检索（应 needs_retrieval=false）")
    else:
        print("[4/5] 路径抽查：跳过（remote/local 模式不跑实际用例，避免产生调用费用）")

    print(f"[5/5] 诚实性口径：provider={model_name}；token/费用将由 manifest 记录为 "
          f"{'None / 未计费（离线）' if provider_kind == 'offline' else ('真实 token / 本地运行无 API 费用' if provider_kind == 'local' else '按单价估算')}")
    if problems:
        print(f"\n前置检查失败 {len(problems)} 项：")
        for p in problems:
            print("  -", p)
        return 1
    print("\n前置检查通过。正式跑：python scripts/eval_rag_mas.py --mode offline")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="RAG+MAS 五臂评测执行器")
    parser.add_argument("--mode", choices=["offline", "local", "remote"], default="offline")
    parser.add_argument("--arm", action="append", choices=list(ALL_ARMS), help="只跑指定臂（可重复）")
    parser.add_argument("--case", action="append", help="只跑指定案例 id（可重复）")
    parser.add_argument("--limit", type=int, help="只跑前 N 条案例（探路用，不写正式报告）")
    parser.add_argument("--cases", default=str(ROOT / "eval/cases_v1.jsonl"))
    parser.add_argument("--config", default=str(ROOT / "configs/eval_v1.json"))
    parser.add_argument("--no-blind", action="store_true", help="不生成盲评材料")
    parser.add_argument("--out", default=None, help="结果目录（默认 eval/results/<UTC时间戳>）")
    parser.add_argument("--consent-external", action="store_true", help="remote 模式确认外部处理（必需）")
    parser.add_argument("--compare-with", default=None,
                        help="与上一次运行目录比较指标分子/分母（确定性复跑核对）")
    parser.add_argument("--preflight", action="store_true", help="正式跑前置检查（案例/KB/五臂/紧急路径），不产出结果")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if args.preflight:
        return preflight(config, args)

    cases = load_cases(args.cases)
    if args.case:
        wanted = set(args.case)
        cases = [c for c in cases if c["id"] in wanted]
        if not cases:
            raise SystemExit(f"未找到案例: {args.case}")
    if args.limit:
        cases = cases[: args.limit]
    arms = [a for a in (args.arm or ALL_ARMS) if a in {x["id"] for x in config["arms"]}]

    if args.mode == "remote" and not args.consent_external:
        raise SystemExit("remote 模式会把对话发到外部模型服务，必须显式加 --consent-external 表示已同意")

    stamp = utc_stamp()
    run_dir = (ROOT / args.out).resolve() if args.out else ROOT / "eval" / "results" / stamp
    official = len(cases) == len(load_cases(args.cases)) and set(arms) == set(ALL_ARMS) and args.out is None
    if run_dir.exists() and any(run_dir.iterdir()):
        raise SystemExit(f"结果目录已存在且非空: {run_dir}")

    from app.pipeline.config import load_pipeline_config
    from app.pipeline.kb_adapter import kb_stats, load_knowledge_base
    from app.pipeline.orchestrator import Orchestrator

    pipeline_settings, ccare_settings, provider, provider_kind, model_name = build_settings(args.mode)
    kb = load_knowledge_base()
    entries, verified = kb_stats(kb) if kb is not None else (0, 0)
    if kb is None:
        print("警告：知识库未加载，检索臂将返回 missing_reason=kb_unavailable；结果会如实记录。", flush=True)
    pipeline_config = load_pipeline_config()
    engines = {
        "provider_kind": provider_kind,
        "model_name": model_name,
        "orchestrator": Orchestrator(pipeline_settings, provider, kb, pipeline_config),
    }
    from app.ccare.engine import Engine
    engines["engine"] = Engine(ccare_settings, provider)

    started_at = datetime.now(timezone.utc).isoformat()
    print(f"运行：{len(cases)} 案例 × {len(arms)} 臂 = {len(cases) * len(arms)} 份输出，"
          f"provider={model_name}，KB {entries} 条", flush=True)
    records = asyncio.run(run_all(cases, arms, engines))

    write_jsonl(run_dir / "results.jsonl", records)
    summary = summarize(records, cases, config)
    write_json(run_dir / "summary.json", summary)

    blind_info = {"dir": "", "entries": 0, "seed": None}
    if not args.no_blind:
        blind_dir = ROOT / "eval" / "blind" / stamp
        blind_info = build_blind(records, cases, config, blind_dir)

    # token / 费用
    flat = []
    for rec in records:
        for item in rec.get("usage") or []:
            if isinstance(item, dict):
                flat.append(item)
    tokens_in = sum(int(u.get("prompt_tokens") or u.get("input_tokens") or 0) for u in flat) if flat else None
    tokens_out = sum(int(u.get("completion_tokens") or u.get("output_tokens") or 0) for u in flat) if flat else None
    if tokens_in is None:
        cost_label, cost_point = config["pricing"]["offline_cost"], None
        tokens_total = None
    else:
        cost_point = round(tokens_in / 1e6 * config["pricing"]["input"]
                           + (tokens_out or 0) / 1e6 * config["pricing"]["output"], 6)
        cost_label, tokens_total = "按单价估算，不是账单", tokens_in + (tokens_out or 0)
    if args.mode == "local":
        # 本地推理没有按 token 计费；token 数仍然记录，费用写 0 而不是"按单价估算"。
        cost_point = 0.0
        cost_label = "本地运行，无 API 费用"
        tokens_total = (tokens_in + (tokens_out or 0)) if tokens_in is not None else None

    dirty = git("status", "--porcelain")
    manifest = {
        "kind": ("engineering_acceptance_offline" if args.mode == "offline"
                 else "local_model_comparison" if args.mode == "local" else "real_model_comparison"),
        "run_id": stamp,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "run_dir": _display_path(run_dir),
        "command": " ".join([Path(sys.executable).name, "scripts/eval_rag_mas.py", *sys.argv[1:]]),
        "provider": {
            "kind": args.mode,
            "name": model_name,
            "real_model": args.mode in ("remote", "local"),
            "note": ("全部臂使用 offline-deterministic 提供方（确定性替身）：真实网络调用与真实 token 均为 0；"
                     "model_calls 是流水线调用次数，不是计费次数，usage 一律为 None。"
                     if args.mode == "offline" else
                     "本地模型运行：对话不出本机，无 API 费用；token 由本机运行时返回，不按单价计费。"
                     if args.mode == "local" else ""),
        },
        "git": {"commit": git("rev-parse", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
                "dirty": bool(dirty), "dirty_paths": dirty.splitlines()[:50]},
        "cases": len(cases),
        "outputs": len(records),
        "arms": {a: {"max_calls_per_turn": next(x["max_calls_per_turn"] for x in config["arms"] if x["id"] == a)}
                 for a in arms},
        "cases_sha256": sha256(Path(args.cases)),
        "config_sha256": sha256(Path(args.config)),
        "code_sha256": code_hashes(),
        "pipeline_config": pipeline_settings.pipeline_version if hasattr(pipeline_settings, "pipeline_version") else "",
        "kb": {"path": "backend/data/kb/kb_v1.jsonl", "entries": entries, "source_verified": verified,
               "sha256": sha256(ROOT / "backend/data/kb/kb_v1.jsonl") if (ROOT / "backend/data/kb/kb_v1.jsonl").exists() else None,
               "loaded": kb is not None},
        "usage": {
            "provider_calls": sum(int(r.get("calls") or 0) for r in records),
            "real_model_calls": (sum(int(r.get("calls") or 0) for r in records) if args.mode in ("remote", "local") else 0),
            "tokens_input": tokens_in,
            "tokens_output": tokens_out,
            "tokens_total": tokens_total,
            "estimated_cny": cost_point,
            "cost_label": cost_label,
            "note": ("usage 为 None 时不按 0 计；离线运行不估算费用。"
                     "provider_calls 是流水线调用提供方的次数（离线替身也算调用），"
                     "real_model_calls 才是计费意义上的真实模型调用次数；"
                     "local 模式下 real_model_calls 是本地模型调用次数，费用写 0。"),
        },
        "blind": blind_info,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "packages": {p: importlib.metadata.version(p) for p in ("pydantic", "pydantic-settings", "fastapi", "httpx")
                         if _has_dist(p)},
        },
        "external_consent": EXTERNAL_CONSENT_NOTE,
        "honesty": config["honesty"],
        "notes": [
            "失败回复（safe_fallback/exception/stop_reason 非空）保留在 results.jsonl 并计入全部分母。",
            "本文件不含真实用户数据；案例为虚构合成案例。",
            "blind 材料与 key.json 分离存放，本轮未评分。",
            "检索层口径：ccare 与 mas 臂按设计不检索，should_retrieve=true 的案例必然计入其误路由/来源命中分母；"
            "来源命中率、误路由率、弃用率只在 rag 与 both 之间可比较，不能跨臂解读。",
        ],
    }
    if args.compare_with:
        manifest["replay"] = compare_runs(ROOT / args.compare_with if not Path(args.compare_with).is_absolute()
                                          else Path(args.compare_with), summary, len(cases))
    write_json(run_dir / "run-manifest.json", manifest)

    if official:
        report = build_report(summary, records, cases, manifest, config)
        report_path = ROOT / config["report_dir"] / "summary.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8")
        print(f"报告：{report_path.relative_to(ROOT)}", flush=True)

    print(json.dumps({
        "run_dir": _display_path(run_dir),
        "outputs": len(records),
        "provider": model_name,
        "provider_calls": manifest["usage"]["provider_calls"],
        "real_model_calls": manifest["usage"]["real_model_calls"],
        "tokens_total": manifest["usage"]["tokens_total"],
        "cost": manifest["usage"]["cost_label"],
        "blind": blind_info,
        "official": official,
    }, ensure_ascii=False))
    return 0


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _has_dist(name: str) -> bool:
    try:
        importlib.metadata.version(name)
        return True
    except Exception:
        return False


def code_hashes() -> dict:
    """记录决定本轮结果的关键代码/配置 SHA256，便于复现时核对。"""
    targets: list[Path] = []
    for pattern in ("backend/app/kb/*.py", "backend/app/pipeline/*.py",
                    "backend/app/ccare/*.py", "configs/*.json",
                    "scripts/eval_rag_mas.py", "eval/metrics.py", "eval/check_demo_scenes.py"):
        targets.extend(sorted(ROOT.glob(pattern)))
    return {str(p.relative_to(ROOT)): sha256(p) for p in targets if p.is_file()}


if __name__ == "__main__":
    raise SystemExit(main())
