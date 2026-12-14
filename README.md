# Runa — 面向微信与中国互联网生态的个人通用执行 AI Agent OS

> **Runa** 是一个以**微信**为核心自然语言交互入口、将开放式目标转化为**可执行、可核验、可恢复、可审计**跨平台真实业务闭环的个人通用执行 Agent 系统（Personal Execution AI Agent OS）。

---

## 1. 核心架构理念与产品特性

1. **双模态无缝协同（WeChat Companion + Runa OS Control Plane）**
   - **微信协同入口**：支持腾讯官方维护的 [`@tencent-weixin/openclaw-weixin`](https://github.com/Tencent/openclaw-weixin) 个人微信扫码桥接、企业微信 Webhook 接入，以及开箱即用的内置高保真微信协同终端；在对话流内原生承载任务进度卡、跨平台比价卡、**Sentinel 交易前绑定参数哈希审批卡**、`WAITING_HUMAN` 人工接管卡与 **Independent Verifier 外部订单凭证卡**。
   - **Runa OS 控制平面**：基于 `React + TypeScript + Vite + Pure Vanilla CSS` 构建，涵盖任务 12 态状态机 DAG 与证据链、全网同规格 9 列比价核验台、Sentinel 审批与间接 Prompt Injection 实时检测沙箱、隔离浏览器 Profile 与多端执行节点管理、版本化 Skill 资产沉淀库与 XXL-Job 定时巡检中心。
2. **Agent 自主决策 + 确定性分级执行 + 独立外部核验**
   - **模型无关（Model-Agnostic）**：支持在线热切换任意 OpenAI 兼容大模型（OpenAI / DeepSeek / Qwen / GLM / 本地 Ollama），并内置高保真确定性智能规划兜底引擎，零外部密钥即可完整跑通全部核心闭环。
   - **逐级执行路由（L1 → L4）**：优先官方结构化 API → Playwright 确定性网页采集 → 用户显式授权的本地隔离浏览器 Profile（零 Cookie 集中导出）→ 遇到登录失效/验证码/风控时安全挂起进入 `WAITING_HUMAN` 请求人工接管，绝不破解风控或绕过平台限制。
   - **独立验证器（Independent Verifier）**：绝不把大模型自述当作真实执行结果；所有跨源报价强制对齐人数、币种、含税结算总价、退改条件与 `observed_at` 时间戳，诚实披露未覆盖渠道；所有订单必须反查上游订单账本取得真实外部订单号方可标记 `SUCCEEDED`。
3. **12 态有副作用状态机与“超时先查后试”零重单保证**
   - 状态流转：`CREATED → PLANNING → EXECUTING → WAITING_APPROVAL / WAITING_HUMAN / VERIFYING → UNKNOWN_OUTCOME → RECONCILING → SUCCEEDED / PARTIAL / FAILED / CANCELLED`。
   - 双层幂等屏障（Redis `SET NX EX` 分布式锁 + PostgreSQL `external_orders.idempotency_key` 唯一约束）：提交超时进入 `UNKNOWN_OUTCOME`，禁止盲目重试或直接取消，必须通过 `OrderReconciler` 先反查外部账本再恢复，实现 **100% 零重复副作用**。
4. **Sentinel 执行边界安全护盾（Security by Design）**
   - 强制驻守工具执行边界（L0–L4 风险分级）：高风险交易签发绑定 `SHA-256(canonical_params)` + Redis 防重放 `approval_nonce` + TTL 的一次性执行令牌；下单前强制二次核价（`reprice_before_commit`），发生涨价漂移自动熔断旧审批单。
   - **四层间接 Prompt Injection 防御**：剥离网页隐藏 HTML 注释与 `display:none`/`opacity:0` 恶意节点，阻断指令劫持与凭证外带 URL，并对审计日志中的手机号、身份证、Token 实施不可逆脱敏。

---

## 2. 轻量级生产技术栈

| 层级 | 选型 | 核心职责 |
|---|---|---|
| **后端核心** | `Python 3.12` + `FastAPI` + `SQLAlchemy 2.0` + `Pydantic v2` | 12 态编排引擎、可替换规划器、Sentinel 安全边界、独立 Verifier/Reconciler、REST + WebSocket |
| **前端工作台** | `React 19` + `TypeScript` + `Vite 8` + `Pure Vanilla CSS` | 东方现代器物质感双模态界面（微信协同终端 + 5 大控制平面工作台） |
| **持久化数据库** | `PostgreSQL 16` (`postgres:16-alpine`) | 10 张核心关系与 JSONB 表（任务、步骤、报价、审批、外部订单账本、节点、Skill、巡检、消息、脱敏审计） |
| **缓存与分布式锁** | `Redis 7` (`redis:7-alpine`) | 幂等锁、审批防重放 Nonce、一次性执行令牌、OpenClaw 消息去重、节点心跳（含内存自动降级） |
| **事件流总线** | `Apache Kafka 3.8` (KRaft 无 ZooKeeper 单节点) | `runa.inbound.messages` / `tasks.commands` / `tasks.events` / `approvals.events` 异步事件解耦（含内存自动降级） |
| **分布式定时调度** | `XXL-Job 2.4.1` + `MariaDB 11` + 内置 `APScheduler` 双保险 | 驱动低价余票定时巡检、过期审批回收、`UNKNOWN_OUTCOME` 超时订单自动对账 |

---

## 3. 工程目录结构

```text
Runa/
├── docker-compose.yml                 # 单机轻量中间件编排 (PG 16 + Redis 7 + Kafka KRaft + XXL-Job 2.4.1)
├── scripts/
│   └── start.sh                       # 一键拉起基础设施、XXL-Job 调度服务、FastAPI 后端与 Vite 前端
├── infra/
│   └── xxl-job/
│       ├── init.sql                   # XXL-Job 2.4.1 标准库表与 Runa 执行器/三大默认任务种子
│       └── xxl_admin_lite.py          # XXL-Job 2.4.1 协议兼容轻量调度服务端（免 Docker Hub 限流即开即用）
├── docs/
│   ├── 01-RESEARCH-AND-BENCHMARK.md   # Muse from Meta / OpenClaw / 微信插件事实核验与技术路线 ADR
│   ├── 02-PRD.md                      # 产品需求文档、双端卡片协议、三大标杆场景与量化验收门禁
│   ├── 03-ARCHITECTURE.md             # 系统架构规范、10 表 DDL、Kafka/XXL-Job 协议与全量 API 契约
│   ├── 04-DESIGN-SYSTEM.md            # UI/UX 交互架构、Vanilla CSS 设计令牌与自动化测试 DOM ID 注册表
│   └── 05-TEST-AND-DELIVERY-REPORT.md # 多 Agent 研发交付总结与全链路自动化/浏览器验收报告
├── backend/                           # FastAPI 核心 Agent Runtime (:8000)
│   ├── app/
│   │   ├── core/                      # state_machine, orchestrator, planner, tool_router, sentinel, verifier, reconciler
│   │   ├── executors/                 # live_probe (Open-Meteo + 安全网页采集), connectors (12306/携程/飞猪/美团)
│   │   ├── infra/                     # redis_store, kafka_bus, xxl_executor, ws_hub
│   │   ├── models/ & schemas/         # SQLAlchemy 2.0 10 表 ORM 与 Pydantic v2 契约
│   │   └── api/                       # /api/v1/* REST 控制器与 /ws/events 实时事件流
│   └── tests/
│       └── test_runa_e2e.py           # 12 项全链路状态机、安全门禁与真实中间件集成测试
└── frontend/                          # React + TypeScript + Vite 双模态控制台 (:5173)
    └── src/
        ├── styles/                    # 模块化 Pure Vanilla CSS 设计系统 (tokens, typography, layout, components)
        ├── components/wechat/         # 微信协同终端与 5 类原生结构化交互卡片
        ├── components/views/          # 5 大控制平面视图 (Tasks, Quotes, Sentinel, Nodes, Skills & XXL-Job)
        └── components/overlays/       # OpenClaw 微信网关配对弹窗与模型引擎在线配置抽屉
```

---

## 4. 快速启动指南

### 一键启动全栈环境
```bash
./scripts/start.sh
```

或分步手动启动：

1. **启动轻量级中间件容器**：
   ```bash
   docker compose up -d postgres redis kafka xxl-job-db
   # 若本地网络未受 Docker Hub 匿名拉取限流，可直接启动官方 xxl-job-admin 容器：
   # docker compose up -d xxl-job-admin
   # 或运行内置 MariaDB 驱动的 XXL-Job 2.4.1 协议兼容调度端：
   backend/.venv/bin/python -m uvicorn xxl_admin_lite:app --host 0.0.0.0 --port 8080 --app-dir infra/xxl-job
   ```

2. **启动 FastAPI 后端（端口 `8000`）**：
   ```bash
   cd backend
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

3. **启动 React + Vite 前端（端口 `5173`）**：
   ```bash
   cd frontend
   npm install
   npm run dev -- --host 0.0.0.0 --port 5173
   ```

### 接入真实个人微信（OpenClaw `@tencent-weixin/openclaw-weixin`）
1. 安装 OpenClaw 与腾讯微信插件并扫码授权（凭证仅保存在本地 `~/.openclaw`）：
   ```bash
   npx -y @tencent-weixin/openclaw-weixin-cli install
   openclaw config set plugins.entries.openclaw-weixin.enabled true
   openclaw channels login --channel openclaw-weixin
   ```
2. 将 OpenClaw Webhook 转发指向 Runa 网关端点 `POST http://<runa-host>:8000/api/v1/wechat/openclaw/webhook`（携带 Header `X-OpenClaw-Token`），即可通过个人微信真机下达跨平台比价、巡检与交易审批指令。

---

## 5. 自动化测试与质量门禁

```bash
# 1. 运行后端全链路 E2E 与真实中间件集成测试 (12/12 PASSED)
cd backend && .venv/bin/pytest -v

# 2. 运行前端静态规则检查与 TypeScript 生产打包 (0 warnings, 0 errors)
cd frontend && npm run lint && npm run build
```
