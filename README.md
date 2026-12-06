# GameCast AI · 视觉模型游戏主播

GameCast 启动指定游戏，以截图作为视觉语言模型的输入。模型根据当前画面、近期动作、目标和弹幕决定单步操作，也生成中文解说和回评。动作通过游戏的方向键或桌面窗口的键鼠入口执行；下一轮送入操作后的画面。模型出错时暂停动作，连续失败后结束会话。

## 在浏览器管理游戏

控制台运行在要运行游戏的电脑上。Windows 用 PowerShell，macOS 和 Linux 用终端，在仓库根目录执行：

```powershell
py -3 -m gamecast web
```

```sh
python3 -m gamecast web
```

浏览器打开 `http://127.0.0.1:8765`。依次填写模型接口类型、模型名和地址，选择游戏后点击「开始游戏」。可在同页查看游戏画面、解说和操作日志，也可以模拟观众评论。点击「停止」会结束 AI 会话；更改目标后点击「换游戏」，后台会先关闭上一场，再启动下一场。桌面应用可继续保留在系统里。

地址为空时，Ollama 使用本机 11434 端口，OpenAI-compatible 使用本机 8080 端口。需要认证时可在网页输入密钥，也可启动前从环境变量传入。网页录入的密钥保存在当前控制台进程内存中。直播面板填写推流环境变量名并选择弹幕来源，浏览器不需要接触直播密钥。控制台只通过当前主机的回环接口访问。

## 先跑一场本地视觉游戏

需要 Python 3.9+ 和一个已运行的视觉模型服务。以下示例使用安装 Ollama 后可下载的 Qwen2.5-VL 3B。服务通常由 Ollama 应用启动，也可用 `ollama serve` 单独启动。

```sh
ollama pull qwen2.5vl:3b
python3 -m gamecast play --game maze --model qwen2.5vl:3b --ticks 10 --speak
```

视觉模式的 `--ticks` 计算有效模型决策轮数。输入一行评论并回车，可观察主播结合画面的回复。若只想离线检查媒体和弹幕，可运行 `python3 -m gamecast play --game snake --demo-rules --ticks 16`。[Ollama 视觉接口](https://docs.ollama.com/capabilities/vision) · [Qwen2.5-VL 模型](https://ollama.com/library/qwen2.5vl)

## 免费预置游戏

这十款游戏随项目提供，Windows、macOS 和 Linux 使用同一内置实现。可在网页的「游戏」菜单中按类型选择，也可用 `python3 -m gamecast list` 查看 ID。它们不需要安装额外的游戏客户端，视觉模式需要一个可用的模型服务。

| 游戏 | ID | 测试内容 |
| --- | --- | --- |
| 贪吃蛇 | `snake` | 看图避障、方向键与计分 |
| 迷宫寻路 | `maze` | 空间判断、连续移动与出口 |
| 信标接力 | `relay` | 通过方向键移动到信标 |
| 星标点击 | `orbit` | 看图定位并发送鼠标点击 |
| 数字中继 | `switchboard` | 识别画面中的数字并选择对应按键 |
| 陨石走廊 | `drift` | 街机躲避，观察障碍并切换轨道 |
| 月面缓降 | `lander` | 物理模拟，控制下降速度与燃料 |
| 线路拼图 | `circuit` | 空间拼图，旋转线路块接通两端 |
| 回声序列 | `echo` | 短时记忆，隐藏提示后复述数字 |
| 节水花园 | `garden` | 资源策略，有限水量分配 |

例如，用 `python3 -m gamecast play --game orbit --model qwen2.5vl:3b --ticks 6` 测鼠标操作。换成 `relay` 或 `switchboard` 可对比同一模型的方向键和数字识别。也可以用 `echo` 测试模型能否在画面变化后记住序列，用 `lander` 测试多步控制。陨石和着陆都按输入推进，以便高延迟模型稳定取得下一帧。网页上选择不同游戏后用「切换游戏」继续测。

## 对比贪吃蛇的观察方式

网页选择贪吃蛇后，可选「截图 + 棋盘坐标」或「仅截图」。默认给模型当前帧和同一棋盘的坐标事实，包括蛇头、蛇身和食物位置。每轮方向仍由模型选择。纯视觉模式只提交截图和既有动作反馈，可用来检查模型从图像识别格子的能力。

```sh
python3 -m gamecast play --game snake --model qwen2.5vl:7b --seed 114 --ticks 6 --snake-input board
python3 -m gamecast play --game snake --model qwen2.5vl:7b --seed 114 --ticks 6 --snake-input pixels
```

一条方向键执行一步，直接撞墙或撞到蛇身会结束这局。原地反向键会被拒绝。蛇头上的眼睛标出朝向，终局画面显示空格提示。限步运行结束时会列出吃食、最高分、碰撞与重开次数。同一种子和步数有助于比较，模型结果可能随推理设置变化。

## 指定桌面游戏

| 主机 | 可选游戏 | 准备 |
| --- | --- | --- |
| Windows 10/11 | 窗口化 `.exe` 和内置游戏 | Windows 10 1607 以上、可交互登录的桌面、Python 和 Pillow |
| macOS 14+ | `.app` 和内置游戏 | Apple Command Line Tools、屏幕录制及辅助功能权限 |
| Linux | 内置游戏 | Python 和浏览器 |

Windows PowerShell 中运行：

```powershell
py -3 -m pip install -r requirements-windows.txt
py -3 -m gamecast desktop-check
py -3 -m gamecast web
```

在网页里选「桌面游戏」，填写实际游戏程序的完整路径，例如 `C:\Games\Example.exe`。也可以使用 CLI：

```powershell
py -3 -m gamecast play --app "C:\Games\Example.exe" --model qwen2.5vl:3b --goal "开始单人模式"
```

macOS 上用 `python3 -m gamecast desktop-check` 查看助手路径和权限状态。授权终端或显示的助手后，在网页填游戏的 `.app` 路径，例如 `/Applications/你的游戏.app`。

可填写窗口标题以匹配启动后的窗口。切到浏览器时，AI 会暂停桌面输入；返回原游戏窗口后恢复。移动或缩放绑定窗口、游戏退出，都需要重新开始。Windows 使用窗口截图和定向消息输入，适合接受这些消息的窗口化游戏。使用 Raw Input、DirectInput、手柄、受保护窗口或多进程启动器的游戏需要单独适配与验证。节目音轨目前使用主播语音，游戏原声尚未接入。[Pillow 窗口截图](https://pillow.readthedocs.io/en/stable/reference/ImageGrab.html) · [Win32 输入消息](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-postmessagew)

## 模型、主持人格与会话记忆

```sh
python3 -m gamecast play --game snake --backend openai \
  --model YOUR_VISION_MODEL --model-url http://127.0.0.1:8080/v1 \
  --persona '我是阿岚，轻松简短，遇到失误会讲清原因。' \
  --record recordings/vision.mp4
```

`--backend openai` 使用支持图片消息的 Chat Completions 服务，例如本机 llama.cpp。可用 `GAMECAST_MODEL`、`GAMECAST_MODEL_URL` 设置模型和地址。需要认证时将令牌写入进程环境变量 `GAMECAST_MODEL_API_KEY`。远程端点须使用 HTTPS，截图和与当局相关的评论将发给该端点。本地 Ollama 的默认地址是 `http://127.0.0.1:11434`。主播会在会话内保留有限动作历史和模型生成的进度记忆，退出后清空。桌面模式用 `--action-ttl` 约束观察到执行的最长延迟。[llama.cpp 多模态接口](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md)

## 录制与多平台开播

录制和推流需要在 PATH 中安装支持 libx264、AAC 和 RTMP(S) 的 FFmpeg。Windows 使用内置 Windows PowerShell 的 System.Speech，可安装中文系统语音。macOS 使用 say 的 Tingting，Linux 使用 eSpeak 中文语音。网页可勾选保存录像或本机播放解说。节目编码为 640×360、30 fps 的 H.264 和 48 kHz 单声道 AAC。CLI 的 `--fps` 控制游戏画面采样节拍。[FFmpeg 的 Windows 构建](https://ffmpeg.org/download.html#build-windows)

```sh
python3 -m gamecast play --game snake --model qwen2.5vl:3b --ticks 10 --record recordings/snake.mp4
ffplay recordings/snake.mp4
```

在每个平台的主播后台创建直播，获取该场次允许使用的 RTMP(S) 服务器地址和串流密钥。按平台说明将它们组合为完整地址，分别存入环境变量。以下为 zsh 中的双平台示例，输入不会回显：

```zsh
read -rs 'ROOM_A?第一个直播间的完整推流地址：' && export ROOM_A
read -rs 'ROOM_B?第二个直播间的完整推流地址：' && export ROOM_B
python3 -m gamecast play --game maze --model qwen2.5vl:3b --stream-env ROOM_A --stream-env ROOM_B
```

可在同一条命令中增加 `--record recordings/live.mp4`，文件名须尚未使用。每个目的地独立编码，单路输出失败会按序号报告，其余直播间和录像可继续。所有音视频输出均失败时程序会返回错误。完整地址会传给本机编码器，避免在共享主机公开进程参数。开播后从观众端确认画面和声音，再启用平台回评。

## 查看评论与自动回复

| 来源 | 视频入口 | 评论接入 | 准备 |
| --- | --- | --- | --- |
| 本机 | 终端 / MP4 | 默认启用 stdin，一行一条，回复显示在终端 | 无账号要求 |
| Twitch | 主播后台提供的推流地址 | TLS IRC，支持收发 | `TWITCH_CHANNEL`、`TWITCH_NICK`、`TWITCH_TOKEN`，用户令牌需具备相应的 chat:read / chat:edit 权限 |
| YouTube Live | 直播控制室提供的推流地址 | Data API v3，支持收发 | `YOUTUBE_LIVE_CHAT_ID` 为该场直播的 activeLiveChatId，`YOUTUBE_ACCESS_TOKEN` 为 OAuth 访问令牌，回发可使用 youtube.force-ssl 范围 |
| 其他提供兼容 RTMP(S) 入口的平台 | 使用该账号获准的完整地址 | 通过单房间 JSON Lines 桥接该平台的 SDK | 按平台的直播权限与编码要求验证 |

```sh
python3 -m gamecast play --game snake --model qwen2.5vl:3b --chat twitch --chat youtube
python3 -m gamecast play --game snake --model qwen2.5vl:3b --stream-env ROOM_A --chat twitch --reply
```

对于其他平台，可使用本机受信任的 SDK 进程，通过双向 JSON Lines 收评与回发。协议、配置和可运行示例见 [弹幕桥接指南](docs/BRIDGE.md)。

第一条命令只读两个直播间的评论。第二条会将生成的回答排入 Twitch 发送队列。每个平台最多每三秒接受一条回复，繁忙时会跳过部分评论。YouTube 从加入后的新消息开始；令牌失效或配额错误会显示在状态行。重新授权后重启会话。协议和授权详见 [Twitch IRC](https://dev.twitch.tv/docs/chat/irc/)、[YouTube 消息列表](https://developers.google.com/youtube/data/reference/rest/v3/liveChatMessages/list) 和 [YouTube 发言](https://developers.google.com/youtube/data/reference/rest/v3/liveChatMessages/insert)。

## 开发验证

```sh
python3 -m unittest discover -s tests -v
```

架构、交班与验收资料见 [设计](docs/DESIGN.md)、[进度](docs/PROGRESS.md)、[交接](docs/HANDOFF.md)、[独立评审](docs/REVIEW.md) 和 [测试记录](docs/TESTING.md)。
