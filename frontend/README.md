# Runa Web OS — Frontend Workspace

`React 19` + `TypeScript` + `Vite 8` + **Pure Vanilla CSS** 双模态工作台（「微信协同终端 WeChat Companion」+「Runa OS 控制平面」）。

## 本地开发与构建

```bash
# 安装依赖
npm install

# 启动开发服务 (默认监听 0.0.0.0:5173，自动代理 /api 与 /ws 至后端 127.0.0.1:8000)
npm run dev

# 执行静态规则检查 (oxlint)
npm run lint

# 执行 TypeScript 严格类型校验与生产构建
npm run build
```

完整视觉令牌、响应式断点与自动化测试 DOM `#id` 契约请参阅 [`../docs/04-DESIGN-SYSTEM.md`](../docs/04-DESIGN-SYSTEM.md)。
