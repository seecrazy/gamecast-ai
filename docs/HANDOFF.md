# 开发交接

## 运行入口

从仓库根目录运行 `python3 -m gamecast list`，或运行 `python3 -m gamecast play --game maze --speak` 现场试玩。主入口负责解析模式和环境变量；会话在退出时统一关闭已开启的资源。完整平台配置见 [README](../README.md)。

| 责任 | 文件 | 接手时注意 |
| --- | --- | --- |
| CLI 与会话 | gamecast/__main__.py、session.py | 游戏状态、评论和语言输出在每个游戏时钟汇合。终端重绘仅对交互终端启用 |
| 自主玩家 | gamecast/game.py、maze.py | 两款游戏均用种子生成可重现的局面。Snake 的 score 为本局食物数，Maze 的 score 为累计过关数 |
| 解说和本机扬声器 | gamecast/host.py、speaker.py | 内置文本按事件生成，可选本机 Ollama。模型在后台运行，不参与游戏操作 |
| 节目输出 | gamecast/media.py | 从同一步的棋盘和音轨生成媒体；改动后复测录像、双路推流和断线收尾 |
| 平台评论 | gamecast/chat.py、bridge.py | 每个平台分别读消息、限频和回发。跨平台评审需验证房间隔离、身份、去重和令牌错误时的行为 |
| 回归和验收 | tests/、docs/TESTING.md | 运行标准库 unittest，按测试记录区分真实媒体、模拟 API 与真实账号 |

## 平台联调交班

用目标平台的测试频道准备完整推流地址、频道 ID 和具备所需权限的访问令牌。先用播放器核对观众侧画面和语音，再从第二个账号发一句询问比分的评论。先检查只读显示，再开启 `--reply` 并核对原频道实际收到的回答。CLI 的回复入队状态早于远端确认送达。用进程环境或账号自己的密钥管理方式传递凭据。

额外平台可复用 RTMP(S) 输出，用 [JSON Lines 桥接](BRIDGE.md) 对接平台提供的评论 SDK。现有游戏依赖可访问的网格状态；桌面游戏需要单独编写启动、观察、操作和画面采集适配器。当前实现不提供通用桌面游戏控制。

独立角色分别为 design（设计）、develop 和 chatdev（开发）、review（评审）、test（测试）；主 agent 维护集成、运行入口与交付文档。各阶段进展见 [PROGRESS](PROGRESS.md)。

本次交班的回归基线为 16 项测试全部通过。评审修复与独立复核分别见 [评审记录](REVIEW.md) 和 [测试记录](TESTING.md)。媒体输出按目的地分别编码，第二个平台的故障测试可复用关闭的回环端口。
