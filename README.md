# KinVoice v0.7.0 · C-CARE 本机个人版

当前版本 **v0.7.0**（原称 v0.7）聚焦大学生的亲子沟通。你可以在本机讲自己的真实经历，在三思中用自己的话练习，也可以主动记录个人事实与沟通偏好。C-CARE 根据用户原话、当前意愿和家庭安全线索限制支持策略。回复下方可按需展开公共资料来源与检查记录。

已实现登录、对话、暂停、清空、账号删除、技术讲解与记录导出、依据面板、纠错入口与可编辑草稿。用户不再预选"先听/理清/表达"——由流水线从当前这句话判断意图；每条回复里三个角色（检索/对话/审核）各说一句，正文就是对话角色通过审核后的回应；另有「查看思考过程」展示可核对的处理轨迹（模型原始思考仅在服务商返回时显示，并明确标注）。网站可以显示后端处理阶段；检测到断连后取消本地任务，停止启动后续步骤。服务商已收到的请求仍可能继续处理或计费。

离线模式用本机规则和公共资料回应。虚构案例可用于试用或复测。历史真实模型对照使用 DeepSeek `deepseek-chat`（28 例 × 5 臂）。专业审阅、人工盲评和真人效果验证仍待完成。

## 2026-11-01 改造：RAG + 多角色流水线

- 方案→实现→证据：[docs/RAG_MAS_REQUIREMENTS_TRACE_2026-11-01.md](docs/RAG_MAS_REQUIREMENTS_TRACE_2026-11-01.md)
- 演示说明：[docs/RAG_MAS_DEMO_2026-11-01.md](docs/RAG_MAS_DEMO_2026-11-01.md)
- 知识库：`backend/data/kb/kb_v1.jsonl`（119 条，四类；来源台账 `docs/kb/SOURCES_2026-11-01.md`）
- 角色与约束配置：`configs/pipeline_v1.json`、`configs/retrieval_v1.json`
- 评测报告：`docs/evaluation/2026-11-01-rag-mas/summary.md`（正式 run `20261101T095233Z`，DeepSeek `deepseek-chat`；
  另有离线工程验收报告存档 `offline-engineering-run-20261101T082921Z.md`）
- 验收证据：`docs/verification/2026-11-01-rag-mas/`

## 在本机运行

建议 Python 3.13（3.12 仍可跑旧代码；新依赖见 `backend/requirements-py313.txt`）。在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-py313.txt
.\scripts\Start-RagMas.ps1          # RAG+多角色，离线确定性模式，http://127.0.0.1:8770
.\scripts\Start-Local.ps1           # 本地模型（Ollama 默认端点），http://127.0.0.1:8771
.\scripts\Start-Demo.ps1            # 旧 v0.5 demo 模式，http://127.0.0.1:8765
```

打开页面后登录或创建本地账号。可以直接在聊天框讲自己的经历，也可以在「个人记忆」中添加并确认事实或偏好。

测试命令如下。

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
node --test "tests/*.test.mjs"
.\.venv\Scripts\python.exe scripts\verify_acceptance.py --out work/acceptance.json    # 8 演示场景 + 5 项工程验收
```

模型模式：复制 `backend/.env.local.example` 为 `backend/.env.local`，填新密钥、把 `KINVOICE_MODE` 改为 `remote`；不要提交这个文件，也不要使用旧历史中暴露过的凭证。配置预检和真实连通检查见 [模型接入说明](docs/MODEL_CONNECTION_2026-10-23.md)。评测复跑：`scripts/eval_rag_mas.py --mode remote --consent-external`。

## 三思与个人记忆

用 `Start-RagMas.ps1` 启动离线网站，登录后打开 **三思**，选「今晚先暂停考研话题」和「对方继续追问」。自己试说「我今晚先不聊考研，等我想好了再说」，查看教练的一句反馈和引用。可以重试、换分支或结束，结束后可选一项偏好并确认。

例如保留「草稿用短句」后，点击「开始新的对话」，发送「家里又催考研，帮我起草回复，今晚先暂停这个话题」。回复可查看两种草稿的规则审核结果和选用理由。同轮补上「写详细一点」可覆盖短句偏好。到「个人记忆」可查看依据、适用范围和更新时间，也可以更正、撤回、删除，或导出账号的记忆和反馈。

- 三思提供考研、求职两个固定情境。角色用受控台词，教练用规则和公共知识库。检测到可能的真实求助会停演，确认存在真实风险后显示现有安全模板。模拟台词只留在临时状态里，主动选留并确认的原句可作为表达记忆查看。
- 默认 `both` 流程按考研、就业或一般情境匹配记忆。本轮明确意愿优先。事实和选留原句作为相关记忆提示，仅在页面查看。短句和详细候选排序限离线、适配的暂停话题草稿。资料反馈只对符合引用条件的资料排序，同场景同一对象少于两次反馈时沿用默认分数。
- 匹配分来自词项与字符相似度，排序分加上账号内反馈调整，审核状态记录实际检查。均无概率含义。演练可自评前后准备度，规则只提示是否说出了边界。在未练过的场景中能否清楚说出自己选择的边界，需要后续用户测试。心理健康效果需另行验证。

设计参考 [Rehearsal](https://doi.org/10.1145/3613904.3642159) 的受控分支与反馈、[Reflexion](https://papers.neurips.cc/paper_files/paper/2023/hash/1b44b878bb782e6954cd888628510e90-Abstract-Conference.html) 的反馈到记忆思路，并参考[模型置信度研究](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6733cf15e10e2cd1d59af033c3bb8507-Abstract-Conference.html)标注排序和审核的含义。

## 演示与技术材料

- [v0.5 答辩 PPT、讲稿与现场演示流程](docs/presentation/README.md)：12 页，10 页主讲、2 页备答，含 90 秒固定案例流程。
- [v0.5 功能与工程验证](docs/STREAMING_DEMO_UPGRADE_2026-10-23.md)：阶段事件、取消任务、技术记录和隐私边界。
- [C-CARE 技术与创新边界](docs/CCARE_V2_TECHNICAL_POSITION.md)：已实现机制、待验证假设、强基线与消融设计。
- [工程验证记录（v0.6）](docs/verification/2026-11-01-rag-mas/README.md)：246 项后端测试、38 项前端测试；这些数字不代表模型准确率或心理支持效果。
- [开发与运行说明](docs/CCARE_DEVELOPMENT.md)：早期原型说明；v0.5 阶段进度与取消行为以本页和升级说明为准。
- [上传范围与历史敏感文件说明](docs/PUBLICATION_2026-10-24.md)。

离线检查可运行 `.venv/Scripts/python.exe scripts/check_ccare.py` 和 `node --test tests/web-session.test.mjs tests/web-stream.test.mjs`。后端测试禁止外部 HTTP 传输，不消耗模型调用。

## 数据与使用范围

本机版只接受回环地址访问。它提供沟通练习和倾听支持，专业审阅与效果验证仍待完成。账号数据库保存登录信息、个人记忆和按回合提交的反馈。聊天只留在页面内存，三思台词保存在本地服务的临时会话里。技术记录不导出对话原文、生成回复、个人记忆、账号和密钥。外部模型在同意后接收本轮消息、最近聊天、处理状态、候选回应及相关公共资料。记忆和反馈可能影响发送的策略和资料顺序，记忆原文、反馈记录和模拟台词都留在本机。清空或暂停不能撤回已外发数据。

旧快应用源码保留，尚未适配新认证与接口。旧入口 `app.legacy_main` 已阻断启动，不应部署。下方内容保留为历史说明，不代表新版网站当前开放的功能。

## 历史项目说明

> 前端：快应用（Quick App） | 后端：FastAPI + SQLite | AI：LLM 大模型  
> 通过 AI 陪伴对话、家庭组、传承笔记、语音合成，促进家庭成员间的沟通与记忆传承。

---

## 一、项目结构

```
KinVoice/
├── src/                         # ★ 快应用前端源码
│   ├── app.ux                   # 入口：全局注入 $utils/$apis/$user，触发身份初始化
│   ├── manifest.json            # 应用配置 + 路由表
│   ├── assets/
│   │   └── styles/              # variables.less, mixins.less, style.less
│   ├── pages/
│   │   ├── Main/                # 单页容器（if 指令切换 4 个 Tab 组件）
│   │   ├── ProfileDetail/       # 用户档案详情（Markdown 阅读/编辑）
│   │   ├── Family/              # 家庭组管理（创建/加入/成员列表）
│   │   ├── FamilyJoin/          # 加入家庭组（输入 ID + 密码）
│   │   ├── ChatRoom/            # 家庭聊天室（私聊/群聊，轮询消息）
│   │   ├── BreakIce/            # 破冰页（独立页，家庭聊天入口）
│   │   └── About/               # 关于页面
│   ├── components/
│   │   ├── CompanionTab/        # Tab 1：Cloudie AI 陪伴对话
│   │   ├── BreakIceTab/         # Tab 2：破冰页入口
│   │   ├── MemoryTab/           # Tab 3：传承笔记（文件夹 + 笔记 CRUD）
│   │   ├── ProfileTab/          # Tab 4：我的（头像/昵称/菜单）
│   │   └── Tabbar/              # 底部 TabBar（事件驱动切换）
│   ├── helper/
│   │   ├── ajax.js              # 网络层：Promise 封装 @system.fetch（超时 20s）
│   │   ├── userIdentity.js      # 用户身份：设备 UUID + 昵称（storage 持久化）
│   │   ├── utils.js             # 工具方法（showToast, queryString 等）
│   │   ├── navigate.js          # 路由封装（safePush/safeBack）
│   │   ├── errorCodes.js        # 错误码体系
│   │   └── apis/                # 业务接口层
│   │       ├── config.js        # baseUrl 配置
│   │       ├── chat.js          # /chat 对话
│   │       ├── cards.js         # /folders, /cards 笔记
│   │       ├── profiles.js      # /profiles 档案
│   │       ├── family.js        # /family 家庭组
│   │       ├── chatroom.js      # /chatroom 聊天室
│   │       └── index.js         # 聚合导出到 $apis
│   └── CardDemo/                # 快应用卡片示例（厂商专属）
│
├── backend/                     # ★ FastAPI 后端
│   ├── start.py                 # 一键启动脚本
│   ├── init_db.py               # 建表 + 迁移脚本
│   ├── .env / .env.example      # LLM_API_KEY 等环境变量
│   ├── data/kinvoice.db         # SQLite 数据库
│   └── app/
│       ├── main.py              # FastAPI 入口（11 个路由 + CORS + 异常处理）
│       ├── config.py            # Pydantic Settings 配置管理
│       ├── api/                 # 路由层
│       │   ├── chat.py          # POST /chat — Cloudie 陪伴对话（核心）
│       │   ├── memory.py        # CRUD /folders, /cards — 传承笔记
│       │   ├── summarize.py     # POST /chat/summarize — 对话总结
│       │   ├── profile.py       # CRUD /profiles — 用户档案
│       │   ├── profile_ai.py    # /profile/ai — AI 档案编写
│       │   ├── cards_ai.py      # /cards/ai — AI 卡片提取
│       │   ├── family.py        # /family — 家庭组管理
│       │   ├── chatroom.py      # /chatroom — 家庭聊天室
│       │   ├── tts.py           # /tts — 文本转语音
│       │   └── replica.py       # /replica — 音色克隆
│       ├── services/            # 业务逻辑层
│       │   ├── llm_service.py   # LLM 调用封装（兼容 OpenAI 接口）
│       │   ├── cloudie_prompt.py # Cloudie 系统提示词工程
│       │   ├── profile_writer.py # AI 档案编写服务
│       │   ├── card_summarizer.py # 对话→传承笔记提取
│       │   ├── search_service.py  # FTS5 全文检索
│       │   ├── family_service.py  # 家庭组业务逻辑
│       │   ├── tts_service.py     # TTS 语音合成
│       │   └── replica_service.py # 音色克隆服务
│       ├── models/              # ORM 数据模型
│       │   ├── card.py          # Conversation + ChatMessage + Card + Folder
│       │   └── profile.py       # FamilyMember（用户档案）
│       ├── schemas/             # Pydantic 请求/响应模型
│       ├── middleware/
│       │   └── user_identity.py # X-User-Id 提取中间件
│       ├── db/
│       │   └── session.py       # 异步 SQLAlchemy 引擎 + Session
│       └── utils/
│           └── logger.py        # loguru 日志配置
│
├── scripts/                     # 前端辅助脚本
├── DEBT.md                      # 技术债务 + 常见错误排查
├── env-requirement.md           # 环境要求
└── package.json                 # 前端依赖
```

---

## 二、核心功能

### 2.1 Cloudie AI 陪伴对话

主 Tab，AI 温暖陪伴者。后端 chat.py 自动编排：
- 每次对话注入用户档案 + FTS5 全文检索上下文
- 对话结束后 fire-and-forget 后台提取档案更新 + 传承卡片
- 支持主动标记 `<!--PROFILE-->` / `<!--CARD-->` 触发即时保存

```
用户输入 → POST /chat → 注入档案 + 检索上下文 → LLM 回复
                                    └→ 后台：更新档案 / 提取卡片
```

### 2.2 家庭组

创建/加入家庭组（8 位 ID + 6 位密码），成员管理。

| 接口 | 功能 |
|------|------|
| POST `/family/create` | 创建家庭组 |
| POST `/family/join` | 加入家庭组 |
| GET `/family/my-group` | 查询我的家庭组 |
| POST `/family/leave` | 退出家庭组 |

### 2.3 家庭聊天室

私聊 + 群聊，轮询增量拉取消息。

| 接口 | 功能 |
|------|------|
| POST `/chatroom/send` | 发送消息 |
| GET `/chatroom/messages` | 增量拉取（after_id 轮询） |
| GET `/chatroom/conversations` | 聊天列表 |

### 2.4 传承笔记

文件夹 + Markdown 笔记 CRUD，支持长按移动、编辑、删除。

| 接口 | 功能 |
|------|------|
| CRUD `/folders` | 文件夹管理 |
| CRUD `/cards` | 笔记增删改查 |
| POST `/chat/summarize` | AI 从对话中自动总结笔记 |

### 2.5 用户档案

每用户一份 Markdown 档案，阅读/编辑双模式。  
Cloudie 对话中可自然语言更新档案（后台 AI 提取）。

| 接口 | 功能 |
|------|------|
| GET `/profiles/mine` | 获取我的档案 |
| POST/PUT/DELETE `/profiles` | 创建/更新/删除 |
| POST `/profile/ai/extract` | AI 从对话更新档案 |

### 2.6 TTS 语音 + 音色克隆

文本转语音（8 种系统音色 + 自定义音色），支持声音复刻。

| 接口 | 功能 |
|------|------|
| POST `/tts` | 文本→WAV 音频 |
| GET `/tts/voices` | 可用音色列表 |
| POST `/replica/create` | 上传录音创建音色 |
| GET `/replica/list` | 自定义音色列表 |

---

## 三、前端架构

### 3.1 单页容器 + Tab 组件

4 个 Tab 通过 MainPage 容器 + `if` 指令切换，Tabbar 用 `$dispatch('tabchange')` 事件驱动。  
每个 Tab 组件通过 `if` 指令控制创建/销毁，`onInit` 时重置数据 + 加载。

```
MainPage
  ├─ if tab === 'companion' → CompanionTab
  ├─ if tab === 'breakice'   → BreakIceTab
  ├─ if tab === 'memory'     → MemoryTab
  └─ if tab === 'profile'    → ProfileTab
```

### 3.2 通信架构

```
页面/组件
  → $apis.xxx.method()          # 业务接口层
    → $ajax.get/post/put/delete()  # 网络封装层
      → @system.fetch               # 快应用原生
        → HTTP → FastAPI 后端
```

### 3.3 用户身份

`userIdentity.js` 管理设备 UUID + 昵称：
- 模块加载时生成 `eagerUuid`，确保 `getUserId()` 永远有值
- `app.ux onCreate()` 触发 `init()` → 从 storage 恢复 UUID + 昵称
- 所有 API 请求自动注入 `X-User-Id` Header
- 未注册用户点击头像即可设置昵称完成登录

### 3.4 前端 API 接口

| 调用方式 | HTTP | 说明 |
|---------|------|------|
| `$apis.chat.sendMessage({message, history})` | POST `/chat` | 陪伴对话 |
| `$apis.cards.list({folder_id?, limit?})` | GET `/cards` | 笔记列表 |
| `$apis.cards.create({title, content, folder_id?})` | POST `/cards` | 创建笔记 |
| `$apis.cards.update(id, data)` | PUT `/cards/{id}` | 更新笔记 |
| `$apis.cards.remove(id)` | DELETE `/cards/{id}` | 删除笔记 |
| `$apis.folders.list()` | GET `/folders` | 文件夹列表 |
| `$apis.folders.create({name})` | POST `/folders` | 创建文件夹 |
| `$apis.profiles.mine()` | GET `/profiles/mine` | 获取我的档案 |
| `$apis.profiles.create({content_md})` | POST `/profiles` | 创建档案 |
| `$apis.profiles.update(id, data)` | PUT `/profiles/{id}` | 更新档案 |
| `$apis.family.create({nickname})` | POST `/family/create` | 创建家庭组 |
| `$apis.family.join({family_id, password})` | POST `/family/join` | 加入家庭组 |
| `$apis.family.getMyGroup()` | GET `/family/my-group` | 查询家庭组 |
| `$apis.chatroom.send({conversation_id, message})` | POST `/chatroom/send` | 发送消息 |
| `$apis.chatroom.getMessages({conversation_id, after_id})` | GET `/chatroom/messages` | 拉取消息 |

---

## 四、后端架构

### 4.1 技术栈

| 组件 | 用途 |
|------|------|
| FastAPI 0.115 | Web 框架 |
| SQLAlchemy 2.0（异步） | ORM |
| aiosqlite | SQLite 异步驱动 |
| httpx | LLM API 调用 |
| Pydantic 2.7 | 数据校验 |
| loguru | 日志 |

### 4.2 数据模型

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  family_members  │     │   conversations   │     │     cards       │
│─────────────────│     │──────────────────│     │─────────────────│
│ id (PK)         │     │ id (PK)           │     │ id (PK)         │
│ user_id         │     │ title             │     │ title           │
│ name            │     │ user_id           │     │ content (MD)    │
│ content_md      │     │ family_id         │     │ author          │
│ relation        │     │ type (ai/private  │     │ folder_id (FK)  │
│ birth_date      │     │        /group)     │     │ family_id       │
│ created_at      │     │ created_at        │     │ created_at      │
│ updated_at      │     └───────┬──────────┘     │ updated_at      │
└─────────────────┘             │                 └────────┬────────┘
                                │ 1:N                      │ N:1
                                ▼                          ▼
                    ┌──────────────────┐     ┌─────────────────┐
                    │  chat_messages    │     │    folders      │
                    │──────────────────│     │─────────────────│
                    │ id (PK)          │     │ id (PK)         │
                    │ conversation_id  │     │ name            │
                    │ role / sender_id │     │ family_id       │
                    │ content          │     │ created_at      │
                    │ created_at       │     └─────────────────┘
                    └──────────────────┘
```

### 4.3 路由注册（main.py）

```
/               → 健康检查
/chat           → Cloudie 陪伴对话
/chat/summarize → 对话总结
/folders        → 文件夹 CRUD
/cards          → 笔记 CRUD
/cards/ai       → AI 卡片提取
/profiles       → 用户档案 CRUD
/profile/ai     → AI 档案编写
/family         → 家庭组管理
/chatroom       → 聊天室
/tts            → 文本转语音
/replica        → 音色克隆
```

---

## 五、环境变量

后端 `.env` 配置：

| 变量 | 说明 | 必填 |
|------|------|------|
| `LLM_API_KEY` | LLM 接口密钥 | 是 |
| `LLM_API_BASE` | LLM 接口地址 | 是 |
| `LLM_MODEL` | 模型名称 | 否（默认 qwen-plus） |
| `DATABASE_URL` | 数据库连接 | 否（默认 SQLite） |
| `LOG_LEVEL` | 日志级别 | 否（默认 INFO） |
| `TTS_APP_ID` | vivo TTS App ID | 否 |
| `TTS_APP_KEY` | vivo TTS App Key | 否 |

前端 `src/helper/apis/config.js`：`baseUrl` 指向后端地址。

---

## 六、启动

### 后端

```bash
cd backend
cp .env.example .env        # 编辑填入 LLM_API_KEY
python init_db.py           # 初始化数据库
uvicorn app.main:app --reload --port 8000
```

### 前端

```bash
npm install                 # 安装依赖
npm run start               # hap server --watch（模拟器预览）
npm run build               # 编译 rpk 包
```

模拟器预览时前端默认请求 `http://localhost:8000`。真机调试需将 `config.js` 中的 `baseUrl` 改为电脑局域网 IP。

---

## 七、设计原则

- **单页容器**：4 个 Tab 共用 MainPage，避免页面频繁销毁重建
- **解耦优先**：AI 服务（Cloudie / Profile / Cards）各有独立 prompt + API，chat.py 统一编排
- **身份透明**：设备 UUID 自动管理，用户无感知；昵称即登录
- **渐进增强**：前端离线降级，后端 Mock 兜底，不阻塞核心体验
- **组件化**：Tab 组件通过 `data:` + `if` 指令控制生命周期
