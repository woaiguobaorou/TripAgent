# TripAgent

TripAgent 是一个面向旅游场景的智能行程规划项目，包含前端展示与后端 Agent 工作流两部分。前端负责用户输入、结果展示和地图渲染；后端负责基于大模型与高德 MCP 生成结构化旅行计划。

## 功能特点

- 根据城市、日期、出行方式、住宿偏好和兴趣偏好生成旅行计划
- 输出结构化行程数据，包含每日景点、餐饮、酒店、天气与预算信息
- 支持前端地图渲染，景点经纬度来自真实 POI 数据
- 后端采用 Planner / Executor / Composer / Validator / Repair 的 Agent 工作流
- 支持 LangFuse 观测、MCP 工具调用日志和请求级 `trace_id`

## 技术栈

- 前端：Vue 3、TypeScript、Vite、Vue Router、Ant Design Vue、Axios、高德 JS API
- 后端：Python 3.10、FastAPI、LangGraph、LangChain OpenAI、Pydantic、MCP、LangFuse、Uvicorn

## 后端框架

后端基于 `FastAPI + LangGraph` 构建，核心主链路为：

`request_normalizer -> memory_loader -> planner -> (poi_executor / weather_executor / hotel_executor) -> composer -> validator -> repair -> memory_writer -> response_mapper`

当前前端对接的核心接口为：

- `POST /api/trip/plan`
- `GET /health`
- `GET /api/poi/photo`

## 项目结构

```text
TripAgent/
├── backend/                # 后端 Agent 工程
│   ├── app/                # FastAPI、Graph、模型、工具、配置
│   ├── prompts/            # 中文 prompts
│   ├── scripts/            # 启动脚本
│   ├── tests/              # 单测、集成测试、接口测试
│   ├── PLAN.md             # 后端规划文档
│   └── pyproject.toml      # Python 依赖配置
└── frontend/               # 前端工程
    ├── src/                # 页面、组件、服务与类型定义
    └── package.json        # 前端依赖与脚本
```

## 快速启动

### 1. 启动后端

```bash
cd backend
cp .env.example .env
uv sync
./.venv/bin/python scripts/run.py
```

默认启动地址：

- `http://127.0.0.1:8000`

说明：

- 运行前需要在 `backend/.env` 中补齐 OpenAI、LangFuse（可选）和高德 MCP 相关配置

### 2. 启动前端

```bash
cd frontend
npm install
npm run dev
```

默认开发地址通常为：

- `http://127.0.0.1:5173`

## 说明

- 后端推荐使用 `uv` 管理 Python 虚拟环境与依赖
- 前后端默认分目录独立启动
- 如需联调，请先确保后端 `.env` 已正确配置
