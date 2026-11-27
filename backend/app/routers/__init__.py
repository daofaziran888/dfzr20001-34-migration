"""业务路由汇总：所有模块共用一套资源路由，流水线路由独立注册。"""
from __future__ import annotations

from app.routers import resource, pipeline_routes, sample_routes, process_routes

# 固定路径的专用路由先注册，避免被 /api/{module} 这类动态路径抢先匹配。
ROUTERS = [sample_routes, process_routes, resource, pipeline_routes]