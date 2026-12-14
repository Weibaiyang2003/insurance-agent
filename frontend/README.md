# 保险优选前端

基于 React 18、TypeScript、Ant Design 5 和 Vite，提供商城、智能顾问和演示投保页面。

## 开发启动

从 `frontend/` 目录执行：

```powershell
if (-not (Test-Path ./.env)) {
    Copy-Item ./.env.example ./.env
}
npm.cmd ci
npm.cmd run dev
```

打开 <http://127.0.0.1:5175>。开发服务器将 `/api` 代理到后端，默认目标为 <http://127.0.0.1:8008>。监听和代理配置见 [.env.example](.env.example)。如果默认前端端口被占用，Vite 会报错。

## 构建与检查

```powershell
npm.cmd run build
npm.cmd run lint
```

构建产物位于 `dist/`。后端及数据服务的启动顺序见[项目 README](../README.md#5-快速启动)。
