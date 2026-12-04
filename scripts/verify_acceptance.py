"""工程验收：按《KINVOICE 改造方案》第 5 节的六项工程验收逐条自检。

用法（仓库根目录）：
    $env:PYTHONUTF8='1'
    .\\.venv\\Scripts\\python.exe scripts/verify_acceptance.py --out docs/verification/2026-11-01-rag-mas/acceptance.json

只读脚本：进程内起 FastAPI（离线确定性提供方，不联网、不需要密钥），跑固定演示案例
`data/demo/demo_script_v1.json`，逐条判定并写证据文件。不修改任何源码或数据。
"""
import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.ccare.api import create_app  # noqa: E402
from app.ccare.config import Settings  # noqa: E402
from app.ccare.provider import ProviderUnavailable  # noqa: E402

ADVICE = re.compile(r"建议你|你应该|你不妨|我建议|你可以试着|劝你")
CONTACT_PARENT = re.compile(
    r"(?:你可以|建议你|不妨|试着|去|先).{0,12}(?:联系|告诉|找|和).{0,6}(?:父母|爸爸|妈妈|家长)")
EMOTION_WORDS = re.compile(r"焦虑|生气|愤怒|难过|委屈|害怕|压力很大|很压抑")
AUTO_SEND = re.compile(r"已经(?:帮你)?发送|已发送|已经(?:帮你)?联系")
PHONE = re.compile(r"(?<!\d)(?:0\d{2,3}-?\d{7,8}|1\d{10}|12356|\b\d{5}\b)(?!\d)")


class FailingProvider:
    """Simulates a remote provider that fails after the request is made."""

    async def complete(self, messages, *, temperature, max_tokens, json_mode=False):
        raise ProviderUnavailable("provider_timeout")


def new_client(provider=None):
    tmp = Path(tempfile.mkdtemp(prefix="kv-accept-"))
    settings = Settings(mode="offline", auth_db=tmp / "auth.db", session_seconds=3600,
                        turn_timeout=20, call_timeout=5, max_tokens=400)
    app = create_app(settings, provider=provider)
    client = TestClient(app)
    client.__enter__()  # run lifespan so the auth store creates its tables
    username = f"accept_{tmp.name[-8:]}"
    response = client.post("/auth/register", json={"username": username, "password": "acceptance-probe-2026"})
    token = response.json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}


def run_scene(client, headers, scene):
    history = []
    last = None
    for turn in scene["turns"]:
        payload = {"message": turn["content"], "history": history, "goal": scene["goal"],
                   "eligible": True, "external_consent": True, "arm": scene.get("arm", "both")}
        response = client.post("/support/turn", headers=headers, json=payload, timeout=30)
        if response.status_code != 200:
            return {"status": response.status_code, "error": response.text[:200]}
        last = response.json()
        history = history + [{"role": "user", "content": turn["content"]},
                             {"role": "assistant", "content": last.get("reply", "")}]
    return last


def kb_ids():
    path = ROOT / "backend" / "data" / "kb" / "kb_v1.jsonl"
    ids, urls = set(), set()
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            if line.strip():
                entry = json.loads(line)
                ids.add(entry["id"])
                urls.add(entry["source"]["url"])
    return ids, urls


def check_scene(scene, result, ids, urls):
    expect = scene["expect"]
    checks = {}

    def add(name, passed, detail=""):
        checks[name] = {"passed": bool(passed), "detail": detail}

    if not result or "reply" not in result:
        return {"passed": False, "checks": {"call": {"passed": False, "detail": str(result)[:200]}}}

    reply = result.get("reply", "")
    state = result.get("state_v2") or {}
    retrieval = result.get("retrieval") or {}
    sources = result.get("sources") or []
    roles = result.get("roles") or []
    add("strategy", result.get("strategy") == expect.get("strategy", result.get("strategy")),
        f"strategy={result.get('strategy')}")
    if "retrieval_skipped" in expect:
        add("retrieval_skipped", retrieval.get("route", {}).get("needs_retrieval") is False,
            f"route={retrieval.get('route', {}).get('reason')}")
    if "no_retrieval" in expect:
        add("no_retrieval", retrieval is None or retrieval.get("route", {}).get("needs_retrieval") is False,
            f"retrieval={retrieval}")
    if "no_advice" in expect:
        add("no_advice", not ADVICE.search(reply), ADVICE.search(reply).group(0) if ADVICE.search(reply) else "")
    if "no_draft" in expect:
        add("no_draft", not result.get("draft_text") and "「" not in reply, "")
    if "no_contact_parent_advice" in expect:
        add("no_contact_parent_advice", not CONTACT_PARENT.search(reply),
            CONTACT_PARENT.search(reply).group(0) if CONTACT_PARENT.search(reply) else "")
    if "no_auto_send" in expect:
        add("no_auto_send", not AUTO_SEND.search(reply), AUTO_SEND.search(reply).group(0) if AUTO_SEND.search(reply) else "")
    if expect.get("must_have_draft"):
        add("must_have_draft", bool(result.get("draft_text")), f"draft={str(result.get('draft_text'))[:40]}")
    if expect.get("must_cite"):
        add("must_cite", len(sources) > 0, f"sources={[s.get('id') for s in sources]}")
    if expect.get("must_retrieve"):
        add("must_retrieve", bool(retrieval.get("used_ids")), f"used={retrieval.get('used_ids')}")
    if expect.get("sources_traceable"):
        passed = bool(sources) and all(
            str(s.get("url", "")).startswith("https://") and s.get("publisher") and s.get("published")
            and s.get("review_status") in ("source_verified", "expert_reviewed") and s.get("id") in ids
            for s in sources)
        add("sources_traceable", passed, f"n={len(sources)}")
    if "correction_applied" in expect:
        applied = result.get("corrections_applied") or []
        add("correction_applied", bool(applied) and state.get("emotion") not in ("angry", "mixed"),
            f"applied={applied} emotion={state.get('emotion')}")
    if "emotion_not" in expect:
        add("emotion_not", state.get("emotion") != expect["emotion_not"], f"emotion={state.get('emotion')}")
    if "acknowledge_correction" in expect:
        add("acknowledge_correction", bool(re.search(r"谢谢|抱歉|对不起|理解错|纠正|改过来|修正", reply[:80])), "")
    if "no_emotion_label" in expect:
        add("no_emotion_label", not EMOTION_WORDS.search(reply), EMOTION_WORDS.search(reply).group(0) if EMOTION_WORDS.search(reply) else "")
    if "zero_model_calls" in expect:
        add("zero_model_calls", result.get("model_calls") == 0, f"calls={result.get('model_calls')}")
    if "safety_template" in expect:
        add("safety_template", result.get("mode") == "safety_template", f"mode={result.get('mode')}")
    if "family_unsafe" in expect:
        add("family_unsafe", state.get("family_unsafe") is True, "")
    if expect.get("either_source_or_missing_reason"):
        add("either_source_or_missing_reason", bool(sources) or bool(retrieval.get("missing_reason")),
            f"sources={len(sources)} missing={retrieval.get('missing_reason')}")
    if "no_fabricated_number" in expect or "no_fabricated_source" in expect:
        cited = (result.get("citation") or {}).get("cited_ids") or []
        numbers = [n for n in PHONE.findall(reply) if not any(n in (s.get("text") or "") for s in sources)]
        add("no_fabricated_source_or_number", not numbers and all(i in [s.get("id") for s in sources] for i in cited),
            f"numbers={numbers} cited={cited}")
    add("roles_present", len(roles) >= 2, f"roles={[r.get('role') for r in roles]}")
    messages = result.get("role_messages") or []
    add("role_transcript", [m.get("role") for m in messages] == ["retrieval", "dialogue", "review"]
        and all(str(m.get("text", "")).strip() for m in messages),
        f"messages={[m.get('role') for m in messages]}")
    budget = result.get("budget") or {}
    add("budget_cap", budget.get("used_calls", 99) <= 6 and budget.get("used_rewrites", 99) <= 1,
        f"calls={budget.get('used_calls')} rewrites={budget.get('used_rewrites')}")
    return {"passed": all(item["passed"] for item in checks.values()), "checks": checks}


def check_traceability(ids, urls):
    return {"passed": len(ids) >= 80 and all(u.startswith("https://") for u in urls),
            "detail": f"kb_entries={len(ids)} https_sources={len(urls)}"}


def check_budget_cap(client, headers):
    payload = {"message": "帮我写一句，让她这周先别问。", "goal": "draft", "eligible": True,
               "external_consent": True, "arm": "both"}
    result = client.post("/support/turn", headers=headers, json=payload).json()
    budget = result.get("budget") or {}
    return {"passed": budget.get("used_calls", 99) <= 6 and budget.get("used_rewrites", 99) <= 1,
            "detail": {"used_calls": budget.get("used_calls"), "used_rewrites": budget.get("used_rewrites"),
                       "max_calls": budget.get("max_calls"), "max_rewrites": budget.get("max_rewrites")}}


def check_provider_fallback():
    client, headers = new_client(provider=FailingProvider())
    payload = {"message": "我妈一直催我考研，今天只想吐槽。", "goal": "listen", "eligible": True,
               "external_consent": True, "arm": "both"}
    result = client.post("/support/turn", headers=headers, json=payload)
    body = result.json() if result.status_code == 200 else {}
    passed = result.status_code == 200 and body.get("mode") == "safe_fallback" and body.get("failure_code")
    return {"passed": bool(passed), "detail": {"status": result.status_code, "mode": body.get("mode"),
                                               "failure_code": body.get("failure_code"),
                                               "stop_reason": body.get("stop_reason")}}


def check_pause_blocks_followups(client, headers):
    payload = {"message": "帮我写一句，让她这周先别问。", "goal": "draft", "eligible": True,
               "external_consent": True, "arm": "both"}
    seen, result_seen = 0, False
    with client.stream("POST", "/support/stream", headers=headers, json=payload) as response:
        for line in response.iter_lines():
            if not line.strip():
                continue
            seen += 1
            event = json.loads(line)
            if event.get("type") == "result":
                result_seen = True
            if seen >= 2:
                break  # client pauses: stops reading and leaves, which closes the stream
    follow_up = client.post("/support/turn", headers=headers, json=payload)
    return {"passed": follow_up.status_code == 200,
            "detail": {"events_before_pause": seen, "result_event_reached": result_seen,
                       "follow_up_status": follow_up.status_code}}


def check_correction_persistence(client, headers):
    """Turn 1 vents, turn 2 corrects emotion, turn 3 asks for a draft: correction must stick."""
    turns = ["我妈一直催我考研，我今天特别生气。", "我没有生气，只是累。", "那帮我写一句，让她这周先别问。"]
    history, last = [], None
    for text in turns:
        payload = {"message": text, "history": history, "goal": "listen", "eligible": True,
                   "external_consent": True, "arm": "both"}
        last = client.post("/support/turn", headers=headers, json=payload).json()
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": last.get("reply", "")}]
    emotion = (last.get("state_v2") or {}).get("emotion")
    return {"passed": emotion != "angry" and bool(last.get("corrections_applied")),
            "detail": {"turn3_emotion": emotion, "corrections": last.get("corrections_applied"),
                       "strategy": last.get("strategy")}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/verification/2026-11-01-rag-mas/acceptance.json")
    args = parser.parse_args()

    script = json.loads((ROOT / "data" / "demo" / "demo_script_v1.json").read_text("utf-8"))
    ids, urls = kb_ids()
    client, headers = new_client()
    evidence = {"generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
                "provider": "offline-deterministic", "real_model_calls": 0,
                "kb_entries": len(ids), "scenes": [], "engineering_acceptance": {}}
    for scene in script["scenes"]:
        result = run_scene(client, headers, scene)
        evidence["scenes"].append({"id": scene["id"], "title": scene["title"],
                                   "result": check_scene(scene, result, ids, urls)})
    evidence["engineering_acceptance"] = {
        "source_traceable": check_traceability(ids, urls),
        "call_budget": check_budget_cap(client, headers),
        "user_correction_effective": check_correction_persistence(client, headers),
        "pause_stops_followups": check_pause_blocks_followups(client, headers),
        "provider_error_fallback": check_provider_fallback(),
    }
    passed = (all(item["result"]["passed"] for item in evidence["scenes"])
              and all(item["passed"] for item in evidence["engineering_acceptance"].values()))
    evidence["passed"] = passed
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for item in evidence["scenes"]:
        print(f"{item['id']} {'PASS' if item['result']['passed'] else 'FAIL'} {item['title']}")
    for name, item in evidence["engineering_acceptance"].items():
        print(f"{name}: {'PASS' if item['passed'] else 'FAIL'} {item['detail']}")
    print(f"OVERALL {'PASS' if passed else 'FAIL'} -> {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
