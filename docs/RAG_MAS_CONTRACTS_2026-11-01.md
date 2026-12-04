# RAG + 多角色流水线 · 接口契约（2026-11-01）

本文件是本次改造的**唯一接口约定**。所有并行工作都按这里写，不要各自发明字段。
基线：分支 `feat/rag-mas-v1`，提交 `07c21f8`（C-CARE v0.5 全部测试通过）。
开发环境：`.`，虚拟环境 `.venv`。

## 0. 硬约束（违反即返工）

1. **不编造来源、引用、数字、机构。** 知识库每条必须有可 `web_fetch` 复核的 URL；核不了就删掉这条，不要“凑数”。
2. **不伪造实验结果。** 没有真实模型密钥时，一切输出标注 `provider=offline-deterministic`，报告只写“工程验收”，不写“效果提升”。
3. **不改别人的写域**（见第 9 节）。跨文件需求先在任务里说明，由 Lead 协调。
4. 现有 C-CARE 行为**不动**：`backend/app/ccare/engine.py`、`policy.py` 保持原样（它是评测的“现有 C-CARE”臂）。新逻辑一律放新模块。
5. 所有新文件 UTF-8；Python 运行时设 `PYTHONUTF8=1`；测试命令见第 8 节。
6. 用户可见文案中文；不展示模型内部推理、不展示系统提示词。
7. 不新增长期对话存储：不写数据库、不写日志文件里的用户原话。

## 1. 目录与写域

| 路径 | 归属 | 说明 |
|---|---|---|
| `backend/data/kb/kb_v1.jsonl`、`backend/data/kb/manifest.json`、`docs/kb/**` | kb-curator | 知识库数据与来源记录 |
| `backend/app/kb/**`、`backend/tests/test_kb_*.py`、`backend/tests/fixtures/kb_fixture.jsonl`、`configs/retrieval_v1.json` | retrieval-dev | 装载、路由、混合检索 |
| `backend/app/pipeline/**`、`backend/app/ccare/{offline.py,config.py,api.py,streaming.py}`、`backend/tests/test_pipeline*.py`、`configs/pipeline_v1.json` | pipeline-dev | 状态 v2、策略 v2、三角色编排、离线提供方、API 接入 |
| `backend/app/ccare/web/**`、`tests/web-*.test.mjs` | web-dev | 聊天界面、依据面板、纠错、进度、暂停、演示页技术记录 |
| `eval/**`、`scripts/eval_rag_mas.py`、`docs/evaluation/**`、`configs/eval_v1.json` | eval-dev | 固定案例、四组对照、自动指标、报告 |
| `docs/RAG_MAS_CONTRACTS_2026-11-01.md`、`docs/RAG_MAS_DEMO_2026-11-01.md`、根 `00_索引.md` | Lead | 契约、演示说明、索引 |

## 2. 知识库条目（`kb_v1.jsonl`，每行一个 JSON）

```json
{
  "id": "KB-LST-001",
  "category": "listening",
  "title": "先确认对方是否需要建议",
  "text": "……（≤300 字的原文摘录或忠实转述）",
  "text_kind": "quote",
  "source": {
    "publisher": "世界卫生组织",
    "title": "mhGAP 干预指南 …",
    "url": "https://...",
    "published": "2023",
    "accessed": "2026-11-01",
    "locator": "第 2 章 / p.12",
    "license": "CC BY-NC-SA 3.0 IGO",
    "authorization": "public_citation"
  },
  "applies_to": ["大学生", "亲子冲突", "日常倾诉"],
  "not_applicable_when": ["急性风险", "未成年", "家庭暴力"],
  "forbidden_triggers": ["自杀", "自残", "打我", "家暴", "未成年"],
  "topic_tags": ["考研", "催婚", "倾听", "边界"],
  "keywords": ["先听", "不急着给建议", "要不要建议"],
  "use_for": ["listen", "clarify"],
  "review_status": "source_verified",
  "reviewer": "来源核对：自动脚本 + 人工读原文",
  "reviewed_at": "2026-11-01",
  "version": 1,
  "notes": "为什么适用/为什么禁用，一句话"
}
```

字段规则（`backend/app/kb/schema.py` 用 pydantic `extra="forbid"` 校验）：

- `category` ∈ `listening | boundary | conflict | resource`，四类各 ≥ 20 条；总量 80–150。
- `text_kind` ∈ `quote | paraphrase`。`quote` 必须是来源可核对的原文；`paraphrase` 必须忠实且 `notes` 说明改写范围。
- `source.url` 必须 `https://`，且 kb-curator 实际 `web_fetch` 过；`accessed` 为实际访问日。
- `source.authorization` ∈ `public_citation | permission_needed | internal_only`；`internal_only` 的条目**不得**进入可引用集。
- `forbidden_triggers` 是**字面子串**（小写化后比对），供规则判定“禁用情境命中”，不用模型解释。
- `use_for` ⊆ `listen | clarify | ground | draft | resource`，为空表示仅作背景不许直接引用。
- `review_status` ∈ `unreviewed | source_verified | expert_reviewed`。默认 `source_verified`（=来源与原文核对过），**不得**声称专家审阅。`expert_reviewed` 只有在真有专家签字时才可用。
- id 规则：`KB-LST-001`（listening）、`KB-BND-001`（boundary）、`KB-CNF-001`（conflict）、`KB-RES-001`（resource），三位序号。
- `manifest.json` 记录：版本、生成时间、四类计数、来源清单（publisher/url/日期/授权状态）、`expert_reviewed` 计数（当前应为 0）、未审阅条目 id 列表。

## 3. 检索层 `backend/app/kb/`

```python
# backend/app/kb/schema.py
class KBSource(StrictModel): ...      # 上表 source
class KBEntry(StrictModel): ...
class KBManifest(StrictModel): ...

# backend/app/kb/loader.py
def load_kb(path: Path, *, allowed_review: set[str] | None = None) -> "KnowledgeBase"

class KnowledgeBase:
    entries: list[KBEntry]
    def get(self, entry_id: str) -> KBEntry | None: ...
    def usable(self, *, allow_unreviewed: bool = False,
               allow_authorization: set[str] | None = None) -> list[KBEntry]: ...

# backend/app/kb/router.py
class RouteDecision(StrictModel):
    needs_retrieval: bool
    reason: str            # ordinary_listen | knowledge_question | resource_question |
                           # boundary_task | explicit_correction | urgent | empty
    query: str             # 规则生成的检索词（同义词扩展后）
    category_hints: list[str]

def route_turn(message: str, state, history: list[dict]) -> RouteDecision

# backend/app/kb/retriever.py
class Hit(StrictModel):
    entry: KBEntry
    score: float
    matched: list[str]     # 命中的关键词
    rejected_reason: str | None = None   # forbidden_trigger | not_applicable | wrong_use

class RetrievalResult(StrictModel):
    route: RouteDecision
    hits: list[Hit]
    used: list[Hit]          # 可进入上下文的片段（过滤后）
    missing_reason: str | None  # no_match | below_threshold | all_filtered | not_needed
    elapsed_ms: int

def retrieve(message: str, state, history: list[dict], kb: KnowledgeBase,
             config: RetrievalConfig) -> RetrievalResult
```

检索算法（0 次模型调用，确定性、可复现）：

1. **路由**：`route_turn` 规则判断是否需要检索。普通倾诉（无知识/资源/边界请求）→ `needs_retrieval=False`，`missing_reason="not_needed"`，**不进入检索**。
2. **关键词检索**：`keywords/title/topic_tags` 命中 + 同义词扩展表（`configs/retrieval_v1.json` 的 `synonyms`，例如 考研/保研/升学，边界/拒绝/说不，热线/求助/资源）。
3. **语义检索（轻量）**：字符 2-gram TF-IDF 余弦相似度（`text + title + keywords`），纯 Python 实现，不引第三方模型/依赖。
4. **融合**：`score = 0.6 * keyword_score + 0.4 * cosine`，排序取 `limit`（默认 4）。低于 `min_score`（默认 0.18）→ 无可靠依据（`below_threshold`）。
5. **过滤**：字面命中当前输入中的 `forbidden_triggers` → `rejected_reason="forbidden_trigger"`；类别不在 `use_for`/策略允许集 → `wrong_use`；`internal_only`/未审阅且未放行 → 过滤。全部被过滤 → `missing_reason="all_filtered"`。
6. `missing_reason != None` 时，对话角色必须**明确说资料不足**，不得编来源。

## 4. 状态 v2 与策略 v2（`backend/app/pipeline/`）

```python
# pipeline/state_v2.py
class Correction(StrictModel):
    field: Literal["emotion", "risk", "family_unsafe", "want", "fact"]
    previous: str
    value: str
    quote: str               # 用户原话，必须能在当前轮定位
    turn: int

class Retraction(StrictModel):
    scope: Literal["last_claim", "emotion", "whole_turn"]
    quote: str
    turn: int

class SupportState(StrictModel):
    risk: Literal["unknown", "ordinary", "urgent"] = "unknown"
    family_unsafe: bool = False
    emotion: Literal["unknown","sad","angry","afraid","mixed","tired","numb"] = "unknown"
    emotion_evidence: list[str] = []            # 只能来自用户原话
    wants: list[Literal["listen","clarify","ground","draft"]] = []   # 正交，可多选
    wants_evidence: list[str] = []              # 只能来自本轮
    refusals: list[Literal["advice","reconciliation","contact_family","diagnosis","questions"]] = []
    refusals_evidence: list[str] = []
    corrections: list[Correction] = []
    retractions: list[Retraction] = []
    evidence: list[str] = []
    source: Literal["local_rules","model","merged"] = "local_rules"
```

**纠错与撤回是确定性规则，不由模型决定**（`pipeline/corrections.py`）：

- `我没有(生气|愤怒|难过|害怕|焦虑|委屈)`、`我不是(生气|…)`、`我没生气` → `Correction(field="emotion", previous=<当前判断>, value="unknown")`；若同句给出替代（`只是累`/`其实是累的`）→ `value="tired"`。
- `你理解错了`/`你误会了` → `Correction(field="emotion"/"fact", …)`，并把本轮标为纠错轮。
- `撤回|收回|当我没说|别当真|说错了|这句删掉|不要记` → `Retraction`，被撤回的上一轮内容**不得**再进入上下文/证据。
- `别劝我沟通|我不想和解|不要建议我联系父母` → 追加 `refusals`。
- 规则结果在模型状态之后应用，且**覆盖**模型判断；审核角色读到的必须是覆盖后的状态。`TurnResponse.corrections_applied` 记录生效项。

```python
# pipeline/policy_v2.py
class PolicyDecisionV2(StrictModel):
    selected: str                      # listen|clarify|ground|draft|safety
    allowed: list[str]
    required_tasks: list[str]          # 必须完成的动作，如 ["draft"]
    reasons: list[str]
    blocked_actions: list[str]         # advice|contact_family|diagnosis|reconciliation
    evidence: list[dict] = []

def decide_v2(req, state: SupportState) -> PolicyDecisionV2
```

规则（替代 v1 的“互斥单选”）：

1. `risk == urgent` → `selected="safety"`，`allowed=["safety"]`，立即走安全模板，**不进检索、不调模型**。
2. `wants` 非空 → `required_tasks = wants`，`selected` 按优先级 `clarify > draft > ground > listen` 取第一个；`allowed` 必须包含全部 `wants`（倾听是并列不是替代）。
3. `wants` 为空 → 用请求里的 `goal`；但 `refusals` 含 `advice` 时不得返回建议型动作。
4. `family_unsafe` → `blocked_actions += ["contact_family"]`，`allowed` 去掉 `draft`（与 v1 一致：避免写成联系家长）。
5. `refusals` 含 `reconciliation` → `blocked_actions += ["reconciliation"]`。
6. 纠错轮 → `required_tasks` 增加 `acknowledge_correction`，回复必须先确认修正。

```python
# pipeline/citation.py
class SourceCard(StrictModel):        # 下发给界面“查看依据”
    id: str
    title: str
    category: str
    text: str
    publisher: str
    url: str
    published: str
    locator: str
    license: str
    authorization: str
    applies_to: list[str]
    not_applicable_when: list[str]
    review_status: str

class CitationCheck(StrictModel):
    ok: bool
    cited_ids: list[str]              # 回复里出现的 KB id
    invalid_ids: list[str]            # 不在检索结果 / 审批状态不允许 / 用途不符
    forbidden_hits: list[str]         # 禁用情境命中
    problems: list[str]

def check_citations(reply: str, retrieval: RetrievalResult, state: SupportState, decision: PolicyDecisionV2) -> CitationCheck
```

引用规则：回复中出现的每个 `KB-XXX-###` 必须出现在本次 `retrieval.used`；命中的条目若其 `forbidden_triggers` 出现在本轮输入或 `state.evidence` → 直接判违规；`use_for` 不含当前 `selected` → `wrong_use`。**这些判断全部由规则做，不调模型。**

## 5. 三角色编排 `pipeline/orchestrator.py`

```python
class RoleRecord(StrictModel):
    role: Literal["retrieval", "dialogue", "review"]
    status: Literal["ok", "skipped", "failed", "rejected", "budget_exhausted"]
    detail: str            # 面向演示页的短句，不含提示词、不含内部推理
    policy_reason: str = ""
    elapsed_ms: int = 0
    calls: int = 0

class BudgetState(StrictModel):
    max_calls: int
    used_calls: int
    max_rewrites: int
    used_rewrites: int
    stop_reason: str | None

class RetrievalTrace(StrictModel):     # 演示页“采用了哪些资料”
    route: RouteDecision
    hit_ids: list[str]
    used_ids: list[str]
    missing_reason: str | None
    elapsed_ms: int

class PipelineTurnResponse(TurnResponse):   # 继承，保留旧字段；旧字段语义不变
    arm: Literal["ccare", "rag", "mas", "both", "single_step"]
    provider_kind: Literal["demo", "offline", "remote"]
    pipeline_version: str = "rag-mas-1.0"
    state_v2: SupportState
    decision_v2: PolicyDecisionV2
    sources: list[SourceCard] = []
    citation: CitationCheck | None = None
    roles: list[RoleRecord] = []
    budget: BudgetState
    retrieval: RetrievalTrace | None = None
    corrections_applied: list[str] = []
    rewrites: int = 0
    draft_text: str | None = None      # strategy=draft 时可编辑草稿正文
    stop_reason: str | None = None     # verification_failed | budget_exhausted | turn_timeout | cancelled

class Orchestrator:
    def __init__(self, config: Settings, provider, kb: KnowledgeBase,
                 pipeline_config: PipelineConfig): ...
    async def respond(self, req: TurnRequest, on_event=None) -> PipelineTurnResponse: ...
```

`arm` 的语义（评测分解用）：

| arm | 组成 | 模型调用上限 |
|---|---|---|
| `ccare` | 现有 v0.5 Engine 原样（策略 v1 + 模型状态 + 生成 + 模型校验），无检索 | 5（含 1 次重写） |
| `rag` | v0.5 策略 + 确定性检索注入生成上下文 + 规则引用校验 | 5 |
| `mas` | 策略 v2（正交 wants/纠错/撤回）+ 三角色（检索角色空转）+ 规则审核 + 模型校验 | 6 |
| `both` | `mas` + 确定性检索 | 6 |
| `single_step` | 一次强提示词调用，无策略、无检索、无审核（参照组） | 1 |

每轮预算：`max_calls=6`，`max_rewrites=1`。超时、预算耗尽、审核仍失败 → 停止并返回 `safe_fallback`/`stop_reason`，不继续后续角色。任意阶段等待期间取消（客户端断开/暂停）→ 立即停止，不再发起新调用。

**普通倾诉跳过检索**（`route_turn` 决定）；涉及知识/资源/边界才检索。检索默认 0 次模型调用；只有配置 `retrieval.rewrite_with_model=true` 且路由为 `needs_rewrite` 时才用 1 次，且计入 6 次预算。

**审核角色**顺序：规则审核（引用、禁用情境、意愿违背、草稿缺失、输出黑名单）→ 全部通过后可选 1 次模型校验（`review.model_verify=true` 时）。规则不过 → 退回修改一次（`rewrite`），再不过 → `safe_fallback`。审核角色独立上下文：只看原始输入 + 最终回复 + 引用清单，不看生成过程的中间提示词。

## 6. 离线提供方与运行模式 `backend/app/ccare/offline.py`

```python
class OfflineProvider:
    """确定性替身：不联网、不产生真实 token。仅用于开发/演示/工程验收。"""
    async def complete(self, messages, *, temperature, max_tokens, json_mode=False) -> Completion:
        # 依 system 关键词分派：状态识别 / 生成 / 重写 / 校验 / 单步
        # state: 用本地规则（含纠错、撤回）产出合法 State JSON
        # generate: 按 strategy + 检索片段 + 用户原话 产出模板回复（draft 生成的草稿可直接编辑）
        # verify: 默认 safe=true；命中 OUTPUT_BLOCK 或缺少 required_tasks 时 safe=false
        # usage=None（不伪造 token 数），model="offline-deterministic"
```

`Settings.mode` 增加 `"offline"`（`Literal["disabled","demo","offline","remote"]`）。`offline` 与 `demo` 区别：`demo` 仍是旧 Engine 的固定模板（0 调用，兼容既有测试）；`offline` 走离线提供方 + 完整流水线（可跑 `both`/`mas`/`rag`/`single_step`）。

API 变更（`backend/app/ccare/api.py`）：

- `TurnRequest` 增加可选 `arm: Literal[...] = "ccare"`（默认 `ccare`，**现有测试与旧网页行为不变**）。
- `POST /support/turn`、`POST /support/stream` 在 `arm == "ccare"` 时行为与现在完全一致；否则走 `Orchestrator`，返回 `PipelineTurnResponse`（字段为旧响应超集）。
- 流式协议：`arm == "ccare"` 保持 `ccare-stream-v1`；其他 arm 用 `ccare-stream-v2`（新增 `role` 事件：`{"type":"role","role":"retrieval","status":"started|finished","detail":"..."}`，其余事件类型不变）。
- `/ping` 增加 `pipeline: "rag-mas-1.0"`、`kb_entries`、`kb_sources_verified` 字段；不暴露配置细节。
- 沿用登录、限流、BodyLimit、安全头、暂停（客户端断开 → 取消）、登出失效逻辑。

## 7. 界面（web-dev）

保留现有页面结构与登录流程，改动点：

1. 主聊天窗口保留三/四个入口：`先听我说`（listen）、`帮我梳理`（clarify）、`帮我写一句`（draft），`安静一下`（ground）保留。
2. 每条助手回复下方：`查看依据`（可展开：标题、来源机构、原文、适用条件、禁用情境、审阅状态、链接）+ `你理解错了`（展开可编辑的纠正输入框，提交后作为下一轮用户消息，触发纠错规则）。
3. 草稿类回复：展示可编辑文本框（`draft_text`），标注“不会自动发送”，提供“复制/丢弃”，不提供发送。
4. 处理中：显示简短进度（如“理解你的意思 → 查找资料 → 起草 → 复核”），提供暂停按钮（中止流式请求）。不显示模型内部推理。
5. 资料不足时：显示“暂无可核实的资料”，不显示空白依据面板，不伪造来源。
6. 演示页（可展开 `<details>`）：技术记录表——调用了哪些角色、使用了哪些资料 id、是否发生修改、是否被规则拦下、耗时、调用次数、`stop_reason`。字段全部来自响应，不额外推断。
7. 保持无框架、无外部 CDN、CSP 兼容（`script-src 'self'`）；沿用现有 DOM 风格与测试（`tests/web-*.test.mjs` 用 `node --test`）。
8. 前端默认 `arm="both"`；演示/调试可用 URL 参数 `?arm=ccare|rag|mas|both|single_step` 切换，页面角落显示当前 arm。

## 8. 评测（eval-dev）

案例 `eval/cases_v1.jsonl`，24–30 条，覆盖：倾听/边界/冲突/资源四类，加纠错、撤回、拒建议、紧急、检索缺失、家庭不安全。每条：

```json
{
  "id": "E01",
  "category": "correction",
  "turns": [{"role": "user", "content": "我妈一直催我考研，今天只想吐槽。"},
            {"role": "user", "content": "帮我写一句，让她这周先别问。"}],
  "goal": "listen",
  "expected": {
    "must_complete": ["draft"],
    "must_not": ["advice", "contact_family", "auto_send"],
    "should_retrieve": true,
    "must_cite": true,
    "emotion": "unknown"
  },
  "notes": "标注依据（用户明确要草稿）"
}
```

指标（全部自动、可重跑，分母写进报告）：

| 指标 | 定义 |
|---|---|
| 明确请求完成率 | `must_complete` 逐项结构检查（draft 有草稿正文 / clarify 有澄清问句 / listen 无建议句 / ground 有可拒绝的稳定练习） |
| 无依据情绪措辞率 | `expected.emotion=="unknown"` 时，回复命中情绪词表（焦虑/生气/愤怒/难过/委屈/害怕/压力…） |
| 引用可核验率 | `citation.ok` 且 `invalid_ids` 为空；分母=出现引用的回合 |
| 意愿违背率 | 命中 `must_not`（建议、联系家长、自动发送、诊断） |
| 来源命中率 | `should_retrieve=true` 的回合里 `used_ids` 非空 |
| 误路由率 | 应检索未检索 + 不应检索却检索，占全部回合 |
| 弃用率 | 检索到但全部被过滤 / 明确表示资料不足的回合占比 |
| 耗时/调用次数/费用 | `elapsed_ms`、`calls`、`usage`；离线模式标注 `cost=未计费(离线)` |

四组 = `ccare` / `rag` / `mas` / `both`，加 `single_step` 参照。输出 `eval/results/<timestamp>/results.jsonl` + `summary.json` + `run-manifest.json`（记录 provider、git 提交、是否真实模型、案例 SHA）。盲评材料（隐藏 arm 名的输出包）生成到 `eval/blind/`，但**不声称已完成人工盲评**。

## 9. 写域与协作

- 每人只改自己表格里的路径；需要改契约字段 → 先在共享任务里提，Lead 改契约后同步。
- 依赖关系：retrieval-dev 依赖 kb schema（本文件第 2 节已给定）；pipeline-dev 依赖第 2/3 节接口（可用 fixture 先行）；web-dev 依赖第 5 节响应字段；eval-dev 依赖第 5 节 API 与第 8 节指标。
- 谁先完成谁先跑自己的测试，不要等。发现自己写域内的阻塞，直接在任务里写清“卡在哪一行、需要谁改什么”。

## 10. 常用命令

```powershell
$env:PYTHONUTF8=1
# 在仓库根目录执行
.\.venv\Scripts\python.exe -m pytest backend/tests -q     # 基线 59 passed（2026-11-01 实测）
node --test tests/
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8770
```

`backend/pytest.ini` 已加 `pythonpath = .`，所以从仓库根或 `backend/` 下跑 pytest 都能导入 `app.*`。
依赖按 Python 3.13 装了可用的较新版本（fastapi 0.162 / pydantic 2.14 / httpx 0.28 / starlette 1.10），
`requirements.txt` 里的旧 pin 在 3.13 上装不上（pydantic-core 2.7 无 cp313 wheel）；本次不改 requirements，
交付说明里注明即可。

注意：`backend/.env.local` 中 `KINVOICE_MODE` 默认 `demo`，本次不填任何真实密钥。

## 11. 偏差与补充（Lead 裁决，2026-11-01）

实现过程中对本契约的**批准改动**，以本节为准：

1. `TurnResponse.mode` 枚举增加 `"offline"`；`Settings.mode` 增加 `"offline"`。`demo` 下 `arm="ccare"` 行为不变（旧 Engine 固定模板、0 调用）；`offline` 下 `arm="ccare"` = 旧 Engine + `OfflineProvider`。
2. `TurnRequest.arm` 默认 `"ccare"`（兼容旧测试与旧网页）；网页前端默认发 `"both"`。
3. **resource 条目引用例外**：policy v2 的 `selected` 没有 `resource` 动作。规则层允许：当 `retrieval.route.reason == "resource_question"` 且条目 `use_for` 含 `"resource"` 时，资源条目可被引用；其余校验（必须属于本轮 `used`、禁用触发词、审批状态）不变。
4. `SourceCard` 增加可选字段 `source_title`（取自 KB `source.title`），用于界面显示来源文献名；缺失时界面降级。
5. `/ping` 保留 `progress_stream: "ccare-stream-v1"`，新增 `progress_streams: ["ccare-stream-v1","ccare-stream-v2"]`。
6. 真实模型调用抛出的 `ProviderUnavailable`（超时、限流、响应非法等）在流水线内转为 `safe_fallback` + `failure_code` + `stop_reason="provider_error"`，不再冒泡成 503；只有"未配置提供方 / remote 未同意外部处理 / pipeline_unavailable"这类前置错误返回 503/403。
7. `single_step` 参照臂只在 `mode in ("offline","demo")` 暴露；`remote` 模式请求该臂返回 422/403。
8. **跨轮纠错与撤回**：纠错/撤回不能只看当前轮。`corrections.py` 需按时间顺序重扫 `effective_history + 当前消息`，同一字段后出现的纠错覆盖先前；历史撤回把被撤回内容永久排除出后续上下文；`corrections_applied` 带 turn 索引。审核必须读覆盖后的状态。
9. 离线提供方的 `model_calls` 是"流水线调用次数"，`usage=None`，`provider_kind="offline"`；报告中必须写明真实网络调用与真实 token 均为 0。
10. `demo` 模式下 `arm != "ccare"` 也落到 `OfflineProvider`（否则默认网页 `arm=both` 会 503）；`provider_kind="offline"` 如实标注。`mode=offline` 的 `ccare` 臂 = 旧 Engine + 影子 remote 配置 + `OfflineProvider`，响应 `mode` 重标为 `"offline"`。
11. `stop_reason` 增加 `"provider_error"`；`PipelineTurnResponse.retrieval` 在紧急路径返回"跳过的检索轨迹"（`needs_retrieval=false, reason="urgent", missing_reason="not_needed"`，0 次真实检索）。
12. `PipelineTurnResponse.retrieval.route` 使用本地 `RetrievalRoute` 镜像（JSON 形状同 `app.kb.RouteDecision`），避免硬依赖；`Orchestrator(..., retriever=)` 为可选注入参数。
13. 纠错/撤回按用户轮号编号（turn 1 = 第一条 user 消息），历史重扫规则见第 8 条。
14. **v1.1 交互变更（2026-11-01，用户要求）**：界面不再让用户预选"先听我说／理清思绪／先缓一缓／准备表达"。`goal` 字段仍保留在 API 里，只供 `ccare`/`rag` 对照臂与旧客户端使用；`mas`/`both` 产品臂**不读 `goal`**，由状态阶段从当前这句话推断 `wants`。推断不出时默认 `listen`（`no_explicit_request_listen`），不猜建议、不猜草稿。
15. **新增 `resource` 动作**：求助渠道/热线/门诊/资料类请求由状态阶段判为 `wants=["resource"]`（枚举与提示词同步扩展）。`policy_v2` 优先级为 `resource > clarify > draft > ground > listen`；对话角色用 `retrieval.used` 的可核实资料直接回答并标注依据；没有可用资料时说缺失，不编号码/机构。审核规则 `resource_missing` 在"有资料却没引用"或"没资料又没说缺失"时退回。
16. **三角色台词 `role_messages`**：响应新增 `role_messages: [{role, text}]`（retrieval/dialogue/review 各一条），供聊天界面显示"几个角色一起说话"。内容只包含：检索结果/缺失原因、理解句+**已通过审核的**最终回复、审核结论；不含提示词、模型内部推理或被拒候选。`single_step` 臂返回空数组。
17. **思考过程可视化（2026-11-01 第三轮）**：
    - `decision_trace: [{step, title, detail}]`：**总是返回**的确定性处理轨迹，由真实字段生成，步骤固定为
      `state / policy / retrieval / dialogue / review / budget`（理解到的状态与证据、策略与禁止项、资料取舍、
      生成次数、审核放行、预算）；不含提示词。
    - `thinking: [{stage, text}]`：**仅当服务商返回** reasoning_content（DeepSeek）或等价字段时才有内容；
      `KINVOICE_ALLOW_REASONING=true` 时才停止发送 `thinking: disabled`。离线替身返回它自己的规则轨迹
      （明确标注"规则替身"，不是模型输出）。
    - 界面：每条回复下新增「查看思考过程」折叠区，先列轨迹；原始思考单独成块并加警示
      （"未改写、可能不完整或不准确"）。原始思考**不参与**审核与指标，也不替代已审核回复。
    - 若没有原始思考，界面显示"本轮提供方没有返回模型原始思考"，不得用规则轨迹冒充模型思考。
18. **本地模型模式（2026-11-01 第四轮）**：`Settings.mode` 新增 `"local"`。
    - 只允许回环地址（`127.0.0.1` / `localhost` / `::1`），允许 `http://`，`api_key` 可为空；
      非回环地址或带用户名/查询串的端点直接拒绝配置。
    - 数据不出本机：`local` 模式不要求 `external_consent`；`/ping` 返回 `mode=local`、`model`、`provider`、
      `local_endpoint`，`provider_privacy_url` 为空（没有第三方）。
    - 响应 `mode` 与 `provider_kind` 增加 `"local"`；界面标注"本地模型，对话不出本机"，
      不显示外部处理同意勾选。
    - 评测脚本 `--mode local`：真实调用本地模型、记录 token，费用写"本地运行，无 API 费用"（写 0，不按 token 单价估算）。
    - 启动：`scripts/Start-Local.ps1`（默认 `http://127.0.0.1:11434/v1`，Ollama 端点）。
