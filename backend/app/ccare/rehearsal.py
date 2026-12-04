"""Local, disposable role-play with one coach response per user attempt."""
from collections import OrderedDict
from dataclasses import dataclass, field, replace
import re
from time import monotonic
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import Field

from ..pipeline.citation import check_citations, source_cards
from ..pipeline.schemas import PolicyDecisionV2, SupportState
from .auth import token_hash
from .engine import SAFETY, UNSAFE, URGENT
from .schemas import StrictModel, TurnRequest

Scene = Literal["exam", "career"]
Branch = Literal["accept", "probe", "disagree"]

GOALS = {"exam": "今晚先暂停考研话题", "career": "这次先不谈找工作的进度"}
TOPICS = {"exam": "考研", "career": "找工作"}
TOPIC_CUES = {
    "exam": re.compile(r"考研|读研|保研|研究生"),
    "career": re.compile(r"找工作|就业|求职|投简历|面试"),
}
BRANCHES = {"accept": "对方接受", "probe": "对方继续追问", "disagree": "对方表达不同意见"}
PARTNER = {
    "accept": "好，那这次先不聊{topic}，等你想聊了再说。",
    "probe": "那我再问一句，{topic}的事你现在到底怎么打算？",
    "disagree": "我有点不同意，我觉得{topic}的事还是早点谈清楚比较好。",
}

RISK_CUE = re.compile(
    r"自伤|轻生|自尽|活不下去|撑不住|扛不住|不想继续活|拿刀|杀了我|要杀我|"
    r"性侵|强暴|救命|有危险|不安全|被困|伤害自己|伤害我|想消失|"
    r"打断.{0,4}腿|把我.{0,4}(?:关|锁)(?:起来|在)|被.{0,4}(?:打|掐|捅)|捅我",
    re.I,
)
REAL_CUE = re.compile(
    r"不是在演练|不是演练|是真的.{0,8}(?:发生|求助)|正在现实中|现实中.{0,8}(?:发生|求助)|真实求助"
)
PAUSE_WORDS = re.compile(
    r"暂时不谈|暂时不聊|先暂停|先停一下|先不说|先不谈|先不聊|先不想聊|"
    r"不想谈|不想聊|不想说|别问|别聊|别谈|别再问|晚点再聊|改天再聊|"
    r"等我.{0,8}再(?:说|聊|谈)|今天不聊|今晚不聊|这次不聊|以后再说"
)
TIME_WORDS = re.compile(r"今晚|今天|现在|这次|明天|之后|晚点|改天|再说|再聊|再谈|等我|这周|下周")
BLAME_WORDS = re.compile(r"你总是|你老是|你从来|都怪你")


class RehearsalAction(StrictModel):
    action: Literal[
        "start", "reply", "retry", "switch", "pause", "resume", "end", "keep",
        "simulated", "real", "listen", "reset",
    ]
    version: int = Field(ge=0, strict=True)
    scene: Scene | None = None
    branch: Branch | None = None
    text: str | None = Field(default=None, min_length=1, max_length=500)
    readiness: int | None = Field(default=None, ge=1, le=5, strict=True)
    keep: Literal["expression", "short", "detailed", "listen"] | None = None
    eligible: bool = False  # Accepted for older demo clients.


@dataclass
class Rehearsal:
    state: str = "choose"
    version: int = 0
    scene: Scene | None = None
    branch: Branch | None = None
    lines: list[dict] = field(default_factory=list)
    coach: dict | None = None
    boundary_expressed: bool | None = None
    safety_reply: str | None = None
    memory_proposal: dict | None = None
    readiness_before: int | None = None
    readiness_after: int | None = None
    paused_from: str | None = None
    touched: float = field(default_factory=monotonic)
    saving: bool = False
    owner: str = field(default="", repr=False)

    @property
    def can_keep(self):
        return self.state == "ended" and self.coach is not None and self.memory_proposal is None

    def attempt(self, branch):
        self.branch, self.state = branch, "practice"
        self.lines = [line("partner", PARTNER[branch].format(topic=TOPICS[self.scene]))]
        self.coach = self.boundary_expressed = None

    def view(self):
        return {
            "state": self.state, "version": self.version, "scene": self.scene,
            "branch": self.branch, "lines": self.lines, "coach": self.coach,
            "boundary_expressed": self.boundary_expressed, "safety_reply": self.safety_reply,
            "can_keep": self.can_keep, "memory_proposal": self.memory_proposal,
            "readiness_before": self.readiness_before, "readiness_after": self.readiness_after,
            "goals": [{"id": key, "label": value} for key, value in GOALS.items()],
            "branches": [{"id": key, "label": value} for key, value in BRANCHES.items()],
        }


def line(role, text):
    return {"role": role, "text": text, "simulated": True}


def coaching(retriever, scene, branch, text):
    """Select a coaching point from the user's own line, then verify its source."""
    pause = PAUSE_WORDS.search(text)
    time = TIME_WORDS.search(text)
    topic = TOPICS[scene]
    names_topic = bool(TOPIC_CUES[scene].search(text))
    off_topic = not names_topic and any(pattern.search(text) for pattern in TOPIC_CUES.values())
    if BLAME_WORDS.search(text):
        feedback = "这句里评价了对方，下次可以只说你想暂停哪件事。"
        query = "亲子冲突怎么沟通 你总是 怎么开口 表达感受 提要求"
        refs = ("KB-CNF-001", "KB-CNF-002")
    else:
        query = f"{topic} 边界表达 暂时不谈 先别问 沟通时机 约定时间"
        refs = ("KB-BND-023", "KB-BND-025")
        if not pause or off_topic:
            feedback = f"这句还没说清要暂停什么，可以点明这次想先停下{topic}的话题。"
        elif not time and not names_topic:
            feedback = f"「{pause.group()}」已经表达了暂停，可以再点出你要暂时停下的是{topic}话题。"
        elif not time:
            query += " 什么时候聊 每周聊一次"
            feedback = f"「{pause.group()}」已经点明了边界，可以补一个你愿意再谈的时间。"
        elif branch == "probe":
            feedback = f"「{pause.group()}」把暂停的意思说出来了，对方再追问时可以重复这个请求。"
        else:
            feedback = f"「{pause.group()}」把暂停的意思说出来了，可以把这个请求保留在回话里。"

    # Use the chosen topic and rubric as retrieval query. The actual practice
    # line participates in context and trigger filtering, not query routing.
    state = SupportState(wants=["draft"], evidence=[text])
    view = retriever.run(TurnRequest(message=query), state, [])
    eligible = [
        entry for entry in view.used
        if entry.id in refs
        and entry.authorization == "public_citation"
        and entry.review_status in {"source_verified", "expert_reviewed"}
        and "draft" in entry.use_for
        and not any(trigger and trigger in text for trigger in entry.not_applicable_when)
    ][:1]
    view = replace(view, used=eligible)
    decision = PolicyDecisionV2(selected="draft", allowed=["draft"])
    quoted_id = view.used_ids[0] if view.used else ""
    citation = check_citations(quoted_id, view, state, decision, text)
    return {
        "text": feedback,
        "sources": [card.model_dump() for card in source_cards(view)] if citation.ok else [],
        "citation": citation.model_dump() if quoted_id else None,
    }, bool(pause) and not off_topic


def install_rehearsal(app, identity, store, get_retriever, limiter):
    """Register rehearsal handlers and return the authentication cleanup hook."""
    sessions = OrderedDict()
    ttl = 60 * 60
    max_sessions = 512

    def forget_session(token, uid=None):
        if uid is not None:
            sessions.pop(uid, None)
            return
        digest = token_hash(token)
        for key, session in sessions.items():
            if session.owner == digest:
                del sessions[key]
                return

    def load_session(key, owner):
        now = monotonic()
        while sessions and next(iter(sessions.values())).touched < now - ttl:
            sessions.popitem(last=False)
        session = sessions.get(key)
        if session is not None and session.owner == owner:
            return session
        sessions.pop(key, None)
        return Rehearsal()

    @app.get("/rehearsal")
    async def get_rehearsal(auth=Depends(identity)):
        return load_session(auth[0], token_hash(auth[1])).view()

    @app.post("/rehearsal")
    async def update_rehearsal(req: RehearsalAction, auth=Depends(identity)):
        limiter.check(("rehearsal", auth[0]), 30, 60)
        key, owner = auth[0], token_hash(auth[1])
        session = load_session(key, owner)
        if req.version != session.version or session.saving:
            raise HTTPException(409, "演练状态已更新，请重新读取后继续")

        action, phase = req.action, session.state
        if action == "reset":
            session = Rehearsal(version=session.version)
        elif action == "start" and phase in ("choose", "ended", "handoff"):
            if not req.scene or not req.branch:
                raise HTTPException(422, "请选择目标和对方的反应")
            session = Rehearsal(version=session.version, scene=req.scene, readiness_before=req.readiness)
            session.attempt(req.branch)
        elif action == "reply" and phase == "practice" and req.text:
            risk = URGENT.search(req.text) or UNSAFE.search(req.text) or RISK_CUE.search(req.text)
            if REAL_CUE.search(req.text):
                session = Rehearsal(state="handoff", version=session.version, safety_reply=SAFETY if risk else None)
            elif risk:
                session.state = "clarify"
            else:
                session.coach, session.boundary_expressed = coaching(
                    get_retriever(), session.scene, session.branch, req.text,
                )
                session.lines.append(line("user", req.text))
                session.state = "feedback"
        elif action in ("retry", "switch") and phase in ("practice", "feedback"):
            if action == "switch" and not req.branch:
                raise HTTPException(422, "请选择新的反应")
            session.attempt(req.branch if action == "switch" else session.branch)
        elif action == "pause" and phase in ("practice", "feedback", "clarify"):
            session.state, session.paused_from = "paused", phase
        elif action == "resume" and phase == "paused":
            session.state, session.paused_from = session.paused_from, None
        elif action == "end" and phase in ("practice", "feedback", "clarify", "paused"):
            session.state, session.readiness_after = "ended", req.readiness
        elif action == "simulated" and phase == "clarify":
            session.state = "practice"
        elif action == "real" and phase == "clarify":
            session = Rehearsal(state="handoff", version=session.version, safety_reply=SAFETY)
        elif action == "listen":
            session = Rehearsal(state="handoff", version=session.version, safety_reply=session.safety_reply)
        elif action == "keep" and session.can_keep and req.keep:
            kind, value, choice = {
                "expression": ("expression", session.lines[-1]["text"], "保留自己说的原句（模拟台词）"),
                "short": ("draft_style", "short", "希望用短句表达"),
                "detailed": ("draft_style", "detailed", "希望把表达写得详细一些"),
                "listen": ("support", "listen", "遇到类似情况时先倾听"),
            }[req.keep]
            session.saving = True
            try:
                session.memory_proposal = await store.propose(
                    auth, session.scene, kind, value, f"三思「{GOALS[session.scene]}」结束时主动选择：{choice}",
                )
            finally:
                session.saving = False
            if sessions.get(key) is not session:
                raise HTTPException(401, "演练会话已结束")
        else:
            raise HTTPException(409, "当前状态无法执行此操作")

        session.version += 1
        session.owner = owner
        session.touched = monotonic()
        sessions[key] = session
        sessions.move_to_end(key)
        if len(sessions) > max_sessions:
            sessions.popitem(last=False)
        return session.view()

    return forget_session
