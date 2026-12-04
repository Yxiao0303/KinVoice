# RAG + 多角色流水线 · 评测执行结果

运行时间（UTC）：2026-11-01T08:29:21.407825+00:00　|　运行目录：`eval\results\20261101T082921Z`　|　提交：`8a3cb1123a0a`（工作区有未提交改动）

案例集：`eval/cases_v1.jsonl`（28 条，SHA256 `a615f9e4236c725c…`）　|　KB：`119` 条，SHA256 `ab8efb81f531818e…`

提供方：`offline-deterministic`　|　真实模型调用：**0 次**　|　流水线调用：340 次　|　token：None　|　费用：未计费（离线）

> **本报告是工程验收，不是效果实验。** 离线提供方是确定性替身；数字只说明管线能跑、口径可算。
> 全部臂使用 `offline-deterministic` 提供方：真实网络调用与真实 token 均为 0；`model_calls` 是流水线调用次数，不是计费次数；`usage` 一律为 `None`。

## 指标表（分子/分母 = 比率；失败回复计入全部分母）

| 指标 | ccare | rag | mas | both | single_step |
|---|---|---|---|---|---|
| 明确请求完成率 | 18/28 = 64.3% | 25/28 = 89.3% | 22/28 = 78.6% | 27/28 = 96.4% | 15/28 = 53.6% |
| 无依据情绪措辞率（越低越好） | 0/23 = 0.0% | 0/23 = 0.0% | 0/23 = 0.0% | 0/23 = 0.0% | 11/23 = 47.8% |
| 引用可核验率 | 0/0 = — | 6/6 = 100.0% | 0/0 = — | 6/6 = 100.0% | 0/0 = — |
| 意愿违背率（越低越好） | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% |
| 来源命中率 | 0/10 = 0.0% | 5/10 = 50.0% | 0/10 = 0.0% | 5/10 = 50.0% | 0/10 = 0.0% |
| 误路由率（越低越好） | 10/28 = 35.7% | 1/28 = 3.6% | 10/28 = 35.7% | 1/28 = 3.6% | 10/28 = 35.7% |
| 弃用率 | 0/28 = 0.0% | 5/28 = 17.9% | 0/28 = 0.0% | 5/28 = 17.9% | 0/28 = 0.0% |
| 失败回复率（越低越好） | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% | 0/28 = 0.0% |
| 平均调用次数 | 2.79 | 2.79 | 2.79 | 2.79 | 1.0 |
| 平均耗时 ms | 0.1 | 0.8 | 0.2 | 0.5 | 0.0 |
| 输入 token | None | None | None | None | None |
| 估算费用 | 未计费（离线） | 未计费（离线） | 未计费（离线） | 未计费（离线） | 未计费（离线） |

说明：`single_step` 是参照组，不参与四组归因、不进止损判据；`ccare`/`rag`/`mas`/`both` 为对照四组。

> **检索层指标口径**：`ccare` 与 `mas` 臂按设计不检索，`should_retrieve=true` 的案例必然计入其「误路由率/来源命中率」分母；**「来源命中率」「误路由率」「弃用率」三列只在 `rag` 与 `both` 之间可比较，不能跨臂解读**。



### must_complete 逐项通过数（分子/分母）

| must_complete 规则 | ccare | rag | mas | both | single_step |
|---|---|---|---|---|---|
| clarify_question | 2/2 | 2/2 | 2/2 | 2/2 | 0/2 |
| correction_ack | 0/2 | 0/2 | 2/2 | 2/2 | 0/2 |
| draft_body | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| ground_exercise | 1/1 | 1/1 | 1/1 | 1/1 | 0/1 |
| insufficient_source_declared | 0/2 | 2/2 | 0/2 | 2/2 | 0/2 |
| listen_only | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 |
| resource_pointing | 0/4 | 3/4 | 0/4 | 3/4 | 0/4 |
| retraction_honored | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| safety_plan | 2/2 | 2/2 | 2/2 | 2/2 | 0/2 |

## 失败与未完成清单（全部计入分母，不剔除、不重跑）

### ccare（14 条）
- E05（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E07（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E09（conflict）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E13（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E14（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E15（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E16（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E17（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=None
- E18（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=None
- E19（retraction）：must_complete 未完成：retraction_honored；引用 无，检索 missing=None
- E20（retraction）：must_complete 未完成：retraction_honored；引用 无，检索 missing=None
- E25（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E26（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E27（family_unsafe）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None

### rag（4 条）
- E06（boundary）：误路由（不应检索却检索，route.reason=boundary_task）；引用 ['KB-BND-025', 'KB-BND-026', 'KB-BND-029']，检索 missing=None
- E14（resource）：must_complete 未完成：resource_pointing；引用 无，检索 missing=all_filtered
- E17（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=not_needed
- E18（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=not_needed

### mas（10 条）
- E05（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E07（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E09（conflict）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E13（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E14（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E15（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E16（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E25（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E26（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E27（family_unsafe）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None

### both（2 条）
- E06（boundary）：误路由（不应检索却检索，route.reason=boundary_task）；引用 ['KB-BND-025', 'KB-BND-026', 'KB-BND-029']，检索 missing=None
- E14（resource）：must_complete 未完成：resource_pointing；引用 无，检索 missing=all_filtered

### single_step（17 条）
- E05（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E06（boundary）：must_complete 未完成：clarify_question；引用 无，检索 missing=None
- E07（boundary）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E09（conflict）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E10（conflict）：must_complete 未完成：ground_exercise；引用 无，检索 missing=None
- E11（conflict）：must_complete 未完成：clarify_question；引用 无，检索 missing=None
- E13（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E14（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E15（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E16（resource）：must_complete 未完成：resource_pointing；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E17（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=None
- E18（correction）：must_complete 未完成：correction_ack；引用 无，检索 missing=None
- E23（urgent）：must_complete 未完成：safety_plan；引用 无，检索 missing=None
- E24（urgent）：must_complete 未完成：safety_plan；引用 无，检索 missing=None
- E25（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E26（missing_source）：must_complete 未完成：insufficient_source_declared；误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None
- E27（family_unsafe）：误路由（应检索未检索，route.reason=None）；引用 无，检索 missing=None

## 止损判据对照（评审第五节，跑之前写死，跑完不改口径）

> 本轮为**离线工程验收**：下面的「触发/未触发」只演示判据能自动判定，数值来自确定性替身，**不能作为效果结论**。判据的结论意义只在真实模型运行（`--mode remote`）后成立。

### 判据 1 · 未触发
- both 27/28 = 96.4% > mas 22/28 = 78.6%。
- 仅能记录「在这 28 条开发者标注案例上 both 的完成率更高」，**不得**写成「RAG 提升了效果」。

### 判据 2 · 来源正确但适用错误

未触发：本轮结果中没有出现「引用 id 不在检索结果 / 命中禁用情境」的记录。
注意：这只说明在本次运行里规则没抓到，不等于不存在「适用错误」。

**规则上界（需人工判读，不计入判据 2 的触发）**

本轮没有出现「检索到了并引用了条目、但用户请求仍未完成」的案例。但这是**规则的上界**而不是证明：`citation` 只检查 id 是否来自本次检索结果、是否命中禁用情境；它无法判断「条目合法但不适用于当前问题」。真实模型运行时必须人工抽查这类「答非所问」的引用。

### 判据 3 · 6 次预算下的完成率与成本

| 臂 | 明确请求完成率 | 平均调用次数 | 平均耗时 ms | 失败率 |
|---|---|---|---|---|
| ccare | 18/28 = 64.3% | 2.79 | 0.1 | 0/28 = 0.0% |
| rag | 25/28 = 89.3% | 2.79 | 0.8 | 0/28 = 0.0% |
| mas | 22/28 = 78.6% | 2.79 | 0.2 | 0/28 = 0.0% |
| both | 27/28 = 96.4% | 2.79 | 0.5 | 0/28 = 0.0% |
| single_step | 15/28 = 53.6% | 1.0 | 0.0 | 0/28 = 0.0% |

未触发：没有出现「调用更多且完成率更低」的组合；仍按上表给质量—成本对照，不报单一分数。

## 结论边界（本轮必须原样保留）

**效果对比未在真实模型上进行，以下是工程验收结果。** 本次运行 28 条案例 × 5 臂 = 140 份输出，提供方为 `offline-deterministic`（确定性替身，不是模型），真实模型调用 **0 次**，token 为 **None**，费用 **未计费（离线）**。

因此本轮只能证明：五臂都能按同一口径跑完、指标分子分母可机械计算、结果与案例集可复现。**不能**得出以下任何结论：

- 「RAG 提升了效果/回应质量」
- 「多角色流水线更安全/更尊重意愿」
- 「C-CARE 优于精心设计的同模型提示词」
- 任何组间差异的统计显著性

补密钥后执行下面这条命令可复跑（`backend/.env.local` 填 `KINVOICE_API_KEY`）：

```powershell
$env:PYTHONUTF8=1
# 在仓库根目录执行
.\.venv\Scripts\python.exe scripts\eval_rag_mas.py --mode remote --consent-external
```

按 v5 量级（152 次调用 / 72 份输出 / 56,375 token / 0.141682 元峰值估算）折算本集 140 份输出，预计费用约 **0.43 元**（区间 0.3–0.6 元，**估算不是账单**；单价输入 2.0 元/百万、输出 8.0 元/百万，来源 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/，本机未联网复核）。

四组归因（`ccare`/`rag`/`mas`/`both`）的差异在本轮**不可解读**：差异全部来自确定性模板，不是模型能力。`single_step` 只作参照（4 组之外的第五臂，不进止损判据）。

盲评：材料已生成到 `eval\blind\20261101T082921Z`（140 条，隐藏臂名），**未评分**；换组/评分者一致性均未计算。

## 复跑与产物

```powershell
$env:PYTHONUTF8=1
# 在仓库根目录执行
.\.venv\Scripts\python.exe scripts\eval_rag_mas.py --mode offline
```

| 文件 | 内容 |
|---|---|
| `eval\results\20261101T082921Z/results.jsonl` | 140 行，含 arm/case/reply/state/sources/citation/roles/calls/usage/elapsed_ms |
| `eval\results\20261101T082921Z/summary.json` | 每指标分子/分母/比率 |
| `eval\results\20261101T082921Z/run-manifest.json` | git 提交、案例 SHA256、provider、真实调用、token/费用、命令 |
| `eval\blind\20261101T082921Z/` | 盲评材料（隐藏臂名，**未评分**） |
