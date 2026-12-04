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
