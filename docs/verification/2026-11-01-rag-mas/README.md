# 2026-11-01 · RAG + 多角色流水线 · 验证记录

本目录保存本次改造的可复核证据。所有命令在仓库根目录
`.` 执行，环境 Python 3.13 + `.venv`。

> 当前**没有真实模型密钥**。全部自动化验证使用 `KINVOICE_MODE=offline` 的确定性提供方：
> 不联网、不产生真实 token、`usage=None`、`model="offline-deterministic"`。
> 这证明的是"流程与规则按设计执行、指标口径可计算"，**不是**"模型效果更好"。

## 1. 一键复核

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m pytest backend/tests -q          # 246 passed
node --test "tests/**/*.test.mjs"                              # 38 passed（旧 15 条 + 新 23 条）
.\.venv\Scripts\python.exe scripts\verify_acceptance.py        # 8 演示场景 + 5 项工程验收 PASS
.\.venv\Scripts\python.exe backend\data\kb\validate_kb.py --refetch
```

**v1.1 交互补充（2026-11-01 第二轮）**：界面去掉"先听/理清/表达"预选，改为模型判断；响应新增
`role_messages`，聊天里显示检索/对话/审核三条台词。验收脚本的 8 个场景在改动后复跑仍全 PASS。
第二轮新增后端测试 `test_pipeline_api.py::RoleTranscriptTests`（3 条台词、紧急路径、拒绝候选不外泄），
第三轮新增处理轨迹/原始思考字段断言（`decision_trace` 六步、离线替身的规则轨迹）以及前端
`roleTranscript` / `thinkingView` 测试；「查看思考过程」面板见 `ui-10-thinking.png`。
第四轮新增 `local` 模式：配置只允许回环 http、无 key、无外部同意；用本地 mock 端点
（`work/mock_local_model.py`，**不是模型**，仅验证接线）实测 `--mode local --limit 2` 五臂全部走通、
token 被记录、费用标"本地运行，无 API 费用"，应用 `/ping` 与单轮响应均为 `local`。

版本锚点：基线 `07c21f8` → 实现 `3999e9d` → 评测产物 `9a9fc77` → v1.1 交互 `428aa39` → 本地模式 `626e555`。
离线正式 run：`eval/results/20261101T082921Z/`（provider=offline-deterministic，真实模型调用 0 次）。
**真实模型正式 run：`eval/results/20261101T095233Z/`**（DeepSeek `deepseek-chat`，329 次真实调用、
129,860 token、≈0.337 元；报告 `docs/evaluation/2026-11-01-rag-mas/summary.md`）。
本次运行后修正了情绪词/引用/纠错确认的判定实现（不影响模型输出），修订记录见评测 README §2.7；
本分支仅保留上述两次正式运行的结果，早期试跑和盲评包未收录。
说明：`run-manifest.json` 的 `git.commit` 是**运行时的 HEAD**（`626e555`）；run 之后只修改了报告生成器与文档，
产品代码以 manifest 里的 `code_sha256` 为准。

## 2. 证据文件

| 文件 | 内容 | 生成方式 |
|---|---|---|
| `acceptance.json` | 8 个固定演示场景 + 5 项工程验收的逐项判定 | `scripts/verify_acceptance.py` |
| `kb-source-verification.json` | 独立复核：119 条知识库原文对 24 个来源 URL 的逐条匹配 | Lead 独立脚本（另写，不复用 kb-curator 的 validator） |
| `baseline-demo-api.json` | 改造前 C-CARE v0.5 demo 的 API 行为（改造前基线） | 改造前快照 |

## 3. 工程验收结果（对应方案第 5 节）

`acceptance.json` 的 5 项工程验收全部 PASS：

| 验收项 | 判定 | 证据要点 |
|---|---|---|
| 来源可追溯 | PASS | 119 条 KB / 24 个 https 来源；每条 source 卡有 publisher、published、review_status、url，id 必须属于 KB |
| 资料不匹配时可弃用 | PASS | 检索层 `forbidden_triggers`/`use_for`/类别不符会过滤；全部过滤时 `missing_reason` 非空，回复明说缺失（SC8） |
| 用户纠正能生效 | PASS | 三轮场景：`emotion: angry->tired (turn 2)`，turn 3 的 state/回复/审核都用修正后状态（SC3） |
| 调用有上限 | PASS | `budget.max_calls=6, max_rewrites=1`；实测 both 臂 3 次，超限即停 |
| 暂停能阻止后续步骤 | PASS | 客户端读取 2 个事件后断开：无 result 事件，账号槽位释放，随后请求 200 |
| 异常有回退 | PASS | 注入 `ProviderUnavailable(provider_timeout)` → `safe_fallback` + `failure_code=provider_timeout` + `stop_reason=provider_error`，不 500/503 外泄 |

8 个固定演示场景（`data/demo/demo_script_v1.json`，对应方案第 4 节）：SC1–SC8 全部 PASS。

## 4. 知识库来源复核

- `backend/data/kb/kb_v1.jsonl`：119 条（listening 33 / boundary 32 / conflict 22 / resource 32），全部 `text_kind=quote`。
- 24 个来源 URL 全部 https、复核时全部 HTTP 200；`expert_reviewed` 计数 0，`review_status` 全部 `source_verified`。
- 独立复核方法：直连 HTTP GET（本机 DNS 把外网域名解析到 198.18/15，内置 web_fetch 会拒绝非公网 IP，故改用直连），
  按响应头字符集 + `utf-8`/`gb18030` 依次解码，去标签、解 HTML 实体、去空白后做**逐字子串比对**。
  结果：119/119 条匹配，0 例外（`kb-source-verification.json`）。
- kb-curator 自带的 `validate_kb.py --refetch` 同一结论：`0 个错误，0 个警告`。
- 已知边界：`source_verified` 只代表"来源与原文核对过"，**没有专家审阅签字**，不能对外称"经审阅知识库"。

## 5. 未覆盖分支（开放验收，如实列出）

- `retrieval.rewrite_with_model=true`（1 次模型查询改写）：已实现并计入 6 次预算，**未测试**；默认关闭，见 `configs/pipeline_v1.json` 的 `notes`。
- `kb_unavailable` / `retrieval_failed` 的规则兜底路径：代码已实现，测试注入的是假检索，未覆盖"真实 KB 缺失/抛错"。
- `/ping` 在 KB 数据缺失时返回 0 计数：未单测。
- `RoleRecord.status="budget_exhausted"`：枚举已定义，预算耗尽时角色记 rejected/failed，该值未使用。
- mood 级撤回（`Retraction.scope="emotion"`，如"刚才说的难过不算"）：规则已实现，未单测。
- `configs/pipeline_v1.json` 缺失/损坏时回退代码默认值：已实现，未单测。
- streaming `heartbeat` 事件（8s 静默）：未单测。
- 非常规中文否定（如"我怎么会生气"）不在保守规则覆盖内，属已知边界。
- 无真实模型密钥：未验证远程模型在此流水线下的行为；真实模型对照见评测报告的口径说明。

## 6. 环境备注

- `backend/requirements.txt` 是 Python 3.12 的旧 pin（pydantic 2.7 无 cp313 wheel，会触发 Rust 源码编译失败）；
  Python 3.13 请用 `backend/requirements-py313.txt`（本次实测通过的版本）。
- 新增 `backend/pytest.ini`（`pythonpath = .`），使仓库根与 `backend/` 下都能直接跑 pytest。
- `backend/data/kb/` 在 `.gitignore` 中已加例外（知识库是交付物），其余 `backend/data/*` 运行时数据仍不入库。
