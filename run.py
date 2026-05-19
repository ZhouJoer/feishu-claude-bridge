#!/usr/bin/env python
"""Simple launcher for feishu-bridge. Usage: python run.py

Automatically loads config.yaml from the project root if no config is specified.
Runs in relay mode by default: Feishu <-> Claude CLI thin bridge.
"""
import sys
import os

# Add project root to Python path so relative imports work
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

# Auto-detect config.yaml in project root (no env vars needed)
config_path = os.environ.get("FEISHU_BRIDGE_CONFIG", "")
if not config_path:
    candidate = os.path.join(project_root, "config.yaml")
    if os.path.exists(candidate):
        os.environ["FEISHU_BRIDGE_CONFIG"] = candidate

from src.main import main

if __name__ == "__main__":
    main()
