# 寻遥 TripQuest

**把一份攻略，变成可以出发的旅程。**

做旅行攻略时，找资料只是第一步：还要把零散的地点分到每天、考虑同行的人和出行方式，再一个个搜索入口、停车场和路线。TripQuest 希望把这些繁琐步骤串起来，让旅行者把时间留给旅途本身。

上传整份攻略后，AI 旅伴会通过一问一答了解你的想法，整理可修改的多日计划；采用计划后，系统根据出行方式匹配地图地点并尝试自动规划道路路线。你可以在百度地图上查看路线和各站信息，旅行中手动打卡、记录照片，结束后生成旅行手账。

> 这是本地单用户演示项目，不包含账号认证或云端同步，请勿直接作为公开服务部署。

## 从攻略到出发

1. **导入完整攻略**：上传 TXT、Markdown、DOCX 或文本型 PDF，无需手动拆分成每天。
2. **和 AI 一起完善计划**：AI 根据攻略整理多日行程，结合对话中的出行方式、同行成员和旅行节奏调整建议，并估计停留时间；不满意可以继续对话修改。
3. **采用计划，自动规划路线**：系统尝试结合百度地图检索和核查地点，并按出行方式推荐具体入口或停车场，再计算道路路线；地点和行程仍可手动调整。
4. **按天查看路线并记录旅途**：在地图上查看各站和已计算的路段，旅行中手动打卡、上传照片；结束后可生成 AI 旅行日志。

目标是减少逐个搜索地点、反复手动规划的操作。实际路线是否完整取决于地图检索、道路算路和所需信息；遇到模糊地点、缺失信息或服务失败时，仍可能需要补充或调整，不能保证每次都能一键生成完整路线。

## 界面展示

### AI 旅伴：导入攻略与生成多日计划

![AI 旅伴阅读攻略并展示多日行程草案](docs/screenshots/ai-planning.png)

### 我的旅程：按天查看和管理行程

![我的旅程中查看多日行程，地图正在加载](docs/screenshots/journeys.png)

### 核对地点：生成当天道路路线

![核对当天的旅行地点并生成道路路线](docs/screenshots/route-planning.png)

### 旅行进行中：查看路线与手动打卡

![旅行进行中，地图展示道路路线与站点打卡](docs/screenshots/trip-navigation.png)

### 修改地图后重新算路

在未开始的当天行程，可从地点列表或地图地点卡片更改地点，也可以重新设置起点。地点编辑支持搜索并采用百度地图返回的候选。确认后的起点或站点发生变化时，当天路线会重新计算；仅修改停留时间不触发道路重算。新位置尚未可靠定位时，保留编辑并显示未算出的路段，不复用旧折线，也不自动启动导航。驾车道路仍使用百度地图 JS SDK；不包含行程中的 GPS 偏航重算。

## 其他功能

- 按天切换行程和进度，支持打卡撤销。
- 本地保存旅行手账照片，并支持自定义头像、主页背景和个人资料。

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
