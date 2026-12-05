# 单房间弹幕桥接协议

当平台提供弹幕 SDK 时，可以把该 SDK 装在独立的本地进程里，再以 `--chat bridge` 接入 GameCast。每个会话支持一个桥接房间，也可以同时启用原生 Twitch、YouTube 评论源。推流地址仍通过 `--stream-env` 设置。直播授权、房间选择、消息发送权限、平台限流和重连由桥接程序管理。

## 启动

`GAMECAST_CHAT_BRIDGE` 指向你信任的可执行文件的绝对路径，可包含空格。该文件直接启动并继承宿主环境。脚本需设置可执行权限并提供解释器首行。可在脚本或启动前的环境变量中配置房间和凭证。程序启动后界面显示 ready，平台登录状态应由适配器自行监测。适配器提前结束会显示连接错误。退出游戏时 GameCast 会关闭管道并结束该进程组。

## 消息格式

标准输出用于发往 GameCast 的 UTF-8 JSON，每行一条，以换行结尾，写完立即 flush。三个字段均为非空字符串。id 使用平台提供的消息 ID，最多 256 个可打印字符。author 和 text 会分别截取前 64 和 500 个字符。单行超过 8192 字节、JSON 无效或字段错误的记录会跳过。桥接程序应过滤自己账号的消息。日志请由桥接程序写入自己的日志文件。

```json
{"id":"msg-42","author":"观众小林","text":"现在得了几分？"}
```

GameCast 启用 `--reply` 并接受该条回复后会向标准输入写入一行 JSON。id 指向被回复的原消息，author 为其作者。桥接程序按平台 SDK 的接口发送 text。协议没有投递确认，桥接程序需自行记录平台返回的投递结果。

```json
{"id":"msg-42","author":"观众小林","text":"这一局已经拿到 3 分。"}
```

## 本地回环示例

下列脚本发送一次模拟评论，把收到的回复写到指定的本地文件。将脚本保存为 `/tmp/gamecast-demo-bridge.py`。

```python
#!/usr/bin/env python3
import json
import os
import sys

print(json.dumps({"id": "demo-1", "author": "小林", "text": "几分了？"}), flush=True)
for line in sys.stdin:
    reply = json.loads(line)
    with open(os.environ["DEMO_REPLY_FILE"], "a", encoding="utf-8") as output:
        print(json.dumps(reply, ensure_ascii=False), file=output)
```

在仓库根目录运行以下命令。输出文件中应出现 id 为 demo-1 的回复。

```sh
chmod +x /tmp/gamecast-demo-bridge.py
export GAMECAST_CHAT_BRIDGE=/tmp/gamecast-demo-bridge.py
export DEMO_REPLY_FILE="$(mktemp)"
python3 -m gamecast play --demo-rules --chat bridge --reply --ticks 24 --fps 8
cat "$DEMO_REPLY_FILE"
```
