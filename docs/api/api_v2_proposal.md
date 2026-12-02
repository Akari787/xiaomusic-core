# API v2 设计

状态：Akari 2026-11-23 认可；第 7 节的问题按草案默认处理；实施计划见第 8 节（2026-11-29）
关联：[ADR-0007](../adr/0007-speaker-owned-queue.md) 第 6 步；现行规范 [api_v1_spec.md](./api_v1_spec.md)

## 1. 为什么要重新设计

v1 是在"服务端逐首指挥音箱"的架构上长出来的。改成"音箱持有队列、服务端跟随"（ADR-0007）以后，很多字段和接口已经没有意义：

- `POST /api/v1/play` 有一个查询字符串、一个来源提示、两套上下文（`context_hint`、`source_payload`）和十几个选项。其中 `confirm_start*` 已无效，`start_position` 音箱根本做不到（不能跳转），`timeout`、`prefer_proxy` 是服务端内部的事。
- 状态里同一个意思有好几种写法：`is_playing` / `transport_state`、`cur_music` / `track.title`、`offset` / `position_ms`、`duration` / `duration_ms`、`current_index` / `context.current_index`。
- 两代接口并存：`/api/v1/*` 37 个，旧式接口（`/playlistadd`、`/savesetting`、`/musiclist` …）66 个；`/api/admin/v1/sources` 与 `/api/v1/sources` 重复。
- 6 个 `debug/auth_*`、`control/probe`、`/diagnostics` 都是诊断，分散在三处。

Akari 的方针（2026-11-23）：**有必要就重新设计，不为兼容保留无用的东西；play 只保留一个接口，播什么由路由决定。**

## 2. 现状：谁在用哪些接口

| 调用方 | 用到的接口 |
|---|---|
| WebUI | `/api/v1/` 下 21 个（play、resolve、control/*、player/state、player/stream、devices、library/*、search/online、system/*），`/api/admin/v1/sources*`，以及 `/api/auth/*`、`/api/get_qrcode`、`/api/jellyfin/login`、`/api/jellyfin/logout`、`/api/file/cleantempdir`、`/diagnostics`、`/downloadlog` |
| Home Assistant | 经 **Node-RED**（192.168.7.6:1880）调用。2026-11-29 读取全部流程（154 个节点）确认只有卧室的两个子流程在用，共 3 个接口：<br>• “播放BGM”（21:00–07:00 电脑关机 → 卧室开灯后）：`GET /api/v1/devices` 取第一台设备 → `POST /api/v1/play` `{device_id, query: <YouTube 链接>, source_hint: "auto", options: {}}`<br>• “晚安模式”（卧室关灯且客厅没人，音量渐降后）：`GET /api/v1/devices` → `POST /api/v1/control/stop` `{device_id}`<br>音量由 HA 的 `media_player.volume_set` 直接调音箱，不经过 xiaomusic。流程里写死的地址是 `192.168.7.178:58090`。 |
| 没有前端在用 | 旧式接口里的歌单增删改、`/savesetting`、`/getsetting`、`/musiclist`、`/searchmusic`、`/playingmusic`、`/curplaylist`、`/uploadmusic`、`/downloadplaylist`、`/delmusic`、`/setmusictag`、`/api/js-plugins*`、`/api/openapi/*`、`/api/plugin-source/*`、版本更新类等。Node-RED 也没有调用（2026-11-29 确认），**可以删除**。 |

音箱访问的媒体地址（`/stream/v1/...`、`/music/...`、`/relay/stream/...`、`/proxy/...`）不属于 API，本次不动。

## 3. 设计原则

1. **一个播放入口**：`POST /play`，来源由服务端按固定规则判断，调用方不传来源。
2. **设备放在路径里**：`/api/v2/devices/{device_id}/...`。HA、Node-RED 写起来更直观，也不用每个请求体都带 `device_id`。
3. **一种状态写法**：每个意思只有一个字段，时间统一用毫秒。
4. **不保留无效字段**：做不到的（跳转、暂停）和服务端内部的（超时、代理偏好）不出现在接口里。
5. **v1 与 v2 短期并存**：先上线 v2，WebUI 和 Node-RED 改完后删除 v1 和旧式接口。

## 4. 新接口清单

前缀统一为 `/api/v2`。响应外壳沿用 v1 的 `{code, message, data, request_id}`。

### 4.1 播放与控制（设备）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/devices/{device_id}/play` | 唯一播放入口，见第 5 节 |
| POST | `/devices/{device_id}/stop` | 停止 |
| POST | `/devices/{device_id}/next` | 下一首（当前会话内） |
| POST | `/devices/{device_id}/previous` | 上一首 |
| PUT | `/devices/{device_id}/volume` | `{"volume": 0-100}` |
| PUT | `/devices/{device_id}/play-mode` | `{"mode": "one" \| "all" \| "random" \| "single" \| "sequence"}` |
| PUT | `/devices/{device_id}/sleep-timer` | `{"minutes": N}`，0 = 取消（原 `control/shutdown-timer`） |

删除：`control/pause`、`control/resume`（已删）、`control/probe`（并入诊断）、`/api/v1/resolve`（改为 `play` 的 `dry_run`）。

### 4.2 状态

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/devices` | 设备列表 |
| GET | `/devices/{device_id}/state` | 当前状态快照 |
| GET | `/devices/{device_id}/events` | SSE，事件体与 `state` 相同 |

状态只有一种写法：

```json
{
  "device_id": "981257654",
  "revision": 42,
  "session": "sess_7",
  "state": "playing",            // idle | starting | switching | playing | stopping | stopped | error
  "track": {"id": "jellyfin:b63a…", "title": "Warm Light-牛尾 憲輔", "source": "jellyfin"},
  "playlist": {"name": "OTS", "index": 142, "length": 181},   // 单独链接时为 null
  "position_ms": 26000,
  "duration_ms": 89933,
  "volume": 30,
  "play_mode": "random",
  "up_next": [{"id": "jellyfin:…", "title": "…"}],             // 音箱队列里接下来的几首
  "error": null,                  // state=error 时说明原因
  "snapshot_at_ms": 1795391943025
}
```

删除的重复字段：`is_playing`、`cur_music`、`offset`、`duration`、`current_track_id`、`current_index`、`context_type`、`transport_state`（改名 `state`）、`server_instance_id`（并入 `session`）。新增 `up_next`、`play_mode`、`error`。

### 4.3 曲库与搜索

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/library/playlists` | 歌单列表 |
| GET | `/library/playlists/{name}` | 歌单内的曲目（按播放顺序） |
| GET | `/library/tracks/{track_id}` | 曲目信息（原 `library/music-info`） |
| POST | `/library/refresh` | 重新扫描/同步 |
| PUT | `/library/favorites/{track_id}` | 加入收藏 |
| DELETE | `/library/favorites/{track_id}` | 移出收藏 |
| GET | `/search?q=…` | 在线搜索，结果里的 `id` 可直接作为 `play` 的 `target` |

歌单增删改（旧式 `/playlistadd` 等）WebUI 没有入口，**是否保留取决于 Node-RED 是否在用**。

### 4.4 来源插件

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/sources` | 插件列表 |
| POST | `/sources` | 上传插件 |
| PUT | `/sources/{name}` | `{"enabled": true/false}` |
| DELETE | `/sources/{name}` | 删除插件 |
| POST | `/sources/reload` | 重新加载 |

合并 `/api/admin/v1/sources*` 与 `/api/v1/sources*`。

### 4.5 系统、登录与诊断

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/system/status` | 版本、运行状态 |
| GET | `/system/settings` | 设置 |
| PATCH | `/system/settings` | 改一项或多项（合并原 `settings` 与 `settings/item`） |
| GET | `/auth` | 小米账号登录状态（原 `/api/auth/status` 与 `/api/v1/auth/status`） |
| POST | `/auth/qrcode` | 发起扫码登录（原 `/api/get_qrcode`） |
| POST | `/auth/refresh` | 刷新登录 |
| POST | `/auth/logout` | 退出登录 |
| GET/POST/DELETE | `/jellyfin` | Jellyfin 状态 / 登录 / 退出 |
| POST | `/jellyfin/sync` | 同步 Jellyfin 歌单 |
| GET | `/diagnostics` | 合并 `/diagnostics`、`control/probe`、6 个 `debug/auth_*` |
| GET | `/diagnostics/log` | 下载日志（原 `/downloadlog`） |
| POST | `/system/clean-temp` | 清理临时目录（原 `/api/file/cleantempdir`） |

## 5. 播放接口

```
POST /api/v2/devices/{device_id}/play
{
  "target": "<要播的东西>",     // 可选（只给 playlist 时：随机模式从随机一首开始，否则从记住的位置继续）
  "playlist": "OTS",           // 可选
  "dry_run": false             // 可选：只返回路由结果，不播放（取代 /resolve）
}
```

### 5.1 `target` 的路由规则（按顺序）

1. 曲库条目 ID：`jellyfin:…`、`local:…` → 曲库
2. 在线搜索结果 ID：`online:…` → 在线插件
3. URL：
   - 主机是配置的 Jellyfin → Jellyfin
   - YouTube、Bilibili 等视频网站 → 视频中转（yt-dlp）
   - `.m3u8` / `.m3u` 及其他未被已有来源插件识别的 http(s) 地址 → 直链；电台分类以后单独实现
4. 本地路径或文件名 → 本地曲库
5. 以上都不是 → 当作歌名在曲库里查找（模糊匹配），找不到返回错误

### 5.2 `playlist` 决定播放方式

| 请求 | 行为 |
|---|---|
| `target` + `playlist` | 从 `target` 在歌单中的位置开始，按队列播放该歌单 |
| 只有 `playlist` | 随机模式从歌单里随机一首开始；其他模式从该歌单记住的位置（没有则第一首）开始按队列播放 |
| 只有 `target` | 单独播放这一首/这个链接 |

`target` 不在 `playlist` 里时返回错误，不静默改成单独播放。

### 5.3 返回路由结果

```json
{
  "accepted": true,
  "source": "site_media",        // jellyfin | local | site_media | radio | direct | online
  "mode": "single",              // queue | single
  "track": {"id": "…", "title": "…"},
  "playlist": null
}
```

`accepted` 只表示命令已受理；是否真正开播看状态里的 `state`（音箱拉流后变为 `playing`）。

## 6. 迁移步骤

1. 实现 v2（与 v1 并存），行为测试覆盖第 5 节的路由规则。
2. WebUI 切到 v2。
3. 改 Node-RED 的两个函数节点（“随机选链接并构造播放请求”、“取首个 device_id 并构造停止请求”）：播放改为 `POST /api/v2/devices/{id}/play` `{target: <链接>}`，停止改为 `POST /api/v2/devices/{id}/stop`；`GET /api/v1/devices` 换成 v2 的设备列表。改动需 Akari 同意后由她或小克在 Node-RED 里操作。
4. 观察一段时间日志，确认没有 v1/旧式接口的调用后，删除 v1 和旧式接口。

## 7. 待 Akari 确认

1. 设备放路径里（`/devices/{id}/play`）还是继续放请求体里（`/play` + `device_id`）？草案用前者。
2. v1 与 v2 并存一小段时间再删，还是 WebUI 和 Node-RED 改好后直接替换？草案用前者，方便 Node-RED 逐步迁移。
3. 歌单增删改要不要保留？Node-RED 和 WebUI 都没有用到，草案建议删除。
4. 状态里的 `up_next` 显示几首？草案取音箱当前窗口里接下来的 5 首。
5. ~~需要先拿到 Node-RED 的流程~~ 已确认（2026-11-29）：Node-RED 只用 `devices`、`play`、`control/stop` 三个接口，第 2 节“没有前端在用”的旧式接口都可以删。


## 8. 实施计划（2026-11-29）

第 6 节第 1 步再切成两片，每片单独测试、部署、实机验证后推送。

### 8.1 第 1a 片：设备与播放（Node-RED 和 WebUI 播放用到的部分）

新文件：

- `xiaomusic/api/routers/v2.py`：第 4.1、4.2 节全部接口。注册方式与 v1 相同（`app.include_router(v2.router, tags=["API v2"], dependencies=[auth_dep])`），响应外壳复用 v1 的 `_api_ok` / 错误映射（`v1_shared`）。
- `xiaomusic/api/models/v2.py`：请求体模型。`PlayV2Request {target?: str, playlist?: str, dry_run: bool = False}`，两者都缺时返回 400。`VolumeRequest {volume: 0..100}`，`PlayModeRequest {mode}`（`one | all | random | single | sequence`，沿用 v1 的 `_PLAY_MODE_HANDLERS`），`SleepTimerRequest {minutes >= 0}`。
- `xiaomusic/playback/target_router.py`：第 5.1、5.2 节规则。尽量写成纯函数，曲库通过参数传入（查实体、查歌单成员、按名查找）：
  - `jellyfin:…` / `local:…` → 在 `music_library.music_entities` 查实体；查不到返回 404。
  - `online:…` → 在线插件引用（现有 `_online_plugin_reference_store`）。
  - http(s) URL → **不在这里分类**：交给来源注册表现有的插件 `can_resolve` 顺序判断（视频网站、Jellyfin 主机、直链）。`.m3u8` / `.m3u` 当前归直链；电台分类以后单独实现。
  - 本地路径 / 文件名 → `local_library`。
  - 其余 → 按歌名在曲库模糊查找，找不到返回 404。
  - `playlist`：歌单不存在返回 404；`target` 不在歌单里返回 400（不静默改成单独播放）；只给 `playlist` 时：随机模式从随机一首开始；其他模式从歌单记住的位置开始（`playlist2music`，没有则第一首）。
  - 输出一个路由结果（来源提示、查询串、实体 ID、标题、歌单名），由外观层转成现有的 `MediaRequest` 交给 coordinator。**不改 coordinator 和设备层**。
- 外观层新增 `play_target(device_id, route)` / `resolve_target(route)`，内部复用 `play` / `resolve` 现有的 `MediaRequest` 构造，v1 的 `play` 暂时保留。
- 状态：`GET /devices/{id}/state` 把 `build_player_state_snapshot` 的结果映射成第 4.2 节的格式（只有一种写法）；`up_next` 取设备 `DispatchedQueue.names` 里当前索引之后的最多 5 首（单首下发时为 `[]`）。`/events` 复用 v1 `player/stream` 的订阅机制，只换事件体格式。
- 返回第 5.3 节的路由结果：`source` 用实际选中的插件名，`mode` 由是否带歌单决定（`queue` / `single`）。

测试：

- `tests/test_target_router.py`：第 5.1、5.2 节每条规则一条用例（含三种错误）。
- `tests/test_api_v2_*.py`：FastAPI TestClient，沿用 v1 接口测试的替身写法；覆盖每个接口的成功、校验失败、设备不存在。
- 行为测试（`tests/behavior/`）：v2 播放歌单曲目 → 队列下发并跟随；v2 播放单独链接 → 单首、不续播旧歌单；v2 停止。
- 现有 v1 测试全部保持通过（v1 本片不动）。

验收：全量通过、行为测试连跑 3 次稳定；测试服实机用 v2 完成“歌单曲目播放 → 下一首 → 上一首 → 停止”和 Node-RED 那种 YouTube 播放 → 停止；部署避开 21:00–07:00。

### 8.2 第 1b 片：曲库、来源、系统、登录与诊断

第 4.3–4.5 节。大多是把现有处理函数挂到新路径、统一请求/响应格式；`PATCH /system/settings` 合并 `settings` 与 `settings/item`；`/diagnostics` 合并 `control/probe` 与 6 个 `debug/auth_*`。

实施记录（2026-11-29，`xiaomusic/api/routers/v2_system.py`）：

- 旧处理函数的几种返回形状（v1 外壳、`success/error`、原样 dict、HTTPException）统一转成 `{code, message, data, request_id}`；下载日志仍是文件。
- 收藏改为按曲目 ID 操作，不再需要设备（v1 是“当前在播的歌”）；ID 不在曲库里返回 404。曲目 ID 可含 `/`（`local:/app/music/…`）。
- `GET /search` 结果里可播放的条目带 `id: "online:<引用>"`，直接作为 `play` 的 `target`。
- `PATCH /system/settings` 只改传入的键，走 v1 整表保存的路径（应用、写盘、重新初始化）；`device_ids` 转为 `mi_did`，`httpauth_password` 为 `******` 时忽略，Jellyfin 凭据字段丢弃，未知键忽略并在返回的 `ignored` 里列出，全部是未知键时返回 400。WebUI 没有用 `settings/item`，不单独保留。
- `GET /auth` 合并 WebUI 用的 `/api/auth/status` 与 v1 的公开状态（同名字段以前者为准）。
- `GET /diagnostics` = 原 `/diagnostics` + `auth_debug`（6 个认证调试状态，含原 `debug/auth_*` 与 `debug/miaccount_login_trace`）；带 `device_id` 时附加对该音箱的探测（原 `control/probe`），不带则不向任何设备发命令。

### 8.3 之后

进度（2026-11-29）：
- ✅ WebUI 切到 v2（`65862cea`）：页面只调 `/api/v2`；v1 调试页（`#/debug/api-v1`）随 v1 一起删除。歌单播放改发 `{target, playlist}`，失败直接报错，不再用第二个请求兜底；“代理播放”按钮随 `prefer_proxy` 删除。
- ✅ Node-RED 两个子流程改调 v2（Akari 授权，小克 17:4x 部署，只部署改动节点；修改前备份在小克的私有目录）。
- ✅ 观察：2026-11-29 晚睡前 BGM（23:18 播放、01:27 停止）全程走 v2；2026-11-30 早上起日志里已无 `/api/v1` 调用。
- ✅ 删除 v1 和旧式接口（2026-11-30，慎平 `c3bf5213`，合并 `22a48076`）：`/api/v1/*`、`/api/admin/v1/sources*`、`/api/auth/*`、`/api/jellyfin/*`、`/getsetting`、`/savesetting`、`/getversion`、`/updateversion`、`/downloadlog`、`/ws/playingmusic`、歌单/上传/下载/插件管理类旧接口，以及 WebUI 的 v1 调试页。保留：服务端自己生成的 `/api/proxy/plugin-url`（移到 `delivery.py`，鉴权不变）、默认关闭的 `/api/experiment/speaker`、全部媒体地址。随 v1.2.0 发布。
- ⏸ 外部点播的两层备用地址回退**没有删**：v2 播放仍会经过 `coordinator._dispatch_with_adaptive_delivery` 写入 `_device_external_fallback`，再由 `external_play.py` 读取重试（`test_t04_c2d_deferred_fallback.py` 覆盖），不是此前以为的不可达。以后要精简需先重新设计、证明哪一层重复。


WebUI 切到 v2 → 改 Node-RED 两个函数节点（先问 Akari）→ 观察日志 → 删除 v1、旧式接口，以及随之不再需要的外部点播上下文登记和设备层 / coordinator 层两套重复的备用地址回退（ADR-0008 第 4 步）。
