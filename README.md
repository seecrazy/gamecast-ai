# GameCast AI · 自主游戏主播

指定一个内置游戏，主播会启动对局、自主选择动作并解说。默认只在本机运行。通过同一个入口可以录制节目、同时推送到多个直播间、查看评论和自动回复。

## 本机试玩

在仓库根目录使用 Python 3.9 或更高版本。终端试玩仅依赖标准库。

```sh
python3 -m gamecast list
python3 -m gamecast play --game snake
python3 -m gamecast play --game maze --ticks 100
```

按 Ctrl+C 停止。媒体输出需要 PATH 中可执行的 FFmpeg。平台凭据通过环境变量传入。各阶段的实施记录见 [进度](docs/PROGRESS.md)、[设计](docs/DESIGN.md) 与 [交接](docs/HANDOFF.md)。

在终端中可看到棋盘、局数、得分和最近评论。贪吃蛇会比较可用空间和通往食物的距离，迷宫玩家会搜索到出口的最短路线。向终端输入一行文字并回车，即可模拟观众提问。管道运行时输出逐行日志：

```sh
echo '主播，现在多少分？' | python3 -m gamecast play --game snake --ticks 12
python3 -m gamecast play --game maze --speak
```

## 录制与多平台开播

支持 macOS 和 Linux。录制和推流需要含 libx264、AAC 的 FFmpeg，以及 macOS 的 say 中文语音 Tingting 或 Linux 的 eSpeak 中文语音。可将 `--speak` 用于本机监听。节目编码为 640×360、30 fps 的 H.264 和 48 kHz 单声道 AAC；`--fps` 控制游戏每秒推进多少步。

```sh
python3 -m gamecast play --game snake --ticks 120 --record recordings/snake.mp4
ffplay recordings/snake.mp4
```

在每个平台的主播后台创建直播，获取该场次允许使用的 RTMP(S) 服务器地址和串流密钥。按平台说明将它们组合为完整地址，分别存入环境变量。以下为 zsh 中的双平台示例，输入不会回显：

```zsh
read -rs 'ROOM_A?第一个直播间的完整推流地址：' && export ROOM_A
read -rs 'ROOM_B?第二个直播间的完整推流地址：' && export ROOM_B
python3 -m gamecast play --game maze --stream-env ROOM_A --stream-env ROOM_B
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
python3 -m gamecast play --game snake --chat twitch --chat youtube
python3 -m gamecast play --game snake --stream-env ROOM_A --chat twitch --reply
```

对于其他平台，可使用本机受信任的 SDK 进程，通过双向 JSON Lines 收评与回发。协议、配置和可运行示例见 [弹幕桥接指南](docs/BRIDGE.md)。

第一条命令只读两个直播间的评论。第二条会将生成的回答排入 Twitch 发送队列。每个平台最多每三秒接受一条回复，繁忙时会跳过部分评论。YouTube 从加入后的新消息开始；令牌失效或配额错误会显示在状态行。重新授权后重启会话。协议和授权详见 [Twitch IRC](https://dev.twitch.tv/docs/chat/irc/)、[YouTube 消息列表](https://developers.google.com/youtube/data/reference/rest/v3/liveChatMessages/list) 和 [YouTube 发言](https://developers.google.com/youtube/data/reference/rest/v3/liveChatMessages/insert)。

## 解说方式

默认主播按游戏事件解说，可回答游戏名、局数、比分和走法。若本机已经运行 Ollama 并安装了中文模型，可以启用生成式解说：

```sh
python3 -m gamecast play --game maze --model YOUR_LOCAL_MODEL --speak
```

模型接收游戏事实和需要回复的评论，通过回环地址调用。模型出错时自动使用内置解说。游戏决策由可复现的搜索策略完成。语音正在播放时可能跳过新的解说，以免音轨持续堆积。[Ollama Chat API](https://docs.ollama.com/api/chat)

## 开发验证

```sh
python3 -m unittest discover -s tests -v
```

开发交班见 [HANDOFF](docs/HANDOFF.md)。真实平台开播需要直播账号，已验证的环境和范围见 [测试记录](docs/TESTING.md)。
