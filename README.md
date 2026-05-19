# feishu-claude-bridge：飞书 ↔ Claude Code 双向桥接

通过飞书聊天框直接与 Claude Code 对话。发消息、传文件、下命令——Claude 在本地处理并自动回复，让飞书变成你的 AI 编程助手遥控器。

## 功能概览

| 功能 | 说明 |
|------|------|
| **飞书 ↔ Claude 实时对话** | 飞书发消息，Claude Code 处理并自动回复 |
| **文件互传** | 飞书发文件给 Claude 分析；Claude 生成的文件自动发回飞书 |
| **WebSocket 长连接** | 无需公网 IP / ngrok，开箱即用（基于飞书 v2 事件体系） |
| **斜杠命令** | `/clear` `/help` `/status` `/model` `/resume` `/file` `/workdir` `/users` `/stats` |
| **多用户隔离** | 按 chat_id 隔离 session、workdir、文件存储 |
| **三级权限** | 允许用户 / 管理员 / 屏蔽用户 |
| **群聊支持** | @机器人才响应，避免干扰 |
| **双 API 后端** | REST 后端（默认）+ lark-cli 后端（可选，基于飞书官方 CLI） |
| **Session 冲突自动恢复** | 重启 bridge 自动检测并处理 Claude session 冲突 |
| **WebSearch 联网** | Claude 可搜索网页获取实时信息 |

## 架构

```
┌──────────────────────────────────────────────────────────┐
│                      你的电脑                              │
│                                                          │
│  Claude Code  ←── subprocess ──┐                        │
│  (持久化 stream-json 会话)       │                        │
│                                 ↓                        │
│                          feishu-bridge                   │
│                        (Python thin relay)               │
│                                 │                        │
│                    ┌────────────┴────────────┐           │
│                    ↓                         ↓           │
│              REST 后端                 lark-cli 后端     │
│           (httpx, 默认)            (官方 CLI, 可选)      │
│                    │                         │           │
│                    └────────────┬────────────┘           │
│                                 ↓                        │
│                         飞书开放 API                      │
│                    (WebSocket 长连接收消息)                │
├──────────────────────────────────────────────────────────┤
│                     飞书机器人                             │
├──────────────────────────────────────────────────────────┤
│                  飞书用户 (手机/PC)                         │
└──────────────────────────────────────────────────────────┘
```

## 快速开始

### 1. 环境要求

- **Python 3.10+**
- **[Claude Code](https://docs.anthropic.com/claude-code)** CLI（`claude` 命令可用）
- **飞书应用凭证**（App ID + App Secret）
- **lark-oapi**（WebSocket 长连接，无需公网 URL）

### 2. 安装

```bash
git clone https://github.com/ZhouJoer/feishu-claude-bridge.git
cd feishu-claude-bridge

pip install -r requirements.txt
pip install lark-oapi          # WebSocket 长连接（必需）
```

### 3. 配置

```bash
cp config.yaml.example config.yaml
```

编辑 `config.yaml`，填入你的飞书应用凭证：

```yaml
feishu:
  app_id: "cli_xxxxxxxxxxxxxxx"
  app_secret: "xxxxxxxxxxxxxxxxxxxxxxxxxxxx"

permissions:
  allowed_users:
    - "ou_xxxxxxxxxxxxx"    # 你的飞书 open_id
  admin_users:
    - "ou_xxxxxxxxxxxxx"
```

> **获取 open_id**：运行 `python capture_openid.py`，然后给机器人发一条消息即可捕获。

### 4. 飞书开放平台配置

1. 创建**企业自建应用**，开通机器人功能
2. 权限添加：`im:message:receive_as_bot`、`im:message:send_as_bot`、`im:chat:readonly`
3. **事件订阅**：订阅 `im.message.receive_v1` 事件
4. **无需配置回调地址**（WebSocket 长连接模式不需要）
5. 发布应用并审批通过

### 5. 运行

```bash
python run.py
```

看到 `Long connection (WebSocket) established` 后，在飞书给机器人发消息即可。

## 可用命令

| 命令 | 说明 |
|------|------|
| 直接发消息 | 与 Claude 对话，自动保持上下文 |
| `/help` | 查看帮助信息 |
| `/clear` | 清除上下文，开始全新会话 |
| `/status` | 查看当前会话状态（模型、消息数、超时） |
| `/model <sonnet\|opus\|haiku>` | 切换 Claude 模型 |
| `/resume [id]` | 查看或切换到历史会话 |
| `/file <文件名>` | 索要 Claude 生成的文件 |
| `/workdir [路径]` | 查看/切换工作目录 |
| `/users` | (管理员) 查看所有活跃会话 |
| `/stats` | (管理员) 查看使用统计 |

## 配置参考

```yaml
# ── 运行模式 ──
mode: "relay"            # relay | webhook | longconn
api_backend: "rest"      # auto | lark-cli | rest（推荐 rest）

# ── 飞书凭证 ──
feishu:
  app_id: "cli_xxx"
  app_secret: "xxx"

# ── Claude CLI ──
claude_cli:
  binary: "claude"
  model: ""                     # 空 = Claude 默认模型
  timeout: 300                  # 每次调用超时(秒)
  max_turns: 50                 # --max-turns
  max_concurrent: 5             # 最大并发 Claude 进程
  workdir_base: "C:/feishu-bridge-data/workdirs"  # 非云盘路径
  shared_workdir: false
  extra_args:
    - "--allowedTools"
    - "Read,Write,Edit,Glob,Grep,WebSearch,WebFetch,Bash"
    - "--max-turns"
    - "50"
    - "--dangerously-skip-permissions"  # subprocess 模式必需

# ── 会话 ──
session:
  timeout: 1800                 # 无操作超时(秒)
  cleanup_on_clear: true
  cleanup_on_shutdown: false
  file_max_age_hours: 24

# ── 权限 ──
permissions:
  allowed_users: []             # 允许的 open_id，空=所有人
  admin_users: []
  blocked_users: []
  group_chat_require_mention: true
  welcome_new_user: true

# ── Lark CLI（可选，api_backend=lark-cli 时使用）──
lark_cli:
  binary: "lark-cli"
  profile: ""
  timeout: 60
```

## 开发

```bash
# 运行测试（47 个）
pip install pytest
python -m pytest tests/ -v
```

## 未来规划

### 1. 安装飞书 Skills（让 Claude 更懂飞书 API）

feishu-cli 内置了 26+ 个飞书领域的 AI Agent Skills（`SKILL.md`），安装后 Claude 能自主调用飞书 API：

```bash
# 安装 feishu-cli
npm install -g @larksuite/cli

# Claude Code 中加载飞书 skills
claude mcp add feishu -- lark-cli skills
```

加载后 Claude 可以直接：
- 查日历、创建会议（`lark-cli calendar`）
- 搜索通讯录（`lark-cli contact`）
- 创建/编辑飞书文档（`lark-cli doc`）
- 管理审批、任务（`lark-cli approval` / `lark-cli task`）

### 2. Claude Code Channels 飞书插件

Claude Code 2026 年 3 月推出 Channels 功能，允许通过 MCP 插件将外部消息（Telegram/Discord/飞书）推送到 Claude Code 会话中。可构建飞书 Channel Plugin，实现更原生的集成。

参考：[Claude Code Channels 文档](https://code.claude.com/docs/en/channels) | 社区已有的 [feishu-channel MCP](https://lobehub.com/mcp/lhhhhappy-feishu-channel)

### 3. 多 Profile 支持

lark-cli 支持多 profile，可让一个 bridge 实例服务多个飞书组织（通过 `/profile` 命令切换）。

### 4. 事件驱动通知

利用飞书事件体系实现 `/watch calendar`、`/watch approval` 等主动推送功能。

## License

MIT
