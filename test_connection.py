#!/usr/bin/env python
"""Core test: sending messages to self via IM API."""

import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import httpx

APP_ID = os.environ["FEISHU_APP_ID"]
APP_SECRET = os.environ["FEISHU_APP_SECRET"]
BASE = "https://open.feishu.cn/open-apis"

print("=" * 60)
print("核心测试：发送消息")
print("=" * 60)

# Get token
resp = httpx.post(f"{BASE}/auth/v3/tenant_access_token/internal",
    json={"app_id": APP_ID, "app_secret": APP_SECRET})
data = resp.json()
if data.get("code") != 0:
    print(f"❌ 认证失败: {data}")
    sys.exit(1)
token = data["tenant_access_token"]
print(f"✅ Token 获取成功")

headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

# Key test: try sending a message via chat_id
# Since user said they have personal Feishu, let's try
# sending a message to the "bot's own chat with user"
#
# In Feishu IM API, the format for sending a message is:
# POST /open-apis/im/v1/messages?receive_id_type=open_id
# with body: {"receive_id": "...", "msg_type": "text", "content": "..."}
#
# But we need a receive_id. Let's check if we can get the bot's info another way.
#
# KEY INSIGHT: The bot_info endpoint might return 404 for
# robots created by personal accounts. Let's check if the
# message SENDING endpoint works by using an app token.

# First, let's verify the IM API base is correct by listing chats
print("\n[1] 测试 IM API 基础连通性...")
r = httpx.get(f"{BASE}/im/v1/chats?page_size=1", headers=headers)
print(f"  GET /im/v1/chats → {r.status_code}")
j = r.json()
print(f"  响应码: {j.get('code')} - {j.get('msg', '')[:80]}")
if j.get("code") == 0:
    chats = j.get("data", {}).get("items", [])
    print(f"  找到 {len(chats)} 个群聊")

# Try listing the bot's own message - this might fail but shows if API is working
print("\n[2] 测试发送消息API（缺少参数，预期报错）...")
r = httpx.post(f"{BASE}/im/v1/messages?receive_id_type=open_id",
    headers=headers,
    json={"receive_id": "test", "msg_type": "text", "content": '{"text":"hello"}'})
print(f"  POST /im/v1/messages → {r.status_code}")
print(f"  响应: {r.text[:300]}")

# This is the real test - check if the message endpoint exists at all
# by checking the HTTP response vs JSON response
print("\n[3] 测试消息API是否存在...")
# Minimal request to check if endpoint exists
r = httpx.post(f"{BASE}/im/v1/messages",
    headers=headers,
    json={})
print(f"  POST /im/v1/messages (empty) → {r.status_code}")
print(f"  响应: {r.text[:300]}")

print(f"\n{'=' * 60}")
print("关键判断：如果看到 JSON 错误（不是 404 HTML），说明 API 可用")
print("需要补充 im:chat:readonly 权限才能正常工作")
print("=" * 60)
