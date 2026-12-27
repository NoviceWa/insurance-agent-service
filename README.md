# 安心保（Anxinbao）— AI 智能保险顾问与保险商城系统

[![CI](https://github.com/NoviceWa/insurance-agent-service/actions/workflows/ci.yml/badge.svg)](https://github.com/NoviceWa/insurance-agent-service/actions/workflows/ci.yml)

面向个人与家庭保障场景的 **多 Agent 智能保险顾问 + 全链路保险业务后端**（Monorepo），覆盖「注册登录 → 产品浏览与动态试算 → AI 顾问需求梳理与条款问答 → 人工确认保存保险方案 → 模拟投保出单 → 我的保单 → AI 理赔助手与理赔指引/PDF 申请表下载」完整闭环。

---

## 系统架构

```mermaid
flowchart TB
    FE["Frontend (React 18 + TypeScript + Vite + Ant Design)"]

    subgraph API["Backend: agent-service (FastAPI + Async SQLAlchemy 2.0)"]
        MW["RequestContextMiddleware (X-Request-ID + 耗时日志)"]
        RL["DistributedRateLimiter (Redis ZSET + Lua 滑动窗口)"]
        AUTH["JWT Bearer + Redis jti 黑名单鉴权"]

        subgraph BIZ["业务模块 (REST API /api/v1)"]
            M1["auth (注册/登录/刷新/登出)"]
            M2["product & pricing (产品/候选/试算模板/报价)"]
            M3["insurance_plan (方案管理/标记投保)"]
            M4["policy & claim (保单/理赔进度/理赔指引/PDF)"]
            M5["chat_thread & chat (会话管理/SSE流式对话)"]
        end

        subgraph AGENT["LangGraph 多 Agent 编排"]
            ORCH["IntentRouter (规则寒暄 + 置信度门控 + 关键词兜底)"]
            A1["Chitchat Agent (闲聊轮次控制)"]
            A2["Insurance Advisor Agent (选品/条款RAG/方案interrupt确认)"]
            A3["Claim Assistant Agent (保单卡片推送/理赔进度/理赔指引)"]
            FB["Fallback & HumanHandoff (动态澄清 + 连续2次自动转人工)"]
            MEM["MemoryCompressor (双水位线静默滚动摘要)"]
        end
    end

    PG[("PostgreSQL 16\n业务表 + LangGraph Checkpointer")]
    RD[("Redis 7\nJWT黑名单 + 分布式限流")]
    MV[("Milvus\n条款混合检索向量库")]
    LLM["DeepSeek LLM / DashScope Embedding"]

    FE -->|"HTTP / SSE (Vite Proxy /api)"| MW --> RL --> AUTH
    AUTH --> BIZ
    M5 --> ORCH
    ORCH --> A1 & A2 & A3 & FB
    A1 & A2 & A3 --> MEM
    BIZ --> PG
    A2 & A3 --> PG
    A2 -->|"RAG检索 (异常降级PG)"| MV
    A1 & A2 & A3 -->|"Context Middleware 组装"| LLM
    MEM -->|"TAG_NOSTREAM 静默摘要"| LLM
    AUTH & RL --> RD
```

---

## 核心工程亮点

1. **多 Agent 意图编排与人机协同（Human-in-the-Loop）**
   - 基于 LangGraph 构建「规则寒暄前置过滤 + LLM 结构化意图路由」主图，按意图分发至闲聊、保险推荐、理赔助手三个子 Agent。
   - 推荐方案落库前通过 `interrupt()` 暂停图状态并持久化至 PostgreSQL Checkpointer，前端用户点击「确认保存方案」后通过 `Command(resume=...)` 精确恢复执行。
   - 依托自定义事件流（`runtime.stream_writer`）实时向前端 SSE 推送推荐方案卡片、保单卡片与条款原文引用来源（支持句内角标跳转与侧栏原文溯源），并按消息 ID 合并持久化至会话历史。
2. **企业级三层记忆压缩与 Context Engineering**
   - **展示层与推理层解耦**：PostgreSQL Checkpointer 完整保留原始消息历史供前端回溯与审计；推理前通过 `@wrap_model_call` 中间件按 `summarized_count` 游标实时组装上下文并注入历史摘要，绝不篡改原始状态。
   - **历史工具结果折叠**：通过 `model_copy` 自动折叠历史轮次超过 300 字符的 `ToolMessage`（如 RAG 条款原文、产品列表 JSON），保留 `tool_call_id` 合法配对，同时 100% 完整保留当前轮次工具结果。
   - **中英文 Token 估算与硬上限兜底**：内置中英文混合权重估算器（中文 ~0.7 / ASCII ~0.25）配合 `trim_messages(..., strategy="last", start_on="human")` 兜底裁剪，绝不拆散 `tool_calls` 与 `ToolMessage` 配对，支持通过 `.env` 按场景配置预算（默认 `12000` / `4000`）。
   - **双水位线静默滚动摘要**：每轮对话后经 `compress_memory` 节点检查未压缩段 Token；未达高水位不触发以保护 Prompt Cache 前缀命中，触达高水位后保留最近 3 轮原文，携带 `TAG_NOSTREAM` 静默将更早对话增量合并为四栏结构化摘要（用户画像 / 已讨论产品 / 已保存方案与保单 / 待跟进事项）并推进游标，确保内部摘要绝不泄漏到前端 SSE 流。
3. **多级 Agent 容错与业务 Fallback 降级体系**
   - **意图置信度门控与规则救场**：意图路由同步输出 `confidence` 与动态澄清问句，低于 `0.6` 时主动拦截澄清防止误派子 Agent；LLM 路由异常时按风险优先级（`投诉/转人工 > 理赔 > 产品推荐`）自动降级为关键词规则路由。
   - **连续兜底自动升级转人工**：跨轮次追踪 `fallback_count`，第 1 次按上下文动态引导澄清，连续 2 次触发 `fallback` 自动升级路由至 `human_handoff`，命中正常业务自动归零。
   - **工具层 Error Boundary 与 RAG 降级**：`query_product_clause` 内置 `15s` 超时控制，Milvus 异常时自动回退读取 PostgreSQL 产品基础信息并附带防幻觉约束；其余业务工具将非法 UUID、越权与数据库异常转化为模型可自纠错的结构化提示，且 `save_insurance_plan` 严格保护 `GraphInterrupt` 信号、落库失败明确返回 `saved=False`。
4. **双 Token 安全认证与 0 秒登出吊销**
   - 密码采用 `pwdlib`（Argon2id）加盐单向哈希存储；认证采用短期 `access_token`（Bearer Header）+ 长期 `refresh_token`（`HttpOnly` Cookie）双令牌机制，前端收到 `401` 自动并发去重刷新并无感重试。
   - Token 内置唯一 `jti`，刷新令牌执行单次消费轮换（Refresh Token Rotation，旧令牌立即进黑名单防重放），退出登录时将双 Token 按剩余有效期写入 Redis 黑名单实现 0 秒吊销；生产模式（`APP_DEBUG=false`）启动时强制拦截默认弱签名密钥。
5. **分布式防刷与全链路可观测性**
   - 基于 **Redis `ZSET` + Lua 原子脚本** 实现分布式滑动窗口限流，保护 `/auth/register`、`/auth/login`、`/auth/refresh` 与 `/chat` 接口；Redis 异常时自动优雅降级至单机内存限流。
   - 自研 `RequestContextMiddleware` 为每次请求生成/透传 `X-Request-ID`，绑定至 `structlog.contextvars`，自动贯穿整条业务日志并输出接口耗时。
6. **生产级数据库与并发实践**
   - **分组取 Top-N**：`GET /api/v1/products/candidates` 采用 SQL 窗口函数 `ROW_NUMBER() OVER (PARTITION BY category ORDER BY id ASC)` 单条 SQL 完成多险种限额筛选。
   - **消除异步 N+1 查询**：所有多表嵌套查询统一通过 `selectinload` 链式预加载关联的方案项、产品与保单。
   - **并发幂等出单**：标记方案项已投保（`PATCH .../insured`）在事务内使用 `SELECT ... FOR UPDATE` 行级悲观锁 + 状态幂等判断，并配合 PostgreSQL 部分唯一索引 `uk_policies_user_product_active`（`WHERE status = 'active'`）与 `SAVEPOINT` 保护，原子完成方案项更新、方案状态机推进（`uninsured → applying → insured`）及保单 JSONB 快照落库，彻底杜绝跨方案重复出单。
   - **数据级防越权**：全部私有资源查询（含 SSE 流式对话建流前置校验）均将 `user_id` 写入 SQL `WHERE` 条件，非本人资源统一返回 `404` 防止 IDOR 探测。
7. **三层自动化测试体系与持续集成（CI）**
   - 构建 40 条 `pytest` 自动化测试：涵盖纯逻辑单测（`unit`）、基于 `httpx.ASGITransport` 的进程内 HTTP 契约与 P0 回归测试（`api`），以及基于 PostgreSQL `SAVEPOINT` 事务回滚与真实 Redis 7 的零脏数据集成测试（`integration`）。
   - 接入 GitHub Actions 流水线，每次推送自动并行执行零外部依赖的后端 `pytest` 套件与前端 TypeScript 生产构建门禁。

---

## 技术栈

| 层级 | 技术选型 |
| :--- | :--- |
| **前端** | React 18、TypeScript 5、Vite 6、Ant Design 5 |
| **后端框架** | Python 3.14、FastAPI、Uvicorn、Pydantic v2、pydantic-settings、structlog |
| **AI / RAG** | LangChain、LangGraph、langgraph-checkpoint-postgres、DeepSeek、DashScope、PyMilvus、MinerU |
| **数据与中间件** | PostgreSQL 16（asyncpg + SQLAlchemy 2.0 异步 ORM）、Redis 7（redis.asyncio）、Milvus |
| **安全认证** | PyJWT（HS256）、pwdlib（Argon2id） |
| **测试与 CI** | pytest、pytest-asyncio、httpx（ASGITransport）、GitHub Actions |

---

## 目录结构

```text
insurance/
├── .github/workflows/ci.yml       # GitHub Actions 持续集成流水线（后端 pytest + 前端构建）
├── agent-service/                 # FastAPI + LangGraph 后端服务
│   ├── app/
│   │   ├── agents/                # 多 Agent 编排（orchestrator / intent_router / chitchat / insurance_advisor / claim_assistant / middleware / memory_compressor / tools）
│   │   ├── common/                # SQLAlchemy Base 与时间戳 Mixin
│   │   ├── core/                  # 配置、日志、统一异常、JWT安全、Request-ID中间件、Redis分布式限流
│   │   ├── infra/                 # PostgreSQL 异步连接池、Redis 异步连接池、LangGraph Checkpointer
│   │   ├── modules/               # 分层业务模块（Router -> Service -> Repository -> Model/Schema/Exception）
│   │   │   ├── auth/              # 注册、登录、刷新、退出
│   │   │   ├── product/           # 产品列表、候选产品、产品详情、关键词搜索
│   │   │   ├── pricing/           # 动态保费试算模板、Mock 算价与报价单落库
│   │   │   ├── insurance_plan/    # 保险方案 CRUD、标记投保与自动出单
│   │   │   ├── policy/            # 保单列表与详情查询
│   │   │   ├── claim/             # 理赔记录、理赔指引与 PDF 申请表下载
│   │   │   ├── chat_thread/       # 会话管理与历史消息读取
│   │   │   └── chat/              # SSE 流式对话与中断恢复
│   │   ├── rag/                   # 条款切分、Embedding、Milvus 混合检索
│   │   └── main.py                # FastAPI 启动入口与生命周期管理
│   ├── data/                      # 原始保险条款/费率表 PDF 与理赔申请表模板
│   ├── scripts/                   # RAG 知识库入库脚本
│   ├── tests/                     # 三层自动化测试（unit / api 契约与 P0 回归 / integration 真库回滚）
│   ├── .env.example               # 环境变量模板
│   └── pyproject.toml
├── deploy/                        # 基础设施一键部署（PostgreSQL / Redis / Milvus / MinIO / etcd / Attu）
│   ├── docker-compose.yml
│   ├── milvus/user.yaml
│   └── postgres/init/             # 数据库初始化建表与种子 SQL
├── frontend/                      # React + Vite 前端应用
│   ├── src/                       # 首页商城、智能顾问页、投保流程页、保单与理赔中心抽屉
│   └── vite.config.ts
└── README.md
```

---

## 核心接口一览（`/api/v1`）

| 模块 | 方法与路径 | 需登录 | 说明 |
| :--- | :--- | :---: | :--- |
| **认证** | `POST /auth/register`、`POST /auth/login` | 否 | 注册 / 登录（签发 `access_token` + `HttpOnly` `refresh_token` Cookie，已限流） |
| **认证** | `POST /auth/refresh`、`POST /auth/logout` | 否 | 单次消费轮换刷新令牌（已限流） / 清除 Cookie 并将双 Token 写入 Redis 黑名单 |
| **产品** | `GET /products`、`GET /products/candidates`、`GET /products/{product_id}` | 否 | 产品列表、窗口函数分组候选、产品详情 |
| **试算** | `GET /products/{product_id}/pricing-schema`、`POST /premium/calculate` | 否 | 查询动态表单模板 / 按模板校验并生成报价单 |
| **保险方案** | `GET/PUT /insurance-plans/current`、`GET /insurance-plans`、`GET /insurance-plans/{plan_id}` | 是 | 方案列表、当前方案查询与保存、按 ID 查详情 |
| **保险方案** | `PATCH /insurance-plans/{plan_id}/items/{item_id}/insured` | 是 | 行级锁幂等标记已投保，更新方案状态并同步生成保单 |
| **保单** | `GET /policies`、`GET /policies/{policy_id}` | 是 | 查询保单列表（支持 `status` 筛选）与保单详情 |
| **理赔** | `GET /claims`、`GET /claims/{claim_id}`、`GET /claim-guides/{policy_id}` | 是 | 查询理赔记录、理赔详情与按险种生成的理赔指引 |
| **理赔** | `GET /claim-guides/application-form` | 否 | `FileResponse` 流式下载理赔申请表 PDF |
| **会话/对话** | `GET/POST /chat-threads`、`PATCH/DELETE /chat-threads/{id}`、`GET /chat-threads/{id}/messages` | 是 | 会话管理与历史消息/卡片状态读取 |
| **会话/对话** | `POST /chat` | 是 | SSE 流式多 Agent 对话与 `interrupt` 人工确认恢复（已限流） |

---

## 快速启动

### 环境要求
- **Docker & Docker Compose**（用于一键启动 PostgreSQL 16、Redis 7、Milvus 等中间件）
- **uv**（Python 包管理器，执行 `uv sync` 时会自动安装项目所需的 **Python 3.14**）
- **Node.js 18+ & npm**（用于运行 React + Vite 前端）
- **外部模型与解析密钥**：
  - `DEEPSEEK_API_KEY`（对话与意图路由 LLM）
  - `DASHSCOPE_API_KEY`（条款向量化 Embedding）
  - `MINERU_TOKEN`（首次执行 `scripts/ingest_rag.py` 解析条款 PDF）

### 核心环境变量说明（`agent-service/.env`）

| 变量名 | 是否必填 | 说明 |
| :--- | :---: | :--- |
| `APP_NAME` | 是 | 应用名称（如 `insurance-agent-service`） |
| `APP_HOST` / `APP_PORT` / `APP_DEBUG` | 否 | 监听地址、端口（默认 `8001`）与调试开关（线上建议 `false`，自动关闭 `/docs`） |
| `CORS_ORIGINS` | 否 | 允许跨域的前端域名，多个用英文逗号分隔 |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | 否 | PostgreSQL 连接信息（默认与 `deploy/docker-compose.yml` 一致） |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` / `REDIS_DB` | 否 | Redis 连接信息（默认与 `deploy/docker-compose.yml` 一致） |
| `JWT_SECRET_KEY` | 是 | JWT HS256 签名密钥（建议用 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成） |
| `REFRESH_COOKIE_SECURE` | 否 | 本地 HTTP 开发设 `false`，线上 HTTPS 设 `true` |
| `DEEPSEEK_API_KEY` / `CHAT_MODEL` | 是 | DeepSeek 密钥与对话模型名 |
| `AGENT_CONTEXT_MAX_TOKENS` / `CHITCHAT_CONTEXT_MAX_TOKENS` | 否 | 业务 Agent 与闲聊场景的上下文 Token 上限与摘要触发高水位（默认 `12000` / `4000`） |
| `MILVUS_HOST` / `MILVUS_PORT` / `MILVUS_COLLECTION_NAME` | 否 | Milvus 向量库连接与集合名 |
| `DASHSCOPE_API_KEY` / `EMBEDDING_MODEL` | 是 | RAG 条款向量化配置 |
| `MINERU_TOKEN` | 否 | 仅首次离线执行 `scripts/ingest_rag.py` 解析条款 PDF 时需要 |

### 1. 一键启动基础中间件
```bash
cd deploy
docker compose up -d
```
自动拉起 **PostgreSQL 16**（含初始化建表 SQL）、**Redis 7**、**Milvus**、**MinIO**、**etcd** 与 **Attu**。

### 2. 启动后端（`agent-service`，默认端口 `8001`）
```bash
cd agent-service

# 1. 复制环境变量模板并填写真实数据库、Redis、LLM 密钥
cp .env.example .env

# 2. 使用 uv 创建虚拟环境并安装依赖（会自动拉取 Python 3.14）
uv sync

# 3. 首次启动前将保险条款 PDF 向量化写入 Milvus（约需 1-2 分钟，仅首次执行）
uv run python scripts/ingest_rag.py

# 4. 启动后端服务
uv run python -m app.main
```
启动成功后（`APP_DEBUG=true`），可访问 `http://127.0.0.1:8001/docs` 查看 Swagger 接口文档。

### 3. 启动前端（`frontend`，默认端口 `5173`）
```bash
cd frontend
npm install
npm run dev
```
浏览器打开 `http://localhost:5173`（Vite 已配置 `/api` 代理至 `http://127.0.0.1:8001`）。

### 4. 运行自动化测试（`pytest`）
```bash
cd agent-service
uv sync --dev

# 日常 / CI 模式：零外部依赖运行单元测试 + FastAPI ASGI 契约与回归测试（约 0.3s）
uv run pytest -v

# 真库集成模式：连接 PostgreSQL 与 Redis 验证窗口函数 SQL、级联孤儿删除与 Lua 原子脚本（事务自动回滚，零脏数据）
uv run pytest -m integration -v
```
