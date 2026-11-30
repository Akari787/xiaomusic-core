# Manual Smoke Test (<TEST_SERVER_HOST>)

目标：在测试服务器 `<TEST_SERVER_HOST>` 上用 hardened compose 做一次非破坏性验证。

## 1) 启动（docker-compose.hardened.yml）

在服务器上：

```bash
cd /root/xiaomusic-core
mkdir -p conf music

docker compose -f docker-compose.hardened.yml up -d --build

curl -fsS http://127.0.0.1:58090/api/v2/system/status
curl -fsS http://<TEST_SERVER_HOST>:58090/api/v2/system/status
```

期望：两次都返回 v2 JSON，`data.version` 为当前版本，且外部可通过 `http://<TEST_SERVER_HOST>:58090` 访问。

## 2) CORS 默认仅 localhost

```bash
curl -s -D - -o /dev/null \
  -H "Origin: http://evil.com" \
  -H "Access-Control-Request-Method: GET" \
  -X OPTIONS http://127.0.0.1:58090/api/v2/system/status | grep -i access-control-allow-origin || true

curl -s -D - -o /dev/null \
  -H "Origin: http://localhost" \
  -H "Access-Control-Request-Method: GET" \
  -X OPTIONS http://127.0.0.1:58090/api/v2/system/status | grep -i access-control-allow-origin || true
```

期望：
- evil.com 不应出现 `Access-Control-Allow-Origin`
- localhost 应允许（返回 `Access-Control-Allow-Origin: http://localhost`

## 3) 旧命令路由已移除

`/cmd`、`/cmdstatus`、`/device_list` 与 `/getvolume` 已退出 HTTP 装配；设备控制使用 `/api/v2/*` 接口。验证旧入口不会复活：

```bash
curl -s -o /dev/null -w "%{http_code}\n" \
  -X POST http://127.0.0.1:58090/cmd \
  -H "Content-Type: application/json" \
  -d '{}'
```

期望：HTTP 404。`exec#` 不再提供 HTTP 入口；命令解析器内部的 exec allowlist 与出站安全由自动化测试覆盖。

## 4) 随机歌单与 next/previous 控制链

先设置随机模式，再用正式入口建立歌单 session：

```bash
curl -fsS -X PUT http://127.0.0.1:58090/api/v2/devices/<DID>/play-mode \
  -H "Content-Type: application/json" -d '{"mode":"random"}'
curl -fsS -X POST http://127.0.0.1:58090/api/v2/devices/<DID>/play \
  -H "Content-Type: application/json; charset=utf-8" \
  -d '{"playlist":"<PLAYLIST_NAME>"}'
```

记录状态：

```bash
curl -fsS "http://127.0.0.1:58090/api/v2/devices/<DID>/state"
```

然后依次执行：

```bash
curl -fsS -X POST http://127.0.0.1:58090/api/v2/devices/<DID>/next
curl -fsS -X POST http://127.0.0.1:58090/api/v2/devices/<DID>/next
curl -fsS -X POST http://127.0.0.1:58090/api/v2/devices/<DID>/previous
```

每次命令完成后重新读取 state。期望：

- `data.playlist.name` 始终为 `<PLAYLIST_NAME>`，`data.play_mode` 为 `random`。
- `data.session` 随每次实际切歌变化。
- 索引轨迹为 `N → N+1 → N+2 → N+1`（随机顺序以音箱队列为准）。
- 最后一步的 `data.track.id` 与第一次 next 后一致。
- next/previous 日志出现 `_play_next` / `_play_prev`，期间没有新的 `/api/v2/devices/<DID>/play` 或 playlist bootstrap。
- 不出现 `retry_same_song_with_sync_stop`、epoch 级 offset 或明文凭据。

WebUI 门禁：

```bash
curl -fsS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:58090/webui/
```

还必须从 `/webui/` 的 `index.html` 读取实际 JS/CSS 文件名，并分别验证 HTTP 200 与非零响应体。不得只验证首页。

> 控制命令成功只表示动作进入链路。以 state 中的新 `data.session`、`data.state=playing` 和实际曲目变化作为完成依据。远端音箱可能受认证刷新或云端限流影响，不要因请求较慢而改用 `/api/v2/devices/<DID>/play` 重试 next。

## 6) 如何定位 outbound 失败原因（不含敏感信息）

```bash
docker logs --tail 300 xiaomusic-core | grep -i -E "SECURITY:|outbound|blocked" || true
```

期望：能看到被拦截原因（domain not allowlisted / ip literal not allowed / resolved to private 等），且日志会脱敏。
