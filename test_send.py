#!/usr/bin/env python
"""Find user open_id from group chat and send test message."""

import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import httpx

APP_ID = os.environ["FEISHU_APP_ID"]
APP_SECRET = os.environ["FEISHU_APP_SECRET"]
BASE = "https://open.feishu.cn/open-apis"

resp = httpx.post(f"{BASE}/auth/v3/tenant_access_token/internal",
    json={"app_id": APP_ID, "app_secret": APP_SECRET})
token = resp.json()["tenant_access_token"]
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

print("=" * 60)
print("从群聊中查找你的 open_id")
print("=" * 60)

# Step 1: List all chats (should find the group now)
print("\n[1] 查找群聊（显示原始响应）...")
r = httpx.get(f"{BASE}/im/v1/chats?page_size=20", headers=headers)
print(f"  状态码: {r.status_code}")
print(f"  原始响应: {r.text[:300]}")
if r.status_code != 200 or r.json().get("code") != 0:
    print(f"  ❌ 获取群聊失败")
    if r.status_code == 200:
        print(f"  错误码: {r.json().get('code')} - {r.json().get('msg', '')}")
    sys.exit(1)

chats = r.json().get("data", {}).get("items", [])
print(f"  找到 {len(chats)} 个群聊:")
for i, chat in enumerate(chats, 1):
    print(f"  [{i}] {chat.get('name', '未命名')} (chat_id: {chat.get('chat_id', 'N/A')})")

if not chats:
    print("  ⚠ 没有找到群聊，请确认已把机器人加到群聊中")
    sys.exit(1)

# Step 2: Let user pick a chat
if len(chats) == 1:
    chat = chats[0]
else:
    idx = int(input("\n选择群聊编号: ")) - 1
    chat = chats[idx]

chat_id = chat["chat_id"]
chat_name = chat.get("name", "未命名")
print(f"\n[2] 查看群「{chat_name}」的成员...")

r = httpx.get(f"{BASE}/im/v1/chats/{chat_id}/members?page_size=50", headers=headers)
if r.status_code == 200 and r.json().get("code") == 0:
    members = r.json().get("data", {}).get("items", [])
    print(f"  找到 {len(members)} 个成员:")
    for m in members:
        name = m.get("name", m.get("member_id", "N/A"))
        member_type = m.get("member_type", "")
        oid = m.get("member_id", "")
        print(f"    - {name}")
        print(f"      member_id: {oid}")
        print(f"      member_type: {member_type}")
else:
    print(f"  ❌ 获取成员失败: {r.text[:300]}")
    print("\n  ⚠ 需要添加权限: im:chat:member:readonly")
    print("  你去开放平台添加这个权限后重新发布")
    sys.exit(1)

# Step 3: Try to send a message to the group
print(f"\n[3] 发送测试消息到群「{chat_name}」...")
import json as j
content = j.dumps({"text": "🤖 **feishu-bridge 测试成功！**\n\nClaude Code 可以通过飞书与您通信了！"})
r = httpx.post(
    f"{BASE}/im/v1/messages?receive_id_type=chat_id",
    headers=headers,
    json={"receive_id": chat_id, "msg_type": "text", "content": content},
)
if r.status_code == 200 and r.json().get("code") == 0:
    print(f"  ✅ 消息已发送到群聊！去飞书看看")
    print(f"  message_id: {r.json()['data']['message_id']}")
else:
    print(f"  ❌ 发送失败: {r.text[:300]}")

print(f"\n{'=' * 60}")
print("完成！")
print("=" * 60)
