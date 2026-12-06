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

## 视觉模型改版交班

`play` 默认运行 `gamecast/live.py` 的视觉会话。内置游戏通过 `controls.py` 提供 PNG 画面和按游戏声明的控制能力，桌面从 `desktop.py` 进入 Swift ScreenCaptureKit 及针对进程的键鼠输入。正常视觉模式在模型不可用时停止动作；旧规则演示只能显式使用 `--demo-rules`。

`player.py` 负责发送图片、当前授权动作、目标、人格、近期结果、弹幕与本场记忆，收到完整合法 JSON 才让会话安排操作。macOS 每轮至多执行一个动作，输入前在原生层再核验游戏窗口身份与前台焦点。以 `python3 -m gamecast desktop-check` 诊断权限，实际游戏验收需指定窗口并观察鼠标或按键是否令下一帧改变。可按 README 使用首次已运行的本地或远程视觉服务。临时模型文件和测试录像保留在 Git 工作区外或忽略目录中。

桌面适配的当前限制包括单窗口、单键、不含游戏原声，以及需要按游戏检验模型延迟和合成输入兼容性。外部平台均按各自授权进行观众端联调。

## 控制台和 Windows 交班

在仓库根目录运行 `python -m gamecast web`。控制台端口默认为 8765，可用 `--port` 修改。前端位于 `gamecast/web/`，无需构建。控制器在 `gamecast/console.py`，控制动作下发给与 CLI 共用的 `gamecast/live.py`。录制启用后会生成唯一文件名，停止后由控制器提供下载。

Windows 安装 `requirements-windows.txt` 后可选择窗口化的游戏 `.exe`。桌面适配器操作以焦点、窗口句柄、进程身份和客户区几何为约束。媒体模块在各平台以相同双回环链路送入 FFmpeg。Windows 真机接手时优先核对启动、初始截图、客户区坐标、鼠标和按键释放，再复测 PowerShell 语音及录制。当前 macOS 验收覆盖浏览器/模型联动、媒体与状态机，Windows 原生调用在测试中使用替身。

## 免费预置游戏交班

`gamecast/settings.py` 维护目录与游戏目标，CLI 和控制台共享这份配置。新增验收游戏沿用 `gamecast/preset_games.py` 中的图像与动作接口。回合街机和物理模拟位于 `motion_games.py`，解谜、记忆和资源分配位于 `puzzle_games.py`。在控制适配器登记构造器，再在共享目录设置显示名称、玩法和分组。对视觉模式验证先比较模型请求中的两帧，再确认操作日志中的游戏反馈。固定种子能复现局面。媒体录制和弹幕使用同一个正常会话入口。

## 贪吃蛇观察模式

CLI 参数 `--snake-input board|pixels` 和控制台同名配置传给会话。在 `board` 下，`controls.py` 提供同帧的原始坐标和得分，`player.py` 同时发送 PNG 和公开棋盘读数。`pixels` 保留只看画面和既有操作反馈的验收入口。动作协议在贪吃蛇每轮要求一个键。手动状态与旧规则演示分开，终局不再消费方向键自动开新局。
