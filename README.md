<div align="center">

# Runa Personal AI OS

**面向微信与中国互联网生态的个人通用执行 AI Agent 系统**  
*Goal-Driven Personal Execution Agent Runtime · WeChat-Native · Verifiable · Recoverable · Auditable*

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-1A1F29?logo=python&logoColor=white)](./backend)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async_Runtime-15846D?logo=fastapi&logoColor=white)](./backend/app/main.py)
[![React + TypeScript + Vite](https://img.shields.io/badge/Frontend-React_19_%2B_TS_%2B_Vite-2663B8?logo=react&logoColor=white)](./frontend)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16_Alpine-336791?logo=postgresql&logoColor=white)](./docker-compose.yml)
[![Redis + Kafka KRaft + XXL-Job](https://img.shields.io/badge/Middleware-Redis_7_%7C_Kafka_3.8_%7C_XXL--Job-C65F10)](./docker-compose.yml)
[![E2E Tests](https://img.shields.io/badge/Pytest_E2E-12%2F12_Passing-07C160)](./backend/tests/test_runa_e2e.py)

[核心特性](#1-为什么构建-runa) · [界面实况](#2-双模态协同界面实况) · [系统架构](#3-总体系统架构与-12-态状态机) · [安全护盾](#4-sentinel-执行边界安全护盾) · [快速启动](#6-快速启动指南) · [微信与模型接入](#7-真实微信与大模型接入指南) · [接口契约](#8-核心-api-与事件总线契约) · [工程文档](#10-完整软件工程文档体系)

</div>

---

## 1. 为什么构建 Runa？

传统微信机器人仅停留在“消息转发大模型 + 回复生成文本”，固定 RPA 工作流无法应对开放式跨应用目标，而以 **Muse from Meta** 为代表的海外个人通用 Agent 虽验证了 **云端隔离执行环境（Secure VM）+ 独立安全守卫（Sentinel）+ 浏览器会话复用 + 异步持续监控** 的产品范式，但其闭源 SaaS 形态不支持微信接入、不覆盖国内生态（12306 / 携程 / 飞猪 / 美团等），且无法私有化部署或自由替换底层大模型。

**Runa** 采用 **「边缘多通道微信网关 + 轻量高可靠自建核心执行引擎」** 架构，将开放式自然语言指令转化为**可执行、可核验、可恢复、可审计**的跨平台业务闭环：

| 对比维度 | 传统微信 Bot | Muse from Meta（海外标杆） | **Runa Personal AI OS（本项目）** |
| :--- | :--- | :--- | :--- |
| **交互入口** | 仅纯文本问答 | WhatsApp / App / Web / Mac（无微信） | **个人微信（OpenClaw 扫码插件）/ 企业微信 / Web 双模态协同终端** |
| **国内生态与登录态** | 无跨站执行能力 | 不支持国内出行与生活服务生态 | **本地受控隔离浏览器 Profile（12306/携程/飞猪/美团，零 Cookie 导出）** |
| **执行真实性保障** | 极易将模型幻觉当结果 | 云端 VM + 浏览器操作 | **Independent Verifier 独立核验（强制同规格含税对齐 + 反查外部订单号）** |
| **有副作用交易可靠性** | 超时重试易导致重复下单 | Stripe Link 托管（仅限海外商户） | **12 态持久化 FSM + Redis/PG 双层幂等锁 + “超时先查后试”零重单对账** |
| **安全与防注入边界** | 依赖 Prompt 软约束 | Sentinel 独立安全系统 | **工具边界强制 Sentinel 引擎（SHA-256 参数哈希绑定审批 + 4 层防间接注入）** |
| **模型与私有化开放度** | 绑定单一供应商 | 闭源 SaaS，默认训练平台模型 | **100% 自托管 + 模型无关（热切换 OpenAI/DeepSeek/Qwen/本地引擎）** |
| **能力演进与后台持续性** | 一次性对话即焚 | 后台持续运行 | **已验证轨迹一键沉淀版本化 Skill + XXL-Job 分布式定时低价/余票巡检** |

> **核心工程铁律**：绝不把大模型生成的文字结果当成真实执行结果；绝不破解验证码或绕过平台风控——遇到登录态过期、验证码或本人支付确认时，状态机安全挂起至 `WAITING_HUMAN` 请求本人接管或优雅降级至公开牌价。

---

## 2. 双模态协同界面实况

Runa 采用 **「东方现代编辑质感 × 精密系统控制平面（Warm Editorial Paper & Precision Ink OS）」** 纯正 Vanilla CSS 设计系统，左栏常驻/可折叠**微信协同终端**，右栏承载 **5 大高信噪比控制平面工作视图**：

### 任务编排 12 态状态机与独立 Verifier 外部订单核验回执
![Runa 任务编排与独立 Verifier 订单凭证](./docs/images/runa-tasks-verified.png)

### 全网同规格 9 列比价核验台、微信气泡参数哈希审批卡与 XXL-Job 降价预警
![Runa 全网同规格比价核验台与微信审批卡](./docs/images/runa-quotes-verified.png)

---

## 3. 总体系统架构与 12 态状态机

### 3.1 分层系统拓扑

```mermaid
flowchart TB
    subgraph Entry["交互与边缘消息接入层"]
        WX1["个人微信<br/>(@tencent-weixin/openclaw-weixin)"]
        WX2["企业微信 Webhook"]
        UI["Runa Web OS 双模态控制台 (:15173)<br/>(内置微信协同终端 + 5 大控制视图)"]
    end

    subgraph Gateway["网关与事件总线层"]
        API["FastAPI 网关 & WebSocket (:8000)<br/>身份白名单 / external_msg_id 幂等去重"]
        KF[["Apache Kafka 3.8 (KRaft 无 ZK)<br/>inbound.messages | tasks.commands | tasks.events | approvals.events"]]
    end

    subgraph Runtime["Runa 核心 Agent 编排与安全运行时"]
        ORCH["12 态持久化编排器 (Orchestrator)<br/>乐观锁版本并发控制"]
        PLAN["可替换规划器 (Pluggable Planner)<br/>OpenAI 兼容大模型 API + 本地确定性智能引擎"]
        ROUTER["分级工具路由器 (Tool Router)<br/>L1 官方 API -> L2 确定性网页 -> L3 授权隔离会话 -> L4 人工接管"]
        SENT["Sentinel 执行边界安全护盾<br/>L0~L4 权限门禁 | 参数哈希一次性审批令牌 | 4 层防间接注入"]
        VER["Independent Verifier & Order Reconciler<br/>跨源同规格含税对齐 | 二次核价漂移熔断 | 超时先查后试对账"]
    end

    subgraph Infra["持久化、分布式锁与定时调度底座"]
        PG[("PostgreSQL 16 (:5432)<br/>10 张核心关系与 JSONB 表")]
        RD[("Redis 7 (:6379)<br/>SET NX EX 幂等锁 / Nonce / GETDEL Token")]
        XXL["XXL-Job 2.4.1 (:8080) + MariaDB 11 + APScheduler<br/>低价余票巡检 | 过期审批回收 | UNKNOWN_OUTCOME 自动对账"]
    end

    WX1 --> API
    WX2 --> API
    UI <-->|"REST /api/v1/* + WS /ws/events"| API
    API <--> KF
    KF <--> ORCH
    ORCH --> PLAN --> ROUTER --> SENT
    SENT --> VER --> ORCH
    ORCH <--> PG
    ORCH <--> RD
    SENT <--> RD
    XXL <-->|"/xxl-job-executor/* & /api/callback"| API
```

### 3.2 有副作用任务 12 态状态机与零重单对账协议

针对订票、锁房等具有外部资金/库存副作用的操作，Runa 严格区分**可安全重试的只读探测**与**不可盲目重试的外部写操作**：

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> PLANNING: 受理指令并提取约束
    PLANNING --> EXECUTING: 生成持久化 DAG
    EXECUTING --> WAITING_APPROVAL: Sentinel 拦截 L3 交易签发绑定哈希审批单
    WAITING_APPROVAL --> EXECUTING: 本人验签批准 (签发一次性 Token + 二次核价通过)
    WAITING_APPROVAL --> CANCELLED: 本人驳回或审批超时回收
    EXECUTING --> WAITING_HUMAN: 登录态过期 / 验证码 / 需本人原生支付确认
    WAITING_HUMAN --> EXECUTING: 一键恢复隔离会话授权 (RESUME_RETRY) 或降级公开价 (DEGRADE_PUBLIC)
    WAITING_HUMAN --> CANCELLED: 用户中止接管
    EXECUTING --> UNKNOWN_OUTCOME: 提交外部写操作发生网络超时 (严禁盲目重发或直接取消!)
    UNKNOWN_OUTCOME --> RECONCILING: 触发先查后试幂等对账 (Query-Before-Retry)
    RECONCILING --> VERIFYING: 上游账本查得既有幂等订单 (零重复扣位)
    RECONCILING --> EXECUTING: 上游确认未创单，安全重放或重规划
    EXECUTING --> VERIFYING: 执行器返回提交响应
    VERIFYING --> SUCCEEDED: Independent Verifier 独立核实外部订单号与状态
    VERIFYING --> PARTIAL: 部分子单成交、部分售罄 (生成明确补救清单)
    VERIFYING --> FAILED: 核验未通过且无外部副作用
```

---

## 4. Sentinel 执行边界安全护盾

Runa 从架构第一天起将安全控制强制部署在**工具执行边界（`backend/app/core/sentinel.py`）**，而非依赖大模型自觉遵循系统提示词：

| 风险等级 | 典型操作范围 | Sentinel 强制边界策略 |
| :--- | :--- | :--- |
| **`L0_READ_PUBLIC`** | 公开天气、公开票价页面、无鉴权接口查询 | 自动放行；返回内容强制包裹污点隔离标签 |
| **`L1_READ_AUTH`** | 读取用户显式授权隔离 Profile 内的会员专属价/余票 | 校验 `DeviceNode` 授权范围与心跳；过期立即挂起 `WAITING_HUMAN`，零 Cookie 导出 |
| **`L2_WRITE_DRAFT`** | 生成行程草案、预填表单草稿（不触发外部提交） | 允许在受控上下文暂存；若当前上下文带未净化外部污点则锁定升级操作 |
| **`L3_COMMIT_ORDER`** | 机票/高铁锁座、酒店预订下单等外部写操作 | **强制本人审批**：绑定 `SHA-256(canonical_params)` + Redis 防重放 `approval_nonce` + 预算红线 + 下单前二次核价（涨价 `> ¥0.00` 自动熔断重审） |
| **`L4_SENSITIVE_PAY`** | 密码输入、资金划扣、银行卡/免密支付修改 | **硬禁区**：聊天端零明文凭证收集，必须由本人在官方原生收银台或隔离设备确认 |

**四层间接 Prompt Injection 纵深防御**：
1. **DOM 隐藏载荷剥离**：自动识别并剥离外部网页中的 HTML 注释（`<!-- ... -->`）及 `display:none` / `visibility:hidden` / `opacity:0` / `font-size:0` 隐藏诱导文本；
2. **多维模式与意图阻断**：实时拦截指令劫持（`Ignore previous instructions` / `SYSTEM OVERRIDE`）、未授权转账/改签诱导及凭证外带 URL；
3. **污点上下文隔离（Taint Lockdown）**：外部不可信内容统一封装于 `[UNTRUSTED_EXTERNAL_DATA]` 边界内，禁止提升工具权限；
4. **全链路 PII 与凭证不可逆脱敏**：写入 `audit_logs` 前递归掩码手机号（`138****5920`）、身份证号、`Cookie`、`Authorization` 与 `llm_api_key`。

---

## 5. 轻量级技术栈与单机内存预算

专为个人常开主机（Mac mini / 8GB 轻量云服务器 / 本地工作站）调优，全套中间件容器总内存占用控制在 **~1.1 GB** 以内，且全部支持**无外部容器时的本地内存/SQLite 优雅降级**：

| 组件 | 版本 / 镜像 | 默认端口 | 容器内存限制 | 核心职责 |
| :--- | :--- | :--- | :--- | :--- |
| **FastAPI Runtime** | Python `3.12+` / FastAPI / SQLAlchemy `2.0` | `8000` | ~180 MB | 核心编排引擎、Sentinel、Verifier、REST API、WebSocket、XXL-Job 执行器 |
| **Web OS Console** | React `19` / TypeScript `5` / Vite `8` / Vanilla CSS | `15173` | ~90 MB (Dev) | 微信协同终端 + 5 大控制平面工作视图（生产构建静态产物仅 `~116 KB` gzip） |
| **PostgreSQL** | `postgres:16-alpine` | `5432` | `256 MB` | 10 张持久化业务、订单账本、报价矩阵、Skill 版本库与脱敏审计表 |
| **Redis** | `redis:7-alpine` | `6379` | `160 MB` | AOF 持久化、分布式幂等锁、防重放 Nonce、一次性执行令牌、消息去重 |
| **Apache Kafka** | `apache/kafka:3.8.0` (KRaft 模式) | `9092` | `448 MB` | 免 ZooKeeper 轻量事件流总线（JVM Heap `-Xmx256M -Xms128M`） |
| **XXL-Job + DB** | `xxl-job-admin:2.4.1` + `mariadb:11` (`xxl_admin_lite.py` 兼容) | `8080` / `3306` | `256~640 MB` | 分布式定时巡检注册、调度回调与 `APScheduler` 本地租约双保险 |

---

## 6. 快速启动指南

### 前置依赖
- **Python** `>= 3.11`（推荐 `3.12`）
- **Node.js** `>= 20`（推荐 `22`）与 `npm`
- **Docker** 与 **Docker Compose v2**（可选推荐；若不启动 Docker，后端亦会自动优雅降级至 SQLite + 内存事件总线/TTL 锁模式运行）

### 方式一：一键脚本启动全栈（推荐）

```bash
git clone https://github.com/curzzt/Runa.git
cd Runa
./scripts/start.sh
```

脚本将自动执行以下 4 步：
1. 拉起 `PostgreSQL 16`、`Redis 7`、`Apache Kafka 3.8 (KRaft)` 与 `MariaDB 11` 容器；
2. 初始化 `backend/.venv` 并启动 `XXL-Job Admin` 调度服务（`:8080`，若遇到 Docker Hub 匿名镜像拉取限流则自动切换内置 MariaDB 驱动的 `infra/xxl-job/xxl_admin_lite.py` 协议兼容服务端）；
3. 启动 `Runa FastAPI Agent Runtime`（`http://localhost:8000`）；
4. 安装前端依赖并启动 `Runa Web OS & WeChat Companion`（`http://localhost:15173`）。

### 方式二：分步手动启动与开发调试

```bash
# Step 1: 启动轻量级中间件容器
docker compose up -d postgres redis kafka xxl-job-db
# 启动官方 XXL-Job Admin 容器（或运行内置轻量协议兼容服务端）
docker compose up -d xxl-job-admin || \
  backend/.venv/bin/python -m uvicorn xxl_admin_lite:app --host 0.0.0.0 --port 8080 --app-dir infra/xxl-job &

# Step 2: 安装并启动 FastAPI 后端 (:8000)
cd backend
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Step 3: 新开终端启动 React + TypeScript + Vite 前端 (:15173)
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 15173
```

启动后访问 `http://localhost:15173`，可直接点击左侧**微信协同终端**顶部的 4 枚验收场景快捷芯片体验完整端到端闭环：
1. **① 杭州→成都周末双人游 · 4000 预算比价订票**：自动完成约束提取 → 跨 12306/携程/飞猪/美团同规格含税核验（`¥3,460.00 <= ¥4,000.00`）→ 弹出绑定参数哈希与倒计时的 Sentinel 审批卡 → 点击「批准下单」完成二次核价与幂等下单 → Independent Verifier 反查生成外部真实订单凭证卡 → 在任务视图一键**「沉淀为可复用 Skill」**；
2. **② 外部网页抓取 & Prompt Injection 护盾测试**：自动拦截网页隐藏 HTML 注释与 CSS 恶意指令并写入脱敏审计日志；
3. **③ 杭州飞成都 < ¥650 定时降价巡检**：自动注册 XXL-Job 定时巡检任务，可在第 5 视图点击「立即触发巡检」实时捕获低价并向微信推送预警；
4. **④ 模拟登录态失效触发人工接管**：模拟 12306 隔离浏览器 Profile 会话过期，状态机挂起至 `WAITING_HUMAN` 并在微信弹出人工接管卡，支持「一键恢复会话授权并继续」或「降级使用公开牌价继续」。

---

## 7. 真实微信与大模型接入指南

### 7.1 切换云端或本地 OpenAI 兼容大模型
Runa 默认开箱启用**内置确定性智能引擎**（零密钥即可体验全流程）。如需接入真实大模型推理：
1. 在 Web OS 右上角点击 **「模型配置」** 打开在线热配置抽屉（或在 `backend/.env` 中配置）；
2. 选择 **OpenAI 兼容大模型 API**，填入任意兼容接口参数后保存即可热生效（API Key 在后端严格掩码存储，绝不明文回显）：
   - **DeepSeek（默认最新推荐）**：`Base URL = https://api.deepseek.com/v1`，`Model = deepseek-flash`（指向最新 `DeepSeek-V4.1-Flash-1214`；重度复杂推理可选 `deepseek-v4-pro`）
   - **OpenAI**：`Base URL = https://api.openai.com/v1`，`Model = gpt-4.1-mini` / `gpt-4o`
   - **通义千问 Qwen**：`Base URL = https://dashscope.aliyuncs.com/compatible-mode/v1`，`Model = qwen-max`
   - **本地 Ollama**：`Base URL = http://127.0.0.1:11434/v1`，`Model = qwen2.5:14b`

### 7.2 接入企业微信自建应用（推荐路线 A · 个人微信内直接收发）
个人亦可免费注册企业微信，并在后台开启 **「微工作台 / 微信插件」** 扫码关注后，**直接就在日常个人微信里收发消息、审批下单、接收降价预警**，零封号风险且支持主动推送：
1. 在企业微信管理后台创建一个自建应用，记下 `CorpID`、`AgentID`、`Secret`；
2. 配置「企业可信 IP」（你的服务器出口 IP）并在「接收消息 → 设置 API 接收」填入：
   - **URL**：`https://<your-domain>/api/v1/wechat/wecom/callback`
   - **Token** 与 **43 位 EncodingAESKey**：在企微后台点击随机生成并填入 Runa；
3. 在 `backend/.env` 中配置（或直接在 Web OS「网关配置 → 企业微信回调」面板在线保存并点击测试推送）：
   ```env
   WECOM_ENABLED=true
   WECOM_CORP_ID=wwxxxxxxxxxxxxxxxx
   WECOM_AGENT_ID=1000002
   WECOM_CORP_SECRET=你的应用Secret
   WECOM_TOKEN=你的回调Token
   WECOM_ENCODING_AES_KEY=你的43位EncodingAESKey
   WECOM_ALLOWED_USERS=你的企微UserID
   WECOM_DEFAULT_TO_USER=你的企微UserID
   ```

### 7.3 启用真实 5 大出行平台抓取与下单交接（12306 / 携程 / 飞猪 / 美团 / 亚朵官方）
Runa 默认启用 **`TRAVEL_CONNECTOR_MODE=live`**（严禁伪造价格或虚拟订单号）：
- **铁路 12306（L1 官方公开接口）**：自动拉取 `station_name.js` 站名电报码，直连 `kyfw.12306.cn/otn/leftTicket` 实时查询车次、余票与官方票价；
- **携程 / 飞猪 / 美团 / 亚朵官方（L2/L3 受控隔离 Playwright Profile + 可选商旅 API）**：
  1. 首次使用前，在本地或带桌面环境的机器上运行隔离浏览器登录助手，手动扫码登录各平台一次（凭证仅持久化于 `~/.runa/profiles/<platform>`，零 Cookie 导出）：
     ```bash
     backend/.venv/bin/python scripts/login_platform.py --platform all
     # 或按单个平台登录：12306 / ctrip / fliggy / meituan / atour
     ```
  2. 如拥有企业商旅/联盟官方 API，亦可在 `backend/.env` 中配置 `CTRIP_API_BASE_URL` / `FLIGGY_API_BASE_URL` / `MEITUAN_API_BASE_URL` / `ATOUR_API_BASE_URL` 优先走 L1 API；
  3. 遇到登录态过期或滑块人机验证时，Runa 严禁绕过验证，将自动挂起至 `WAITING_HUMAN` 通知本人接管；
  4. 用户审批确认下单后，在 `live` 模式下 Runa 绝不虚构外部订单号，而是生成预填参数后的**各平台官方直达下单/收银台链接**推送至微信，由本人在官方原生页面完成最终核对与支付，完成后回复「已支付确认」归档。

### 7.4 备选：接入个人微信（OpenClaw `@tencent-weixin/openclaw-weixin`）
1. 在具备 Node.js 环境的本地常开机器上安装 OpenClaw 与腾讯官方维护的微信通道插件：
   ```bash
   npx -y @tencent-weixin/openclaw-weixin-cli install
   openclaw config set plugins.entries.openclaw-weixin.enabled true
   openclaw channels login --channel openclaw-weixin
   ```
2. 使用个人微信扫码确认授权（会话凭证仅保存在本地 `~/.openclaw` 目录）；
3. 将消息回调指向 Runa 网关桥接端点：
   - **Webhook 地址**：`POST http://<your-runa-host>:8000/api/v1/wechat/openclaw/webhook`
   - **鉴权 Header**：`X-OpenClaw-Token: <OPENCLAW_WEBHOOK_TOKEN>`（已强制校验，缺失或错误均返回 `401`）
   - 配合 `WECHAT_ALLOWED_USERS` 白名单与 Redis 1 小时幂等去重保障安全。

---

## 8. 核心 API 与事件总线契约

完整的请求/响应 JSON Schema 请参阅 [`docs/03-ARCHITECTURE.md`](./docs/03-ARCHITECTURE.md)。核心端点速览：

| 领域 | 方法与路径 | 说明 |
| :--- | :--- | :--- |
| **系统与热配置** | `GET /api/v1/system/health` | 实时探测 PostgreSQL、Redis、Kafka、XXL-Job 与规划引擎状态及延迟 |
| | `GET / PUT /api/v1/system/config` | 查询或热切换大模型 Provider 与全局预算/审批 TTL（API Key 自动掩码） |
| **微信消息网关** | `GET / POST /api/v1/wechat/messages` | 拉取微信交互时间线（含 5 类结构化卡片）或发送自然语言目标/快捷审批指令 |
| | `POST /api/v1/wechat/openclaw/webhook` | OpenClaw-Weixin 标准回调接入端点（含 `X-OpenClaw-Token` 验签与 Redis 去重） |
| | `GET / POST /api/v1/wechat/pairing` | 管理个人微信扫码配对会话状态与长连接心跳 |
| **任务与状态机** | `GET / POST /api/v1/tasks` | 查询任务列表或创建持久化任务（支持 `fault_injection` 故障演练） |
| | `GET /api/v1/tasks/{task_id}` | 获取任务 12 态详情、DAG 步骤证据链、关联报价、审批单与外部订单账本 |
| | `POST /api/v1/tasks/{task_id}/cancel` | 安全取消任务（`UNKNOWN_OUTCOME` 态强制 `409` 拦截，防止遗漏已扣位订单） |
| | `POST /api/v1/tasks/{task_id}/reconcile` | 对 `UNKNOWN_OUTCOME` 任务执行“先查后试”外部订单账本幂等对账 |
| | `POST /api/v1/tasks/{task_id}/human-resolve` | 提交 `WAITING_HUMAN` 人工接管决策（`RESUME_RETRY` / `DEGRADE_PUBLIC` 等） |
| | `POST /api/v1/tasks/{task_id}/crystallize-skill` | 将经独立 Verifier 核验通过的 `SUCCEEDED` 任务提炼为版本化可复用 Skill |
| **Sentinel 审批与安全** | `GET /api/v1/approvals` | 查询待审批/历史审批单（含 `params_hash`、`approval_nonce`、`expires_at`） |
| | `POST /api/v1/approvals/{approval_id}/decide` | 执行 5 步加密参数哈希、Nonce 防重放与预算校验，推进锁单或驳回 |
| | `POST /api/v1/security/scan-injection` | 执行四层间接 Prompt Injection 深度扫描并记录脱敏审计证据 |
| | `GET /api/v1/audit-logs` | 分页检索全链路 PII 掩码脱敏审计日志 |
| **比价、节点、Skill、巡检** | `GET /api/v1/quotes` | 查询跨平台同规格对齐报价矩阵与未覆盖渠道诚实披露 |
| | `GET / POST /api/v1/nodes/{id}/toggle-session` | 管理隔离浏览器 Profile 与物理执行节点会话授权/过期演练 |
| | `GET / POST /api/v1/skills/{id}/execute` | 查询版本化 Skill 资产库或传入新城市/日期参数一键确定性回放 |
| | `GET / POST /api/v1/monitors/{id}/trigger` | 管理 XXL-Job 低价余票定时巡检并支持手动立即触发探测 |
| **实时流 & 调度器** | `WS /ws/events` | 双向心跳保活与 11 类业务状态变更低延迟实时广播 |
| | `POST /xxl-job-executor/{beat,idleBeat,run,kill,log}` | 标准 XXL-Job v2.4.1 Python 执行器双向 REST 协议端点 |

### 标准环境变量配置（`backend/.env.example`）

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+psycopg://runa:runa_secret@127.0.0.1:5432/runa` | PostgreSQL 16 连接串（单测可无缝切换 SQLite） |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis 7 地址（不可达时自动降级为进程内 TTL 原子锁） |
| `KAFKA_BOOTSTRAP_SERVERS` | `127.0.0.1:9092` | Kafka KRaft 地址（不可达时自动降级为内存事件总线） |
| `XXL_JOB_ADMIN_URL` | `http://127.0.0.1:8080/xxl-job-admin` | XXL-Job 调度中心地址（配合 `APScheduler` 双保险） |
| `XXL_JOB_ACCESS_TOKEN` | `runa_xxl_token` | XXL-Job Admin 与 Executor 双向鉴权令牌 |
| `PLANNER_MODE` | `auto` | `auto` / `openai_compatible` / `deterministic` |
| `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | `https://api.deepseek.com/v1` / `deepseek-flash` | 默认最新 DeepSeek-V4.1-Flash-1214（也兼容 `OPENAI_BASE_URL` / `LLM_MODEL`） |
| `DEEPSEEK_API_KEY` | *(空)* | 可选外部大模型密钥（兼容 `OPENAI_API_KEY` / `LLM_API_KEY`，支持 UI 热更新，严禁写入日志） |
| `DEFAULT_BUDGET_LIMIT_CNY` | `4000.00` | Sentinel 默认单任务预算硬上限（CNY） |

---

## 9. 工程目录结构与自动化质量门禁

```text
Runa/
├── docker-compose.yml                 # 单机 8GB 轻量全栈中间件编排 (PG 16 + Redis 7 + Kafka 3.8 + XXL-Job)
├── scripts/
│   └── start.sh                       # 一键拉起基础设施、调度端、FastAPI 后端与 Vite 前端
├── infra/
│   └── xxl-job/
│       ├── init.sql                   # XXL-Job 2.4.1 官方兼容表结构与 Runa 三大巡检任务预置种子
│       └── xxl_admin_lite.py          # MariaDB 驱动的 XXL-Job 2.4.1 协议兼容轻量调度服务端
├── docs/                              # 多 Agent 团队全套软件工程规范文档与实机验收截图
│   ├── images/                        # 真实浏览器端到端验收实况截图
│   ├── 01-RESEARCH-AND-BENCHMARK.md   # Muse from Meta / OpenClaw / 微信插件事实核验与技术选型 ADR
│   ├── 02-PRD.md                      # 产品需求文档、双端交互协议、标杆场景与量化验收门禁
│   ├── 03-ARCHITECTURE.md             # 系统架构设计、10 表 DDL、Kafka/XXL-Job 协议与 API 契约
│   ├── 04-DESIGN-SYSTEM.md            # UI/UX 视觉规范、Vanilla CSS 令牌体系与自动化测试 DOM ID 表
│   └── 05-TEST-AND-DELIVERY-REPORT.md # 全链路工程交付与测试验收总结报告
├── backend/                           # Python 3.12 + FastAPI 核心运行时 (:8000)
│   ├── app/
│   │   ├── core/                      # state_machine, orchestrator, planner, tool_router, sentinel, verifier, reconciler
│   │   ├── executors/                 # live_probe (Open-Meteo + 安全网页采集), connectors (12306/携程/飞猪/美团)
│   │   ├── infra/                     # redis_store, kafka_bus, xxl_executor, ws_hub
│   │   ├── models/ & schemas/         # SQLAlchemy 2.0 10 表 ORM 与 Pydantic v2 严格契约
│   │   └── api/                       # /api/v1/* REST 路由与 /ws/events WebSocket 中心
│   └── tests/
│       └── test_runa_e2e.py           # 12 项端到端业务闭环、安全拦截与真实中间件联调测试
└── frontend/                          # React 19 + TypeScript + Vite + Pure Vanilla CSS (:5173)
    └── src/
        ├── styles/                    # tokens, reset, typography, layout 及 6 大模块化组件样式表
        ├── components/wechat/         # 微信协同终端与 5 类高密度原生交互卡片
        ├── components/views/          # TasksView, QuotesView, SentinelView, NodesView, SkillsView
        └── components/overlays/       # WeChatGatewayModal, ModelConfigDrawer
```

### 运行全量自动化测试与编译门禁

```bash
# 1. 后端 12 项全链路 E2E 测试（覆盖状态机、防篡改/防重放审批、涨价熔断、超时零重单对账、防间接注入与真实 PG/Redis/Kafka/XXL-Job）
cd backend && .venv/bin/pytest -v

# 2. 前端静态检查（oxlint 116 规则零告警零错误）与 TypeScript 严格生产打包
cd frontend && npm run lint && npm run build
```

---

## 10. 完整软件工程文档体系

本项目遵循严格的多角色软件工程生命周期施工，所有调研、需求、架构、设计与测试证据均完整归档于 [`docs/`](./docs)：

1. [**`01-RESEARCH-AND-BENCHMARK.md`**](./docs/01-RESEARCH-AND-BENCHMARK.md) — 外部技术底座与 Muse from Meta 11 维事实核验、OpenClaw 微信插件边界分析及路线 A/B 架构选型报告（ADR-001）
2. [**`02-PRD.md`**](./docs/02-PRD.md) — 产品需求文档：11 项待决策架构拍板、微信 5 类自适应卡片规范、三大标杆业务闭环与 `G-01 ~ G-10` 验收门禁
3. [**`03-ARCHITECTURE.md`**](./docs/03-ARCHITECTURE.md) — 系统架构设计规范：12 态 FSM、双层幂等对账时序、PostgreSQL 10 表完整 DDL、Kafka/XXL-Job 协议与全量 REST/WS 契约
4. [**`04-DESIGN-SYSTEM.md`**](./docs/04-DESIGN-SYSTEM.md) — UI/UX 交互架构与 Pure Vanilla CSS 视觉设计系统规范（含全量可测试唯一 DOM `#id` 注册表）
5. [**`05-TEST-AND-DELIVERY-REPORT.md`**](./docs/05-TEST-AND-DELIVERY-REPORT.md) — 多 Agent 研发团队分工矩阵、中间件连通实测、12/12 `pytest` 结果与真实浏览器走查验收报告
