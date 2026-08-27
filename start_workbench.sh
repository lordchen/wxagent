#!/bin/bash
# 启动微信聊天工作台
cd "$(dirname "$0")"
exec .venv/bin/python workbench.py
