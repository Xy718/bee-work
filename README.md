# bee-work

面向本地运行与单台服务器部署的轻量级多 Agent 赛博办公室平台。通过电脑端轻量 `bee-bridge` 桥接用户本机个人 Agent 产品（如 Claude Code、Codex、Antigravity 等），实现零额外算力成本的人机协同工作台。

## 架构概览

- `server/`：Python 3.12 + FastAPI + PostgreSQL 控制面（工作区、协同编排、黑板、任务、技能、用量账本、混合鉴权）
- `web/`：Vue 3 + TypeScript + Vite + Tailwind CSS + shadcn-vue + Three.js 赛博办公室界面
- `bridge/`：用户电脑端轻量 Bridge 客户端（状态展示 + 出站 WebSocket 桥接 + `Provider × Driver` 抽象驱动）
- `deploy/`：单台服务器 Docker Compose + Nginx 部署套件

## 本地快速启动

```bash
./dev.sh --docker-pg
```

- Web 门户：`http://localhost:4517`（本机访问默认免登录直达工作台，非本机访问自动要求账号密码认证）
- 后端 API：`http://localhost:4510`（Swagger 文档：`http://localhost:4510/docs`）
