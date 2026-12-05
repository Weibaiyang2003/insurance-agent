# 安心保前端

React + Ant Design 前端，本机使用 Vite 开发服务器。

当前后端保留练习入口，仅启用 `/healthy`。商城产品和会话页面会在对应业务 API 启用后使用；现有前端代理地址已准备好。

```powershell
Set-Location D:\insurance\frontend
npm.cmd ci
npm.cmd run dev
```

访问 http://127.0.0.1:5175。依赖已安装且未变更时，可直接执行 `npm.cmd run dev`。

`frontend/.env` 已配置：

```dotenv
VITE_DEV_HOST=127.0.0.1
VITE_DEV_PORT=5175
VITE_BACKEND_HOST=127.0.0.1
VITE_BACKEND_PORT=8008
```

Vite 将 `/api` 代理到 `http://127.0.0.1:8008`，端口占用时会报错。修改配置后重启前端，或确认 Vite 已自动重新加载配置。

构建：

```powershell
npm.cmd run build
```

前后端均在本机启动；`deploy/docker-compose.yml` 仅管理本项目的数据服务。完整说明见项目根目录 `README.md`。
