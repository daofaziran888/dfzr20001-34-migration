"""样品留样领域服务：登记留样、旧标签迁移、取样节点更正与待核记录。

取样节点以「工序模块 + 记录ID」作为唯一有效关联；旧版中文标签只在留样工作台
用于检索和待核，不参与工序匹配。解析规则是严格的：萎凋#9 只对应萎凋记录 9，
不会命中杀青#9（同编号不同工序）或萎凋#90（同工序不同编号）。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.processes import PROCESS_NAMES, normalize_process, process_label
from app.services.base import BaseModuleService
from app.store import store


LEGACY_NODE_PATTERN = re.compile(r"^([一-鿿A-Za-z_]+?)\s*#\s*(\d+)$")


def parse_legacy_label(label: object) -> tuple[str, int] | None:
    """把旧版中文标签解析成 (工序模块, 记录ID)；无法严格解析时返回 None。"""
    text = str(label or "").strip()
    match = LEGACY_NODE_PATTERN.match(text)
    if not match:
        return None
    module = normalize_process(match.group(1))
    if module is None:
        return None
    return module, int(match.group(2))


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class SampleService(BaseModuleService):
    MODULE = "sample"
    ENTITY = "留样记录"
    OPERATION_TERM = "登记留样"
    LIST_FIELDS = ["留样编号", "取样节点", "样品形态", "保存期限", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["留样编号", "样品形态", "保存期限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记留样": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    # 留样工作台专用检索字段（不在 LIST_FIELDS 里，但仍要参与筛选）
    VIRTUAL_FILTERS = ["旧标签"]

    # ── 创建与节点初始化 ──

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if entry is None:
            return None, errors
        self._initialize_node(entry, values)
        return entry, errors

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        sample_no = str(values.get("留样编号", "")).strip()
        existing = [r for r in store.rows(self.MODULE)
                    if r.get("留样编号") == sample_no]
        if existing:
            errors.append(f"留样编号 {sample_no} 已存在")
        shelf_life = str(values.get("保存期限", ""))[:10]
        try:
            dt = datetime.strptime(shelf_life, "%Y-%m-%d")
            if dt < datetime.now():
                errors.append("保存期限不能早于当前日期")
        except ValueError:
            pass
        # 显式指定工序记录时必须存在；旧标签无法匹配则保留为待核，不拦住登记。
        process_module = values.get("process_module")
        process_entry_id = values.get("process_entry_id")
        if process_module and process_entry_id is not None:
            module = normalize_process(process_module) or str(process_module)
            if store.find(module, int(process_entry_id)) is None:
                errors.append(f"关联工序记录 {process_module}/{process_entry_id} 不存在")
        return errors

    def _initialize_node(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        raw_label = str(values.get("取样节点") or "").strip()
        entry["取样节点原始标签"] = raw_label
        module = normalize_process(values.get("process_module"))
        entry_id = values.get("process_entry_id")
        source = "新登记"
        if module and entry_id is not None:
            node = self._node_from_structured(module, int(entry_id))
            if node is None:
                self._mark_pending(entry, raw_label, f"工序记录 {module}/{entry_id} 不存在")
                return
            source = "新登记"
        elif raw_label:
            parsed = parse_legacy_label(raw_label)
            node = self._node_from_structured(*parsed) if parsed else None
            source = "旧版中文标签"
            if node is None:
                reason = (
                    f"旧标签 {raw_label} 未匹配到工序记录"
                    if parsed else f"旧标签 {raw_label} 无法解析为工序"
                )
                self._mark_pending(entry, raw_label, reason)
                return
        else:
            self._mark_pending(entry, "", "未提供取样节点")
            return

        self._apply_node(entry, node["module"], node["entry_id"], source)
        entry.pop("待核原因", None)
        self._resolve_reviews(entry, correction_id=None)

    def _node_from_structured(self, module: str, entry_id: int) -> dict[str, Any] | None:
        module = normalize_process(module) or module
        row = store.find(module, entry_id)
        if row is None:
            return None
        return {"module": module, "entry_id": entry_id, "label": process_label(module, entry_id)}

    def _apply_node(self, entry: dict[str, Any], module: str, entry_id: int, source: str) -> None:
        entry["process_module"] = module
        entry["process_entry_id"] = int(entry_id)
        entry["取样节点"] = process_label(module, entry_id)
        entry["取样节点来源"] = source
        entry["取样节点状态"] = "有效"

    def _mark_pending(self, entry: dict[str, Any], raw_label: str, reason: str) -> None:
        entry.pop("process_module", None)
        entry.pop("process_entry_id", None)
        entry["取样节点状态"] = "待核"
        entry["待核原因"] = reason
        entry["取样节点来源"] = "旧版中文标签" if raw_label else "未指定"
        if raw_label:
            entry["取样节点"] = raw_label
        self._register_review(entry, raw_label or "（空标签）", reason)

    # ── 待核记录 ──

    def _register_review(self, entry: dict[str, Any], raw_label: str, reason: str) -> dict[str, Any]:
        reviews = store.sample_reviews
        existing = next(
            (r for r in reviews if r.get("sample_id") == int(entry["id"])
             and r.get("status") == "待核"),
            None,
        )
        if existing:
            existing["原始标签"] = raw_label
            existing["原因"] = reason
            return existing
        record = {
            "id": max((int(r.get("id", 0)) for r in reviews), default=0) + 1,
            "sample_id": int(entry["id"]),
            "留样编号": entry.get("留样编号", ""),
            "原始标签": raw_label,
            "原因": reason,
            "status": "待核",
            "created_at": _now(),
        }
        reviews.append(record)
        store.log_event("sample", int(entry["id"]), "pending_node", {"label": raw_label, "reason": reason})
        return record

    def _resolve_reviews(self, entry: dict[str, Any], correction_id: int | None) -> None:
        for review in store.sample_reviews:
            if review.get("sample_id") == int(entry["id"]) and review.get("status") == "待核":
                review["status"] = "已核销"
                review["resolved_at"] = _now()
                review["resolved_by_correction"] = correction_id

    def get_pending_samples(self) -> list[dict[str, Any]]:
        """留样工作台待核记录：旧标签没有匹配到工序。"""
        result = []
        for row in store.rows(self.MODULE):
            node = self.current_node(row)
            if node["status"] != "有效":
                result.append({
                    "sample_id": row.get("id"),
                    "留样编号": row.get("留样编号", ""),
                    "原始标签": node.get("raw_label", ""),
                    "原因": node.get("reason", ""),
                    "status": row.get("status", ""),
                    "取样节点状态": "待核",
                })
        return result

    def get_pending_reviews(self) -> list[dict[str, Any]]:
        """历史遗留的待核台账，包含已核销记录。"""
        return list(store.sample_reviews)

    # ── 当前有效节点 ──

    def current_node(self, sample: dict[str, Any]) -> dict[str, Any]:
        """解析留样当前有效取样节点；结构化字段优先，旧标签严格解析。"""
        raw_label = str(sample.get("取样节点原始标签") or sample.get("取样节点") or "")
        module = normalize_process(sample.get("process_module"))
        entry_id = sample.get("process_entry_id")
        if module and entry_id is not None:
            node = self._node_from_structured(module, int(entry_id))
            if node is None:
                return {
                    "status": "待核", "module": module, "entry_id": int(entry_id),
                    "label": process_label(module, int(entry_id)), "raw_label": raw_label,
                    "reason": f"工序记录 {module}/{entry_id} 不存在",
                }
            node.update({
                "status": "有效",
                "raw_label": raw_label,
                "source": sample.get("取样节点来源", "新登记"),
            })
            self._reconcile_pending_state(sample, node)
            return node

        parsed = parse_legacy_label(raw_label)
        if parsed:
            node = self._node_from_structured(*parsed)
            if node is not None:
                node.update({"status": "有效", "raw_label": raw_label, "source": "旧版中文标签"})
                self._reconcile_pending_state(sample, node)
                return node
            return {
                "status": "待核", "module": parsed[0], "entry_id": parsed[1],
                "label": process_label(*parsed), "raw_label": raw_label,
                "reason": f"旧标签 {raw_label} 未匹配到工序记录",
            }
        return {
            "status": "待核", "module": None, "entry_id": None, "label": raw_label,
            "raw_label": raw_label, "source": sample.get("取样节点来源", "旧版中文标签"),
            "reason": (
                f"旧标签 {raw_label} 无法解析为工序" if raw_label else "未提供取样节点"
            ),
        }

    def _reconcile_pending_state(self, sample: dict[str, Any], node: dict[str, Any]) -> None:
        """节点已能匹配工序时，把上一次留下的待核标记核销掉，避免状态自相矛盾。"""
        if sample.get("取样节点状态") == "待核":
            sample["取样节点状态"] = "有效"
            sample.pop("待核原因", None)
        self._resolve_reviews(sample, correction_id=None)

    def get_samples_by_node(self, process_module: str, process_entry_id: int) -> list[dict[str, Any]]:
        """获取当前有效关联到指定工序记录的留样。严格按工序+记录ID匹配。"""
        module = normalize_process(process_module) or str(process_module)
        entry_id = int(process_entry_id)
        result = []
        for row in store.rows(self.MODULE):
            node = self.current_node(row)
            if (
                node["status"] == "有效"
                and node.get("module") == module
                and int(node.get("entry_id", -1)) == entry_id
            ):
                item = dict(row)
                item["取样节点"] = node["label"]
                item["有效工序模块"] = module
                result.append(item)
        return result

    def get_samples_by_legacy_label(self, label: str) -> list[dict[str, Any]]:
        """留样工作台按旧标签查找：同时匹配原始标签与当前展示标签。"""
        text = str(label or "").strip().casefold()
        if not text:
            return []
        result = []
        for row in store.rows(self.MODULE):
            raw = str(row.get("取样节点原始标签") or "").casefold()
            current = str(row.get("取样节点") or "").casefold()
            if text in raw or text in current:
                result.append(row)
        return result

    def get_samples_by_process(self, process_module: str) -> list[dict[str, Any]]:
        """获取本工序下有有效留样关联的全部留样。"""
        module = normalize_process(process_module) or str(process_module)
        result = []
        for row in store.rows(self.MODULE):
            node = self.current_node(row)
            if node["status"] == "有效" and node.get("module") == module:
                result.append(row)
        return result

    # ── 取样节点更正 ──

    def correct_node(self, sample_id: int, process_module: str, process_entry_id: int,
                     operator: str = "", request_id: str = "") -> tuple[dict[str, Any] | None, str]:
        """品控员在留样工作台修正取样节点；生效后登记留样不得回退到旧节点。"""
        if request_id:
            cached = store.check_idempotent(f"sample-correction:{request_id}")
            if cached:
                return cached.get("correction"), f"幂等: {cached.get('message', '')}"

        sample = store.find(self.MODULE, sample_id)
        if sample is None:
            return None, f"留样记录 {sample_id} 不存在"
        module = normalize_process(process_module) or str(process_module)
        if module not in PROCESS_NAMES:
            return None, f"未知工序：{process_module}"
        process_row = store.find(module, int(process_entry_id))
        if process_row is None:
            return None, f"{PROCESS_NAMES.get(module, module)}记录 {process_entry_id} 不存在"
        if store.is_frozen(module, int(process_entry_id)):
            return None, f"{PROCESS_NAMES.get(module)}记录 {process_entry_id} 已被冻结，不能作为取样节点"

        old_node = self.current_node(sample)
        original_task_results = self._invalidate_active_rechecks(
            sample, f"取样节点更正为 {process_label(module, int(process_entry_id))}")
        completed_tasks = [
            t for t in store.sample_rechecks
            if t.get("sample_id") == int(sample_id) and t.get("status") == "已完成"
        ]

        corrections = store.sample_corrections
        correction = {
            "id": max((int(c.get("id", 0)) for c in corrections), default=0) + 1,
            "sample_id": int(sample_id),
            "留样编号": sample.get("留样编号", ""),
            "原取样节点": old_node.get("label") or old_node.get("raw_label", ""),
            "原取样节点状态": old_node.get("status", ""),
            "原工序模块": old_node.get("module"),
            "原记录ID": old_node.get("entry_id"),
            "新工序模块": module,
            "新记录ID": int(process_entry_id),
            "新取样节点": process_label(module, int(process_entry_id)),
            "status": "已生效",
            "effective": True,
            "operator": operator,
            "created_at": _now(),
            "original_task_results": original_task_results,
            "原复检任务受理结果": self._summarize_task_results(original_task_results),
            "completed_task_results": [
                {"task_id": t["id"], "取样节点": t.get("取样节点"),
                 "status": t.get("status"), "受理结果": t.get("受理结果", "已受理")}
                for t in completed_tasks
            ],
        }
        corrections.append(correction)

        self._apply_node(sample, module, int(process_entry_id), "更正")
        sample["取样节点状态"] = "有效"
        sample.pop("待核原因", None)
        sample["生效更正编号"] = correction["id"]
        self._resolve_reviews(sample, correction_id=correction["id"])
        store.log_event("sample", int(sample_id), "correct_node", {
            "from": correction["原取样节点"], "to": correction["新取样节点"],
            "correction_id": correction["id"], "operator": operator,
        })
        result = dict(correction)
        if request_id:
            store.record_idempotent(f"sample-correction:{request_id}", {
                "correction": result, "message": "取样节点更正已生效",
            })
        return result, (
            f"留样 {sample.get('留样编号')} 的取样节点已由「{correction['原取样节点']}」"
            f"更正为「{correction['新取样节点']}」并生效"
        )

    def get_corrections(self, sample_id: int | None = None) -> list[dict[str, Any]]:
        corrections = store.sample_corrections
        if sample_id is None:
            return [dict(c) for c in corrections]
        return [dict(c) for c in corrections if c.get("sample_id") == int(sample_id)]

    def _invalidate_active_rechecks(self, sample: dict[str, Any], reason: str) -> list[dict[str, Any]]:
        """取样节点更正后，原取样节点上尚未完成的复检任务不再受理。"""
        results = []
        for task in store.sample_rechecks:
            if task.get("sample_id") != int(sample["id"]) or task.get("status") != "进行中":
                continue
            task["status"] = "已失效"
            task["有效"] = False
            task["受理结果"] = "不受理（取样节点已更正，原任务失效）"
            task["失效原因"] = reason
            task["invalidated_at"] = _now()
            results.append({
                "task_id": task["id"],
                "取样节点": task.get("取样节点"),
                "status": task["status"],
                "受理结果": task["受理结果"],
            })
            store.log_event("sample", int(sample["id"]), "recheck_invalidated", {
                "task_id": task["id"], "node": task.get("取样节点"), "reason": reason,
            })
        if results:
            sample["复检状态"] = "已失效"
            sample["复检受理结果"] = results[0]["受理结果"]
        return results

    @staticmethod
    def _summarize_task_results(results: list[dict[str, Any]]) -> str:
        if not results:
            return "无进行中的复检任务"
        return "；".join(
            f"任务{r['task_id']}（{r['取样节点']}）{r['受理结果']}" for r in results
        )

    def pending_task_summary(self, sample: dict[str, Any]) -> str:
        """留样工作台展示：该样品所有复检任务里原任务的受理结果。"""
        tasks = [t for t in store.sample_rechecks
                 if t.get("sample_id") == int(sample["id"])]
        invalid = [t for t in tasks if t.get("status") == "已失效"]
        if invalid:
            return self._summarize_task_results([
                {"task_id": t["id"], "取样节点": t.get("取样节点"),
                 "受理结果": t.get("受理结果", "不受理")}
                for t in invalid
            ])
        return "无失效的复检任务"

    # ── 登记留样 ──

    def on_confirm(self, entry: dict[str, Any], action: str) -> tuple[bool, str | None]:
        if action == "登记留样":
            corrections = [
                c for c in store.sample_corrections
                if c.get("sample_id") == int(entry["id"]) and c.get("effective")
            ]
            if corrections:
                latest = corrections[-1]
                # 修正已生效：登记留样固定使用生效后的节点，不回退到旧标签。
                self._apply_node(entry, latest["新工序模块"], int(latest["新记录ID"]), "更正")
                entry.pop("待核原因", None)
            node = self.current_node(entry)
            if node["status"] != "有效":
                return False, (
                    f"留样 {entry.get('留样编号')} 取样节点待核（{node.get('reason', '')}），"
                    "请先在留样工作台修正取样节点"
                )
            self._apply_node(entry, node["module"], int(node["entry_id"]),
                             entry.get("取样节点来源", "新登记"))
            store.log_event("sample", int(entry["id"]), "register_node", {
                "node": entry["取样节点"], "module": node["module"], "entry_id": node["entry_id"],
            })
        return True, None

    def is_expired(self, entry: dict[str, Any]) -> bool:
        """判断样品是否超过保存期限。"""
        try:
            shelf_life = str(entry.get("保存期限", ""))[:10]
            return datetime.strptime(shelf_life, "%Y-%m-%d") < datetime.now()
        except ValueError:
            return False

    # ── 留样工作台检索 ──

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        rows = list(store.rows(self.MODULE))
        filters = dict(filters or {})
        legacy = filters.pop("旧标签", None)
        node_filter = filters.pop("取样节点", None)
        if legacy:
            text = str(legacy).casefold()
            rows = [
                row for row in rows
                if text in str(row.get("取样节点原始标签") or "").casefold()
                or text in str(row.get("取样节点") or "").casefold()
            ]
        if node_filter:
            text = str(node_filter).casefold()
            rows = [
                row for row in rows
                if text in str(row.get("取样节点") or "").casefold()
                or text in str(row.get("取样节点原始标签") or "").casefold()
            ]
        for field, expected in filters.items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if str(expected).casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            text = keyword.casefold()
            rows = [
                row for row in rows
                if any(text in str(row.get(field, "")).casefold()
                       for field in ("留样编号", "取样节点", "取样节点原始标签"))
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def node_detail(self, sample_id: int) -> dict[str, Any] | None:
        """留样工作台节点详情：当前节点、待核状态、更正生效情况与复检受理结果。"""
        from app.services.recheck import rechecks

        sample = store.find(self.MODULE, sample_id)
        if sample is None:
            return None
        node = self.current_node(sample)
        return {
            "sample_id": sample_id,
            "留样编号": sample.get("留样编号", ""),
            "当前取样节点": node["label"],
            "原始标签": node.get("raw_label", ""),
            "节点状态": node["status"],
            "待核原因": node.get("reason", ""),
            "节点来源": node.get("source", ""),
            "更正记录": self.get_corrections(sample_id),
            "复检任务": rechecks.list_tasks(sample_id),
        }


# 旧版种子数据迁移：保留中文标签用于检索，能严格匹配的补上工序+记录编号，
# 匹配不上的进入待核台账。
def migrate_legacy_samples() -> None:
    service = SERVICE
    for row in store.rows("sample"):
        if row.get("取样节点状态") and row.get("取样节点原始标签") is not None:
            continue
        raw_label = str(row.get("取样节点") or "").strip()
        row["取样节点原始标签"] = raw_label
        parsed = parse_legacy_label(raw_label)
        node = service._node_from_structured(*parsed) if parsed else None
        if node is not None:
            service._apply_node(row, node["module"], node["entry_id"], "旧版中文标签")
            row.pop("待核原因", None)
        else:
            service._mark_pending(
                row, raw_label,
                f"旧标签 {raw_label} 未匹配到工序记录" if parsed else f"旧标签 {raw_label} 无法解析为工序",
            )


SERVICE = SampleService()
migrate_legacy_samples()
