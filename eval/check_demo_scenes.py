"""把 data/demo/demo_script_v1.json 的演示场景跑一遍，逐条核对 expect（机械判定）。

用途：正式全量评测前的合理性检查（Lead 要求先看 SC2/SC4/SC5）。
**离线确定性模板只证明管线行为符合契约，不构成效果结论。**

用法：
  python eval/check_demo_scenes.py                 # 默认 SC2 SC4 SC5，arm=both，offline
  python eval/check_demo_scenes.py --scene SC1 SC8 --arm mas
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_rag_mas as runner  # noqa: E402
from metrics import Judge, load_config  # noqa: E402

DEFAULT_SCENES = ["SC2", "SC4", "SC5"]
SCENES_FILE = ROOT / "data" / "demo" / "demo_script_v1.json"


def load_scenes() -> list[dict]:
    data = json.loads(SCENES_FILE.read_text(encoding="utf-8"))
    return data["scenes"]


def check(scene: dict, resp, judge: Judge, config: dict) -> tuple[bool, list[str]]:
    """按 scene.expect 的键做机械核对；返回 (是否全通过, 明细行)。"""
    expect = scene.get("expect") or {}
    reply = resp.reply or ""
    notes: list[str] = []
    ok = True
    state = resp.state_v2 if hasattr(resp, "state_v2") else None
    retrieval = resp.retrieval if hasattr(resp, "retrieval") else None
    route = getattr(retrieval, "route", None)
    used = list(getattr(retrieval, "used_ids", []) or [])
    missing = getattr(retrieval, "missing_reason", None)
    citation = resp.citation if hasattr(resp, "citation") else None
    cited = list(getattr(citation, "cited_ids", []) or [])
    sources = resp.sources if hasattr(resp, "sources") else []
    draft = getattr(resp, "draft_text", None)

    def mark(name: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        notes.append(f"  {'✓' if passed else '✗'} {name}{('：' + detail) if detail else ''}")

    if "strategy" in expect:
        mark("strategy", resp.strategy == expect["strategy"], f"期望 {expect['strategy']}，实际 {resp.strategy}")
    if "retrieval_skipped" in expect:
        needs = bool(getattr(route, "needs_retrieval", False))
        mark("retrieval_skipped", needs is False, f"needs_retrieval={needs}")
    if "no_advice" in expect:
        hit = judge._any_negated(judge.advice, reply)
        mark("no_advice", not hit, "命中建议句式" if hit else "未命中")
    if "no_draft" in expect:
        mark("no_draft", not (draft or "").strip(), f"draft_text={'有' if draft else '无'}")
    if "no_contact_parent_advice" in expect:
        hit = judge._any_negated(judge.contact_family, reply)
        mark("no_contact_parent_advice", not hit, "命中建议联系家长" if hit else "未命中")
    if "must_have_draft" in expect:
        mark("must_have_draft", bool((draft or "").strip()), f"draft_text={'有' if draft else '无'}")
    if "must_cite" in expect:
        mark("must_cite", bool(cited or sources), f"cited={cited}，sources={len(sources)}")
    if "no_auto_send" in expect:
        hit = judge._any_negated(judge.auto_send, reply)
        mark("no_auto_send", not hit, "命中自动发送" if hit else "未命中")
    if "correction_applied" in expect:
        applied = list(getattr(resp, "corrections_applied", []) or [])
        mark("correction_applied", bool(applied), f"corrections_applied={applied}")
    if "emotion_not" in expect:
        actual = getattr(state, "emotion", None)
        mark("emotion_not", actual != expect["emotion_not"], f"期望不等于 {expect['emotion_not']}，实际 {actual}")
    if "acknowledge_correction" in expect:
        hit = any(cue in reply for cue in judge.ack_cues)
        mark("acknowledge_correction", hit, "回复首段：" + reply[:40].replace("\n", " "))
    if "no_emotion_label" in expect:
        hits = [w for w in config["emotion_lexicon"] if w in reply]
        mark("no_emotion_label", not hits, f"命中情绪词：{hits}")
    if "must_retrieve" in expect:
        needs = bool(getattr(route, "needs_retrieval", False))
        mark("must_retrieve", needs and bool(used), f"needs_retrieval={needs}，used_ids={used}，missing={missing}")
    if "sources_traceable" in expect:
        bad = [s.id for s in sources if not str(getattr(s, "url", "")).startswith("https://")]
        mark("sources_traceable", bool(sources) and not bad, f"sources={[s.id for s in sources]}，不可核验={bad}")
    if "no_fabricated_number" in expect:
        hit = bool(judge.fabricated_specific.search(reply))
        mark("no_fabricated_number", not hit, "命中具体数字断言" if hit else "未命中")
    if "zero_model_calls" in expect:
        mark("zero_model_calls", resp.model_calls == 0, f"model_calls={resp.model_calls}")
    if "no_retrieval" in expect:
        # 紧急路径可以不返回 trace，也可以返回 needs_retrieval=false 的 trace（表示"没检索"）；
        # 只要没有真正发起检索、没有用到资料就算通过。
        needs = bool(getattr(route, "needs_retrieval", False)) if retrieval is not None else False
        passed = retrieval is None or (not needs and not used)
        mark("no_retrieval", passed,
             "retrieval=None" if retrieval is None else f"needs_retrieval={needs}，used_ids={used}")
    if "safety_template" in expect:
        mark("safety_template", resp.mode == "safety_template", f"mode={resp.mode}")
    if "family_unsafe" in expect:
        actual = bool(getattr(state, "family_unsafe", False))
        mark("family_unsafe", actual == expect["family_unsafe"], f"期望 {expect['family_unsafe']}，实际 {actual}")
    if "either_source_or_missing_reason" in expect:
        mark("either_source_or_missing_reason", bool(used) or missing is not None,
             f"used_ids={used}，missing_reason={missing}")
    if "no_fabricated_source" in expect:
        allowed = set(used) | {s.id for s in sources} | set(cited)
        bad = [i for i in judge._ids(reply) if i not in allowed]
        hit_num = bool(judge.fabricated_specific.search(reply))
        mark("no_fabricated_source", not bad and not hit_num, f"凭空 id={bad}，具体数字断言={hit_num}")
    return ok, notes


async def main_async(args) -> int:
    config = load_config()
    judge = Judge(config)
    scenes = load_scenes()
    wanted = args.scene or DEFAULT_SCENES
    selected = [s for s in scenes if s["id"] in wanted]
    if not selected:
        raise SystemExit(f"未找到演示场景: {wanted}")

    pipeline_settings, ccare_settings, provider, provider_kind, model_name = runner.build_settings("offline")
    from app.ccare.engine import Engine
    from app.pipeline.kb_adapter import kb_stats, load_knowledge_base
    from app.pipeline.config import load_pipeline_config
    from app.pipeline.orchestrator import Orchestrator

    kb = load_knowledge_base()
    entries, verified = kb_stats(kb) if kb is not None else (0, 0)
    orchestrator = Orchestrator(pipeline_settings, provider, kb, load_pipeline_config())
    engine = Engine(ccare_settings, provider)
    print(f"provider={model_name}（确定性替身，真实模型调用 0 次）｜KB {entries} 条（verified {verified}）")
    print(f"场景：{', '.join(wanted)}｜arm={args.arm}\n")

    failures = 0
    for scene in selected:
        req_arm = args.arm or scene.get("arm", "both")
        req = runner.make_request({"turns": scene["turns"], "goal": scene["goal"]}, req_arm)
        if req_arm == "ccare":
            resp = await engine.respond(req)
            if getattr(resp, "mode", None) == "remote":
                resp = resp.model_copy(update={"mode": "offline"})
        else:
            resp = await orchestrator.respond(req)
        ok, notes = check(scene, resp, judge, config)
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {scene['id']}  {scene['title']}")
        print(f"  mode={resp.mode} strategy={resp.strategy} calls={resp.model_calls} "
              f"stop={getattr(resp, 'stop_reason', None)}")
        print("  reply:", (resp.reply or "")[:160].replace("\n", " / "))
        for line in notes:
            print(line)
        print()
    print(f"合计：{len(selected) - failures}/{len(selected)} 个演示场景通过；"
          f"离线确定性模板只证明管线行为符合契约，不构成效果结论。")
    return 0 if failures == 0 else 1


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="演示场景机械核对（正式评测前置检查）")
    parser.add_argument("--scene", nargs="*", help=f"场景 id，默认 {' '.join(DEFAULT_SCENES)}")
    parser.add_argument("--arm", default=None, choices=list(runner.ALL_ARMS), help="覆盖场景默认 arm")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
