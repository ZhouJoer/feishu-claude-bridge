# feishu-bridge 完整连接指南

本文档带你从零开始完成飞书应用创建、配置、部署到实际连接的全过程。

---

## 第一步：确认本地环境

打开命令行终端（CMD 或 PowerShell），确认已安装 Python 3.10+：

```bash
python --version
# 应输出: Python 3.10.x 或更高
```

如果没有 Python，请从 https://www.python.org/downloads/ 下载安装。

安装项目依赖：

```bash
cd E:\work\programs\feishu\feishu-bridge
pip install -r requirements.txt
```

---

## 第二步：创建飞书应用

1. 打开 [飞书开放平台](https://open.feishu.cn/app) → 点击「创建企业自建应用」

2. 填写应用名称（如"Claude Code 助手"）和描述 → 创建完成

3. **开启机器人能力**
   - 左侧菜单 →「应用功能」→「机器人」
   - 点击「启用」按钮

4. **添加权限**
   - 左侧菜单 →「权限管理」→ 添加以下权限：

   | 权限代码 | 用途 |
   |---------|------|
   | `im:message:send_as_bot` | 以机器人身份发送消息 |
   | `im:message:read` | 读取消息内容 |
   | `im:resource` | 上传/下载文件 |
   | `im:message:receive` | 接收消息事件 |

   > 点击搜索框逐一搜索并添加

5. **配置事件订阅**（如需 Feishu → Claude Code 方向）
   - 左侧菜单 →「事件订阅」→「添加事件」
   - 搜索并添加 `im.message.receive_v1`
   - 配置「回调地址」（见下一步）

6. **获取凭证**
   - 左侧菜单 →「凭证与基础信息」
   - 记录 **App ID** 和 **App Secret**
   - ⚠️ App Secret 只显示一次，建议立即保存

7. **配置 IP 白名单**
   - 左侧菜单 →「安全设置」
   - 添加你的服务器 IP（如果使用 ngrok 则添加 `0.0.0.0/0`）

8. **发布应用**
   - 点击「创建版本」→「申请发布」
   - 需要管理员审批，审批后应用生效

9. **开启技能**（可选但推荐）
   - 在飞书移动端或桌面端，找到你的应用
   - 在应用配置中开启「允许用户与机器人私聊」

---

## 第三步：配置并运行服务器

### 选项 A：仅 MCP 模式（发消息/文件给用户，不接收消息）

这种模式下 Claude Code 可以主动给用户发消息和文件，但无法自动接收用户发来的消息。

```bash
cd E:\work\programs\feishu\feishu-bridge
set FEISHU_APP_ID=你获取到的app_id
set FEISHU_APP_SECRET=你获取到的app_secret
set FEISHU_BRIDGE_MODE=mcp-server
python -m src.main
```

### 选项 B：完整模式（双向交互 + 文件传输）

需要配置 Webhook。

#### 步骤 1：启动 Webhook 服务器

```bash
cd E:\work\programs\feishu\feishu-bridge
set FEISHU_APP_ID=你获取到的app_id
set FEISHU_APP_SECRET=你获取到的app_secret
set FEISHU_BRIDGE_MODE=all
python -m src.main
```

此时会同时启动：
- MCP 服务器（通过 stdio 与 Claude Code 通信）
- Webhook 服务器（在 http://localhost:18080 监听飞书事件）

#### 步骤 2：暴露 Webhook 地址到外网

飞书需要能访问到你的 Webhook 服务器。由于你的电脑在局域网内，需要一个公网地址：

**方法：使用 ngrok（推荐）**

```bash
# 下载 ngrok: https://ngrok.com/download
ngrok http 18080
```

你会看到类似输出：
```
Forwarding  https://abc123.ngrok.io -> http://localhost:18080
```

记下这个 `https://abc123.ngrok.io` 地址。

#### 步骤 3：配置飞书事件订阅回调地址

1. 回到飞书开放平台 → 你的应用 → 「事件订阅」
2. 在「回调地址」中输入：`https://abc123.ngrok.io/webhook/feishu`
3. 点击「验证」：
   - 确保本地 Webhook 服务器正在运行
   - 飞书会发送一个验证请求到该地址
   - 验证通过后显示「验证成功」
4. 在「事件」列表中确认 `im.message.receive_v1` 已添加

#### 步骤 4：添加机器人好友

1. 打开飞书，搜索你的应用名称（如"Claude Code 助手"）
2. 给机器人发送一条消息，如"你好"

---

## 第四步：配置 Claude Code 连接 MCP 服务器

### 在 Claude Desktop 中配置

编辑 `claude_desktop_config.json`（通常位于 `%APPDATA%\Claude\claude_desktop_config.json`）：

```json
{
  "mcpServers": {
    "feishu-bridge": {
      "command": "python",
      "args": ["-m", "src.main", "--mode", "mcp-server"],
      "env": {
        "FEISHU_APP_ID": "cli_xxxxxxxxxxxxxxxx",
        "FEISHU_APP_SECRET": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
      },
      "cwd": "E:/work/programs/feishu/feishu-bridge"
    }
  }
}
```

重启 Claude Desktop 后，Claude 即可使用 Feishu 工具。

### 在 Claude Code CLI 中配置

编辑 `claude.json` 或通过 CLI 参数添加 MCP 服务器：

```bash
claude --mcp-servers '{"feishu-bridge":{"command":"python","args":["-m","src.main"],"env":{"FEISHU_APP_ID":"xxx","FEISHU_APP_SECRET":"xxx"},"cwd":"E:/work/programs/feishu/feishu-bridge"}}'
```

---

## 第五步：验证连接

### 测试 1：发送消息

启动服务器后，在 Claude Code 会话中尝试：

> "使用 feishu-bridge 的 send_message 工具给我发送一条测试消息"

系统会提示需要 `receive_id`（用户的 open_id）。获取方式：
- 先让用户在飞书给机器人发一条消息
- 通过 `get_pending_tasks` 工具查看消息中的 `sender_id`

### 测试 2：获取 Bot 信息

```json
// 调用 get_bot_info 工具
{
  "name": "get_bot_info",
  "arguments": {}
}
```

### 测试 3：完整流程（Feishu → Claude Code → Feishu）

1. 在飞书给机器人发送消息："帮我写一个 Python 脚本"
2. 在 Claude Code 中调用 `get_pending_tasks`

---

## 常见问题排查

### Q: 测试 Webhook 时显示"回调地址验证失败"
A: 排查步骤：
1. 确认本地 Webhook 服务器正在运行（`python -m src.main --mode webhook`）
2. 确认 ngrok 正常运行并指向正确的端口
3. 检查防火墙是否阻止了 ngrok 的连接
4. 用浏览器访问 `http://localhost:18080/health` 确认显示 `{"status":"ok"}`

### Q: 发送消息返回"invalid auth"
A: App ID 或 App Secret 不正确。请重新检查：
1. 飞书开放平台 → 凭证与基础信息
2. 确认 App ID 和 App Secret 无误
3. 确认应用已发布

### Q: 发送消息返回"permission denied"
A: 权限配置问题：
1. 确认已添加 `im:message:send_as_bot` 权限
2. 确认权限已生效（可能需要重新发布应用）
3. 确认接收方已与机器人建立过会话

### Q: 用户无法给机器人发消息
A:
1. 确认飞书应用已开启机器人能力
2. 在飞书中搜索并进入机器人的聊天界面
3. 确认机器人已启用（在企业自建应用列表中显示"已启用"）

### Q: 文件上传失败
A:
1. 确认已添加 `im:resource` 权限
2. 检查文件路径是否正确
3. 检查文件大小是否超过飞书限制（通常 20MB）

---

## 完整启动命令参考

```bash
# 最小启动（仅 MCP）
set FEISHU_APP_ID=cli_xxx
set FEISHU_APP_SECRET=xxx
python -m src.main

# 完整模式（MCP + Webhook）
set FEISHU_APP_ID=cli_xxx
set FEISHU_APP_SECRET=xxx
set FEISHU_BRIDGE_MODE=all
python -m src.main

# 仅 Webhook 模式
set FEISHU_APP_ID=cli_xxx
set FEISHU_APP_SECRET=xxx
set FEISHU_BRIDGE_MODE=webhook
python -m src.main

# 带配置文件
python -m src.main -c config.yaml --mode all
```

---

## 架构示意图

```
┌────────────────────────────────────────────────────────────┐
│                     本机 (Windows)                          │
│                                                            │
│  ┌──────────────┐  MCP stdio  ┌────────────────────────┐  │
│  │  Claude Code  │ ◄────────► │  feishu-bridge          │  │
│  │  (本应用)      │            │  ├─ MCP Server (工具)    │  │
│  └──────────────┘            │  └─ Webhook Server      │  │
│                                                     │     │
│                          Feishu Open API (HTTPS)     │     │
│                                                     │     │
├────────────────────────────────────────────────────────────┤
│                     Internet (ngrok)                       │
├────────────────────────────────────────────────────────────┤
│                      ┌──────────────┐                      │
│                      │  Feishu 机器人 │                      │
│                      │  (你的应用)    │                      │
│                      └──────┬───────┘                      │
│                             │                              │
│                   ┌─────────▼─────────┐                    │
│                   │   Feishu 用户      │                    │
│                   │  (手机/电脑)       │                    │
│                   └───────────────────┘                    │
└────────────────────────────────────────────────────────────┘
```
