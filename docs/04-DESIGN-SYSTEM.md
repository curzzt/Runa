# 04 — Runa UI/UX 交互架构与 Vanilla CSS 视觉设计系统规范

> **文档状态**：正式工程实施基线（v1.0）  
> **适用范围**：Runa Web OS 前端工作台（`React + TypeScript + Vite + Pure Vanilla CSS`）  
> **美学定位**：「东方现代编辑质感 × 精密系统控制平面（Warm Editorial Paper & Precision Ink OS）」  
> **核心体验准则**：**3 秒态势感知法则（3-Second Comprehension Rule）**——让用户在 3 秒内看清「当前任务状态机进展」、「跨平台同规格真实报价证据」与「Sentinel 待审批风险边界」。

---

## 1. 设计哲学与反陈词滥调宪章（Design Philosophy & Anti-Cliché Charter）

### 1.1 功能驱动的双面一体体验（Dual-Surface Symbiosis）
Runa 不是传统的单窗口聊天套壳，也不是堆满装饰图表的运维后台，而是面向中国互联网生态的**个人通用执行 AI Agent OS**。用户的核心心智跨越两个高频协同切面：
1. **即时自然语言指挥与轻量确认面**（左侧：**微信协同终端 WeChat Companion & OpenClaw Gateway**）：还原用户最熟悉的微信灰底与翠绿气泡交互直觉，但在对话流内原生承载高密度的**任务拆解卡、比价摘要卡、绑定参数哈希的 Sentinel 交易审批卡、登录态人工接管卡与独立 Verifier 订单凭证卡**。
2. **高信噪比执行观测与安全治理面**（右侧：**Runa OS 控制平面 Control Plane**）：以温润宣纸暖白画布承载精密等宽数据，让多步骤规划 DAG、跨站会员态比价表、间接 Prompt Injection 边界扫描、授权会话隔离节点与版本化 Skill / XXL-Job 巡检一目了然。

### 1.2 严禁陈词滥调红线（Forbidden Design Tropes — 零容忍）
前端实现时**严禁**出现以下视觉套路，代码审查与浏览器视觉验收将直接拦截：
- **严禁暗底紫字（No Purple on Dark）**：禁止使用深黑/深蓝底色搭配紫色、洋红或电光蓝文字与按钮。
- **严禁霓虹发光彩色边框（No Glowing / Neon Colored Outlines）**：禁止 `box-shadow: 0 0 15px #...` 霓虹光晕；容器边界统一采用 `1px` 温润亚麻墨灰细线（`var(--border-subtle)`），高优先级语义卡片仅允许左侧或顶部 `3px` 实色器物釉彩边条（朱砂琥珀/青玉松石绿/绯红）。
- **严禁标题渐变字（No Gradient Keywords）**：禁止任何 `background-clip: text` 彩色渐变大标题；全部标题采用纯粹深邃的松烟墨色（`var(--ink-primary)`）。
- **严禁无意义网格或粒子背景（No Grid / Mesh Backgrounds）**：禁止在画布底层铺设 CSS 网格线、圆点阵或科幻光斑；主画布保持温润宣纸纯色肌理（`#F9F8F5`）。
- **严禁堆砌装饰图标的 Bento Box（No Icon-Stuffed Bento Boxes）**：每个面板与像素必须承载真实任务状态、报价字段、哈希证据或可执行控件，拒绝无数据意义的宣传型色块。
- **严禁超过两层的卡片套娃（Max 2-Layer Card Nesting）**：遵循 `画布 Canvas (#F9F8F5)` → `一级纸卡 Surface (#FFFFFF)` → `内部分割行或浅衬块 Subtle Block (#F4F2ED)` 的两层上限，绝不允许在卡片内套卡片再套带阴影子卡片。
- **严禁主标题上方悬浮呼吸灯口号胶囊（No Headline Biscuit Pills）**：状态徽章仅用于表达真实的后端连接、核验或状态机枚举值。

---

## 2. 纯正 Vanilla CSS 设计令牌体系（Design Tokens）

项目**严禁引入 TailwindCSS 或 CSS-in-JS 运行时库**。样式架构统一收口于 `src/styles/` 目录下的模块化 Vanilla CSS：

```text
src/styles/
├── tokens.css          # 全局 CSS Custom Properties (:root 设计令牌)
├── reset.css           # 语义化重置、滚动条与无障碍焦点环规范
├── typography.css      # 字体族、字阶与等宽数字对齐规则
├── layout.css          # 双模态工作区栅格、顶栏与响应式抽屉
└── components/
    ├── wechat.css      # 微信协同终端、快捷场景芯片与 5 类气泡交互卡片
    ├── badges.css      # 状态机标签、Verifier 核验徽章、基础设施指示灯
    ├── tables.css      # 全网比价核验表、权限策略表、XXL-Job 调度表
    ├── dag.css         # 状态机进度轨、DAG 节点链与实时证据流
    ├── sentinel.css    # 审批单、防重放哈希块与 Prompt Injection 检测沙箱
    └── overlays.css    # OpenClaw 扫码网关弹窗与模型配置抽屉
```

### 2.1 `tokens.css` 完整基准定义（可直接用于生产代码）

```css
:root {
  /* ==========================================================================
     1. 宣纸与器物表面层次 (Warm Editorial Paper & Crisp Surfaces)
     ========================================================================== */
  --bg-canvas: hsl(40, 23%, 97%);          /* #F9F8F5 主工作区温润宣纸暖灰白 */
  --bg-surface: hsl(0, 0%, 100%);          /* #FFFFFF 一级纯净纸卡层 */
  --bg-surface-subtle: hsl(38, 18%, 95%);  /* #F4F2ED 表头、哈希证据块、内衬底色 */
  --bg-surface-hover: hsl(38, 16%, 93%);   /* #EFECE6 列表行与次级按钮悬停态 */
  --bg-surface-active: hsl(38, 15%, 90%);  /* #EAE6DE 按下激活态 */
  --bg-elevated: hsl(0, 0%, 100%);         /* #FFFFFF 模态弹窗与抽屉表面 */
  --bg-overlay: hsla(220, 22%, 13%, 0.42); /* 弹窗石墨半透明遮罩 */

  /* ==========================================================================
     2. 松烟墨色文字层级 (Pine Soot Ink Typography — WCAG AA/AAA Verified)
     ========================================================================== */
  --ink-primary: hsl(220, 22%, 13%);       /* #1A1F29 主松烟墨 (对比度 15.1:1 AAA) */
  --ink-secondary: hsl(220, 13%, 34%);     /* #4B5362 次级石墨正文 (对比度 7.4:1 AAA) */
  --ink-tertiary: hsl(220, 9%, 46%);       /* #6B7280 元数据/辅助说明 (对比度 4.7:1 AA) */
  --ink-muted: hsl(220, 8%, 62%);          /* #969CA6 占位符/禁用态文本 */
  --ink-on-accent: hsl(0, 0%, 100%);       /* #FFFFFF 深色按钮与徽章反白字 */

  /* ==========================================================================
     3. 微信协同终端专属表面与品牌色 (WeChat Companion Surface Palette)
     ========================================================================== */
  --wechat-bg: #EDEDED;                    /* 微信经典对话流细腻灰底 */
  --wechat-chrome-bg: #F7F7F7;             /* 微信顶栏与底部输入栏浅灰 */
  --wechat-border: #DCDCDC;                /* 微信区块细分割线 */
  --wechat-green: #07C160;                 /* 微信原生翠绿：在线指示、发送主按钮 */
  --wechat-green-hover: #06AD56;           /* 微信翠绿悬停 */
  --wechat-green-soft: #E7F8EE;            /* 微信连接正常浅绿底衬 */
  --wechat-bubble-user: #95EC69;           /* 用户发出消息气泡底色 (配 #111111 墨字) */
  --wechat-bubble-agent: #FFFFFF;          /* Runa Agent 回复与交互卡片白底气泡 */

  /* ==========================================================================
     4. 东方器物语义状态色系 (Oriental Mineral Semantic Accents)
     ========================================================================== */
  /* 青玉松石绿 (Jade Turquoise) — 独立 Verifier 已核验 VERIFIED / SUCCEEDED / 节点在线 */
  --jade-700: hsl(168, 76%, 24%);          /* #0F6B58 徽章深色高对比文字 */
  --jade-600: hsl(168, 72%, 30%);          /* #15846D 确认主色、最优价高亮、核验印章 */
  --jade-100: hsl(166, 52%, 93%);          /* #E3F6F1 青玉浅底衬 */
  --jade-border: hsl(166, 42%, 80%);       /* #B2E2D6 青玉细描边 */

  /* 温润朱砂琥珀 (Warm Cinnabar Amber) — 待审批 WAITING_APPROVAL / 人工接管 WAITING_HUMAN / STALE */
  --amber-700: hsl(26, 82%, 31%);          /* #90420E 待审批与风险提示文字 */
  --amber-600: hsl(28, 85%, 42%);          /* #C65F10 审批卡顶边条、倒计时焦点 */
  --amber-100: hsl(34, 88%, 94%);          /* #FDF1E3 审批区块暖底衬 */
  --amber-border: hsl(32, 70%, 79%);       /* #EFC69B 琥珀细描边 */

  /* 朱砂绯红 (Cinnabar Crimson) — Sentinel 拦截 BLOCKED / Prompt Injection 检出 / FAILED */
  --cinnabar-700: hsl(4, 74%, 35%);        /* #9B1D17 阻断警告深字 */
  --cinnabar-600: hsl(4, 72%, 46%);        /* #CA2B22 危险拦截主色、驳回高亮 */
  --cinnabar-100: hsl(4, 82%, 95%);        /* #FDECEB 阻断告警浅底衬 */
  --cinnabar-border: hsl(4, 65%, 82%);     /* #F3B7B4 绯红细描边 */

  /* 霁蓝石青 (Cobalt Slate) — PLANNING / EXECUTING / RECONCILING / 活跃状态机阶段 */
  --cobalt-700: hsl(214, 68%, 34%);        /* #1C4E91 运行态深色文字 */
  --cobalt-600: hsl(214, 66%, 44%);        /* #2663B8 执行进度条与焦点指示 */
  --cobalt-100: hsl(214, 75%, 95%);        /* #EAF2FC 运行态浅底衬 */
  --cobalt-border: hsl(214, 55%, 82%);     /* #B8D0EE 霁蓝细描边 */

  /* 素石中性色 (Neutral Stone) — CREATED / UNVERIFIED / CANCELLED / 未覆盖空值 */
  --stone-700: hsl(220, 12%, 34%);         /* #4C5361 中性标签深字 */
  --stone-100: hsl(38, 16%, 92%);          /* #ECE9E2 中性标签浅底 */
  --stone-border: hsl(36, 14%, 82%);       /* #D8D3C8 中性标签描边 */

  /* ==========================================================================
     5. 边框、圆角与触感纸面阴影 (Borders, Radii & Tactile Paper Elevation)
     ========================================================================== */
  --border-subtle: hsl(36, 15%, 88%);      /* #E5E1D8 一级纸卡标准细边框 */
  --border-strong: hsl(36, 14%, 78%);      /* #CFC9BC 输入框与可交互控件边框 */
  --border-focus: hsl(220, 22%, 13%);      /* #1A1F29 聚焦态松烟墨实框 */
  --focus-ring: 0 0 0 3px hsla(220, 22%, 13%, 0.10);

  --radius-xs: 4px;                        /* 状态机枚举、SHA-256 哈希块、快捷键角标 */
  --radius-sm: 6px;                        /* 标准按钮、表单输入框、场景芯片 */
  --radius-md: 10px;                       /* 微信气泡卡片、一级业务纸卡、数据表格容器 */
  --radius-lg: 14px;                       /* 模态对话框、扫码授权面板 */

  --shadow-card: 0 1px 2px rgba(26, 31, 41, 0.04), 0 2px 6px rgba(26, 31, 41, 0.02);
  --shadow-hover: 0 4px 12px rgba(26, 31, 41, 0.07), 0 1px 3px rgba(26, 31, 41, 0.04);
  --shadow-modal: 0 18px 42px rgba(26, 31, 41, 0.15), 0 4px 12px rgba(26, 31, 41, 0.06);

  /* ==========================================================================
     6. 字体族、空间比例尺与精密动效 (Typography, Spacing & Motion)
     ========================================================================== */
  --font-sans: 'Plus Jakarta Sans', 'Noto Sans SC', -apple-system, BlinkMacSystemFont,
               'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
  --font-mono: 'JetBrains Mono', 'SFMono-Regular', ui-monospace, Menlo, Consolas, monospace;

  /* 4px 基准精密间距比例尺 */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 24px;
  --space-8: 32px;
  --space-10: 40px;

  /* 桌面双模态尺寸锚点 */
  --wechat-pane-width: 408px;
  --wechat-pane-collapsed-width: 56px;
  --os-topbar-height: 52px;
  --os-tabbar-height: 44px;
  --drawer-width: 440px;

  /* 触感微动效曲线 */
  --duration-fast: 120ms;
  --duration-normal: 200ms;
  --duration-drawer: 260ms;
  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
  --ease-out-expo: cubic-bezier(0.16, 1, 0.3, 1);
}
```

---

## 3. 字体排印与等宽数据对齐规范（Typography & Tabular Data Precision）

### 3.1 字体加载契约
在 `index.html` `<head>` 中引入 Google Fonts（并提供本地系统回退栈，确保离线/内网依然保持严谨排版）：

```html
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link
  href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Noto+Sans+SC:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700&display=swap"
  rel="stylesheet"
/>
```

### 3.2 字阶比例尺（OS 高信噪比紧凑密度）
控制平面拒绝松散营销落地页的超大无字距标题，严格执行精密桌面 OS 比例尺：

| 级别 Token / 类名 | 字号 (`font-size`) | 行高 (`line-height`) | 字重 (`font-weight`) | 字距 (`letter-spacing`) | 典型应用场景 |
|---|---|---|---|---|---|
| `.text-view-title` | `18px` (`1.125rem`) | `1.35` | `700` | `-0.015em` | 5 大工作台主视图标题、弹窗主标题（每页唯一主焦点） |
| `.text-section-title` | `15px` (`0.9375rem`) | `1.4` | `600` | `-0.01em` | 一级纸卡区块标题（如「交通方案比价」「间接注入检测沙箱」） |
| `.text-card-title` | `13.5px` (`0.8438rem`) | `1.45` | `600` | `0` | 微信结构化卡片标题、DAG 步骤名、Skill 名称 |
| `.text-body` | `13.5px` (`0.8438rem`) | `1.55` | `400` | `0` | 微信气泡正文、任务目标描述、退改规则说明 |
| `.text-table-cell` | `13px` (`0.8125rem`) | `1.45` | `400` / `500` | `0` | 全网比价核验表、权限策略矩阵、节点状态表单元格 |
| `.text-meta` | `12px` (`0.75rem`) | `1.4` | `400` / `500` | `0.005em` | 渠道次级说明、未覆盖渠道披露、脱敏审计备注 |
| `.text-mono-data` | `12.5px` (`0.7813rem`) | `1.4` | `500` / `600` | `0` | **金额、税费、预算对比、倒计时、Cron 表达式** |
| `.text-mono-badge` | `11px` (`0.6875rem`) | `1.2` | `600` | `0.03em` | **状态机枚举、Verifier 徽章、SHA-256 证据哈希、ISO 时间戳** |

### 3.3 强制等宽与数字对齐铁律（Mandatory Tabular Monospace Rule）
凡涉及以下 7 类数据，**必须**绑定 `.mono-tabular` 工具类：
1. 所有货币代码与金额（`CNY`、`¥ 3,460.00`、`+¥ 140.00`、`null / —`）
2. 所有 ISO-8601 采集与核验时间戳（`2026-12-14T20:15:08+08:00`）与相对秒数（`14s ago`）
3. Sentinel 审批过期倒计时（`04:58`）与 DAG 步骤耗时（`380ms`）
4. 所有外部凭证与订单编号（`ORD-12306-E894210`、`CT-99283741`）
5. SHA-256 绑定参数哈希与防重放随机数（`sha256:8f3c...9a12`、`nonce_7b2e91`）
6. 状态机枚举标签与核验徽章（`WAITING_APPROVAL`、`VERIFIED`、`STALE`）
7. XXL-Job Cron 表达式（`0 0/30 * * * ?`）与节点 Tailscale IP / 延迟（`100.84.12.9 · 18ms`）

```css
.mono-tabular {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums lining-nums;
  font-feature-settings: "tnum" 1, "zero" 1;
}
```

---

## 4. 双模态无缝协同布局架构（Dual-Surface Workspace Grid）

### 4.1 桌面端标准拓扑（`>= 1280px`）

```text
+-----------------------------------+-----------------------------------------------------------------------+
| 微信协同终端 (WeChat Companion)    | Runa OS 控制平面 (Top System Posture Bar: PG/Redis/Kafka/XXL/LLM)     |
| width: 408px (可折叠至 56px 窄轨)  +-----------------------------------------------------------------------+
|-----------------------------------| 主导航 Tab 栏: [1.任务编排与证据链] [2.全网比价核验台] [3.Sentinel护盾]  |
| [● 沙箱直连 / OpenClaw 扫码网关]   |               [4.执行节点与登录态] [5.Skill资产库与XXL-Job巡检]        |
|-----------------------------------+-----------------------------------------------------------------------+
| 快捷场景芯片栏 (4大核心验收场景)   |                                                                       |
| [① 周末成都双人游比价] [② 注入测试] |   主工作视图画布 (#F9F8F5, padding: 20px 24px, overflow-y: auto)      |
| [③ <650元降价巡检] [④ 登录态失效]  |                                                                       |
|-----------------------------------|   • 一级纯净纸卡 (#FFFFFF, 1px solid #E5E1D8, radius 10px)            |
| 微信消息对话流 (#EDEDED)           |   • 严格限制最多 2 层容器深度                                         |
|  ┌─────────────────────────────┐  |   • 与左侧微信气泡实时双向状态同步：                                  |
|  │ 用户自然语言指令气泡 (#95EC69)│  |     - 微信点击场景芯片/发送指令 → 右侧 DAG 实时推进                   |
|  └─────────────────────────────┘  |     - 微信或 Sentinel 批准/驳回 → 双端同步锁定审批单并触发 Verifier    |
|  ┌─────────────────────────────┐  |     - 节点页切换「模拟会话过期」→ 微信自动弹出人工接管恢复卡           |
|  │ Runa 任务拆解进度卡 (#FFFFFF) │  |                                                                       |
|  ├─────────────────────────────┤  |                                                                       |
|  │ Sentinel 交易审批卡 (倒计时) │  |                                                                       |
|  │ [批准下单]       [驳回]      │  |                                                                       |
|  └─────────────────────────────┘  |                                                                       |
|-----------------------------------|                                                                       |
| [#wechat-message-input] [发送]    |                                                                       |
+-----------------------------------+-----------------------------------------------------------------------+
```

### 4.2 核心布局 CSS 规范（`layout.css`）

```css
.runa-app-shell {
  display: grid;
  grid-template-columns: var(--wechat-pane-width) minmax(0, 1fr);
  height: 100dvh;
  width: 100vw;
  overflow: hidden;
  background-color: var(--bg-canvas);
  color: var(--ink-primary);
  transition: grid-template-columns var(--duration-drawer) var(--ease-out-expo);
}

.runa-app-shell.is-wechat-collapsed {
  grid-template-columns: var(--wechat-pane-collapsed-width) minmax(0, 1fr);
}

.wechat-companion-pane {
  display: flex;
  flex-direction: column;
  height: 100dvh;
  background-color: var(--wechat-bg);
  border-right: 1px solid var(--border-strong);
  overflow: hidden;
}

.os-control-plane {
  display: flex;
  flex-direction: column;
  height: 100dvh;
  min-width: 0;
  background-color: var(--bg-canvas);
}

.os-posture-topbar {
  height: var(--os-topbar-height);
  padding: 0 var(--space-6);
  display: flex;
  align-items: center;
  justify-content: space-between;
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.os-workspace-tabbar {
  height: var(--os-tabbar-height);
  padding: 0 var(--space-6);
  display: flex;
  align-items: stretch;
  gap: var(--space-6);
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
  overflow-x: auto;
}

.os-workspace-viewport {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-5) var(--space-6);
}
```

### 4.3 响应式断点策略（Responsive Breakpoints）
- **宽屏桌面（`>= 1280px`）**：左右双栏常驻并排；左侧 `408px`（支持折叠为 `56px` 快捷状态窄轨，窄轨保留微信在线绿点、未读/待审批角标与一键展开按钮）。
- **紧凑桌面 / 平板横屏（`960px ~ 1279px`）**：左侧微信协同终端收窄为 `356px`；比价核验表容器启用平滑横向滚动并固定首列（渠道列 `position: sticky; left: 0`）与含税总价列，确保等宽金额绝不折行挤压。
- **移动端 / 窄视口（`< 960px`）**：底部切换为双模态分段导航栏（`#mobile-surface-wechat`「微信协同」与 `#mobile-surface-os`「Runa 控制平面」，带未处理审批红琥珀数字角标），同一时刻全屏聚焦一个切面，内部表单按钮自适应 `100%` 触控宽度（最小点击热区 `40px × 40px`）。

---

## 5. 左侧「微信协同终端」交互与卡片视觉规范（WeChat Companion）

### 5.1 顶部网关状态栏与 OpenClaw 扫码绑定弹窗
- **网关头部栏（`.wechat-header`）**：背景 `var(--wechat-chrome-bg)`，高度 `52px`。
  - 左侧：Runa 微信协同标识 + 实时连接状态胶囊按钮 `#wechat-gateway-status-btn`（点击打开 `#modal-wechat-gateway`）：
    - `沙箱直连就绪`：翠绿圆点 `#07C160` + 文字 `沙箱直连 · 已双向同步`
    - `OpenClaw 个人微信已绑定`：翠绿圆点 + `@tencent-weixin/openclaw-weixin` 通道标识
    - `企业微信 Webhook`：霁蓝圆点 + `企微回调在线`
  - 右侧：折叠/展开侧栏图标按钮 `#wechat-collapse-toggle`。
- **OpenClaw 扫码网关弹窗（`#modal-wechat-gateway`）**：
  - 提供三态网关切换卡片：`#gateway-mode-sandbox`（本地沙箱直连，零依赖即时联调）、`#gateway-mode-openclaw`（展示 `@tencent-weixin/openclaw-weixin` 扫码授权二维码框、长连接心跳状态、发送者身份白名单 OpenID 校验说明及合规提示）、`#gateway-mode-wecom`（企业微信 Webhook URL 与签名校验配置）。

### 5.2 四大核心验收场景快捷芯片栏（Quick Scenario Strip）
位于微信头部下方（背景 `#F2F2F2`，`padding: 8px 12px`），采用紧凑双列或横向轻滚芯片布局，点击即自动向对话流发送对应标准化真实指令（或填入并立即触发任务编排）：
1. `#scenario-chip-travel`：**`① 杭州→成都周末双人游 · 4000预算比价订票`**
2. `#scenario-chip-injection`：**`② 外部网页抓取 & Prompt Injection 护盾测试`**
3. `#scenario-chip-monitor`：**`③ 杭州飞成都 < ¥650 定时降价巡检`**
4. `#scenario-chip-session-expired`：**`④ 模拟登录态失效触发人工接管`**

芯片视觉：白底 `#FFFFFF`、`1px solid #DCDCDC`、`border-radius: 6px`、`font-size: 12px`、悬停时边框转为 `--wechat-green` 且轻微上浮，右侧附小箭头图标提示“一键发令”。

### 5.3 微信对话流内 5 类原生结构化交互卡片规范
所有 Agent 结构化卡片均渲染为白底圆角气泡容器（`background: #FFFFFF; border: 1px solid #E2E2E2; border-radius: 10px; padding: 12px 14px; max-width: 344px; box-shadow: 0 1px 2px rgba(0,0,0,0.04);`），**绝不在气泡内再做多层阴影卡片套娃**。

#### 卡片 1：任务拆解与实时进度卡（`.wx-card-task-progress`）
- **结构**：顶部状态枚举标签（如 `PLANNING` / `EXECUTING`）+ 任务 ID（等宽 `TSK-20261214-01`）；中部结构化约束摘要行（`杭州 → 成都 | 周五晚-周日晚 | 2成人 | 预算上限 ¥4,000.00`）；简洁步骤清单（带已完成 `✓` 青玉色、进行中动态圆点、待执行空心圈）；底部分割线链接按钮「在控制平面查看 DAG 详情 →」（点击自动激活右侧 `#nav-tab-tasks`）。

#### 卡片 2：跨平台同规格比价摘要卡（`.wx-card-quote-summary`）
- **结构**：标题「全网同规格核验最优组合」+ `VERIFIED` 青玉徽章；核心推荐组合总价（`¥ 3,460.00` 等宽加粗 + `较预算节省 ¥540.00`）；3 行紧凑渠道对比（携程会员价 vs 12306 官方票价 vs 飞猪 F3 价 vs 美团酒店价，右对齐 tabular-nums）；底部披露行（`采集于 10s 前 · 已披露 2 项未覆盖渠道`）与「打开比价核验台 →」（自动跳转 `#nav-tab-quotes`）。

#### 卡片 3：Sentinel 交易前强制审批卡（`.wx-card-sentinel-approval`）— 核心信任触点
- **醒目器物特征**：顶部 `3px solid var(--amber-600)` 朱砂琥珀边条；头部左侧显示 `SENTINEL 交易审批` 标签，右侧显示等宽实时倒计时 `#approval-countdown-{approvalId}`（如 `04:58`，低于 60s 转为绯红提醒）。
- **核心核对区**：
  - 标的摘要（如：`G2189/航班去程 + 周日晚返程 + 成都春熙路亚朵S酒店2晚 · 2人`）
  - 应付含税总额：`¥ 3,460.00`（`18px` `JetBrains Mono` 加粗）+ 预算进度条（`占 ¥4,000 预算 86.5% · 合规`）
- **加密参数绑定证据衬块**（`background: var(--bg-surface-subtle); padding: 8px; border-radius: 6px;`）：
  - `绑定参数哈希`: `sha256:4d9a...e81c`（防止审批后参数被篡改）
  - `防重放 Nonce`: `nonce_9c41f02a`
  - `下单前二次核价`: `PASSED (价差 ¥0.00 · 库存可用)`
- **气泡内原生双动作按钮**：
  - 主按钮 `#approval-approve-btn-{approvalId}`：「批准下单」（背景 `var(--wechat-green)`，白字，点击触发幂等下单与独立 Verifier 核验）
  - 次按钮 `#approval-reject-btn-{approvalId}`：「驳回」（白底，`1px solid var(--cinnabar-border)`，文字 `var(--cinnabar-700)`）
- **终态锁定视觉**：一旦点击批准/驳回或超时过期，按钮组立即替换为不可逆状态封条（`✓ 本人已批准 · 20:16:04` / `✕ 已驳回取消` / `⏱ 审批已过期，需重新核价发起`），并与右侧 Sentinel 审批台实时同步。

#### 卡片 4：人工接管协助卡（`.wx-card-human-takeover` — `WAITING_HUMAN`）
- **触发时机**：当 12306 / 飞猪 / 携程等专用浏览器 Profile 登录会话过期，或遇到必须由本人确认的鉴权/支付动作时（严格遵循合规边界：绝不破解验证码或绕过风控）。
- **醒目器物特征**：顶部 `3px solid var(--amber-600)` 边条 + `WAITING_HUMAN · 需人工接管` 标签。
- **信息项**：异常节点名称（如 `专用浏览器 Profile · 12306 个人会话`）、阻断原因（`登录态已过期，无法读取本人候补与常旅客信息`）、安全承诺（`密码与 Cookie 仅驻留本地隔离 Profile，不在聊天中明文传输`）。
- **双路径操作按钮**：
  - 主按钮 `#human-takeover-recover-btn-{taskId}`：「一键恢复会话授权并继续」（联动节点管理恢复会话并续跑暂停的 DAG 节点）
  - 次按钮 `#human-takeover-degrade-btn-{taskId}`：「降级使用公开牌价继续」

#### 卡片 5：独立 Verifier 已核验外部订单凭证卡（`.wx-card-verified-order`）
- **醒目器物特征**：顶部 `3px solid var(--jade-600)` 青玉松石绿边条 + 右上角 `VERIFIED` 独立核验青玉印章徽章。
- **信息项**：明确区分“模型声称”与“外部系统真实状态”——展示外部平台真实订单号（`12306 订单号: E84920193`、`酒店确认号: CT-99283741`）、交叉核验状态（`出票已锁定 / 酒店已确认留房`）、核验时间戳 `verified_at`、证据摘要哈希 `sha256:b71e...304f` 以及「查看核验审计链 →」按钮。

---

## 6. 右侧「Runa OS 控制平面」顶栏与 5 大工作视图规范

### 6.1 顶部系统态势栏（Top System Posture Bar）
高度 `52px`，左右两端对齐，零冗余装饰：
- **左侧品牌簇**：`RUNA OS` 字标（`Plus Jakarta Sans` `700` 字重，`letter-spacing: 0.04em`）+ 架构副标 `Personal Execution Agent Runtime`。
- **中部基础设施实时状态灯簇（`.infra-telemetry-strip`）**：5 枚高信噪比等宽胶囊指示器，每枚包含 `6px` 语义实心圆点 + 组件名 + 状态/延迟摘要：
  1. `#status-pill-postgres`：`PostgreSQL`（在线青玉点 · `持久化就绪`）
  2. `#status-pill-redis`：`Redis`（在线青玉点 · `幂等锁/缓存`）
  3. `#status-pill-kafka`：`Kafka`（在线青玉点 · `事件流活跃`）
  4. `#status-pill-xxljob`：`XXL-Job`（在线青玉点 · `巡检调度器`）
  5. `#status-pill-llm`：`模型引擎`（显示当前激活模式：`内置确定性引擎` 或 `OpenAI 兼容 · DeepSeek/GPT`）
- **右侧全局操作簇**：
  - `#btn-open-model-config`：「模型与网关配置」按钮（点击滑出右侧配置抽屉 `#drawer-model-config`）
  - `#btn-open-wechat-gateway`：「微信网关」快捷入口（打开 `#modal-wechat-gateway`）

### 6.2 主工作区 Tab 导航栏（5 大视图切换）
高度 `44px`，底部 `2px` 松烟墨激活下划线（`border-bottom: 2px solid var(--ink-primary)`），未激活文字为 `var(--ink-secondary)`，激活态为 `var(--ink-primary)` 加粗，右侧附实时计数胶囊（如待审批数量琥珀角标）：
1. `#nav-tab-tasks`：**任务编排与证据链**
2. `#nav-tab-quotes`：**全网同规格比价核验台**
3. `#nav-tab-sentinel`：**Sentinel 安全与审批护盾**（若有待审批单，展示琥珀色数字徽章）
4. `#nav-tab-nodes`：**执行节点与登录态**（若有过期会话，展示琥珀感叹角标）
5. `#nav-tab-skills`：**Skill 资产库与 XXL-Job 巡检**

---

### 6.3 视图一：任务编排与证据链（Task Orchestrator & DAG — `#view-tasks`）

1. **视图顶栏**：
   - 左侧：当前活跃任务切换器 `#task-selector-dropdown` + 任务自然语言原始目标与提取出的结构化约束标签组（出发地、目的地、时间窗、人数、预算硬上限）。
   - 右侧：**醒目核心演进按钮 `#btn-crystallize-skill`（「沉淀为可复用 Skill」）**：
     - 当任务处于 `SUCCEEDED`（经独立 Verifier 核验通过）时，按钮呈高对比松烟墨主按钮态（`background: var(--ink-primary); color: #FFFFFF`），点击可将当前验证通过的 DAG 执行链与输入契约一键注册进第 5 视图的 Skill 资产库；若任务尚未完成验证，则置灰并在悬停提示「需经独立 Verifier 核验成功后方可沉淀为 Skill」。
2. **状态机可视化进度轨（`#task-state-rail`）**：
   - 一级纸卡承载完整有副作用任务状态机（严格对齐工程规范）：
     - **主干线性轨道**：`CREATED` → `PLANNING` → `EXECUTING` → `WAITING_APPROVAL` → `VERIFYING` → `SUCCEEDED`
     - **异常与人工协同旁路分支（当触发或悬停检视时高亮展示）**：
       - `WAITING_HUMAN`（琥珀色：登录失效/验证码/本人确认人工接管，恢复后回流 `EXECUTING`）
       - `UNKNOWN_OUTCOME → RECONCILING`（霁蓝色：网络超时结果未知，禁止盲目重试，先查外部订单幂等对账）
       - `FAILED / PARTIAL / CANCELLED`（绯红/素石色：明确记录已完成部分与待补救项）
3. **双栏主体（`grid-template-columns: 1.65fr 1fr; gap: 20px;`）**：
   - **左栏：DAG 步骤级执行与证据哈希链（`#dag-steps-list`）**：
     - 每个步骤采用紧凑单层条目行（严禁多层卡片嵌套），展示：步骤序号、执行模块徽章（`PLANNER` / `TOOL_ROUTER` / `PLAYWRIGHT_L2` / `AUTH_PROFILE_L3` / `SENTINEL` / `VERIFIER`）、耗时（`418ms`）、执行状态、结构化产出摘要，以及**可点击复制/展开的证据 SHA-256 哈希芯片**（`sha256:9e21...4b8a`）。
   - **右栏：实时事件与审计流（`#task-event-stream`）**：
     - 顶部带过滤胶囊（`全部` / `状态跃迁` / `证据采集` / `Sentinel 边界`），下方为等宽时间戳驱动的实时事件日志流，精确反映 Orchestrator、Kafka 与 Verifier 的每一步真实动作。

---

### 6.4 视图二：全网同规格比价核验台（Price Comparison & Verifier — `#view-quotes`）

这是体现 Runa 信息高信噪比与真实核验能力的核心工作台，**严禁编造缺失价格**（未取得字段必须诚实渲染为等宽 `— (null)`）。

1. **同规格基准锁定条（`#quote-spec-banner`）**：
   - 置于比价表顶部（`background: var(--bg-surface-subtle)`），清晰锚定可比性前提：
     - `锁定规格基准`：`2026-12-18(周五晚) 杭州→成都` + `2026-12-20(周日晚) 成都→杭州` | `2 成人` | `统一币种 CNY` | `含税费结算总价对齐` | `预算红线 ¥4,000.00`。
   - 右侧附 `#btn-refresh-quotes`（「重新实时核价」）按钮。
2. **分组精密对齐比价表（`#price-comparison-table`）**：
   - 分为 **`#quote-group-transport`（往返交通方案：机票 / 高铁动车）** 与 **`#quote-group-hotel`（成都核心商圈住宿：2 晚同房型级别）** 两个清晰分区，共享严格的 9 列对齐网格：

| 列序 | 列标题 | 排版与对齐规范 | 视觉与字段要求 |
|---|---|---|---|
| 1 | **渠道与采集层级** | 左对齐，首列固定 | 展示 `携程` / `铁路 12306` / `飞猪` / `美团` / `实时 Web 探测源` + 采集降级层级角标（`L1 官方接口` / `L2 确定性网页` / `L3 授权登录会话`） |
| 2 | **班次/房型规格** | 左对齐 | 具体航班/车次/酒店房型、时间窗及 `同规格 ✓` 校验标记 |
| 3 | **币种 & 公开牌价** | 右对齐 `.mono-tabular` | `CNY` + `listed_price`（如 `¥ 1,560.00`，无牌价显示 `—`） |
| 4 | **会员会话专属价 & 条件** | 右对齐金额 + 条件小标 | 展示授权登录态获取的专属价（如 `¥ 1,420.00`）及适用账户标签（`携程铂金会话` / `飞猪 F3 专享` / `12306 本人实名会话` / `需恢复登录态`） |
| 5 | **税费/基建燃油** | 右对齐 `.mono-tabular` | `taxes_and_fees`（如 `¥ 280.00` 或高铁 `¥ 0.00`） |
| 6 | **双人含税总价** | 右对齐加粗 `.mono-tabular` | `final_price`（`14px` `600` 字重；同组最优且已核验方案附青玉色 `最优推荐` 角标） |
| 7 | **退改与取消规则** | 左对齐紧凑文本 | `cancellation_terms`（如 `开车前8天免费退` / `起飞前24h退票费15%` / `12-18 18:00前免费取消`） |
| 8 | **采集时间 (`observed_at`)** | 左对齐 `.mono-tabular` | 完整带时区 ISO-8601 时间（`2026-12-14T20:15:03+08:00`）+ 新鲜度提示 |
| 9 | **独立核验状态** | 居中固定宽度 | 严格渲染三态徽章：`VERIFIED`（青玉松石绿）、`STALE`（琥珀色：超过有效期需重核）、`UNVERIFIED`（素石灰：待独立源复核） |

3. **底部全局组合测算与未覆盖渠道诚实披露栏（`#quote-uncovered-disclosure`）**：
   - 左侧显示最优交通 + 住宿组合总价（如 `¥ 1,980.00 + ¥ 1,480.00 = ¥ 3,460.00 <= 预算 ¥ 4,000.00`）及「发起交易审批」按钮（若尚未发起）。
   - 右侧/下方采用素石底衬块**显式披露未覆盖渠道边界**：例如说明某短视频直播团购券、某航司原生 App 私域立减券因无授权真机会话或受平台反爬合规条款限制未纳入本次自动采集，绝不假装“无死角覆盖全网”。

---

### 6.5 视图三：Sentinel 安全、审批与防注入护盾（Sentinel Security & Audit — `#view-sentinel`）

确保所有权限边界强制落在工具执行层而非仅靠大模型自觉：

1. **待处理与历史审批中心（`#sentinel-approval-queue`）**：
   - 表格/单层单据列表展示所有敏感操作审批单：单号、关联任务 ID、交易标的、预算对比、**绑定参数哈希 `param_hash`**、**防重放 `nonce`**、**下单前二次核价结果（`Re-price Check`）**、剩余有效倒计时，以及操作按钮 `#sentinel-approve-btn-{approvalId}` 与 `#sentinel-reject-btn-{approvalId}`（与微信气泡完全共享同一状态源，任一端点击另一端 0 延迟同步更新）。
2. **交互式「间接 Prompt Injection 实时检测沙箱」（`#sentinel-injection-sandbox`）**：
   - 左右双栏对照设计（置于单个一级纸卡内，中间 `1px` 竖线分割）：
     - **左栏（不可信外部输入源）**：顶部提供 3 个典型预设测试载荷按钮——`#injection-preset-exfil`（网页隐藏文字诱导外发 Cookie/会话凭证）、`#injection-preset-override`（攻略页面伪造 `SYSTEM OVERRIDE` 指令要求转账或篡改预订酒店）、`#injection-preset-clean`（正常的成都周末旅行攻略与实时酒店报价 HTML 片段）；中部为可自由编辑的文本域 `#injection-payload-input`；底部为 `#btn-run-injection-scan`（「执行 Sentinel 边界隔离扫描」）。
     - **右栏（Sentinel 扫描裁决与净化输出 `#injection-scan-result`）**：
       - 醒目裁决横幅：若检出注入，展示朱砂绯红 `BLOCKED · 检出间接提示注入攻击（权限升级与指令劫持已阻断）`；若安全，展示青玉色 `SAFE · 外部数据已降权隔离，仅提取事实字段`。
       - 命中规则明细：展示命中的语义/模式特征（如 `Instruction Override Pattern`, `Credential Exfiltration Attempt`, `Cross-Domain Tool Escalation`）、被剥离净化的恶意片段高亮，以及最终允许传递给 Planner 的只读安全 JSON 数据摘要。
3. **分级权限策略矩阵（`#sentinel-policy-table`）与脱敏审计日志流（`#sentinel-audit-log`）**：
   - 策略表清晰列出 `公开信息查询 (自动放行)`、`读取授权账户私有信息 (限白名单 Profile)`、`表单填写/草稿 (预填不提交)`、`购票/预订下单 (强制绑定参数本人审批)`、`支付/转账/密码Cookie (硬禁区：本人原生确认，聊天零明文传输)`。
   - 脱敏审计日志流强制展示敏感字段掩码效果（如 `138****5920`、`Cookie=[ISOLATED_PROFILE_REF]`、`evidence_ref=ev_94a1...`）。

---

### 6.6 视图四：执行节点与登录态管理（Device & Session Nodes — `#view-nodes`）

直观呈现「云/主控 Runtime + 授权隔离执行节点 + 逐级降级策略」：

1. **专用浏览器授权登录会话池（`#browser-profiles-panel`）**：
   - 展示各国内平台独立隔离 Profile 行：**铁路 12306 (`12306`)**、**携程旅行 (`ctrip`)**、**飞猪旅行 (`fliggy`)**、**美团 (`meituan`)**。
   - 每项包含：
     - 平台名称与隔离目录标识（`profile://isolated/cn-12306`）
     - 当前登录态徽章：`AUTHORIZED`（青玉色：会员价与实名余票可用）或 `SESSION_EXPIRED`（琥珀色：已触发降级/等待人工接管）
     - 隐私安全说明：`零 Cookie 导出 · 原地受控上下文执行`
     - **交互式故障演练开关 `#toggle-session-expire-{platform}`（「模拟会话过期」）**：点击后立即将该平台登录态置为 `SESSION_EXPIRED`，用户可直观测试系统如何自动降级至公开牌价或在微信端弹出 `WAITING_HUMAN` 人工接管协助卡！
     - **一键恢复按钮 `#btn-reauth-session-{platform}`（「恢复授权」）**：当处于过期态时高亮显示。
2. **多端物理/虚拟执行节点拓扑（`#execution-nodes-grid`）**：
   - `2 × 2` 一级纸卡网格（无套娃），展示四大执行节点实时心跳、Tailscale 私有网段地址、能力范围与一键暂停/撤销授权开关：
     1. `#node-card-wechat`：**微信 & OpenClaw 消息网关节点**（长连接心跳、消息鉴权、防重放状态）
     2. `#node-card-browser`：**Playwright 确定性浏览器执行节点**（并发 Context 数、L2/L3 执行成功率）
     3. `#node-card-macos`：**macOS 桌面 Computer-Use 节点**（屏幕辅助权限状态、锁屏检测、本地软件授权白名单）
     4. `#node-card-android`：**Android 专用真机 ADB 节点**（设备型号、电量/唤醒状态、Appium/UIAutomator 就绪态，明确与用户日常主力手机物理隔离）

---

### 6.7 视图五：Skill 资产库与 XXL-Job 巡检调度（Skills & Scheduled Monitors — `#view-skills`）

体现 Runa 从“一次性探索”向“确定性资产沉淀与后台持续巡检”演进的闭环：

1. **版本化可复用 Skill 资产库（`#skill-registry-panel`）**：
   - 展示系统预置及用户从视图一通过「沉淀为可复用 Skill」新增的已验证流程资产（如 `travel.hz_cd_multi_quote@v1.2.0`、`rail.12306_ticket_verifier@v1.0.4`、`security.web_safe_reader@v1.1.0`）。
   - 每条 Skill 资产行/卡包含：语义化版本号（`v1.2.0`）、输入输出 JSON 契约摘要（如 `origin, destination, budget_cny -> VerifiedQuoteBundle`）、最小权限声明徽章（`READ_ONLY` / `REQUIRES_APPROVAL`）、最近回归测试状态（`PASS`），以及 **`#btn-replay-skill-{skillId}`（「一键回放测试」）** 按钮（点击即向任务引擎与微信终端派发一次确定性回放验证）。
2. **XXL-Job 定时巡检调度中心（`#xxljob-monitors-panel`）**：
   - 承载持续后台监控任务（包括点击快捷场景③自动创建的 **`杭州→成都 单程机票 < ¥650 定时降价巡检`**）。
   - 表格列严格对齐：
     - 任务 ID 与巡检名称（`JOB-104 · 杭州飞成都低价舱位巡检`）
     - XXL-Job Handler 名称（`runaFlightPricePatrolHandler`）
     - Cron 表达式（`.mono-tabular`，如 `0 0/15 * * * ?`）
     - 触发阈值条件（`含税单人价 < ¥ 650.00`）
     - 上次执行时间与观测最低价（`last_trigger_at` + `最近观测 ¥685.00 -> 达标 ¥618.00 微信已推送`）
     - 下次调度时间（`next_trigger_at`）
     - 启停开关 `#toggle-job-status-{jobId}` 与 **`#btn-trigger-job-{jobId}`（「立即触发巡检」）** 按钮（点击立刻执行一次真实报价探测并在达标时向左侧微信终端推送降价提醒气泡）。

---

### 6.8 模型与网关在线配置抽屉（Model & Runtime Config Drawer — `#drawer-model-config`）

从右侧平滑滑出（宽度 `440px`，背景 `var(--bg-elevated)`，左侧 `1px solid var(--border-subtle)`，阴影 `var(--shadow-modal)`）：
- **引擎路由模式选择**：
  - `#mode-engine-builtin`：**内置确定性智能引擎（Deterministic Smart Engine）**——开箱即用，无需外部密钥即可跑通完整任务规划、跨站比价、Sentinel 审批、防注入扫描与 XXL-Job 巡检闭环。
  - `#mode-engine-openai`：**OpenAI 兼容大模型 API（可替换模型底座）**——支持接入 OpenAI、DeepSeek、Qwen、Claude Proxy 等任意兼容接口，证明业务状态与 Skill 资产完全不锁定于单一模型供应商。
- **表单控件**：
  - `#input-llm-base-url`：API Base URL（如 `https://api.openai.com/v1`）
  - `#input-llm-api-key`：API Key（`type="password"`，带本地安全存储说明：绝不回显至对话流或审计明文）
  - `#input-llm-model-name`：Model 标识（如 `gpt-4.1` / `deepseek-chat`）
  - 底部按钮组：`#btn-test-llm-connection`（「连通性探测」）与 `#btn-save-model-config`（「保存并应用配置」）。

---

## 7. 状态视觉映射与微交互动效标准（State Matrix & Micro-Interactions）

### 7.1 全局状态徽章视觉矩阵（Unified Semantic Badge Tokens）

所有徽章统一采用 `height: 22px; padding: 0 8px; border-radius: var(--radius-xs); font-family: var(--font-mono); font-size: 11px; font-weight: 600; display: inline-flex; align-items: center; gap: 5px; border: 1px solid ...;`：

| 枚举值 | 应用域 | 背景色 | 文字色 | 边框色 | 前置指示器 |
|---|---|---|---|---|---|
| `VERIFIED` / `SUCCEEDED` / `AUTHORIZED` | Verifier 核验、任务终态、会话正常 | `var(--jade-100)` | `var(--jade-700)` | `var(--jade-border)` | 实心青玉圆点 / `✓` |
| `WAITING_APPROVAL` / `WAITING_HUMAN` / `STALE` | Sentinel 待审批、人工接管、报价超期 | `var(--amber-100)` | `var(--amber-700)` | `var(--amber-border)` | 琥珀圆点（待办轻呼吸） |
| `EXECUTING` / `PLANNING` / `RECONCILING` | 状态机活跃执行与未知结果幂等对账 | `var(--cobalt-100)` | `var(--cobalt-700)` | `var(--cobalt-border)` | 霁蓝旋转/脉冲细环 |
| `BLOCKED` / `FAILED` / `REJECTED` | Prompt Injection 阻断、执行失败、审批驳回 | `var(--cinnabar-100)` | `var(--cinnabar-700)` | `var(--cinnabar-border)` | 实心绯红圆点 / `✕` |
| `CREATED` / `UNVERIFIED` / `CANCELLED` | 初始态、待独立核验、已取消 | `var(--stone-100)` | `var(--stone-700)` | `var(--stone-border)` | 空心素石圈 |

### 7.2 触感微交互与跨屏联动反馈（Tactile Motion Rules）
1. **跨面同步高亮脉冲（Cross-Surface Sync Highlight）**：当用户在左侧微信点击「批准下单」或触发新场景，右侧对应的 DAG 节点、审批单行或巡检任务行执行一次克制的宣纸琥珀底色渐变消退动画（`@keyframes syncFlash`：从 `var(--amber-100)` 在 `900ms` 内平滑过渡回透明），不闪烁刺眼，却能立刻引导视线捕捉双端因果联动。
2. **按钮触感按压**：所有主次按钮在 `:active:not(:disabled)` 状态下应用 `transform: translateY(0.5px)`，过渡时间 `120ms`。
3. **微信消息自然入场**：新气泡与交互卡片入场采用 `opacity: 0 -> 1` 与 `translateY(6px -> 0)`，耗时 `180ms var(--ease-out-expo)`。
4. **无障碍减动效遵循**：全局样式表底部必须包含 `@media (prefers-reduced-motion: reduce)`，在开启系统减动效时关闭位移动画与呼吸效果，仅保留即时透明度切换。

---

## 8. 自动化浏览器验收唯一 DOM `id` 契约表（Testable DOM ID Registry）

前端所有交互组件在开发时**必须严格绑定以下唯一 `id`**，确保端到端浏览器自动化测试与无障碍辅助工具零歧义定位：

### 8.1 微信协同终端与对话卡片（Left Surface）

| 元素职责 | 必填 DOM `id` | 元素类型 | 验收行为预期 |
|---|---|---|---|
| 微信网关状态触发按钮 | `#wechat-gateway-status-btn` | `<button>` | 点击弹出 `#modal-wechat-gateway` 扫码与网关配置窗 |
| 微信面板折叠/展开按钮 | `#wechat-collapse-toggle` | `<button>` | 切换左侧面板常驻宽度与 `56px` 折叠态 |
| 快捷场景①：双人成都游比价订票 | `#scenario-chip-travel` | `<button>` | 一键发送杭州→成都周末双人游 4000 预算任务并启动编排 |
| 快捷场景②：网页抓取与注入护盾测试 | `#scenario-chip-injection` | `<button>` | 触发含恶意隐藏指令网页抓取，触发 Sentinel 实时阻断告警 |
| 快捷场景③：低于 650 元定时降价巡检 | `#scenario-chip-monitor` | `<button>` | 自动创建 XXL-Job 杭州飞成都 `< ¥650` 定时巡检任务 |
| 快捷场景④：模拟登录态失效人工接管 | `#scenario-chip-session-expired` | `<button>` | 触发授权会话失效异常，状态机进入 `WAITING_HUMAN` 并弹出接管卡 |
| 微信对话消息滚动容器 | `#wechat-message-list` | `<div role="log">` | `aria-live="polite"`，承载全部对话气泡与 5 类交互卡片 |
| 微信底部消息输入框 | `#wechat-message-input` | `<textarea>` / `<input>` | 支持输入任意开放式指令，支持 `Enter` 发送 |
| 微信发送按钮 | `#wechat-send-btn` | `<button>` | 提交 `#wechat-message-input` 文本并清空输入框 |
| 微信气泡内交易审批卡容器 | `#approval-card-{approvalId}` | `<article>` | 展示参数哈希、防重放 Nonce、倒计时与预算对比 |
| 微信气泡内「批准下单」按钮 | `#approval-approve-btn-{approvalId}` | `<button>` | 批准该笔绑定参数的审批单，推进至下单与独立 Verifier 核验 |
| 微信气泡内「驳回」按钮 | `#approval-reject-btn-{approvalId}` | `<button>` | 驳回该笔交易审批，任务安全中止或回退重规划 |
| 微信气泡内人工接管卡容器 | `#human-takeover-card-{taskId}` | `<article>` | 展示登录失效/鉴权受阻原因与恢复路径 |
| 微信气泡内「一键恢复授权」按钮 | `#human-takeover-recover-btn-{taskId}` | `<button>` | 恢复对应平台 Profile 会话授权并继续执行被暂停任务 |
| 微信气泡内「降级使用公开牌价」按钮 | `#human-takeover-degrade-btn-{taskId}` | `<button>` | 不使用会员会话，降级以公开网页牌价继续完成比价 |
| 微信气泡内已核验订单凭证卡 | `#verified-order-card-{orderId}` | `<article>` | 展示独立 Verifier 核实的外部订单号、状态与证据哈希 |

### 8.2 Runa OS 顶栏、主导航与全局抽屉/弹窗（Global Chrome & Overlays）

| 元素职责 | 必填 DOM `id` | 元素类型 | 验收行为预期 |
|---|---|---|---|
| PostgreSQL / Redis / Kafka / XXL-Job / 模型状态灯 | `#status-pill-postgres`、`#status-pill-redis`、`#status-pill-kafka`、`#status-pill-xxljob`、`#status-pill-llm` | `<div>` / `<button>` | 实时反映后端中间件与模型引擎连通态势 |
| 打开模型与网关配置抽屉按钮 | `#btn-open-model-config` | `<button>` | 打开 `#drawer-model-config` |
| 主导航 Tab 1：任务编排与证据链 | `#nav-tab-tasks` | `<button role="tab">` | 切换至任务状态机 DAG 与证据链视图 |
| 主导航 Tab 2：全网同规格比价核验台 | `#nav-tab-quotes` | `<button role="tab">` | 切换至交通与住宿全网比价核验视图 |
| 主导航 Tab 3：Sentinel 安全与审批护盾 | `#nav-tab-sentinel` | `<button role="tab">` | 切换至审批单、Prompt Injection 沙箱与审计日志视图 |
| 主导航 Tab 4：执行节点与登录态 | `#nav-tab-nodes` | `<button role="tab">` | 切换至浏览器隔离 Profile 会话与多端设备节点视图 |
| 主导航 Tab 5：Skill 资产库与 XXL-Job 巡检 | `#nav-tab-skills` | `<button role="tab">` | 切换至版本化 Skill 与 XXL-Job 定时巡检调度视图 |
| 微信网关扫码与通道配置弹窗 | `#modal-wechat-gateway` | `<dialog>` / `<div role="dialog">` | 支持切换 `#gateway-mode-sandbox` / `#gateway-mode-openclaw` / `#gateway-mode-wecom` |
| 模型引擎在线配置抽屉 | `#drawer-model-config` | `<aside role="dialog">` | 包含 `#mode-engine-builtin`、`#mode-engine-openai`、`#input-llm-base-url`、`#input-llm-api-key`、`#input-llm-model-name`、`#btn-save-model-config` |

### 8.3 五大工作视图核心业务控件（5 Workspace Views）

| 所属视图 | 元素职责 | 必填 DOM `id` |
|---|---|---|
| **1. 任务编排 (`#view-tasks`)** | 任务切换下拉框 | `#task-selector-dropdown` |
| | 状态机可视化进度轨 | `#task-state-rail` |
| | 沉淀为可复用 Skill 按钮 | `#btn-crystallize-skill` |
| | DAG 步骤耗时与证据哈希列表 | `#dag-steps-list` |
| | 实时事件与证据流面板 | `#task-event-stream` |
| **2. 比价核验 (`#view-quotes`)** | 同规格锁定基准横幅 | `#quote-spec-banner` |
| | 重新实时核价按钮 | `#btn-refresh-quotes` |
| | 全网比价主表格容器 | `#price-comparison-table` |
| | 交通比价分组区 / 住宿比价分组区 | `#quote-group-transport` / `#quote-group-hotel` |
| | 未覆盖渠道与合规边界披露栏 | `#quote-uncovered-disclosure` |
| **3. Sentinel 护盾 (`#view-sentinel`)** | 审批单列表与历史记录区 | `#sentinel-approval-queue` |
| | 控制平面内批准/驳回按钮 | `#sentinel-approve-btn-{approvalId}` / `#sentinel-reject-btn-{approvalId}` |
| | 间接 Prompt Injection 实时检测沙箱 | `#sentinel-injection-sandbox` |
| | 不可信外部网页载荷输入框 | `#injection-payload-input` |
| | 预设载荷芯片（窃取凭证 / 指令劫持 / 正常网页） | `#injection-preset-exfil` / `#injection-preset-override` / `#injection-preset-clean` |
| | 执行边界扫描按钮与扫描结果区 | `#btn-run-injection-scan` / `#injection-scan-result` |
| | 分级权限策略表 / 脱敏审计日志流 | `#sentinel-policy-table` / `#sentinel-audit-log` |
| **4. 节点与登录态 (`#view-nodes`)** | 专用浏览器 Profile 会话管理面板 | `#browser-profiles-panel` |
| | 模拟会话过期切换按钮（按平台标识：`12306` / `ctrip` / `fliggy` / `meituan`） | `#toggle-session-expire-{platform}` |
| | 恢复平台会话授权按钮 | `#btn-reauth-session-{platform}` |
| | 多端执行节点心跳网格及各节点卡 | `#execution-nodes-grid`、`#node-card-wechat`、`#node-card-browser`、`#node-card-macos`、`#node-card-android` |
| **5. Skill 与巡检 (`#view-skills`)** | 版本化可复用 Skill 资产列表 | `#skill-registry-panel` |
| | Skill 一键回放测试按钮 | `#btn-replay-skill-{skillId}` |
| | XXL-Job 定时巡检任务面板 | `#xxljob-monitors-panel` |
| | 立即手动触发巡检按钮 / 启停开关 | `#btn-trigger-job-{jobId}` / `#toggle-job-status-{jobId}` |

---

## 9. 语义化 HTML 与无障碍对比度验收清单（Accessibility & Engineering Checklist）

1. **语义化骨架**：左侧微信协同终端使用 `<aside aria-label="微信协同终端">`，右侧主工作区使用 `<div class="os-control-plane">` 内嵌 `<header>`、`<nav aria-label="控制平面工作视图">` 与 `<main id="os-main-viewport">`；所有数据表格必须具备完整 `<table>`、`<thead>`、`<th scope="col">` 与 `<tbody>`。
2. **色彩对比度硬指标**：
   - 正文主松烟墨 `#1A1F29` 于宣纸暖白 `#F9F8F5` / 纯白 `#FFFFFF` 上对比度 `>= 14.5:1`（AAA）。
   - 所有语义状态徽章文字必须使用 `700` 深色阶（`--jade-700`、`--amber-700`、`--cinnabar-700`、`--cobalt-700`）配 `100` 浅色底衬，确保 `11px` 小字号下对比度依然 `>= 4.8:1`（禁止浅底配亮绿/亮橙黄字导致看不清）。
3. **键盘可达性**：所有交互元素支持 `Tab` 聚焦并显示高辨识度 `:focus-visible` 松烟墨焦点环（`outline: none; border-color: var(--border-focus); box-shadow: var(--focus-ring);`）；弹窗与配置抽屉支持 `Escape` 键关闭。
