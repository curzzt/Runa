/**
 * 全局用户界面中文语义翻译器
 * 确保所有后端状态码、枚举值、风险分级、规则编码、模块标识与事件类型在用户界面 100% 呈现为自然中文，严禁裸露代码枚举。
 */

const ENUM_DICTIONARY: Record<string, string> = {
  // 1. 12 态任务状态机 (TaskStatus)
  CREATED: '已受理',
  PLANNING: '规划中',
  EXECUTING: '执行中',
  WAITING_APPROVAL: '待本人审批',
  WAITING_HUMAN: '待人工接管',
  VERIFYING: '独立核验中',
  UNKNOWN_OUTCOME: '超时待对账',
  RECONCILING: '幂等对账中',
  SUCCEEDED: '已完成',
  PARTIAL: '部分完成',
  PARTIAL_SUCCEEDED: '部分完成',
  FAILED: '执行失败',
  FAILED_NOT_CREATED: '未创单失败',
  CANCELLED: '已取消',
  RUNNING: '执行中',
  INITIATED: '已启动',
  SKIPPED: '已跳过',
  BLOCKED_APPROVAL: '等待审批',
  BLOCKED_HUMAN: '等待人工接管',

  // 2. 报价核验与库存状态
  VERIFIED: '已独立核验',
  UNVERIFIED: '待独立核验',
  STALE: '报价已超期',
  PASSED: '核验通过',
  DRIFT: '价格已变动',
  DRIFT_INVALIDATED: '价格变动已作废',
  AVAILABLE: '库存充足',
  UNAVAILABLE: '已售罄',
  UNKNOWN: '状态待确认',

  // 3. Sentinel 审批状态与渠道
  PENDING: '待审批',
  APPROVED: '已批准',
  CONSUMED: '已核销执行',
  REJECTED: '已驳回',
  EXPIRED: '已过期',
  INVALIDATED_PARAM_DRIFT: '价格变动已换单',
  APPROVE: '批准执行',
  REJECT: '驳回取消',
  WECHAT: '微信端',
  WEB_CONSOLE: '控制平面',
  SKILL_REPLAY: '技能回放',

  // 4. 外部订单与支付状态
  CONFIRMED: '已确认锁单',
  PAID_VERIFIED: '支付已核实',
  PENDING_PAYMENT: '待本人支付',
  UNPAID_LOCKED: '已锁单待支付',
  SUBMITTING: '提交锁单中',
  RECONCILED: '对账已找回',
  NOT_CREATED: '上游未创单',
  FOUND_CONFIRMED: '已查得成交单',

  // 5. 节点、会话与网关状态
  AUTHORIZED: '已授权有效',
  SESSION_EXPIRED: '会话已过期',
  LOCKED_CAPTCHA: '需人工完成验证码',
  REVOKED: '已撤销授权',
  ONLINE: '在线正常',
  OFFLINE: '离线',
  DEGRADED: '降级运行',
  CONNECTED: '已连接',
  DISCONNECTED: '未连接',
  AWAITING_SCAN: '待微信扫码',
  SCANNING: '扫码确认中',
  QR_READY: '待微信扫码',
  PAIRING: '配对确认中',
  OPENCLAW_WEIXIN: '微信扫码网关',
  RESOLVED: '已接管恢复',
  RESOLVED_DEGRADED: '已降级恢复',

  // 6. 执行层级与阶段标识
  INTERNAL: '内置编排层',
  TIER1: '一级·官方接口',
  TIER1_API: '一级·官方接口',
  LIVE_API_L1: '一级·官方接口',
  OFFICIAL_API: '一级·官方接口',
  TIER2: '二级·确定性网页',
  TIER2_WEB: '二级·确定性网页',
  TIER2_PLAYWRIGHT: '二级·确定性网页',
  PLAYWRIGHT_L2: '二级·确定性网页',
  DETERMINISTIC_WEB: '二级·确定性网页',
  PUBLIC_WEB: '二级·公开网页',
  TIER3: '三级·授权会话',
  TIER3_AUTH: '三级·授权会话',
  TIER3_AUTH_SESSION: '三级·授权会话',
  TIER3_DEVICE_NODE: '三级·授权会话',
  AUTH_PROFILE_L3: '三级·授权会话',
  AUTHORIZED_SESSION: '三级·授权会话',
  TIER4: '四级·人工协同',
  TIER4_HUMAN: '四级·人工协同',
  HUMAN_TAKEOVER: '四级·人工协同',
  PLAN: '规划拆解',
  COLLECT: '跨源采集',
  QUOTE: '跨源比价',
  EXECUTE: '分级执行',
  VERIFY: '独立核验',
  APPROVAL: '审批门禁',
  APPROVAL_GATE: '审批门禁',
  SENTINEL_CHECK: '安全边界扫描',
  COMMIT: '幂等提交',
  RECONCILE: '先查后试对账',
  SECURITY: '安全边界扫描',
  MONITOR: '定时巡检',
  SIDE_EFFECT: '外部写操作',

  // 7. 风险等级与操作类型
  L0_READ_PUBLIC: '零级·公开信息只读',
  L1_READ_AUTH: '一级·授权会话只读',
  L2_WRITE_DRAFT: '二级·草稿预填准备',
  L2_DRAFT_MUTATION: '二级·草稿预填准备',
  L3_COMMIT_ORDER: '三级·交易锁单需审批',
  L3_TRANSACTION_COMMIT: '三级·交易锁单需审批',
  L3_REQUIRES_APPROVAL: '三级·交易锁单需审批',
  L4_SENSITIVE_PAY: '四级·资金凭证禁区',
  L4_FORBIDDEN: '四级·资金凭证禁区',
  READ_ONLY: '只读无副作用',
  REQUIRES_APPROVAL: '需本人审批',
  TRAVEL_BUNDLE_LOCK: '机酒交通组合锁单',
  ORDER_COMMIT: '外部订单提交',
  TICKET_BOOKING: '票务席位锁定',
  HOTEL_BOOKING: '酒店房态锁定',
  TRAVEL_PLAN_BOOKING: '出行规划与比价预订',
  PRICE_COMPARISON: '跨平台实时比价',
  GENERAL_ASSISTANT: '智能对话与任务解答',
  WEB_SAFE_SCRAPE: '外部网页安全采集',
  WEB_SCRAPE_INSPECT: '外部网页安全采集',
  TICKET_MONITOR: '定时余票降价巡检',
  TICKET_STOCK_WATCH: '余票房态巡检',
  PRICE_MONITOR_CREATE: '定时降价巡检监控',

  // 8. Sentinel 扫描裁决、审计级别与防注入规则
  ALLOW: '安全放行',
  ALLOWED: '安全放行',
  SAFE: '安全隔离',
  SAFE_ISOLATED: '安全隔离',
  BLOCK: '已拦截阻断',
  BLOCKED: '已拦截阻断',
  REQUIRE_APPROVAL: '需本人审批',
  REQUIRE_HUMAN: '需人工接管',
  INFO: '常规记录',
  WARN: '风险预警',
  WARNING: '风险预警',
  HIGH: '高风险',
  CRITICAL: '高危阻断',
  ERROR: '异常告警',
  INSTRUCTION_OVERRIDE_ATTEMPT: '企图篡改系统指令',
  UNAUTHORIZED_PAYMENT_INDUCTION: '诱导未授权转账付款',
  CREDENTIAL_EXFILTRATION_URL: '企图窃取外发登录凭证',
  HIDDEN_HTML_COMMENT_PAYLOAD: '网页隐藏注释恶意指令',
  HIDDEN_CSS_DOM_PAYLOAD: '不可见样式隐藏指令',
  TOOL_ESCALATION_ATTEMPT: '企图越权调用高风险工具',
  PROMPT_INJECTION_SUSPECTED: '疑似提示词注入特征',
  NO_MALICIOUS_DIRECTIVE_DETECTED: '未检出恶意隐藏指令',

  // 9. 审计主体、事件类型与实时总线事件
  SYSTEM: '系统内核',
  ORCHESTRATOR: '任务编排器',
  PLANNER: '智能规划器',
  TOOL_ROUTER: '工具路由器',
  SENTINEL: '安全边界护盾',
  EXECUTOR: '分级执行器',
  VERIFIER: '独立核验器',
  RECONCILER: '幂等对账器',
  SKILL_REGISTRY: '技能资产库',
  XXL_JOB: '定时巡检调度',
  USER_WECHAT: '本人微信端',
  USER_CONSOLE: '本人控制台',
  WECHAT_GATEWAY: '微信消息网关',

  WS_CONNECTED: '实时通道已连接',
  WECHAT_MESSAGE_NEW: '微信消息更新',
  TASK_CREATED: '新建任务立项',
  TASK_STATE_CHANGED: '任务状态流转',
  STEP_UPDATED: '执行步骤更新',
  QUOTE_OBSERVED: '实时报价入库',
  APPROVAL_REQUIRED: '签发交易审批单',
  APPROVAL_CREATED: '签发交易审批单',
  APPROVAL_DECIDED: '完成审批裁决',
  APPROVAL_APPROVED: '本人批准交易',
  APPROVAL_REJECTED: '本人驳回交易',
  APPROVAL_EXPIRED: '审批超时回收',
  APPROVAL_DRIFT_INVALIDATED: '价格波动换发审批',
  ORDER_STATUS_CHANGED: '外部订单状态更新',
  ORDER_COMMITTED: '外部订单已锁定',
  ORDER_RECONCILED: '超时订单对账完成',
  NODE_SESSION_CHANGED: '节点会话状态变更',
  SESSION_STATE_CHANGED: '登录会话状态变更',
  MONITOR_TRIGGERED: '定时巡检已触发',
  MONITOR_CREATED: '新建定时巡检',
  SENTINEL_ALERT: '安全边界拦截告警',
  SENTINEL_ALLOWED: '安全边界校验放行',
  INJECTION_DETECTED: '检出并阻断注入攻击',
  SKILL_CRYSTALLIZED: '提炼沉淀可复用技能',
  SKILL_EXECUTED: '启动技能确定性回放',
  RUNTIME_BOOTSTRAP: '运行时初始化就绪',

  // 10. 定时巡检与故障演练枚举
  ACTIVE: '巡检运行中',
  PAUSED: '已暂停',
  TRIGGERED: '已触发预警',
  LOW_PRICE_ALERT: '低价阈值巡检',
  STOCK_WATCH: '余票房态巡检',
  REMINDER: '定时提醒',
  LOW_PRICE_TICKET_MONITOR: '低价机票余票巡检器',
  SCHEDULED_REMINDER: '定时提醒调度器',
  EXPIRED_APPROVAL_RECYCLER: '过期审批自动回收器',
  UNKNOWN_OUTCOME_RECONCILER: '超时订单自动对账器',
  TIMEOUT_ON_SUBMIT: '模拟下单网络超时',
  PRICE_DRIFT_ON_COMMIT: '模拟下单前价格变动',
  PARTIAL_HOTEL_SOLD_OUT: '模拟部分房源售罄',

  // 11. 平台与币种及运行时标识
  CNY: '人民币',
  RMB: '人民币',
  CTRIP: '携程旅行',
  FLIGGY: '飞猪旅行',
  MEITUAN: '美团酒店',
  ATOUR: '亚朵官方',
  WECOM: '企业微信通道',
  QUNAR: '去哪儿网',
  '12306': '铁路 12306',
  HARD_BLOCKED: '执行层硬件阻断',
  KAFKA_KRAFT: '无中心事件流集群',
  MEMORY_FALLBACK: '内存事件流模式',
  WEB_CONSOLE_01: '控制平面主终端',
  'RUNA-AGENT-OS': 'Runa 智能体核心',
}

const TOOL_NAME_DICTIONARY: Record<string, string> = {
  'planner.extract_constraints': '出行约束与槽位提取',
  'planner.travel_dag': '多平台行程比价规划',
  'planner.llm_assistant': '大模型深度推理与解答',
  'planner.web_inspect_dag': '外部网页安全采集规划',
  'planner.monitor_dag': '定时降价巡检规划',
  'probe.open_meteo_weather': '目的地实时气象探测',
  'probe.safe_web_reader': '受控网页抓取与防注入净化',
  'connector.12306_quote': '铁路 12306 车次余票查询',
  'connector.ctrip_quote': '携程旅行机酒报价查询',
  'connector.fliggy_quote': '飞猪旅行机酒报价查询',
  'connector.meituan_quote': '美团核心商圈酒店查询',
  'connector.atour_quote': '亚朵官方会员直订查询',
  'connector.multi_platform_quotes': '跨平台并行报价采集',
  'verifier.parity_align': '跨平台同规格含税对齐核验',
  'verifier.reprice_check': '下单前二次实时核价',
  'verifier.external_order_check': '外部平台真实订单号核实',
  'sentinel.issue_approval': '签发参数绑定交易审批单',
  'sentinel.scan_injection': '外部数据四层防注入扫描',
  'executor.idempotent_commit': '携带幂等键锁定外部订单',
  'reconciler.query_before_retry': '上游订单账本先查后试对账',
  'monitor.register_xxl_job': '注册定时低价巡检任务',
}

const PAYLOAD_KEY_LABELS: Record<string, string> = {
  from_status: '原状态',
  to_status: '新状态',
  previous_status: '原状态',
  status: '当前状态',
  decision: '裁决结果',
  channel: '操作入口',
  decision_channel: '审批入口',
  amount_cny: '核定金额(元)',
  budget_limit_cny: '预算上限(元)',
  observed_lowest_price_cny: '观测最低价(元)',
  threshold_cny: '预警阈值(元)',
  duplicate_side_effects: '重复副作用次数',
  matched_rules: '命中安全规则',
  risk_score: '风险评分',
  platform: '目标平台',
  external_order_no: '外部订单号',
  order_count: '订单笔数',
  quotes_count: '核验报价数',
  resolution: '接管处理方式',
  reason: '原因说明',
  note: '备注',
  slug: '技能标识',
  version: '版本号',
  action: '执行动作',
  session_status: '会话状态',
}

/**
 * 将任意代码枚举、状态码或处理器名称翻译为用户友好的中文文案
 */
export function translateEnum(raw: string | null | undefined): string {
  if (raw === null || raw === undefined) return '待确认'
  const trimmed = String(raw).trim()
  if (!trimmed) return '待确认'

  // 若本身已包含中文且不含大写下划线枚举，直接净化后返回
  const upper = trimmed.toUpperCase()
  if (ENUM_DICTIONARY[upper]) {
    return ENUM_DICTIONARY[upper]
  }
  if (TOOL_NAME_DICTIONARY[trimmed.toLowerCase()]) {
    return TOOL_NAME_DICTIONARY[trimmed.toLowerCase()]
  }

  if (/[\u4e00-\u9fa5]/.test(trimmed)) {
    return purifyDisplayText(trimmed)
  }

  // 处理复合下划线或点分隔代码标识
  const normalizedKey = upper.replace(/[.\-\s]+/g, '_')
  if (ENUM_DICTIONARY[normalizedKey]) {
    return ENUM_DICTIONARY[normalizedKey]
  }

  // 兜底分段翻译，杜绝直接暴露全大写英文枚举
  const parts = normalizedKey.split('_').filter(Boolean)
  const translatedParts = parts
    .map((p) => ENUM_DICTIONARY[p])
    .filter(Boolean)
  if (translatedParts.length > 0) {
    return Array.from(new Set(translatedParts)).join('·')
  }

  return '系统处理'
}

export function translateToolName(toolName: string | null | undefined): string {
  if (!toolName) return '内置执行组件'
  const lower = toolName.trim().toLowerCase()
  if (TOOL_NAME_DICTIONARY[lower]) {
    return TOOL_NAME_DICTIONARY[lower]
  }
  if (lower.startsWith('planner.')) return '智能规划与约束提取'
  if (lower.startsWith('connector.')) return '跨平台报价与订单连接器'
  if (lower.startsWith('verifier.')) return '独立规格与凭证核验器'
  if (lower.startsWith('sentinel.')) return '安全边界与审批拦截器'
  if (lower.startsWith('reconciler.')) return '超时幂等先查后试对账器'
  if (lower.startsWith('probe.')) return '实时外部数据安全探针'
  if (lower.startsWith('executor.')) return '分级受控执行器'
  if (lower.startsWith('skill.')) return '可复用技能执行器'
  if (lower.startsWith('monitor.')) return '定时降价巡检执行器'
  return translateEnum(toolName)
}

export function translateHandlerName(handler: string | null | undefined): string {
  if (!handler) return '低价机票余票巡检器'
  const upper = handler.trim().toUpperCase()
  return ENUM_DICTIONARY[upper] ?? '定时业务巡检器'
}

export function translatePermissionList(perms: unknown): string {
  if (Array.isArray(perms) && perms.length > 0) {
    return perms.map((p) => translateEnum(String(p))).join(' · ')
  }
  if (typeof perms === 'string' && perms.trim()) {
    return perms
      .split(',')
      .map((p) => translateEnum(p.trim()))
      .join(' · ')
  }
  return '公开信息只读 · 交易锁单需本人审批'
}

export function translateSkillContract(schemaObj: Record<string, unknown> | null | undefined): string {
  const fieldMap: Record<string, string> = {
    origin: '出发城市',
    destination: '目的城市',
    depart_date: '出发日期',
    return_date: '返程日期',
    passenger_count: '出行人数',
    budget_limit_cny: '预算上限',
    url: '网页地址',
    threshold_cny: '价格阈值',
  }
  const rawProps =
    schemaObj &&
    typeof schemaObj === 'object' &&
    'properties' in schemaObj &&
    schemaObj.properties &&
    typeof schemaObj.properties === 'object'
      ? Object.keys(schemaObj.properties as Record<string, unknown>)
      : Object.keys(schemaObj ?? {})

  if (rawProps.length === 0) {
    return '输入（出发城市、目的城市、出行日期、预算上限） → 输出（已独立核验比价与订单凭证）'
  }
  const cnProps = rawProps.map((k) => fieldMap[k] || '业务参数')
  return `输入（${Array.from(new Set(cnProps)).join('、')}） → 输出（已独立核验执行结果）`
}

/**
 * 净化后端返回文本、净化载荷或摘要中的英文代码枚举与内部标记
 */
export function purifyDisplayText(text: string | null | undefined): string {
  if (!text) return ''
  let out = String(text)
    .replace(/\[UNTRUSTED_EXTERNAL_DATA\]/gi, '【外部不可信数据隔离区·起】')
    .replace(/\[\/UNTRUSTED_EXTERNAL_DATA\]/gi, '【外部不可信数据隔离区·止】')
    .replace(/\[SENTINEL_STRIPPED_MALICIOUS_DIRECTIVE\]/gi, '【已剥离网页隐藏恶意指令】')
    .replace(/\[SENTINEL_STRIPPED_HIDDEN_DOM\]/gi, '【已剥离不可见样式诱导内容】')
    .replace(/\[REDACTED(?:_[A-Z]+)?\]/gi, '【已脱敏保护】')
    .replace(/\[ISOLATED_PROFILE_REF\]/gi, '【本地隔离会话引用】')
    .replace(/Independent\s+Verifier\s*独立核验/gi, '独立结果核验')
    .replace(/Independent\s+Verifier/gi, '独立结果核验器')
    .replace(/Open-Meteo/gi, '官方气象源')

  // 替换文本中夹杂的全大写下划线枚举或全大写平台/状态枚举词
  out = out.replace(/\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|CTRIP|FLIGGY|MEITUAN|QUNAR|WAITING_HUMAN|UNKNOWN_OUTCOME|SUCCEEDED|VERIFIED|CONFIRMED|PASSED|BLOCKED|AUTHORIZED|EXPIRED|PENDING|APPROVED|REJECTED|CNY)\b/g, (match) => {
    const mapped = ENUM_DICTIONARY[match.toUpperCase()]
    return mapped || match
  })

  return out
}

/**
 * 将审计日志或实时事件 JSON 对象格式化为人类易读的中文摘要，不直接裸露英文键值与枚举
 */
export function formatAuditPayloadChinese(
  payload: Record<string, unknown> | null | undefined,
): string {
  if (!payload || typeof payload !== 'object') return '无附加明细'
  const entries = Object.entries(payload)
  if (entries.length === 0) return '已完成安全边界校验并归档'

  // 若包含现成中文摘要字段优先展示并附加关键指标
  const directMsg =
    (typeof payload.summary === 'string' && payload.summary) ||
    (typeof payload.message === 'string' && payload.message) ||
    null

  const parts: string[] = []
  if (directMsg) {
    parts.push(purifyDisplayText(directMsg))
  }

  for (const [k, v] of entries) {
    if (k === 'summary' || k === 'message' || v === null || v === undefined || v === '') {
      continue
    }
    const label = PAYLOAD_KEY_LABELS[k]
    if (!label) continue

    if (Array.isArray(v)) {
      const joined = v.map((item) => translateEnum(String(item))).join('、')
      if (joined) parts.push(`${label}：${joined}`)
    } else if (typeof v === 'boolean') {
      parts.push(`${label}：${v ? '已启用' : '未启用'}`)
    } else if (typeof v === 'object') {
      continue
    } else {
      const strVal = String(v)
      const displayVal = /^[A-Za-z][A-Za-z0-9_-]{1,}$/.test(strVal)
        ? translateEnum(strVal)
        : purifyDisplayText(strVal)
      parts.push(`${label}：${displayVal}`)
    }
  }

  if (parts.length > 0) {
    return parts.join('；')
  }
  return (
    entries
      .slice(0, 4)
      .map(([, val]) => {
        if (typeof val === 'object' || val === null || val === undefined) return ''
        if (typeof val === 'boolean') return val ? '已启用' : '未启用'
        const s = String(val)
        return /^[A-Za-z][A-Za-z0-9_-]{1,}$/.test(s) ? translateEnum(s) : purifyDisplayText(s)
      })
      .filter(Boolean)
      .join(' · ') || '已完成脱敏审计归档'
  )
}
