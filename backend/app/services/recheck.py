"""工序复检领域服务：按当前有效的留样关联发起复检、领取与结果受理。

规则：
1. 工序工作台只能看到并领取「当前有效取样节点」正好是本工序记录的留样；
   旧标签、待核记录、已更正到别处的留样都不会出现在这里。
2. 同一瓶留样在同一时间只能有一条进行中的复检任务，不能被两个工序同时领取。
3. 取样节点更正后，原节点上尚未完成的复检任务立即失效，其受理结果写进更正记录。
4. 复检完成时冻结当时的取样节点；重复提交同一结果只留痕、不再增加有效记录；
   旧任务的结果不会记到另一条工序。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from app.processes import PROCESS_NAMES, normalize_process, process_label
from app.store import store


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _result_fingerprint(result: str) -> str:
    return hashlib.sha1(str(result).strip().encode("utf-8")).hexdigest()


class RecheckService:

    def sample_service(self):
        from app.services.sample import SERVICE
        return SERVICE

    # ── 工序工作台：可用留样 ──

    def available_samples(self, process_module: str, process_entry_id: int) -> list[dict[str, Any]]:
        """工序记录上可发起复检的留样：只认当前有效关联。"""
        module = normalize_process(process_module) or str(process_module)
        service = self.sample_service()
        samples = service.get_samples_by_node(module, int(process_entry_id))
        result = []
        for sample in samples:
            active = self._active_task(int(sample["id"]))
            result.append({
                "sample_id": sample["id"],
                "留样编号": sample.get("留样编号", ""),
                "取样节点": sample.get("取样节点", ""),
                "取样节点状态": "有效",
                "可领取": active is None,
                "进行中任务": active["id"] if active else None,
                "不可领取原因": (
                    f"已被{PROCESS_NAMES.get(active['工序模块'], active['工序模块'])}"
                    f"记录 {active['记录ID']} 的复检任务 {active['id']} 领取"
                ) if active else "",
            })
        return result

    def _active_task(self, sample_id: int) -> dict[str, Any] | None:
        for task in store.sample_rechecks:
            if task.get("sample_id") == int(sample_id) and task.get("status") == "进行中":
                return task
        return None

    # ── 领取复检任务 ──

    def claim(self, process_module: str, process_entry_id: int, sample_id: int,
              operator: str = "") -> tuple[dict[str, Any] | None, str]:
        module = normalize_process(process_module) or str(process_module)
        if module not in PROCESS_NAMES:
            return None, f"未知工序：{process_module}"
        service = self.sample_service()
        sample = store.find("sample", int(sample_id))
        if sample is None:
            return None, f"留样记录 {sample_id} 不存在"

        node = service.current_node(sample)
        if node["status"] != "有效":
            return None, (
                f"留样 {sample.get('留样编号')} 取样节点待核（{node.get('reason', '')}），"
                "工序工作台不能用它发起复检"
            )
        if node.get("module") != module or int(node.get("entry_id", -1)) != int(process_entry_id):
            return None, (
                f"留样 {sample.get('留样编号')} 当前有效取样节点为「{node['label']}」，"
                f"不属于{PROCESS_NAMES.get(module)}记录 {process_entry_id}，不能在此发起复检"
            )

        active = self._active_task(int(sample_id))
        if active is not None:
            if active.get("工序模块") == module and int(active.get("记录ID", -1)) == int(process_entry_id):
                return active, f"复检任务 {active['id']} 已在进行中，请勿重复领取"
            return None, (
                f"留样 {sample.get('留样编号')} 已被{PROCESS_NAMES.get(active['工序模块'])}"
                f"记录 {active['记录ID']} 的复检任务 {active['id']} 领取，同一瓶样品不能同时被两个工序领取"
            )

        task = {
            "id": max((int(t.get("id", 0)) for t in store.sample_rechecks), default=0) + 1,
            "sample_id": int(sample_id),
            "留样编号": sample.get("留样编号", ""),
            "工序模块": module,
            "工序名称": PROCESS_NAMES.get(module, module),
            "记录ID": int(process_entry_id),
            "取样节点": process_label(module, int(process_entry_id)),
            "status": "进行中",
            "有效": True,
            "领取人": operator,
            "领取时间": _now(),
            "结果数量": 0,
        }
        store.sample_rechecks.append(task)
        sample["复检状态"] = "进行中"
        sample["复检任务编号"] = task["id"]
        sample["复检取样节点"] = task["取样节点"]
        sample.pop("复检受理结果", None)
        store.log_event("sample", int(sample_id), "recheck_claim", {
            "task_id": task["id"], "module": module, "entry_id": int(process_entry_id),
            "operator": operator,
        })
        return task, (
            f"已从{PROCESS_NAMES.get(module)}记录 {process_entry_id} 领取留样 "
            f"{sample.get('留样编号')} 的复检任务 {task['id']}（取样节点 {task['取样节点']}）"
        )

    # ── 受理复检结果 ──

    def submit_result(self, task_id: int, result: str, operator: str = "",
                      request_id: str = "") -> tuple[dict[str, Any] | None, str]:
        if request_id:
            cached = store.check_idempotent(f"recheck-result:{request_id}")
            if cached:
                return cached.get("record"), f"幂等: {cached.get('message', '')}"

        task = next((t for t in store.sample_rechecks if int(t.get("id", -1)) == int(task_id)), None)
        if task is None:
            return None, f"复检任务 {task_id} 不存在"

        text = str(result or "").strip()
        if not text:
            return None, "复检结果不能为空"

        sample = store.find("sample", int(task["sample_id"]))
        if sample is None:
            return None, f"留样记录 {task['sample_id']} 不存在"

        # 任务已因取样节点更正失效：不受理，且不能改记到别的工序。
        if task.get("status") == "已失效" or not task.get("有效", True):
            record = self._record_result(task, sample, text, valid=False,
                                         accepted="不受理（原复检任务已失效）", operator=operator,
                                         duplicate_of=None)
            sample["复检受理结果"] = record["受理结果"]
            store.log_event("sample", int(sample["id"]), "recheck_rejected", {
                "task_id": task["id"], "node": task["取样节点"], "reason": record["受理结果"],
            })
            return record, (
                f"复检任务 {task['id']}（{task['取样节点']}）已因取样节点更正失效，"
                "结果不受理，也不会改记到当前有效的另一条工序"
            )

        if task.get("status") == "已完成":
            # 已完成任务的重复提交：不增加有效记录
            previous = self._last_valid_result(task["id"])
            record = self._record_result(
                task, sample, text, valid=False,
                accepted="不受理（复检任务已完成，重复提交不增加有效记录）",
                operator=operator,
                duplicate_of=previous["id"] if previous else None,
            )
            return record, f"复检任务 {task['id']} 已完成，重复提交的结果不再增加有效记录"

        # 提交时仍要校验当前有效关联，避免旧任务把结果落到另一条工序。
        node = self.sample_service().current_node(sample)
        if node["status"] != "有效" or node.get("module") != task.get("工序模块") \
                or int(node.get("entry_id", -1)) != int(task.get("记录ID", -1)):
            task["status"] = "已失效"
            task["有效"] = False
            task["受理结果"] = "不受理（取样节点已变更，原任务失效）"
            record = self._record_result(task, sample, text, valid=False,
                                         accepted=task["受理结果"], operator=operator,
                                         duplicate_of=None)
            sample["复检受理结果"] = record["受理结果"]
            return record, (
                f"复检任务 {task['id']} 对应的取样节点已不是当前有效关联，"
                "结果不受理，也不能记到另一条工序"
            )

        # 同一任务同一结果重复提交：只留痕，不增加有效记录。
        fingerprint = _result_fingerprint(text)
        if any(
            r.get("task_id") == task["id"] and r.get("有效")
            and r.get("结果指纹") == fingerprint
            for r in store.sample_recheck_results
        ):
            previous = self._last_valid_result(task["id"])
            record = self._record_result(
                task, sample, text, valid=False,
                accepted="不受理（同一复检结果已受理，重复提交不增加有效记录）",
                operator=operator, duplicate_of=previous["id"] if previous else None,
            )
            return record, "相同复检结果已受理过，本次重复提交不再增加有效记录"

        record = self._record_result(task, sample, text, valid=True,
                                     accepted="已受理", operator=operator, duplicate_of=None)
        task["status"] = "已完成"
        task["有效"] = True
        task["受理结果"] = "已受理"
        task["完成时间"] = _now()
        task["结果数量"] = int(task.get("结果数量", 0)) + 1
        # 完成时冻结当时取样节点，之后再有更正也不改写这条结果。
        task["完成节点"] = task["取样节点"]
        sample["复检状态"] = "已完成"
        sample["复检受理结果"] = record["受理结果"]
        sample["复检取样节点"] = task["取样节点"]
        store.log_event("sample", int(sample["id"]), "recheck_result", {
            "task_id": task["id"], "node": task["取样节点"], "result": text,
        })
        if request_id:
            store.record_idempotent(f"recheck-result:{request_id}", {
                "record": record, "message": "复检结果已受理",
            })
        return record, (
            f"复检任务 {task['id']}（取样节点 {task['取样节点']}）结果已受理，"
            "已保留当时的取样节点"
        )

    def _last_valid_result(self, task_id: int) -> dict[str, Any] | None:
        valid = [r for r in store.sample_recheck_results
                 if r.get("task_id") == task_id and r.get("有效")]
        return valid[-1] if valid else None

    def _record_result(self, task: dict[str, Any], sample: dict[str, Any], result: str,
                       *, valid: bool, accepted: str, operator: str,
                       duplicate_of: int | None) -> dict[str, Any]:
        results = store.sample_recheck_results
        record = {
            "id": max((int(r.get("id", 0)) for r in results), default=0) + 1,
            "task_id": task["id"],
            "sample_id": task["sample_id"],
            "留样编号": task.get("留样编号", ""),
            # 结果永远记在任务领取时的工序与记录上，不跟随当前有效节点漂移。
            "工序模块": task.get("工序模块"),
            "记录ID": task.get("记录ID"),
            "取样节点": task.get("取样节点"),
            "结果": result,
            "结果指纹": _result_fingerprint(result),
            "有效": bool(valid),
            "计入有效记录": bool(valid),
            "受理结果": accepted,
            "duplicate_of": duplicate_of,
            "提交人": operator,
            "提交时间": _now(),
        }
        results.append(record)
        return record

    # ── 查询 ──

    def list_tasks(self, sample_id: int | None = None, process_module: str | None = None,
                   process_entry_id: int | None = None) -> list[dict[str, Any]]:
        tasks = store.sample_rechecks
        if sample_id is not None:
            tasks = [t for t in tasks if t.get("sample_id") == int(sample_id)]
        if process_module is not None:
            module = normalize_process(process_module) or str(process_module)
            tasks = [t for t in tasks if t.get("工序模块") == module]
        if process_entry_id is not None:
            tasks = [t for t in tasks if int(t.get("记录ID", -1)) == int(process_entry_id)]
        return [dict(t) for t in tasks]

    def list_results(self, task_id: int | None = None, sample_id: int | None = None) -> list[dict[str, Any]]:
        results = store.sample_recheck_results
        if task_id is not None:
            results = [r for r in results if r.get("task_id") == int(task_id)]
        if sample_id is not None:
            results = [r for r in results if r.get("sample_id") == int(sample_id)]
        return [dict(r) for r in results]

    def sample_trace(self, sample_id: int) -> dict[str, Any] | None:
        """留样工作台查询：更正是否生效、原复检任务受理结果、有效复检记录。"""
        from app.services.sample import SERVICE as sample_service

        sample = store.find("sample", int(sample_id))
        if sample is None:
            return None
        node = sample_service.current_node(sample)
        tasks = self.list_tasks(sample_id=sample_id)
        results = self.list_results(sample_id=sample_id)
        corrections = sample_service.get_corrections(sample_id)
        latest_correction = corrections[-1] if corrections else None
        original_task_result = "尚无复检任务"
        if latest_correction:
            original_task_result = latest_correction.get("原复检任务受理结果", original_task_result)
        else:
            invalidated = [t for t in tasks if t.get("status") == "已失效"]
            if invalidated:
                original_task_result = "；".join(
                    f"任务{t['id']}（{t.get('取样节点')}）{t.get('受理结果', '不受理')}"
                    for t in invalidated
                )
            elif tasks:
                original_task_result = tasks[-1].get("受理结果", "进行中")
        return {
            "sample_id": int(sample_id),
            "留样编号": sample.get("留样编号", ""),
            "当前取样节点": node["label"],
            "节点状态": node["status"],
            "当前有效关联": (
                {"工序模块": node["module"], "记录ID": node["entry_id"]}
                if node["status"] == "有效" else None
            ),
            "更正": latest_correction,
            "更正是否生效": bool(latest_correction and latest_correction.get("effective")),
            "原复检任务受理结果": original_task_result,
            "复检任务": tasks,
            "复检结果": results,
            "有效复检记录数": sum(1 for r in results if r.get("有效")),
        }


rechecks = RecheckService()
