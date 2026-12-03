# 寻遥 TripQuest

TripQuest 是一个旅行规划 Demo：导入旅行攻略，与 AI 旅伴对话整理多日行程，在百度地图上查看路线，并记录沿途的打卡与照片。

> 这是本地单用户演示项目，不包含账号认证或云端同步，请勿直接作为公开服务部署。

## 功能

- 导入 TXT、Markdown、DOCX 或文本型 PDF 攻略；支持多日行程与继续对话调整。
- 接入百度地图浏览器端 JavaScript API，搜索地点并展示实际道路路线；具体算路结果依赖地图服务。
- 每天独立查看行程和进度，支持手动打卡、撤销及旅行手账照片。
- 旅行结束后可根据行程和照片生成 AI 日志；支持本地自定义头像、主页背景和个人资料。

## 环境要求

- Node.js 22，Python 3.12–3.14。
- 地图功能需要百度地图浏览器端 AK；AI 功能需要兼容 Chat Completions 的模型服务。
- 尚未配置服务时可查看演示界面，但不能视为已完成真实地图算路或 AI 分析。

## 快速开始

克隆仓库后进入项目目录：

```sh
cd TripQuest
cp .env.example .env
```

按需编辑 `.env`：

```dotenv
VITE_BAIDU_BROWSER_AK=你的浏览器端百度地图AK
LLM_API_KEY=你的模型服务密钥
LLM_BASE_URL=https://你的模型服务地址/v1
LLM_MODEL=你的模型名称
```

浏览器端地图 AK 会随前端加载，应在百度地图控制台设置适当的 Referer 限制。模型密钥只配置在后端环境中。`BAIDU_SERVER_AK` 是预留项，不是当前地图功能的必填项。修改前端 AK 后需要重启前端。

macOS 可双击 `TripQuest/start.command`，或在 `TripQuest` 目录运行 `./start.command`。也可在仓库根目录分别打开两个终端启动：

```sh
# 终端一：后端
cd TripQuest/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
# 终端二：前端
cd TripQuest/frontend
npm ci
npm run dev
```

访问 http://127.0.0.1:5173 。后端首次启动时会创建本地 SQLite 数据库和示例旅程。

## 测试

```sh
cd TripQuest/backend
.venv/bin/python -m pytest -q
```

```sh
cd TripQuest/frontend
npm run test:routes
npm run build
```

## 数据与使用限制

旅行、对话、手账照片和个人资料保存在本地 `TripQuest/backend/tripquest.sqlite3` 中，`.env` 和数据库不属于仓库内容。配置 AI 服务后，相关对话、攻略及生成日志所需的旅行记录与照片会发送给你配置的模型服务商；地图检索与算路由百度地图服务处理。请勿上传不希望发送给相应服务商的内容。

地图可用性、推荐地点、开放状态和道路情况受第三方服务及当地实际情况影响。当前不支持实时定位、语音导航、实时偏航重算和公交换乘；实际出行请以现场信息为准。

## 目录

- `TripQuest/frontend/`：Vue 3、TypeScript、Vite 前端。
- `TripQuest/backend/`：FastAPI、SQLite 后端及测试。
- `TripQuest/examples/`：演示攻略。
- `TripQuest/.env.example`：配置模板，不包含密钥。

## 许可

项目源代码采用 [MIT License](LICENSE)。第三方依赖及地图、模型服务分别遵循其各自的许可和服务条款。
