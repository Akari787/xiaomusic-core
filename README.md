# xiaomusic-core

小爱音箱播放控制核心，聚焦自托管部署、认证运行时恢复与来源扩展能力。

## 1. 项目简介

xiaomusic-core 是基于 [hanxi/xiaomusic](https://github.com/hanxi/xiaomusic) 的独立维护分支，当前核心维护方向是小爱音箱交互、播放控制与认证运行时基础的稳定性。

## 2. 特性概览

**核心能力**

- 统一播放控制：`POST /api/v2/devices/{device_id}/play` `{target, playlist}` 为唯一播放入口，来源由服务端判断，所有播放请求经由统一调度链路执行
- 控制面与状态面分离：命令接口与播放状态观测相互独立，状态通过 `GET /api/v2/devices/{device_id}/state` 与 SSE（`/events`）获取
- 认证运行时恢复：扫码登录后 auth.json 持久化，短期会话失效时自动从长期态重建，无需频繁重新扫码

**来源与扩展**

- 来源扩展层：播放能力通过统一的来源扩展层接入，当前支持直链（direct_url）、本地媒体库（local_library）、Jellyfin、站点媒体（site_media）等

**工程化能力**

- API v2：`/api/v2/*` 为唯一对外接口层（v1.2.0 起删除 v1），设备放在路径里，统一 `{code, message, data, request_id}` 外壳
- WebUI：React + TypeScript 前端，默认后端托管构建产物
- 自托管部署：Docker Hub 镜像分发，配套 hardened compose 与安全默认配置（HTTP_AUTH_HASH、SSRF 防护、日志脱敏）

## 3. 快速开始

```bash
# 1. 准备目录
mkdir -p conf music

# 2. 拉取镜像
docker pull akari787/xiaomusic-core:stable

# 3. 启动普通内网容器（默认无 HTTP Basic）
docker run -d --name xiaomusic-core \
  -p 58090:8090 \
  -v $(pwd)/conf:/app/conf \
  -v $(pwd)/music:/app/music \
  -e XIAOMUSIC_DISABLE_HTTPAUTH=true \
  akari787/xiaomusic-core:stable

# 4. 访问
# http://<HOST>:58090/
```

说明：

- 普通内网部署默认 `XIAOMUSIC_DISABLE_HTTPAUTH=true`，没有 `HTTP_AUTH_HASH`/`HTTP_AUTH_PASSWORD` 也能启动
- 如需启用 Basic，显式设置 `XIAOMUSIC_DISABLE_HTTPAUTH=false`，并提供 `HTTP_AUTH_PASSWORD` 或 `HTTP_AUTH_HASH`；缺少凭据时 CLI 会拒绝启动
- `HTTP_AUTH_PASSWORD` 会在启动时自动生成 bcrypt 哈希；固定哈希可通过 `python scripts/auth/generate_password_hash.py` 生成
- Docker Compose 的 hardened 模板 `docker-compose.hardened.yml` 是 opt-in，会显式启用 Basic 并要求凭据
- 启动后在设置页完成扫码登录即可使用

## 4. 文档导航

### 入口索引（AI 开工必读）

| 文档 | 说明 |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | AI 开工协议入口，含九大边界与约束清单 |
| [Architecture 文档地图](docs/architecture/README.md) | 架构文档索引 |
| [Spec 文档地图](docs/spec/README.md) | 规范文档索引（规范 > 架构） |
| [API v2 设计](docs/api/api_v2_proposal.md) | v2 接口清单、播放路由规则、状态格式 |

### 关键专题文档（按领域）

| 文档 | 说明 |
|---|---|
| [系统总览](docs/architecture/system_overview.md) | 九大边界、调用规则、文档优先级 |
| [状态权威与约束](docs/architecture/state-authority.md) | 状态权威归属、禁止跨边界规则 |
| [播放状态快照规范](docs/spec/player_state_projection_spec.md) | 权威状态快照字段模型 |
| [SSE 推送协议](docs/spec/player_stream_sse_spec.md) | 播放状态主通道、重连、心跳 |
| [WebUI 状态机规范](docs/spec/webui_playback_state_machine_spec.md) | 前端状态机定义 |
| [Runtime 技术规范](docs/spec/runtime_specification.md) | core 层数据模型、错误体系 |
| [Relay 术语](docs/spec/relay_terminology.md) | relay/proxy/delivery 术语定义 |
| [ADR 目录](docs/adr/README.md) | 架构决策记录 |

### auth 主线阅读路径

详见 [auth spec 子目录入口](docs/spec/auth/README.md)，包含恢复链路、状态机、singleflight 等文档。

## 5. Roadmap

- [x] API v2（v1.2.0）：设备放在路径里、唯一播放入口 `POST /api/v2/devices/{id}/play`，v1 和旧式接口已删除
- [x] 控制面与状态面已拆分，播放器状态通过 `GET /api/v2/devices/{id}/state` 与 `/events`（SSE）提供
- [x] 认证运行时恢复链路已建立，长期态 / 短期态分层、auth.json 持久化与 runtime rebind 已落地
- [x] WebUI 已全部改用 v2；此前围绕 v1 控制面的收敛（链接/在线搜索契约、测试服务器入口与设备实播均已验收，最终原始设备 `status=2`；见 `docs/maintenance/2026-09-23-webui-playback-contract-incident.md`）
- [ ] 核心能力与来源扩展边界仍需继续收敛，减少实现层相互渗透
- [ ] 现有来源能力仍需进一步整理为更清晰的插件范式
- [ ] 播放稳定性与认证恢复可观测性仍需继续加强
- [ ] 自托管部署体验与安全默认配置仍需持续打磨

## 6. 免责声明与致谢

本项目为非官方项目，与小米公司无关。

感谢 [hanxi/xiaomusic](https://github.com/hanxi/xiaomusic) 原作者与社区贡献，以及 Jellyfin 等开源生态支持。

许可证：[MIT](LICENSE)
