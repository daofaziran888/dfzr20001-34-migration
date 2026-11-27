"""制茶工序的固定命名表：工序顺序、工序中文名与节点标签格式。

放在独立模块里，供流水线、留样节点解析和复检服务共用，避免各处重复维护。
"""
from __future__ import annotations

# 制茶工序顺序（下游模块按顺序消费上游产出）
PROCESS_ORDER = [
    "picking",       # 鲜叶采摘
    "withering",     # 萎凋
    "fixing",        # 杀青
    "rolling",       # 揉捻
    "fermentation",  # 发酵
    "drying",        # 干燥
    "grading",       # 精制分级
    "blending",      # 拼配
    "packing",       # 包装
    "trace_code",    # 溯源码段
    "shipment",      # 发运交接
]

# 工序中文名称
PROCESS_NAMES = {
    "picking": "鲜叶采摘",
    "withering": "萎凋",
    "fixing": "杀青",
    "rolling": "揉捻",
    "fermentation": "发酵",
    "drying": "干燥",
    "grading": "精制分级",
    "blending": "拼配",
    "packing": "包装",
    "trace_code": "溯源码段",
    "shipment": "发运交接",
}

# 中文名/模块 key -> 模块 key。额外兼容旧标签里带“工序”后缀的写法。
NAME_TO_MODULE: dict[str, str] = {}
for _module, _name in PROCESS_NAMES.items():
    NAME_TO_MODULE[_module] = _module
    NAME_TO_MODULE[_name] = _module
    NAME_TO_MODULE[f"{_name}工序"] = _module


def normalize_process(value: object) -> str | None:
    """把工序中文名或模块 key 规范成模块 key；不认识时返回 None。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text in NAME_TO_MODULE:
        return NAME_TO_MODULE[text]
    # 允许“萎凋工序”这类旧写法
    if text.endswith("工序"):
        text = text[:-2]
    return NAME_TO_MODULE.get(text)


def process_label(module: str, entry_id: int | str) -> str:
    """统一的新节点标签格式：中文工序名#记录ID，例如 萎凋#9。"""
    return f"{PROCESS_NAMES.get(module, module)}#{int(entry_id)}"
