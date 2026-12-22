## v1.2.2 (2026-12-22)

### 播放

- 修复：随机模式下，播放中途偶尔会把刚开始的歌切掉，换成另一首随机歌。原因是每 30 分钟一次的 Jellyfin 同步会把正在播放的歌单重新打乱，和音箱手里的队列对不上。现在曲库刷新（Jellyfin 同步、刷新列表、删歌等）会保留当前的随机顺序：还在歌单里的歌顺序不变，删掉的去掉，新增的随机排到末尾。切换歌单或播放模式时仍会重新打乱。
- Jellyfin 歌曲不再统统转码：此前服务端向 Jellyfin 取的是 `stream.mp3`，每首都会被实时转成 mp3（mp3 也要重转一遍）。现在 mp3、flac、wav 直接送原文件（带文件长度、支持分段读取），其它格式仍转成 mp3。m4a 继续转码：实测 OH2P 能播 AAC m4a 原文件，但播完不会自己切到下一首。

### 构建

- `package-lock.json` 全部改用 registry.npmjs.org：新版 npm 拒绝来自第二个源的条目，导致 Docker 构建中 `npm ci` 失败。

## v1.2.1 (2026-12-03)

### 播放

- 修复：随机模式下只指定歌单播放（如 Node-RED 的 `{"playlist": "日语"}`）总是从歌单第一首开始，只有后面的曲目是随机的。现在随机模式从歌单里随机一首开始；其他模式仍从记住的那首（没有则第一首）开始。

### 构建

- 不再构建 ARMv7（32 位 ARM）镜像，只发布 AMD64 和 ARM64：ARMv7 在 QEMU 下编译太慢，拖长整个发版流程。

## v1.2.0 (2026-11-30)

### API v2（替换 v1）

> **升级注意**：`/api/v1/*` 和旧式接口（`/getsetting`、`/savesetting`、`/api/auth/*`、`/api/jellyfin/*`、`/api/admin/v1/sources*`、`/ws/playingmusic` 等）全部删除，调用方需改用 `/api/v2`，接口说明见 `docs/api/api_v2_proposal.md`。音箱访问的媒体地址（`/stream/v1/…`、`/music/…`、`/relay/stream/…`、`/proxy/…`）不变。

- 设备放在路径里：`/api/v2/devices/{device_id}/play|stop|next|previous|volume|play-mode|sleep-timer|state|events`；所有 JSON 回答统一为 `{code, message, data, request_id}`。
- 只有一个播放入口 `POST /devices/{id}/play` `{target, playlist, dry_run}`：曲目 ID（`jellyfin:…` / `local:…`）、`online:<引用>`、链接、本地路径或歌名都由服务端判断来源，不再传 `source_hint` / `options`。返回实际选中的来源和播放方式（`queue` / `single`）。
- 状态只有一种写法：`state`、`track`、`playlist {name, index, length}`、`position_ms`、`duration_ms`、`volume`、`play_mode`、`up_next`（音箱窗口里接下来的 5 首）、`error`；`/events` 用 SSE 推送同样的结构。单独链接播放时不再显示“全部”歌单。
- 曲库、搜索、来源插件、系统设置（`PATCH` 只改传入的键）、登录、Jellyfin、诊断都挂到 `/api/v2`；收藏改为按曲目 ID 操作。
- 搜索先列出曲库里名字包含全部关键词的歌曲（可直接播放），再列在线插件结果；没装在线插件时也能搜到自己曲库里的歌。
- WebUI 全部改用 v2：歌单点播失败直接报错，不再换一种请求兜底；删除“代理播放”按钮和 v1 调试页；播放模式跟随服务端状态。
- Node-RED 卧室“播放BGM”“晚安模式”两个子流程已改调 v2。

### 播放

- 删除语音口令时代没有调用方的播放入口。
- 修复：通过 API（WebUI）点播歌单里的歌曲时，下发失败直接进入失败状态、不重试。现在与歌单播放一样按失败策略重试同曲、切下一首或降级。没有歌单的单独链接（如 YouTube）仍失败即停，由调用方决定是否重发。
- 新增 StreamGateway（ADR-0007 第 1 步）：下发给音箱的地址统一改为 `/stream/v1/<did>/<queue>/<index>/<source>/<item>?sig=`，用 `conf/stream_gateway.key` 签名。服务重启后地址仍然有效（此前的 `/proxy` 令牌只存在内存里），只接受自己签发的地址；Jellyfin 地址只含曲目 ID，令牌在服务端拉流时附加，重新登录后旧地址照样能播。本地文件沿用 `/music` 的处理（含 m4a 转码），网络来源由服务端转发并透传 Range。YouTube 中转、电台和 m3u8 暂不经过网关。
- 新增 SpeakerClient（ADR-0007 第 2 步）：所有发往小米云的音箱命令集中到 `xiaomusic/speaker_client.py`，调用方式、重试与日志标签不变；守护测试保证其他代码不再直接调用 `mina_call` / `miio_call`。删除没有调用方的 `relay/xiaomi_adapter.py`。
- 音箱拉流时会对同一首歌连发多个请求，网关把它们合并为一条 `track_fetched` 日志，用来确认当前曲目；本步只记录，不改变播放逻辑。
- **音箱持有播放队列**（ADR-0007 第 3 步）：支持 music API 的型号（如 OH2P）播放歌单时，一次下发一个窗口（默认 20 首），由音箱自己切歌，服务端根据音箱的拉流跟随当前曲目。歌曲之间不再经过小米云，“切歌时从头重放几秒”和云端卡顿导致的长时间停顿随之消失。
  - 单曲循环：只下发当前曲并让音箱循环；单曲播放：只下发当前曲，放完音箱自己停止；顺序播放：放到歌单末尾停止；列表循环和随机：窗口按会话顺序首尾相接。
  - 窗口末尾放一段静音（服务端生成，60 s）；音箱放到静音时服务端下发下一个窗口，每个窗口多约 1 s 静音。
  - 改播放模式时不打断当前曲，只改音箱的循环方式；必要时在下一首开始时重新下发。
  - 计时器只作兜底：预期结束后 8 s 仍未收到音箱拉流才由服务端切歌。
  - 新环境变量 `XIAOMUSIC_QUEUE_WINDOW_SIZE`（默认 20；设为 0 恢复逐首下发）。
  - 通过 v1 API（WebUI）点播歌单中的歌曲时，从第一首起就按队列下发（ADR-0007 第 5 步）；没有歌单上下文的单独链接仍单首播放。
- 修复网络长视频（如几小时的 BGM）播放中不规律地“卡一下、跳过几秒到一分钟”：中转在音箱暂停读取时会丢弃排不进队列的音频（YouTube 源约 2 倍实时速度产出，实测音箱缓冲满后每次停读 40–60 s）。现在改为等待音箱读取，不再丢数据；流结束时也不再丢掉最后约 16 s。日志 `relay_backpressure` 记录这些等待。
- 开播确认改为“音箱来拉流了”（ADR-0007 第 4 步）：经服务端网关下发的曲目，音箱拉取后才显示为播放中，15 s 内没有拉流按播放失败处理（照常重试/降级）。不再在开播后轮询音箱状态，Jellyfin 也不再有“直连失败改走代理”的回退（现在本来就经网关）。
  - **升级注意**：删除环境变量 `XIAOMUSIC_AUTO_NEXT_CONFIRM_DELAY_MS` / `_RETRIES` / `_INTERVAL_MS` 和 `XIAOMUSIC_AUTO_NEXT_PREPLAY_STOP`（自动切歌固定不先停止）。v1 API 的 `options.confirm_start*` 仍可传，但不再起作用。
- **删除暂停/恢复**（ADR-0007 第 6 步）：`POST /api/v1/control/pause`、`/api/v1/control/resume`（v1 白名单 24 → 22）、播放状态 `paused`，以及 WebUI 调试页的暂停/恢复按钮。项目不提供暂停功能，OH2P 实测也无法原地恢复。
- 内部：防过期判断只保留命令代际与播放会话号两个计数器（ADR-0008），删除队列会话号和尝试编号；行为不变。
- 内部：音箱窗口状态与“拉流意味着什么”的判断抽成纯模型（`DispatchedQueue`、`decide_fetch`），连续失败状态收拢为 `FailureTracker`（ADR-0008 第 4 步）；行为不变。
- 歌单不再按歌名重新排序：手动切歌、自动切歌与 WebUI 点播一样使用歌单原本的顺序（Jellyfin 歌单顺序、本地库顺序）。

- 切歌更及时，减少"当前歌曲从头播几秒再切"：音箱会循环只有一首的播放队列，服务端切歌的每一秒都会让刚播完的歌从头重放。实测切换耗时 3.4–6.4 s（云端慢时停止命令可达 31 s），而计时器只提前 2 s。
  - 计时器到点直接切歌，不再先查询音箱状态（结果从不改变决定，只多一次云端往返，查询失败时还会再推迟 3–9 s）。
  - 新增 `auto_next_preplay_stop`（默认 `false`）：计时器触发的自动切歌不再先发 `player_stop`，直接用 `play_by_music_url` 替换队列；OH2P 实测切换从 31.5 s 降到 1.5 s。手动切歌与重试仍先停止；如某型号音箱必须先停止才能切换，可设为 `true`。
  - API/外部链接播放的计时器改为从下发返回时起算，与歌单播放一致（此前晚约 2 s）。
- 顺序播放放完最后一首时主动停止音箱；此前服务端停在"播放中"，音箱持续循环最后一首。
- 连续失败进入降级时只播报提示，不再在播报后再试一次当前歌曲。

### 配置精简

> **升级注意**：下列设置已删除，旧 `setting.json` 里的这些键会被忽略。
> - 播放地址只认 `public_base_url`（环境变量 `XIAOMUSIC_PUBLIC_BASE_URL`）。留空时，打开 WebUI 会按浏览器地址自动填写；`hostname` / `public_port` / `XIAOMUSIC_PUBLIC_PORT` 不再生效。
> - 歌单 URL 导入（`music_list_url`、`/downloadjson`、`/api/file/fetch_playlist_json`）和定时任务（`crontab_json`）整体删除。Jellyfin 歌单同步不受影响。

- 删除没有代码读取的配置：`pull_ask_sec`、`use_music_id`、`mina_high_freq_min_interval_seconds`、`mina_auth_fail_threshold`、`mina_auth_cooldown_seconds`、`jellyfin_force_proxy`、`enable_config_example`（含 `--enable_config_example`）。
- 删除谷歌统计（`enable_analytics`、`API_SECRET`、依赖 `ga4mp`）和上报到原作者服务器的 Sentry 错误收集（`XIAOMUSIC_ENABLE_SENTRY`、依赖 `sentry-sdk`）。
- 显式声明依赖 `tzlocal`：扫码登录直接使用它，此前只是随 `apscheduler` 间接安装。
- 删除播放兼容开关，改为固定行为：
  - `play_url_mode` / `use_music_api` / `continue_play`：按音箱型号选择 `play_by_music_url` 或 `play_by_url`；不再为每首歌额外调用一次 `/music/search` 取 audio id。
  - `use_music_audio_id`：固定使用内置 id。
  - `enable_force_stop`：停止时直接发 `player_stop`，不再先查询状态（OH2P 暂停时状态仍报 1，查询只多一次云端往返）。
  - `jellyfin_proxy_mode` / `web_music_proxy`：Jellyfin 先直连，音箱没开播时自动改走代理；其他网络歌曲始终走代理。
  - `get_duration_type`：先用 ffprobe，失败再用 mutagen。
- 以下改为内置默认值，不再在页面显示：目录深度（10）、目录监控刷新延迟（10 s）、最近新增数量（50）、模糊匹配（始终开启，阈值 0.6）、不扫描标签目录（删除）。临时目录改为每天自动清空一次（此前的定时清理只在配置了 `crontab_json` 时才会生效）。
- 文件路径、日志路径等部署参数从设置页撤下，仍可用环境变量配置。
- 设置页删除“文件路径”“播放控制”“搜索匹配”“歌单定时”分类，以及三个未实现的工具链接。

### 删除语音控制与 TTS

> **升级注意**：不再轮询音箱对话记录，音箱上说“播放歌曲 xx”之类的口令不会再被 xiaomusic 响应。请用 WebUI、API 或 Home Assistant 控制。

- 删除对话记录轮询（`enable_pull_ask`、`get_ask_by_mina`、`channel_*`）和口令匹配（`keywords_*`、`active_cmd`、`user_key_word_dict`、`keyword_override_mode`、`enable_cmd_del_music`）。轮询小米云对话记录容易导致掉线，而且最长要等 60 s 才响应。
- 删除只服务于语音口令的 `exec#` 插件（`enable_exec_plugin`、`allowed_exec_commands`、`plugins/` 目录）和语音专用的在线搜索播放流程（在线播放、播放歌手、推送歌单）。
- 删除停止和切换播放模式时的语音播报（`stop_tts_msg`、`play_type_*_tts_msg`）：只有语音口令会触发它们，WebUI 和 API 调用从不播报。
- **删除 TTS**：`POST /api/v1/control/tts`（v1 白名单 25 → 24）、WebUI 的“播放文字”、Edge-TTS（依赖 `edge-tts` 与 `edge_tts_voice` 设置），以及“本地没有歌曲”“正在下载”“播放失败过多”“x 分钟后关机”等提示播报（改为日志）。TTS 原本主要为语音控制回话；OH2P 上 MiIO 播报需要本分支从未获取的第二张服务票据（上游靠后台静默登录获得），MiNA 播报实测 3 次只成功 1 次。之后若需要播报，可按“生成音频再当作歌曲播放”的方式以插件实现。
- 随之删除只为播报服务的 `check_replay` 与 REPLAY 意图、`TTS_TIMER` 任务类型。
- `delay_sec` 删除，改为固定提前 2 s 切歌（`TRACK_END_LEAD_SEC`）：音箱会重放只有一首的队列，提前切歌可以避开“从头播几秒”。改为音箱持有队列（ADR-0007）后这个提前量会一起去掉。
- 设置页删除“语音命令”分类和首页的“语音口令”开关；“设备对话”改名为“设备”。
- 删除 MiIO 残留：登录时不再创建 `MiIOService`，`AuthManager` 去掉 `miio_service` / `miio_call`，删除 `adapters/miio`（`MiioTransport`）。原 `MiioTransport` 并不走 MiIO，只是转调设备播放器（实际仍是 MiNA），却排在每个控制动作的首位；它失败时路由会再用 MinaTransport 把同一动作执行一次（下一首可能被执行两次）。现在所有动作只走 `mina`，API 返回的 `transport` 字段从 `miio` 变为 `mina`；诊断页的可达性显示为 `local/cloud`。

### 测试

- 新增行为测试（`tests/behavior/`）：在唯一的云端接缝放置假音箱，只通过公开入口驱动播放器，覆盖播放模式、手动控制、失败策略与并发竞态。

## v1.1.9 (2026-11-22)

> 包含尚未单独发布的 v1.1.8 全部改动（见下方 v1.1.8 一节）。
>
> **升级注意**：Jellyfin 不再使用 API key。升级后在 WebUI 设置页用 Jellyfin 用户名密码登录一次，歌单才会恢复同步；旧的 `jellyfin_api_key` / `jellyfin_user_id` 配置会被忽略。

### 播放

- 切歌前停止音箱失败（如小米云 `远程控制超时 code 3012`）时，改为进入失败策略（同曲重试 → 切下一首 → 降级），不再只标记失败后停住；此前服务端停止推进，音箱持续循环单曲列表，表现为"单曲循环"。
- 该类失败的重试不再因"音箱正在播放"而跳过：新曲目尚未下发，此时的播放状态只能来自旧曲目。

### Jellyfin

- 移除 API key（`jellyfin_api_key`、`jellyfin_user_id`），改为设置页用户名密码登录（`/api/jellyfin/login`、`/logout`、`/status`）。密码只用于一次登录请求，不保存、不记录、不返回；会话令牌保存在 `conf/jellyfin_auth.json`（0600）。
- Jellyfin 12.4 起拒绝旧式 `X-Emby-Token` 请求头，导致歌单同步持续 401；API 请求改用标准 `Authorization: MediaBrowser` 头。
- 新增定时歌单同步（`jellyfin_sync_interval_minutes`，默认 30，0 关闭），登录成功后立即同步一次。
- 同步遇到 401 或单个歌单拉取失败时整次中止并保留旧歌单，不再静默丢弃歌单。

### CI

- Contract Gates 安装 `httpx`：starlette 1.10 的测试客户端需要它，缺失时测试在收集阶段即失败。

## v1.1.8 (2026-11-22)

### 认证身份与恢复

- 扫码、持久认证续期与 STS 请求使用一致的账号 UA 和设备标识；旧凭据使用稳定的 UA 回退，不增加刷新频率或启用隐式密码登录。
- 保留验证后原子 CAS 提交、无效/删除凭据过滤及扫码代际校验；普通运行时恢复不清除长期续期挂起状态。
- 单独记录长期凭据取得时间。移除固定 60 小时到期风险判定，前端中性展示年龄；续期挂起仍明确提示，当前会话可用性独立显示。
- 修复成功保活未清零连续失败计数的问题，验证恢复同时清理旧 backoff；增加白名单保活诊断和进程内计数，区分实际探测与门禁跳过。
- 探测异常仅输出原因类别；可选 cookie 观测不再记录凭据指纹、长度或异常原文。
- 默认容器时区同步为 Asia/Tokyo；认证回归加入 CI 门禁。

### 观察与验证

- 测试服同一轮凭据持续约 15 天 20 小时，31 次计划续期均对应换票及验证后 CAS 提交；长期凭据未轮换、容器重启计数为 0。
- 该观察针对单账号单周期。间歇保活失败的具体原因仍未知，不能断言固定 UA 是唯一根因或凭据永久有效。
- 本版收尾改动尚未部署服务器；详见 `docs/release/v1.1.8.md`。

## v1.1.7 (2026-09-22)

### 认证状态机与持久会话

- 私有 SSO 仅提供受限持久认证能力：官方 OAuth 不替代 `micoapi`；最小持久字段为 `userId`、`passToken`、`deviceId`。无账号密码时不执行 full login；候选 `MiAccount` 使用隔离的 `MemoryTokenStore`。
- TTL 配置实际参与调度。unknown TTL 以 12h scheduled 辅助轮转，reactive 401 作为主恢复路径。
- `70016 + captchaUrl=null` 分类为 `credential_session_rejected`；`87001` 或 truthy captcha 分类为 `interactive_captcha_challenge`。scheduled 刷新遇到这两类拒绝时保留现有 healthy runtime 并挂起后续自动刷新，等待 verified recovery。
- DNS、connector 与网络 errno 会沿异常链分类。健康探测遇到网络瞬断时只进入 cooldown，恢复后优先重探现有 runtime，不触发持久认证交换、manual gate 或 destructive login。
- QR 保存后使用现有 short session 做 verified atomic rebind；失败保留旧 runtime，避免半成品候选覆盖可用会话。startup 从持久化 `saveTime` 同步 `login_at`；env override 的 unknown、NaN/Inf 输入安全归零。

### 内网部署与媒体兼容

- 普通内网部署默认 `XIAOMUSIC_DISABLE_HTTPAUTH=true`，无需 `HTTP_AUTH_HASH` 或 `HTTP_AUTH_PASSWORD` 即可启动。只有显式设置为 `false` 时 CLI 才要求凭据并 fail-closed；`docker-compose.hardened.yml` 保留为主动选择的鉴权模板。
- 插件、OpenAPI 与插件源路由使用可被 no-auth 模式覆盖的普通 `verification`：默认内网模式匿名可用，显式启用 Basic 后仍拒绝无效凭据。
- 插件上传拒绝空名、绝对路径、POSIX/Windows 路径穿越、NUL 与非单一 `.js` basename；`AuthStaticFiles` 不再依赖 `assert` 执行认证。
- 设备媒体数据面与管理控制面分离：`/music`、`/picture`、两段占位音频及服务端签发的 proxy token 可供设备直接访问；管理写接口仍跟随部署鉴权模式。媒体路径使用 `Path.resolve()` 与 `relative_to()` 阻断兄弟前缀、目录回溯和符号链接越界。
- 匿名 `/proxy` 只接受服务端签发的 `t.<token>`；legacy base64 URL 仅在显式启用 Basic 时要求有效凭据，避免把任意匿名出站代理暴露给非内网部署。

### 依赖与构建

- 根 Node lockfile 固定 axios `1.20.0`、follow-redirects `1.16.0`、form-data `4.0.6`、qs `6.16.0`、undici `7.29.1`；官方 registry `npm audit --omit=dev` 为 0。
- Node 安全门禁覆盖 redirect 敏感头、form-data CRLF、qs GHSA-4mjr 与 axios prototype gadget。
- ARMv7 使用 Alpine builder/runner，并补齐 `cargo` 与 `linux-headers`；正式 AMD64、ARM64、ARMv7 镜像由 `v1.1.7` tag CI 构建、测试并发布。

### 兼容性与验证

- 不改变公开 API 形状、播放协调器或来源实现。
- 本地与测试服务器的最终验证结果、源码校验值和 CI 发布状态详见 `docs/release/v1.1.7.md` 与 `docs/release/v1.1.7_checklist.md`。

## v1.1.6 (2026-09-19)

### 认证恢复（重启免扫码）

- `set_token` 重建 miservice 所需的 `micoapi` 会话元组。此前持久化的 `auth.json` 只保留平铺的
  `ssecurity` / `serviceToken`，`set_token` 照原样平铺回写，从未拼回
  `token["micoapi"]`；而 miservice 的 `mi_request(sid)` 只有在 token 中存在该 sid 时才**不**
  触发 login，否则退回 `login(sid)`——本部署无账号口令，那条路必然失败。
- `_try_login` 新增快速路径：运行时未绑定但已有会话 token 时，先用
  `_build_verified_runtime_candidate` 构造候选并校验，**通过后才原子提交**到 self；
  全程不发起 login。校验失败不写回 self，避免覆盖并发建立的运行时。
- 修正登录凤暴根因：`_maybe_scheduled_refresh` 的 TTL 基准与最小间隔基准改用
  “上次成功认证时刻”（`_last_login_ts` / `_last_ok_ts`），而非只在 token 变化时才推进的
  `saveTime`（实测 12 次/小时强制登录）。

### DNS 自愈（部署层，不在本仓库）

- 新增宿主机侧看门人 `docker-dns-watchdog`（systemd timer，每 2 分钟）：检测“容器不能解析
  而宿主可以解析”即重启容器重建 DNS sandbox；每容器每小时重启上限 3 次，到顶置位失败
  并等待人工介入。

### 时区

- 仓库默认保持 `Asia/Shanghai`；本机部署通过 compose 覆盖为 `Asia/Tokyo`。

### 验证

- `tests/test_auth_runtime_stability.py`：14 passed（新增 5 条，关键几条已逐一验证
  “对修复前代码必失败”）。
- 测试服务器（192.168.7.178 / OH2P）实机：容器重建后日志出现
  `认证成功（已持有会话，直接重绑运行时，未发起登录）`，**未扫码即恢复**；
  随后 15 分钟内 `认证失败 / 87001 / 70016 / 认证不可用` 均为 0。
- 播放实机：`/api/v1/play` → `code=0 status=playing transport=mina`，`player/state` 观察到
  `playing` 且 `position_ms` 递增；stop 后 `transport=stopped`，原始设备 `status=2`。

## v1.1.5 (2026-07-30)

### API 边界治理

- Runtime Public API 的 OpenAPI 白名单收敛为 25 项正式接口；来源管理与认证状态迁入 `/api/admin/v1/*`，内部诊断迁入 `/api/internal/diagnostics/*`。
- 原 `/api/v1/sources/*`、`/api/v1/auth/status` 与 `/api/v1/debug/*` 路径继续保留兼容，隐藏于公开 schema 并标记弃用。
- 新旧管理与诊断路径复用同一业务实现和唯一 `PlaybackFacade`，避免运行时状态分叉。
- `PlayRequest` / `ResolveRequest` 增加非空查询、来源枚举、结构化 options 与未知字段拒绝；v1 请求校验错误统一返回 `E_INVALID_REQUEST` / `stage=request`。

### WebUI 状态通道收口

- Sources 页面改用 Admin API。
- 首页不再消费 `POST /api/v1/play` 响应中的即时 `state`；播放器展示仅接受 SSE 或 `/api/v1/player/state` 轮询产生的权威快照。
- 增加过期命令快照忽略、Admin Sources 路径与生产路由装配回归测试。

### 验证

- Python API 与相关回归：90 passed；WebUI：48 passed。
- 测试服务器 Docker 构建通过；版本、WebUI 静态资源、25 项 Public API、7 项 Admin API 与结构化 422 均通过运行时检查。
- OH2P 实机通过：SSE 与 `/player/state` 均观察到权威 `playing`，Raw device `status=1`；验收后 stop，连续两次 probe `status=2`，10 秒无复播。
- OH2P 将 volume 0 钳制为物理最低值 4；本次经用户确认后以最低物理音量 4 使用 8 秒静音媒体验收。

### 兼容性

- 本版不删除旧 API 路径，不改变 `/api/v1/play` 后端成功响应字段。
- 旧管理与诊断路径将在后续破坏性版本中另行评估移除。

## v1.1.4 (2026-07-28)

### 播放运行时架构

- 引入设备级 `DeviceCommandArbiter`，统一 PLAY、NEXT、PREVIOUS、AUTO_NEXT、STOP、PAUSE、RESUME 与 RETRY；支持 barrier、latest-pending-wins 和 stale intent 静默失效。
- 引入结构化 `PlaybackRuntimeState`、独立 lifecycle token，以及 `PlaybackTaskRegistry` 单一任务所有权，收口 confirmation、duration probe、completion timer 与 failure retry。
- `get_offset_duration()` 保持纯读；正常 completion 只由 duration timer 提交 AUTO_NEXT，后台确认不再破坏性重播同曲。
- `POST /api/v1/play` 支持来源感知的稳定随机队列；WebUI next/previous 只发送控制意图，不重建队列或重新洗牌。
- Public API 与日志递归脱敏 token、API key、authorization、cookie 与 password。

### WebUI、文档与仓库整理

- WebUI 播放控制与设备 identity、队列 session 对齐；加入 lockfile，确保前端依赖和构建可复现。
- 更新 API、ADR、Spec、运行时架构与播放控制模型，新增可编辑 Draw.io 和离线 HTML 架构图。
- 公开仓库收敛到正式源码、测试、架构、API、ADR、Spec 与 Release Note；开发过程和旧工具不再进入发布树。

### 验证

- 播放域专项：655 passed。
- WebUI：41 passed，production build 通过；VitePress build 通过。
- 全量基线为 453 passed / 115 failed / 5 skipped；v1.1.4 候选为 1034 passed / 110 failed / 5 skipped，新增失败 0，消除既有失败 5。
- OH2P 实机验证通过：`POST /api/v1/play` 17 ms、AUTO_NEXT 完整链、next burst latest-pending-wins、stop barrier、Raw Mina `status=2` / `volume=4`，30 秒无复播。

详细说明见 `docs/release/v1.1.4.md`。

## v1.1.1 (2026-04-26)

### 相对 v1.1.0 的主要变化

- **WebUI 歌单选择状态彻底整改**：引入完整 identity 体系，彻底解决同实体异名、不同实体同名、聚合歌单重复 entry 问题。
- **音乐库主模型 identity 化**：建立 `music_entities` / `playlist_memberships` / `playlist_definitions` 主模型，替代 `all_music={name:url}` / `music_list={playlist:[name]}` 的 name-based 旧结构。
- **设备运行态 identity 化**：`Device` 增加 `current_entity_id` / `current_playlist_item_id` / `current_display_name`；`device_player.py` 维护结构化 `_play_list_items`，external URL bootstrap 优先按 `playlist_item_id -> entity_id -> display_name` 对位。
- **Legacy API identity 收口**：`/playingmusic` 与 `/ws/playingmusic` 新增 `entity_id` / `playlist_item_id` / `current_index` / `context_id`；`/api/v1/library/music-info` 与 `/musicinfo` 支持 `entity_id` 查询。
- **Favorites entity 全链路**：`FavoritesRequest` entity_id 优先透传，`/api/v1/library/favorites/add|remove` 优先处理 entity_id，`play_list_add_music('收藏', ...)` 修复新建后引用丢失问题。
- **WebUI 前端修复**：歌曲 selector key 从 `item.id` 改为 `${effectivePlaylist}:${item.id}:${idx}`，解决重复 id 导致 React 残留问题。
- 版本号提升到 `1.1.1`，`pyproject.toml` / `xiaomusic/__init__.py` 与对外版本展示入口继续统一。

### 本版本仍保留的边界

- `disabled_plugins` 当前仍为内存态，不持久化。
- 前端 HomePage 状态逻辑仍偏集中，后续建议拆出独立 hooks。
- pending invalidation 仍依赖前端本地判据组合，若后端某些路径存在投影延迟，仍可能出现边界误差。

## v1.1.0 (2026-04-17)

### 相对 v1.0.10 的主要变化

- 版本号提升到 `1.1.0`，`pyproject.toml`、`xiaomusic/__init__.py` 与对外版本展示入口继续统一到同一版本来源。
- auth 从“主线文档收口”推进到“正式状态接口 + 短会话重建实现”：新增 `GET /api/v1/auth/status`，并在 `auth.py` 中接入统一公开状态映射、persistent-auth rebuild 主路径与 `MiJia` fallback。
- `GET /diagnostics` 从 startup/self-check 碎片信息升级为统一五维诊断视图，WebUI 同步新增最小诊断页。
- 来源插件新增最小管理骨架：`SourcePluginManager`、`/api/v1/sources` 观察/管理接口，以及 WebUI 最小 sources 管理页。
- playback / player state 相对 v1.0.10 继续推进：Jellyfin playlist context、external URL post-start hook、`track.source` 规范化、`volume` 暴露与若干 `player_state` / SSE 重复推送收口已进入当前代码。
- 新增 `docs/release/v1.1.0.md` 与 `docs/release/v1.1.0_checklist.md`，把本次相对 `v1.0.10` 的真实变化与发布边界固定下来。

### 本版本仍保留的边界

- `disabled_plugins` 当前仍为内存态，不持久化。
- M2 P2 尚未完成。
- 浏览器自动化不稳定与部分旧 HomePage vitest 漂移仍是独立问题。
- 当前验收覆盖关键主路径，不等于所有来源、所有模式、所有网络条件下的长期稳定性总验收。

## v1.0.10 (2026-04-09)

### 发布收口

- 版本号提升到 `1.0.10`，`pyproject.toml`、`xiaomusic/__init__.py` 与对外版本展示入口继续统一到同一版本来源。
- 新增 `docs/release/v1.0.10.md` 与 `docs/release/v1.0.10_checklist.md`，固定本次发布说明与发布前核对项。

### Auth 主线对齐

- 将 auth 主线文档收口到当前真实实现：`_try_login()` → fresh session login → candidate runtime readiness → verify → runtime swap。
- 明确 `login-stage failure` 与 `verify-stage failure` 的区分，以及 verify 失败不得污染旧 runtime。
- 新增 `docs/implementation/auth_fresh_session_runtime_recovery_acceptance.md`，将本轮已确认通过的 fresh session `_try_login()` 主路径稳定性独立收口。

### Playback 与验收口径收口

- 保持 `local_library` / `direct_url` 首轮 start confirmation 的局部验收口径，不扩写为 playback 全量长期稳定。
- 新增 `docs/implementation/spec_rebuild_acceptance_matrix_2026-04-09.md`，把当前已覆盖 / 未覆盖范围与下一阶段优先级固定为正式矩阵。

### 本版本已确认范围

- fresh session 修补后的 `_try_login()` 主路径稳定。
- status/debug 在本轮观察内业务结论一致。
- playback 首轮 start confirmation（`local_library` / `direct_url`）已有局部实机证据。

### 本版本未覆盖范围

- spec rebuild 全量。
- auto runtime reload 全量。
- singleflight / fallback 全量。
- auth/playback 交叉边界。
- 极端网络扰动。

## v1.0.9 (2026-03-25)

### 后端：统一播放状态快照与 SSE 实时推送

- **统一快照构建器**：`build_player_state_snapshot()` 作为 `/api/v1/player/state` 与 `/api/v1/player/stream` 的唯一权威状态来源
- **新增 SSE 端点**：`GET /api/v1/player/stream?device_id=...` 支持 Server-Sent Events 实时推送
  - 建连立即推送完整快照
  - 15 秒心跳，5 秒重连提示
  - 支持同一设备多订阅者
- **revision 语义修正**：移除 `position_ms` 从 revision key，仅离散状态变化触发 revision 递增
- **transport_state 推导**：从设备内部状态 + 硬件实际状态推导出 idle/starting/switching/playing/paused/stopped/error
- **play_session_id 暴露**：从设备播放器暴露当前会话 ID
- **PLAYER_STATE_CHANGED 事件**：统一使用 canonical did 作为 device_id，解决事件过滤不生效问题

### 前端：播放状态机重构

- **serverState + uiState 模型**：WebUI 播放状态拆分为服务端权威快照 + 本地 UI 辅助状态
- **SSE 实时更新**：WebUI 通过 SSE 接收播放状态增量推送，替代旧轮询
- **进度条插值优化**：基于 `snapshot_at_ms` 持续推进，不再 5 秒后停止
- **deviceId 切换**：切换设备时正确关闭旧 SSE 并连接新设备
- **进度缓存清理**：仅清理 xm_ 前缀的 localStorage 项

### 前端：歌单选中项 track.id 驱动

- **playlist item 携带稳定 identity**：`/api/v1/library/playlists` 返回 `{ id, title }[]`，引入稳定 playlist item identity 用于与 `track.id` 对齐
- **track.id 同步**：下拉框选中项由 `selectedTrackId` 驱动，不再依赖 `context.current_index`
- **item.id 一致性**：playlist item.id 与 snapshot.track.id 使用同一算法生成 (`build_track_id`)
- **strip 引号修复**：解决硬件返回的 track_title 包含引号导致匹配失败问题

### Bug 修复

- **stop 后 next/prev 长期显示 switching**：`_play_next()` / `_play_prev()` 现在正确设置 `_last_cmd`
- **stopped 显示"已停止：xxx"**：改为显示"空闲"
- **异步 EventBus 订阅者**：修复 async callback 未被正确调度执行的问题
- **current_index 与 track.title 不一致**：验证 `_current_index` 是否与实际歌曲匹配，不一致时重新查找

### API 边界

- `/api/v1/player/state` 返回完整新快照格式 + 旧字段兼容层
- `/api/v1/player/stream` SSE 端点支持设备不存在时返回 404
- 将 `network_audio` 相关模块、API 路由与开发文档正式收口为 `relay` 命名，统一代码结构与术语体系

## v1.0.8 (2026-03-21)

### Bug 修复

- 修复 `_persist_auth_data()` 无条件覆盖 `saveTime` 导致 24 小时掉线问题：仅在新 token 与旧 token 不同时更新 `saveTime`
- 优化 `_maybe_scheduled_refresh()` 触发机制：改用百分比阈值判断（默认剩余 30% 时触发），替代固定时间窗口
- 新增 `auth_refresh_threshold` 配置项（默认 0.3，范围 0.01~0.99），可通过环境变量 `AUTH_REFRESH_THRESHOLD` 覆盖
- 保留降级路径：TTL 未知时仍使用原有时间窗口逻辑

### API 边界与收口

- 将 `/api/v1/play` 固化为唯一正式播放入口，Public / Internal / Forbidden 三层接口边界在文档与代码层同步落地。
- 完成 Public API / Internal API schema 隐藏策略：Internal API 不再出现在公开 OpenAPI 面中，WebUI service 层同步拆分为 `v1Api.ts`、`homeApi.ts`、`auth.ts`。
- 删除已被 v1 替代的旧 device wrapper 与 facade compatibility 层，旧播放入口、旧 wrapper、legacy facade 方法全部进入 Removed 清单。

### WebUI 与交互体验

- WebUI 主播放流程统一收敛到 `/api/v1/play`，歌单内点歌恢复为“统一播放入口 + playlist context”语义，不再退化为 direct_url 单曲播放。
- 播放页状态同步提速：常规轮询收紧到约 1s，操作后进入短时快轮询，时间轴本地推进更顺滑，切歌后的状态回写明显更快。
- WebUI 已脱离 `/device_list`、`/getvolume`、`/musiclist`、`/musicinfo`、`/getversion`、`/savesetting`、`/api/system/modifiysetting`、`/api/search/online` 等历史主路径依赖。

### 新增正式 v1 能力

- 新增媒体库上下文查询：`/api/v1/library/playlists`、`/api/v1/library/music-info`。
- 新增系统设置接口：`/api/v1/system/settings`、`/api/v1/system/settings/item`。
- 新增正式在线搜索接口：`/api/v1/search/online`。

### 错误模型与契约一致性

- 完成 Class B / C 以及剩余公共 v1 接口错误模型收口，`InvalidRequestError` 外部语义统一为请求级错误，Public whitelist 接口不再返回 `stage=null`。
- `player/state` 返回收紧为最小正式字段集合，前后端围绕同一最小状态模型运行。

### Internal API 收口

- 删除 `/refreshmusictag`，保留 `/api/file/cleantempdir` 作为内部维护动作。
- `/api/file/fetch_playlist_json` 被收紧为仅服务 WebUI 歌单 JSON 导入流程的 Internal API，增加 URL 与 JSON 有效性约束。

### 测试与验收

- 增加并更新接口边界、Removed 路由、设置接口、媒体库查询、搜索接口、playlist context 播放等 focused tests。
- 测试服务器完成多轮后端与 WebUI 实机验收，覆盖 schema 暴露、播放主链路、自动切歌、设置页、搜索与 Internal API 最终状态。

## v1.0.7 (2026-03-15)

### 认证恢复链稳定化

- 固化认证恢复主链：`clear_short_session -> rebuild_short_session_from_persistent_auth -> runtime_rebind -> verify`，将短会话恢复行为收敛为单一路径。
- 禁用自动 `mi_account.login("micoapi")` 作为恢复主路径，避免 Xiaomi `70016` 风控导致的恢复放大故障。
- 将 `POST /api/auth/refresh` 与 `POST /api/auth/refresh_runtime` 固化为“从磁盘重载认证状态并重建运行时”的语义，不再把云端 refresh 作为主恢复机制。
- 新增/完善分阶段观测：`miaccount_login_trace`、`auth_runtime_reload`、短会话重建状态与 passToken 轮换日志，便于定位认证恢复问题。

### 命名与接口收口

- 项目对外名称统一为 `xiaomusic-core`，README、Docker、GitHub workflow、WebUI 与部署文档同步收口到新名称。
- 配置、CLI、接口与前端语义统一到 `auth`：`auth_token_file`、`/api/auth/*`、`AuthStatus` 等成为唯一主线命名。
- 清理旧认证术语与历史命名残留，WebUI 默认只使用 `/api/auth/*`。

### 文档与发布准备

- 新增 `docs/authentication_architecture.md`，系统性说明长期态 / 短期态、自动恢复链、runtime rebind 与调试接口设计。
- 重写 `docs/spec/auth_runtime_recovery.md` 并清理主线文档中的旧接口 / 旧术语表述，使文档口径与当前实现一致。
- 调整 CI / Pages / hardened compose：主线改为 `main` 触发，hardened 部署读取 `.env`，发布链路与当前仓库命名保持一致。

### 测试与验收

- 补充认证配置、刷新运行时、debug 路由与文档命名检查的 focused 测试。
- 测试服务器完成 `xiaomusic-core` 实机验收：`/api/auth/status`、`/api/auth/refresh_runtime`、`/api/v1/play`、`/api/v1/player/state`、`/api/v1/control/volume` 与 WebUI 入口均验证通过。

### 本版本边界

- 本版本不扩展播放 API 面；playlist / queue / library / object API 继续延期。

## v1.0.6 (2026-03-08)

### API v1 收敛

- 将 v1 控制面收敛为白名单结构：`/api/v1/play`、`/api/v1/control/*`、`/api/v1/devices`、`/api/v1/system/status`、`/api/v1/player/state`、`/api/v1/resolve`。
- 统一播放入参语义为 `device_id + query`，并在 v1 响应中固定 `code/message/data/request_id` Envelope。
- 清理旧 v1 路由与兼容字段依赖（如 `play_url`、`/api/v1/stop`、`/api/v1/status`、`speaker_id`、`url`）。

### WebUI 与交互调整

- 首页恢复默认入口并拆分 v1 调试入口，减少生产页面与调试能力耦合。
- WebUI 播放态改为对齐 `/api/v1/player/state`，修复刷新后“当前播放”不同步与下一首切换状态回写问题。

### 架构修复与稳定性

- 继续完成播放链路插件化与 API 绑定收敛，来源插件与传输层职责边界更清晰。
- 修复 API 层导入循环问题并收紧 v1 播放状态契约，降低回归风险。
- 加固站点媒体（site-media）播放链路与错误映射，提升失败场景可观测性。

### 文档

- API 规范以 `docs/api/api_v1_spec.md` 为唯一正式来源。
- 清理并重组重构期文档到 `docs/dev/`，减少正式文档与开发过程文档混杂。

## v1.0.5 (2026-02-28)

### 稳定性增强

- 增强网络播放长期稳定性：新增 `ResolverCache`（live 30s / vod 300s）并透出命中统计，重复同链接播放可显著降低解析开销。
- 固化 session 状态机与观测字段：统一状态集合与迁移入口，补充 `last_transition_at`、`last_error_code`、`resolve_ms` 等排障信息。
- 增加资源治理：限制最大活跃 session（默认 3）、idle 回收（默认 120s），并完善 stop 子进程回收保险逻辑。
- 新增异常自愈保护：状态机非法跳转保护、`resolving` 超时自动失败（默认 15s）、流级失败触发 resolver cache 失效，避免坏源反复命中。

### API 与可观测性

- 统一 API 响应构造与错误语义（`success == ok`），错误码与 message 来源收敛。
- 控制面彻底收敛到 `/api/v1/*`，移除 legacy `/network_audio/play_*` compat 控制接口。
- `status/healthz` 在保持原有字段兼容前提下，新增阶段、缓存与 session 运行态观测字段。

### 修复

- 修复播放结束不自动切歌的关键竞态：认证 keepalive 重登后复用同 DID 设备实例，不再误取消正在播放会话的下一首定时器。
- 修复 API runtime provider 耦合点，降低路由间隐式依赖导致的不确定行为。
- 修复 HTTP Basic 明文校验风险：改为基于 `HTTP_AUTH_HASH` 的 bcrypt 校验，并提供哈希生成脚本。
- 修复 analytics API Secret 硬编码：改为通过环境变量 `API_SECRET` 注入。
- 修复外部二维码登录链路降级能力：新增超时、指数退避重试与结构化错误返回（含 error_id）。
- 重构超大文件布局：`online_music.py`、`js_plugin_manager.py` 拆分到 `services/providers/managers` 并保留兼容入口。

### 弃用与移除

- 从 `v1.0.6` 起移除旧版 `key/code` 链接鉴权能力（历史模式）。
- 迁移方案：使用 HTTP Basic + `HTTP_AUTH_HASH`（bcrypt）或 认证 登录态。

## v1.0.4 (2026-02-26)

### Feat

- 新增面向外部调用的稳定播放接口：`/api/v1/play_url`、`/api/v1/stop`、`/api/v1/status`、`/api/v1/test_reachability`、`/api/v1/detect_base_url`。
- 设置页新增 Base URL 自动检测与可达性测试，默认主题和 Tailwind 主题的播放入口统一走 v1 API。

### Fix

- 修复 认证 扫码登录闭环稳定性：扫码轮询增加超时兜底，状态接口透出 `last_error`，前端可直接显示失败原因。
- 修复 Base URL 自动检测边界：`localhost/loopback/0.0.0.0` 及容器环境下不再返回 Docker bridge 地址，无法可靠判断时返回 `null`。
- 修复网络音频 runtime 在不同路由重复实例化导致的端口冲突（`Errno 98: Address in use`）。
- 修复配置与 token 持久化可靠性：`setting.json`/`auth.json` 改为原子写（`tmp + fsync + os.replace`），降低并发和异常中断导致的半截 JSON 风险。
- 修复播放定时器竞态：定时器与 `play_session_id` 绑定，避免 stop/pause 后旧定时器误触发下一首。

### Refactor

- 旧播放接口改为 deprecated wrapper 并内部收敛到 `PlaybackFacade`（如 `/playurl`、`/device/stop`、`/network_audio/play_*`）。
- 网络音频命名与路径继续去 `m1` 化，统一到 `network_audio`/`playback` 语义。

### Test & Docs

- 新增并完善关键回归测试：`test_base_url_detection.py`、`test_config_atomic_write.py`、`test_token_store_atomic.py`、`test_play_session_timer.py` 等。
- 更新测试服务器回归基线与排障文档，补充 A/B/C/D 记录与 Jellyfin 播放故障说明。

## v1.0.3 (2026-02-16)

### Fix

- 修复默认主题设备播放按钮在部分场景下无响应的问题：补齐 `did` 兜底并统一设备播放调用路径
- 修复默认主题停止按钮重复语音播报：设备停止改回专用接口 `/device/stop`，避免走口令链路重复播报
- 修复默认主题与 Tailwind 主题在跨主机媒体地址场景下的播放拦截：移除对 `validHost(...)` 的播放前置阻断，确保可直接下发播放请求
- 修复网络音频 `/network_audio/stream/{sid}` 在读超时时返回 500 导致设备中断的问题：改为超时继续等待流数据
- 修复 YouTube 部分场景 `yt-dlp` 顶层缺少 `url` 导致解析失败的问题：增加 `requested_formats/formats` 的音频 URL 回退解析

### Feat

- 默认主题“播放测试”整合为单一“播放链接”入口：同一输入可处理普通链接、B 站、YouTube
- 新增统一入口接口 `POST /network_audio/play_link`，支持 `direct/proxy/network_audio` 三种模式路由
- 网络音频流对外统一为 `/network_audio/stream/{sid}`，无需额外外部端口

### Refactor

- 将临时 `m1` 包规范化为 `xiaomusic/network_audio`
- 抽取共享策略层 `xiaomusic/playback/link_strategy.py`，统一 URL 分类、规范化、代理构造与 Jellyfin 自动降级判定

## v1.0.2 (2026-02-15)

### Fix

- 修复 Jellyfin 自动降级策略在 `web_music_proxy=false` 场景下可能不生效的问题：Jellyfin URL 识别不再依赖 base_url 的字符串前缀格式（支持 http/https 差异、base path、端口校验）
- 修复 Jellyfin 直连播放 URL query 兼容性问题：改为 `urlencode` 且直连仅使用单参数 `?api_key=...`，避免小爱设备将 `&` 变为 `+` 后触发 Jellyfin 400

## v1.0.1 (2026-02-14)

### Feat

- 安全默认：默认禁用 `exec#...`，加入白名单与参数校验，并加固 `http_get` 出站请求策略
- Token 治理：支持环境变量优先，支持 `persist_token=false` 的不落盘模式
- 日志脱敏：统一对 token/Authorization/api_key 等敏感字段做 best-effort 脱敏

### Docs

- 增加 `SECURITY.md`，补充内网安全部署与迁移说明，清理文档里不安全的 `exec#` 示例

### Build

- Docker 构建改为 `npm ci`，并固定 PDM 版本/锁定依赖以提升可复现性

## v1.0.0 (2026-02-13)

### Feat

- 认证-only 登录流程：移除账号密码与 cookie 登录入口
- 新增 Jellyfin 客户端能力：在线搜索与歌单同步接口
- Jellyfin 歌单可按原始名称同步到本地播放列表

### Fix

- 修复出站请求 DNS rebinding 回归点：`exec#http_get` 统一走 `security/outbound.py` 并增加二次解析校验

- 修复 Jellyfin `.m4a` 无声播放问题，统一走可播放的 MP3 转码链路
- 优化下一首定时触发逻辑，降低播放结束后的竞态与重复触发

## v0.4.22 (2026-01-26)

### Feat

- 新增 HMusic 客户端

### Fix

- 修复播放歌曲口令问题 close #731
- 修复nodejs进程无限重启的问题 see #728

## v0.4.21 (2026-01-24)

### Feat

- 优化首页

### Fix

- 修复定时任务播放临时歌单报错问题

## v0.4.20 (2026-01-23)

### Feat

- 优化默认主题的无障碍使用
- 完善默认主题本机播放功能
- 优化默认主题界面布局
- 添加测试口令入口

## v0.4.19 (2026-01-23)

### Feat

- 默认主题支持无障碍使用

### Fix

- 修复收藏歌曲报错
- 修复 playlist相关接口报错问题

## v0.4.18 (2026-01-21)

### Feat

- 默认口令都允许唤醒
- 优化默认主题设置页面

### Fix

- 修复插件获取最后一条命令的问题
- 修复 /proxy 接口问题

## v0.4.17 (2026-01-20)

### Fix

- 支持代理 m3u8 格式链接 close #711
- 兼容旧配置 hostname 报错 close #713
- 修复下载歌曲报错 close #709
- 修复报错 close #708

## v0.4.16 (2026-01-18)

### Feat

- 新增【风花雪乐】手机APP入口
- 优化获取时长卡顿问题
- 删除怀旧主题

### Fix

- 只有一单音乐，同时不在播放列表中时更新播放列表 (#703)

## v0.4.15 (2026-01-17)

### Feat

- TTS默认值修改

## v0.4.14 (2026-01-16)

### Fix

- 修复报错 close #696

## v0.4.13 (2026-01-16)

### Feat

- 登录支持仅填 cookie #688
- 网络歌单插件功能更新 (#690)
- 编译出 arm/v7 架构的镜像

### Fix

- 修复网络歌曲 proxy 处理问题

## v0.4.12 (2026-01-15)

### Fix

- 修复启动报错

## v0.4.11 (2026-01-15)

### Fix

- 修复报错 close #684
- 修复登陆报错问题
- 修复保存报错

## v0.4.10 (2026-01-15)

### Feat

- 主页新增获取对话记录开关

### Fix

- 设置token到account，解决登陆问题 (#680)
- 把cookie到.mi.token，解决登录报错问题 (#676)
- 修复ws连接错误

## v0.4.9 (2026-01-15)

### Feat

- 新增清空临时目录接口，优化tts接口

### Fix

- 修复刷新列表问题 close #621
- 修复定时器关闭问题

### Refactor

- 修改api接口

## v0.4.8 (2026-01-13)

### Feat

- 支持配置 cookie
- 接入 edge-tts 解决文字转语音的问题 close #642

### Fix

- 修复关机慢的问题，关机改完接口 close #479
- 修复一直循环播放一首歌曲的问题 close #519

## v0.4.7 (2026-01-12)

### Feat

- 默认关闭语音口令
- 修复同一个时间不能执行多个定时任务的问题
- 打包docker镜像并上传github
- 重构播放时长获取规则 see #668

### Fix

- 修改cache目录，修复播放时长问题
- 修复异常未加载插件无法禁用bug (#666)

## v0.4.6 (2026-01-12)

### Feat

- 定时任务支持选多个歌曲组成一个歌单播放

### Fix

- 修复【启用】网络歌曲过代理后，在线歌曲播放链接被base编码两次bug (#664)
- 修复报错 #660
- 修复在线推送发出设置成循环播放回复的问题

## v0.4.5 (2026-01-10)

### Feat

- 在线播放功能优化，新增AI智能提取用户口令 (#654)

### Fix

- 修复重构后的问题
- 修复部分网络歌曲无法播放的问题
- 解决在线歌曲链接转换问题
- 修复重构引起的问题
- 修复重构后遇到的问题

## v0.4.4 (2026-01-07)

### Fix

- 修复无法关闭的问题
- 修复无法关闭的问题
- 修复关闭不了的问题
- self.log.inf缺少o

### Refactor

- lint code

## v0.4.3 (2026-01-07)

### Fix

- 定时播放报错

## v0.4.2 (2026-01-06)

### Fix

- 修复不能播放的问题

## v0.4.1 (2026-01-06)

### Fix

- 修复不能播放的问题

## v0.4.0 (2026-01-06)

### Feat

- 移除第三方设备播放功能
- 新增定时任务刷新网络歌单 #616
- add last_cmd to store latest query (#635)
- 增加musicfree插件集成功能

### Fix

- 修复 python3.14 中无法运行的问题
- 修复顺序播放上一首失效的问题
- 修复本地歌曲无法播放的问题

### Refactor

- 重构 xiaomusic.py 模块
- 重构 xiaomusic.py 模块
- 重构 xiaomusic.py 模块
- 优化日志
- 优化日志
- 重构拆分 httpserver 文件
- 重构拆分 utils 文件
- 优化日志输出
- 清理 httpserver.py 中的无效代码

## v0.3.102 (2025-12-21)

### Feat

- 支持记录每个播放列表上次播放的歌曲 close #613

## v0.3.101 (2025-12-01)

### Fix

- hostname 不允许填 127.0.0.1 和 localhost
- 修复自动填端口为0的问题
- SoundSpace随机播放模式失效 #578 (#585)
- 下线失效的统计服务 close #579

## v0.3.100 (2025-11-09)

### Feat

- soundSpace兼容移动端 (#577)

## v0.3.99 (2025-11-02)

### Feat

- 新增 SoundScape 主题
- add path aliases and base URL configuration in Vite（SoundSpace） (#569)
- SoundSpace Theme (#568)

## v0.3.98 (2025-11-02)

## v0.3.97 (2025-11-01)

### Feat

- 升级 miservice

### Fix

- 优化登录问题

## v0.3.96 (2025-10-28)

### Fix

- tts问题临时处理

## v0.3.95 (2025-10-26)

### Fix

- 修复型号M01不能播放问题

## v0.3.94 (2025-10-25)

### Fix

- 尝试修复登录问题

## v0.3.93 (2025-10-25)

### Fix

- 尝试修复登录问题

## v0.3.92 (2025-10-25)

### Fix

- 尝试解决登录失败问题

## v0.3.91 (2025-10-24)

### Feat

- 删掉没用的网页更新功能
- 获取对话记录接口修改

### Fix

- 尝试修复登录问题

## v0.3.90 (2025-10-22)

### Fix

- 修复登录问题 see #547

## v0.3.89 (2025-10-21)

### Fix

- 修复缺失库报错

## v0.3.88 (2025-09-16)

### Feat

- 新增歌单合并工具
- 兼容 X6A 型号

## v0.3.87 (2025-09-11)

### Feat

- 新增 websocket 接口获取当前播放状态

### Fix

- 修复本地播放失败问题

## v0.3.86 (2025-09-08)

### Feat

- LX音源支持http_proxy
- 支持LX歌单
- 代理播放模式使用原始地址获取歌曲时长
- 网络歌曲支持使用代理的方式播放
- 新增代理播放链接功能 see: #525

## v0.3.85 (2025-08-08)

### Fix

- 修复延迟关机按钮失效问题

## v0.3.84 (2025-08-03)

### Feat

- 下一首歌延迟播放秒数支持负数，用于解决播放下一首时会播放上一首的开头几秒的问题

### Fix

- 修复谷歌字体问题
- 文件监控: 忽略非文件创建、删除和移动事件 (#514)
- 修复中文定时关机无法识别的BUG (#510)
- 修复日志文件删除失败的问题

## v0.3.83 (2025-06-12)

### Feat

- 新增开关控制是否开始谷歌统计 see #473
- 支持b站合集和收藏下载 (#487)

### Fix

- 修复安全问题
- 修复安全问题

## v0.3.82 (2025-05-30)

### Fix

- 修复节假日文件没有打包到 docker 镜像里的问题

## v0.3.81 (2025-05-28)

### Feat

- 定时任务支持工作日和休息日 see #182

### Fix

- 动态小程序码生成接口 (#478)
- 指定日志编码,避免中文乱码 (#475)

## v0.3.80 (2025-05-18)

### Feat

- 新增 OH2 型号的支持
- 支持配置最大搜索歌曲数量 see #462

### Fix

- 修复获取在线歌曲长度 (#469)

## v0.3.79 (2025-04-29)

### Fix

- 修复型号LX05不能播放问题

## v0.3.78 (2025-04-09)

### Feat

- 优化获取时长的方式

### Fix

- 修复部分型号单曲播放功能无效的问题
- 监控文件夹仅对音乐格式生效，减少不必要的刷新 (#441)
- 修复型号X4B不能播放问题

## v0.3.77 (2025-03-13)

### Feat

- OH2P 型号支持打断说话

### Fix

- 修复首页看不到设备的问题

## v0.3.76 (2025-03-11)

### Feat

- 整理第三方播放设备的代码
- 删除歌曲口令默认关闭
- 新增删除歌曲口令 see #402
- 增加音量控制for -3thplay.html by socketio.emit (#404)
- 增加大声,音量,继续的指令,用于3thplay (#401)
- 不用再手动配置 tts command, 优先使用已知的 tts command
- 新增重新初始的定时任务 #182
- 新增定时任务用于开启和关闭拉取对话记录 #182
- 加入了遥控网页播放，用于实现电视上使用 (#395)

### Fix

- tailwind播放页面有报错，暂时禁用
- tailwind 主题问题
- 修复下载后不自动播放的问题
- 修复每次打开页面都是随机播放的问题

## v0.3.75 (2025-02-18)

### Feat

- 监测音乐文件夹变化更新歌曲列表 (#394)
- 添加正在播放页面 (#386)
- 更新tailwind主题  (#383)

### Fix

- 未开启模糊匹配播放错误问题 (#393)
- 修复tailwind主题样式问题 (#384)

## v0.3.74 (2025-01-21)

### Feat

- 新增 Tailwind 主题
- 修改设置页面文档链接

### Fix

- 修复下载歌单重命名问题

## v0.3.73 (2025-01-16)

### Fix

- 当前歌曲不在列表中时才切换列表 close #359
- 修复默认主题播放进度时间问题
- 尝试修复获取对话记录失败的问题 close #362

## v0.3.72 (2025-01-11)

### Feat

- 新增播放文字功能

### Fix

- 修复默认主题没有单曲循环的问题 see #355

## v0.3.71 (2025-01-07)

### Feat

- 支持自动填 ip 和端口

### Fix

- 搜索歌曲窗口不自动关闭 see #351
- 解决歌词信息写入失败的问题
- 修复一些小问题
- 非播放中也返回歌曲时长 see #340

## v0.3.70 (2025-01-04)

### Fix

- 尝试修复部分设备无法启动的问题
- 解决首页提示翻译英文问题
- 尝试解决 supervisor 启动报错

## v0.3.69 (2025-01-01)

### Feat

- 支持关闭获取对话记录功能

### Fix

- 尝试解决网络卡顿问题

## v0.3.68 (2024-12-31)

### Feat

- umami 脚本改为异步加载
- 支持 python3.13 版本
- 增加均衡歌曲响度（可选） (#338)

### Fix

- 修复保存设置时可能出现报错的情况

## v0.3.67 (2024-12-29)

### Feat

- 简化设置，不允许修改监听端口

### Fix

- 修复默认主题搜索问题

## v0.3.66 (2024-12-26)

### Fix

- 修复歌曲批量重命名的问题
- 修复自定义歌单删除后没刷新歌单列表
- 尝试修复更新失败问题

## v0.3.65 (2024-12-24)

### Fix

- 处理图像报错
- 修改歌单名字漏更新歌单列表
- 修复获取自定义歌单接口报错

## v0.3.64 (2024-12-22)

### Fix

- 使用自己架设的 sentry 服务，解决 Cloudflare 额度超量问题

## v0.3.63 (2024-12-22)

### Perf

- 只监控报错信息

## v0.3.62 (2024-12-21)

### Fix

- 修复首次配置时，默认主题只有一个设备的问题。
- 修复一些报错问题

## v0.3.61 (2024-12-19)

### Fix

- 尝试修复更新问题

### Refactor

- 重构更新流程

## v0.3.60 (2024-12-19)

## v0.3.59 (2024-12-19)

### Feat

- 新增更多的歌单编辑相关接口
- 一键更新功能
- 接入 sentry 平台
- 实现更新接口
- 下载完成之后修改文件权限为755 close #316

### Fix

- 解决飞牛平台报错问题

### Refactor

- 优化代码日志级别
- 更新等消息推送到客户端再重启
- 更新接口修改

## v0.3.58 (2024-12-15)

### Fix

- 尝试解决七牛设备问题
- 修复 umami 统计函数报错，解决七牛环境问题

## v0.3.57 (2024-12-14)

### Feat

- 优化批量下载工具命名和下载高码率音频
- 新增搜索播放口令用于生成临时播放列表
- 新增设置项 ignore_tag_dirs 用于忽略读取目录下的标签信息，解决挂载 alist 目录的问题
- 新主题 Material (#299)

### Fix

- 默认主题刷新时选中当前播放歌曲
- 修复当前播放列表没更新的问题
- 修复搜索时不显示保存输入框问题
- 收藏 (#301)
- 修复收藏歌曲失败的问题
- 小屏幕设备主页显示问题 (#300)

### Refactor

- 修改默认主题
- 后端也加入 umami 统计
- 新增自托管 umami 统计
- XIAOMUSIC_HOSTNAME 携带端口号友好提醒并处理 (#303)
- 修改标题
- 冲突解决错误

## v0.3.56 (2024-12-07)

### Feat

- tag 信息支持写入到歌曲文件 see #266
- 开启gzip压缩

### Fix

- 播放失败设置重试次数10次，解决设备失联后无限重试的问题
- 修复最近新增歌单问题
- 小程序码移动端布局兼容 (#293)

## v0.3.55 (2024-12-04)

### Fix

- 修复播放接口报错问题

## v0.3.54 (2024-12-04)

### Feat

- 新增最近新增歌单 close #273

### Fix

- 安卓低版本webview对audio的src为空值的报错 (#289)
- 修复M01语音播放问题，X08C X08E X8F 型号默认采用型号兼容模式 see #30

## v0.3.53 (2024-12-03)

### Fix

- 解决播放接口修改后播放失败的问题

## v0.3.52 (2024-12-03)

### Fix

- 修复播放接口参数错误的问题

## v0.3.51 (2024-12-03)

### Fix

- 修复空配置启动失败问题 close #284

## v0.3.50 (2024-12-03)

### Feat

- 修改日志文件的默认值
- 新增修改tag缓存信息的接口 close #266
- 新增专用的播放歌曲和播放歌单接口，解决默认口令提示词被修改了导致后台失效的问题
- 统计设备型号
- 页面与设置中的HOST不一致时弹窗提醒 (#281)
- 未发现小爱设备时给予提示 (#278)
- 优化设置页面提示

### Fix

- 更新 yt-dlp ，解决 B 站下载问题 close #279
- 网页播放audio获取到错误url无法播放时提醒用户 (#280)
- input标签自闭合

### Refactor

- 调整设置页面

## v0.3.49 (2024-11-28)

### Feat

- 临时文件目录支持配置 #99
- 新增单曲播放和顺序播放功能 close #277
- 设置播放类型支持配置语音提示词，定时任务支持设置播放类型

### Fix

- 修复中文数字转换函数对'十、十一'等数字的处理 (#275)

## v0.3.48 (2024-11-20)

### Feat

- 支持替换默认口令，而不是追加 close #259
- 新增自定义个歌单接口 #242

### Fix

- 锁定 PWA 应用旋转方向

## v0.3.47 (2024-11-14)

### Feat

- 支持 PWA 应用安装
- 新增模糊匹配测试用例

### Fix

- 修复 PWA 应用有密码时报错的问题
- 修复播放顺序没有按数字排序的问题 close #249

## v0.3.46 (2024-11-08)

### Feat

- 升级依赖库

### Fix

- 添加依赖库 requests

### Refactor

- 依赖库已经支持分段获取静态文件，重构代码

## v0.3.45 (2024-11-08)

### Feat

- 定时任务支持设置音量
- 播放歌单口令支持配置

### Fix

- 修复定时任务报错问题

## v0.3.44 (2024-11-01)

### Feat

- 日志时间里加上日期

### Fix

- 修复搜索失败的问题

## v0.3.43 (2024-10-30)

### Feat

- 播放列表可以删除当前歌曲(!危险操作，请在设置中心开启相关功能) (#250)
- 插件自定义口令支持获取语音输入内容 #105

### Fix

- 修复谷歌统计导致的卡顿问题
- 解决挂载网盘卡死的问题

## v0.3.42 (2024-10-24)

### Fix

- 尝试修复缺少 libtiff.so.6 文件的问题 #244
- 修复默认主题播放歌曲输入框空的情况
- 尝试修复停止后自动播放的问题

## v0.3.41 (2024-10-17)

### Feat

- 设置默认时区为东八区 closed #236

### Fix

- 修复获取标签信息报错问题
- remove_id3_tags return None if no id3 tag (#238)
- bug in del_music (#237)

## v0.3.40 (2024-10-16)

### Feat

- 默认主题的播放列表上显示歌曲数量

### Fix

- 修复播放卡顿问题（谷歌统计地址无法访问的情况）

## v0.3.39 (2024-10-15)

### Feat

- 固定的播放列表全部初始化
- 生产环境与开发环境接口分离、关于页面增加返回到主页的链接
update: 支持https页面未及时更新的问题

### Fix

- pure主题 当前设备与远程设备未正确区分的问题 (#234)
- static和doc添加basic auth (#231)

### Refactor

- 修改默认UI播放提示词 (#233)

## v0.3.38 (2024-10-14)

### Feat

- 播放状态接口返回当前播放列表 (#229)
- 新增口令收藏歌曲用来收藏当前播放的歌曲
- 默认UI搜索框动态显示 (#228)
- 文件转换逻辑延迟到读取文件的时候 see #218
- 重写播放组件，现在支持歌词显示了
- 使用 /cmdstatus 接口来判断异步任务是否完成
- 新增接口 /cmdstatus 用于查询异步任务是否执行完毕
- XMusicPlayer播放器主题优化 (#216)
- XMusicPlayer播放器主题 (#214)
- 新增 yt-dlp cookies 文件参数支持
- 新增批量下载歌曲工具
- 新增后台网站图标
- 加密音乐和图片访问链接 (#200)
- 歌曲信息中的图片改为url #190
- 新增更新提醒
- 定时任务新增刷新播放列表接口
- 后台设置名称优化
- 新增按钮刷新 tag 信息
- 新增 musicinfos 接口用于批量查询歌曲信息
- 增加 tags 缓存 (#193)
- 使用 opencc 将歌曲名转化为简体 (#192)
- 搜索的歌曲存成列表供前端显示,实现额外索引 (#188)
- 搜索多个结果，并更新“当前”播放列表 (#185)
- musicinfo接口新增musictag参数，用于返回歌曲额外信息
- 新增口令【播放列表第几个+列表名】来播放列表里的第几个 #158
- 新增定时任务功能 #182
- hostname can take protocol，域名支持 https 格式 (#181)

### Fix

- xplayer 收藏歌曲、取消收藏 (#230)
- 修复型号M01获取对话记录时间戳的问题
- 修复型号M01无法获取到对话记录的问题
- 使用小爱设备播放时组件异常的问题 (#217)
- 修复图片获取失败的问题
- 修复 yt-dlp-cookies 报错
- 修复自定义口令末尾多余逗号的情况
- 修复windows下路径问题
- 解决 L05C 无提示音问题 support MiIOService tts (#198)
- 解决歌曲信息乱码问题
- 修复搜索补全不生效的问题
- 修复默认主题没有选中上次播放列表的问题
- ffmpeg only output audio (#184)

### Refactor

- 新增清理缓存按钮
- 优化默认UI的搜索框#226 (#227)
- 修复告警
- 体验优化，音乐列表缓存 (#222)
- 修改为播放选中歌曲
- 更新静态文件

### Perf

- 对歌曲信息中的图片缩小到300 #190

## v0.3.37 (2024-09-20)

### Feat

- Pure主题更新 设置中心新增主题音乐列表样式选择、夜间模式、其他多项优化 (#180)

## v0.3.36 (2024-09-19)

### Feat

- Pure 主题更新 (#178)
- 支持配置获取对话记录间隔时间 #169
- 允许在后台设置监听端口

### Fix

- 修复开启继续播放时歌曲播放不完整问题 (#177)

## v0.3.35 (2024-09-18)

### Feat

- 允许跨域访问 #172

### Fix

- 修复 Pure 主题白屏无法打开的问题 (#176)

## v0.3.34 (2024-09-18)

### Feat

- 新增 pure 主题 vue + elementUI (#172)

### Fix

- 主页适配移动端
- 修复网页播放点击后没有关闭旧声音的问题 #166
- 修复单曲循环的情况下歌曲不在当前播放列表时失效的情况

### Refactor

- 优化代码:输入框处理抖动问题，网页播放修改实现方式 see #166

## v0.3.33 (2024-09-15)

### Feat

- 调整页面布局
- 支持继续播放 (#171)

### Fix

- #168 安全优化: 设置数据接口密码隐藏处理
- 修复谷歌统计报错问题

### Refactor

- 优化谷歌统计

## v0.3.32 (2024-09-14)

### Feat

- 新增谷歌统计
- 增加播放进度 (#160)

### Fix

- 优化audio_id查询方式 (#165)
- 播放链接接口支持复杂的链接

## v0.3.31 (2024-09-10)

### Feat

- 新增播放上一首歌曲功能 #90
- 新增所有歌曲列表
- 触屏版显示歌曲名称 (#156)

### Fix

- 修复插件示例报错 #105
- 修复当前播放歌曲没保存的问题 #90

## v0.3.30 (2024-09-07)

### Feat

- 修改设置按钮位置
- 新增网页播放接口 #138

## v0.3.29 (2024-09-06)

### Feat

- 设置页面新增接口文档入口

### Fix

- 修复网页开启秘密验证无法播歌的问题 #149

## v0.3.28 (2024-09-03)

### Feat

- 新增歌曲收藏功能 #87

### Fix

- docker下minetypes无法判断m4a

### Refactor

- ffmpeg_location 从配置里读取

## v0.3.27 (2024-09-02)

### Feat

- Add feature as requested in issue #143

### Fix

- 默认下载目录修改

### Refactor

- 处理 code review 问题'

## v0.3.26 (2024-08-17)

### Feat

- 删除网关模式

## v0.3.25 (2024-08-16)

### Feat

- 设置页面支持配置 use_music_api 选项

## v0.3.24 (2024-08-01)

### Fix

- #131 修复多设备切换时播放模式显示错误问题

## v0.3.23 (2024-08-01)

### Fix

- 修复部分文件获取不到播放时长问题
- 处理安全问题

## v0.3.22 (2024-08-01)

### Feat

- 网关模式支持配置，默认关闭

### Fix

- 继续优化延迟问题

## v0.3.21 (2024-07-30)

### Feat

- 尝试加个网关在前面处理静态文件来加速文件获取

### Fix

- 使用前置网关处理静态文件来加速，尝试解决延迟的问题
- 播放前先立即暂停之前的音乐

## v0.3.20 (2024-07-30)

### Fix

- 尝试修复延迟问题，修复播放停止不了的问题

## v0.3.19 (2024-07-30)

### Fix

- 调整配置，优化获取歌曲时长接口

## v0.3.18 (2024-07-29)

### Fix

- #135 修复获取不到播放时长时只播放3秒的问题

## v0.3.17 (2024-07-28)

### Fix

- 优化日志输出，尝试排查延迟播放的问题

## v0.3.16 (2024-07-28)

## v0.3.15 (2024-07-28)

### Fix

- 修复自定义口令重复的问题
- 修复日志输出问题
- 修复退出异常问题

## v0.3.14 (2024-07-28)

### Feat

- 优化播放延迟问题，并新增配置下一首播放的延迟秒数

## v0.3.13 (2024-07-24)

### Fix

- 解决 docker 镜像问题

## v0.3.12 (2024-07-24)

### Feat

- 优化获取文件播放时长接口，尝试解决播放延迟和操作面板卡顿的问题

## v0.3.11 (2024-07-22)

### Feat

- Add remove mp3 id3 tag function

### Fix

- #130 单曲循环的模式下，播放列表的指令不生效

### Refactor

- 优化代码

## v0.3.10 (2024-07-19)

### Feat

- 支持软连接的接口直接用os.walk即可

### Fix

- 修复软连接目录不能播放的问题
- 修复自定义语音口令设置不生效的问题

## v0.3.9 (2024-07-17)

### Feat

- #119 音乐目录支持软连接

### Fix

- 修复日志下载报错问题
- 兼容旧的setting.json文件中conf_path为空的情况
- 修复设置页面可能打不开的问题

## v0.3.8 (2024-07-16)

### Fix

- 修复播放url接口问题

## v0.3.7 (2024-07-16)

### Feat

- 播放链接按钮对应给个默认的链接用于测试
- Uvicorn 的日志信息合并到 xiaomusic 日志里显示

## v0.3.6 (2024-07-15)

### Fix

- #126 修复pip安装时主页打不开的问题

## v0.3.5 (2024-07-15)

### Fix

- #116 播放失败自动切下首歌

## v0.3.4 (2024-07-15)

### Fix

- #125 修复本地英文歌曲匹大小写字母配不到的问题

## v0.3.3 (2024-07-15)

### Fix

- 尝试修复播放卡顿问题 see #124

## v0.3.2 (2024-07-15)

### Fix

- #122 pip安装方式下，static目录找不到报错
- 版本更新时更新页面缓存

## v0.3.1 (2024-07-15)

### Fix

- 修复主页选择设备不生效的问题 see #120

## v0.3.0 (2024-07-14)

### Feat

- 建议音乐目录和配置目录分开不同目录
- 优化后台网络设置，同时支持ipv4和ipv6
- 使用fastapi替换flask,解决多线程问题
- #106 网页上显示音箱当前状态（播放中or空闲中）以及当前的播放模式
- 优化首页加载慢的问题
- 优化设置页面布局，方便配置必须项
- 优化配置界面，支持配置分组
- 支持多设备分开播放 see #65

### Fix

- #114 修复部分 mp3 文件长度识别错误
- 删除 armv6 的支持
- 修复编译问题
- 修复音乐路径设置后找不到音乐的问题
- 修复启动报错的问题
- 修复CI警告问题

## v0.2.0 (2024-07-09)

### Feat

- 触屏版可以不用设置 XIAOMUSIC_USE_MUSIC_API
- 升级依赖库
- 唤醒口令配置支持配语音词，简化自定义口令配置 see #105

## v0.1.101 (2024-07-07)

### Fix

- #81 修复播放列表时，当前歌曲不在列表没有更换歌曲的问题
- #110 修复配置加载问题

## v0.1.100 (2024-07-07)

### Fix

- 日志代码写错

## v0.1.99 (2024-07-07)

### Fix

- #81 修复播放列表没有继续播放上次播放的歌曲，并把随机播放，全部循环，单曲循环状态落地

## v0.1.98 (2024-07-07)

### Fix

- 修复多设备获取不到对话记录的问题 see #65
- #93 修复目录深度设置后导致目录下的歌曲无法加到播放列表里的问题

## v0.1.97 (2024-07-06)

### Fix

- 修复网页控制台设置页面保存报错

## v0.1.96 (2024-07-06)

### Feat

- 使用commitizen管理版本号
- 页面版本号链接到CHANGELOG页面
- 规范版本管理

## v0.1.95 (2024-07-06)

## v0.1.94 (2024-07-06)

### Feat

- 优化多设备接口执行效果，尽量做到同时执行

### Fix

- 新增参数配置强制打断小爱说话
- 修复多设备获取对话记录的问题
- 修复windows下路径分隔符被视为转移符导致音箱无法播放音乐的问题
- 修复播放链接报错
- 修复配置页面默认配置被置空的问题

## v0.1.93 (2024-07-05)

### Feat

- 访问账号密码默认为空
- 支持下载的目录与本地音乐目录分开 see #98
- 新增m4a文件格式支持
- 设置页面支持配置多设备
- 默认用空的后台账号和密码
- 支持多个设备同时播放 see #65
- 新增自定义口令功能 #105

### Fix

- 修复设置页面没成功初始化设置问题
- 修复镜像缺少文件问题
- 尝试解决插件路径问题
- 设置页面日志路径写错了
- 修复口令导致异常关闭的问题

## v0.1.92 (2024-07-04)

### Feat

- 启动参数新增 --port 配置监听端口
- 外网访问端口可独立配置
- 优化设置页面，新增更多配置项
- 首次保存设置后不需要重启容器

### Fix

- 日志文件配置的环境变量写错了

## v0.1.91 (2024-07-03)

### Fix

- 尝试解决触屏版不能播放的问题

## v0.1.90 (2024-07-02)

### Feat

- 优化触屏版播放页面显示歌曲

## v0.1.89 (2024-07-02)

### Feat

- 尝试解决触屏版无法播放的问题

### Fix

- 播放歌曲写成固定的了
- 播放歌曲时被其他指令打断后没有继续播放

## v0.1.88 (2024-07-02)

### Feat

- 日志里不要输出敏感信息
- 优化下载 ffmpeg 脚本，尝试解决 armv7 环境问题
- 优化日志输出信息
- 尝试解决触屏版无法播放的问题

### Fix

- 是否下载中判断错误导致播放无法自动重新开始播放
- 升级yt-dlp到2024.07.01
- 修复部分型号关机失败的问题

## v0.1.87 (2024-07-01)

### Fix

- 修复XIAOMUSIC_USE_MUSIC_API=true时播放不了的问题

## v0.1.86 (2024-07-01)

### Feat

- 优化 ffmpeg 安装脚本
- 新增调试工具用来调试 player_play_music 接口
- 升级依赖库 MiService

### Fix

- 尝试修复 armv7 的 ffmpeg 问题
- 尝试修复关机失败的问题
- 修复口令不能播放的问题

## v0.1.85 (2024-06-30)

### Feat

- 版本号链接到github的release页面，方便查看版本更新日志

### Fix

- 修复电台删除后没有从电台列表中删除的问题

## v0.1.84 (2024-06-30)

### Feat

- config.json 支持更多配置选项
- 新增 XIAOMUSIC_STOP_TTS_MSG 配置关机提示音

## v0.1.83 (2024-06-30)

## v0.1.82 (2024-06-30)

### Feat

- 优化指令匹配规则

## v0.1.81 (2024-06-30)

## v0.1.80 (2024-06-30)

### Fix

- #91 修复下载歌曲报错

## v0.1.79 (2024-06-29)

## v0.1.77 (2024-06-29)

### Fix

- #52 支持配置模糊匹配本地歌曲

## v0.1.76 (2024-06-28)

## v0.1.75 (2024-06-28)

## v0.1.74 (2024-06-28)

## v0.1.73 (2024-06-28)

## v0.1.72 (2024-06-28)

## v0.1.71 (2024-06-28)

### Fix

- #83

## v0.1.70 (2024-06-27)

## v0.1.69 (2024-06-26)

## v0.1.67 (2024-06-26)

## v0.1.66 (2024-06-26)

## v0.1.65 (2024-06-26)

## v0.1.64 (2024-06-26)

## v0.1.62 (2024-06-25)

## v0.1.61 (2024-06-25)

## v0.1.60 (2024-06-25)

## v0.1.58 (2024-06-25)

### Fix

- 登陆失败不阻塞启动

## v0.1.57 (2024-06-24)

## v0.1.56 (2024-06-24)

## v0.1.55 (2024-06-23)

### Fix

- #47 支持配置基础的BaseAuth登录

## v0.1.54 (2024-06-23)

### Fix

- #76 新增XIAOMUSIC_MUSIC_PATH_DEPTH配置生成播放列表的目录深度，默认10
- #74 配置目录可以和下载目录分开配置, 新增XIAOMUSIC_CONF_PATH用来设置配置目录，不配置时使用下载目录

## v0.1.53 (2024-06-23)

## v0.1.52 (2024-06-21)

## v0.1.51 (2024-06-20)

## v0.1.49 (2024-06-20)

## v0.1.48 (2024-06-16)

## v0.1.47 (2024-06-16)

## v0.1.46 (2024-06-15)

## v0.1.45 (2024-06-15)

## v0.1.44 (2024-06-14)

## v0.1.43 (2024-06-14)

## v0.1.41 (2024-06-14)

## v0.1.40 (2024-06-12)

## v0.1.39 (2024-06-12)

## v0.1.38 (2024-06-12)

### Fix

- #70 下一首歌曲不存在时从播放列表中删除并继续找下一首

## v0.1.37 (2024-06-04)

## v0.1.36 (2024-05-30)

## v0.1.35 (2024-05-30)

### Fix

- #67 没配置did时也允许启动 http 服务

## v0.1.34 (2024-05-19)

## v0.1.33 (2024-05-19)

### Fix

- #50 新增配置页面
- #62

## v0.1.32 (2024-05-17)

## v0.1.31 (2024-05-16)

## v0.1.30 (2024-05-16)

### Fix

- 控制台显示版本号 #59

## v0.1.29 (2024-05-16)

### Fix

- #57 #55

## v0.1.28 (2024-05-16)

## v0.1.27 (2024-05-16)

## v0.1.26 (2024-05-08)

## v0.1.25 (2024-05-06)

## v0.1.24 (2024-04-30)

## v0.1.23 (2024-04-30)

## v0.1.22 (2024-04-30)

## v0.1.21 (2024-04-08)

## v0.1.20 (2024-04-08)

## v0.1.19 (2024-04-04)

## v0.1.18 (2024-02-24)

## v0.1.16 (2024-02-24)

## v0.1.15 (2024-02-03)

## v0.1.14 (2024-02-03)

## v0.1.13 (2024-02-02)

## v0.1.12 (2024-01-30)

### Fix

- set volume failed

## v0.1.11 (2024-01-29)

## v0.1.10 (2024-01-29)

## v0.1.9 (2024-01-28)

### Fix

- arg1 漏修改

## v0.1.8 (2024-01-28)

### Fix

- http server listen host

## v0.1.7 (2024-01-28)

## v0.1.6 (2024-01-28)

## v0.1.5 (2024-01-27)

## v0.1.4 (2024-01-27)

### Fix

- error when play next

## v0.1.3 (2023-10-15)

## v0.1.2 (2023-10-15)

## v0.1.1 (2023-10-14)
