"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import evidence, resource

# 证据接口含固定前缀，先注册以避免与动态模块路径产生歧义
ROUTERS = [evidence, resource]
