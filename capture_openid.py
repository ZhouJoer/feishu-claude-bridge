#!/usr/bin/env python
"""捕获你的飞书 open_id — 给机器人发条消息就能抓到。

先安装: pip install lark-oapi
然后运行: python capture_openid.py
然后去飞书给你的机器人发一条消息。
"""

import os, sys, json, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

APP_ID = os.environ.get("FEISHU_APP_ID", "") or input("App ID: ").strip()
APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "") or input("App Secret: ").strip()

try:
    import lark_oapi as lark
except ImportError:
    print("请先安装: pip install lark-oapi")
    sys.exit(1)

print("=" * 60)
print("等待你给飞书机器人发消息...")
print("=" * 60)

captured_open_id = None
done = threading.Event()

def on_message(data):
    global captured_open_id
    try:
        # Convert the typed SDK object to dict using SDK's marshaller
        raw = json.loads(lark.JSON.marshal(data))
        # Navigate to the event data
        event = raw.get("event", raw)
        sender = event.get("sender", {})
        sender_id = sender.get("sender_id", {})
        open_id = sender_id.get("open_id", "")
        name = sender_id.get("name", "N/A")
        if open_id:
            captured_open_id = open_id
            print(f"\n✅ 捕获到你的 open_id: {open_id}")
            print(f"   发送者: {name}")
            done.set()
    except Exception as e:
        print(f"处理消息出错: {e}")
        import traceback
        traceback.print_exc()
    return None

# Build event handler using generic approach
handler = (
    lark.EventDispatcherHandler.builder("", "")
    .register_p2_im_message_receive_v1(on_message)
    .build()
)

# Start WebSocket client
print("\n正在连接飞书事件服务 (长连接)...")
print("🟢 连接中... 去飞书给你的机器人发一条消息")
print("   (等待最多 120 秒)")

client = lark.ws.Client(
    APP_ID,
    APP_SECRET,
    event_handler=handler,
    log_level=lark.LogLevel.WARNING,
)

def run():
    try:
        client.start()
    except Exception as e:
        print(f"\n连接结束: {e}")
        done.set()

t = threading.Thread(target=run, daemon=True)
t.start()

if done.wait(timeout=120):
    print(f"\n{'=' * 60}")
    print(f"你的 open_id: {captured_open_id}")
    print(f"{'=' * 60}")
else:
    print("\n⏰ 超时了。请确认:")
    print("  1. 应用已发布（版本管理与发布）")
    print("  2. 你在飞书中能找到这个机器人并发了消息")
    print("  3. 或者换用 App ID: cli_aa88220a7c3b9cdd 试试")
