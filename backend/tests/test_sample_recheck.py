"""留样取样节点迁移与复检任务测试。

覆盖：
1. 旧中文标签严格按「工序 + 记录编号」匹配，萎凋#9 不会命中杀青#9 或萎凋#90；
2. 无匹配工序的旧标签留在待核记录，工序工作台不能拿它发起复检；
3. 留样工作台修正取样节点后再登记留样，节点不回退到旧标签；
4. 同一瓶样品不能被两个工序同时领取；
5. 复检进行中更正节点后，原任务失效，新节点可重新领取；
6. 已完成复检保留当时节点，重复提交不增加有效记录，旧任务结果不落到另一条工序。
"""
from __future__ import annotations

import unittest

from app.services import service_for
from app.services.recheck import rechecks
from app.services.sample import SERVICE as sample_service
from app.store import store


WITHERING_NODE_ID = 9
WITHERING_OTHER_ID = 90
FIXING_NODE_ID = 9


def _make_withering(label: str) -> dict:
    entry, errors = service_for("withering").create_entry({
        "摊晾厚度": "5", "萎凋时长": "6", "失水率": "30", "登记编号": label,
    })
    assert entry, errors
    return entry


def _make_fixing(label: str) -> dict:
    entry, errors = service_for("fixing").create_entry({
        "锅温设定": "200", "杀青时长": "3", "投叶量": "5", "登记编号": label,
    })
    assert entry, errors
    return entry


def _ensure_id(module: str, target: int, factory) -> None:
    """补足记录，确保目标编号的记录存在。"""
    rows = store.rows(module)
    next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
    while next_id <= target:
        factory(f"{module.upper()}-FILL-{next_id}")
        next_id += 1


def _new_sample(no: str, **extra) -> dict:
    no = f"{no}-{len(store.rows('sample'))}"
    entry, errors = sample_service.create_entry({
        "留样编号": no, "样品形态": "散茶", "保存期限": "2027-12-31", **extra,
    })
    assert entry, errors
    return entry


def setUpModule() -> None:  # noqa: N802 - unittest 约定
    """整个模块只准备一次：萎凋记录 9 与 90、杀青记录 9 都真实存在。"""
    _ensure_id("withering", WITHERING_OTHER_ID, _make_withering)
    _ensure_id("fixing", FIXING_NODE_ID, _make_fixing)


def _sample_by_id(sample_id: int) -> dict:
    return store.find("sample", sample_id)


class TestLegacyNodeMatching(unittest.TestCase):
    def test_legacy_label_only_matches_exact_process_and_id(self):
        """萎凋#9 只对应萎凋第 9 条记录，杀青第 9 条和萎凋第 90 条都查不到。"""
        sample = _new_sample("SAMP-LEGACY-EXACT", 取样节点="萎凋#9")
        self.assertEqual(sample_service.current_node(sample)["status"], "有效")

        self.assertIn(sample["id"],
                      [h["id"] for h in sample_service.get_samples_by_node("withering", 9)])
        # 同编号的杀青记录不应命中
        self.assertNotIn(sample["id"],
                         [h["id"] for h in sample_service.get_samples_by_node("fixing", 9)])
        # 萎凋第 90 条也不应命中
        self.assertNotIn(sample["id"],
                         [h["id"] for h in sample_service.get_samples_by_node("withering", 90)])

        # 工序工作台的三个视角
        self.assertIn(sample["id"],
                      [i["sample_id"] for i in rechecks.available_samples("withering", 9)])
        self.assertEqual(rechecks.available_samples("fixing", 9), [])
        self.assertEqual(rechecks.available_samples("withering", 90), [])

    def test_unmatched_legacy_label_stays_pending(self):
        """旧标签匹配不到工序时留在待核，工序工作台不能用它发起复检。"""
        sample = _new_sample("SAMP-LEGACY-PENDING", 取样节点="萎凋#999999")
        self.assertEqual(sample_service.current_node(sample)["status"], "待核")
        self.assertIn(sample["id"],
                      [p["sample_id"] for p in sample_service.get_pending_samples()])

        task, message = rechecks.claim("withering", 9, int(sample["id"]))
        self.assertIsNone(task)
        self.assertIn("待核", message)

    def test_unparseable_label_cannot_register(self):
        """无法解析成工序的旧标签无法登记留样。"""
        sample = _new_sample("SAMP-LEGACY-UNPARSEABLE", 取样节点="无工序说明的标签")
        self.assertEqual(sample_service.current_node(sample)["status"], "待核")
        entry, message = sample_service.run_action(int(sample["id"]), "登记留样")
        self.assertIsNone(entry)
        self.assertIn("待核", message)


class TestCorrectionThenRegister(unittest.TestCase):
    def test_correction_applies_and_register_keeps_new_node(self):
        """修正取样节点生效后再登记留样，节点固定为新节点，不回退旧标签。"""
        sample = _new_sample("SAMP-CORRECT-THEN-REGISTER", 取样节点="萎凋#999999")
        self.assertEqual(sample_service.current_node(sample)["status"], "待核")

        correction, message = sample_service.correct_node(
            int(sample["id"]), "withering", WITHERING_NODE_ID, operator="品控员甲")
        self.assertIsNotNone(correction, message)
        self.assertTrue(correction["effective"])
        self.assertEqual(correction["新取样节点"], "萎凋#9")

        entry, message = sample_service.run_action(int(sample["id"]), "登记留样")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["取样节点"], "萎凋#9")
        self.assertEqual(entry["process_module"], "withering")
        self.assertEqual(int(entry["process_entry_id"]), WITHERING_NODE_ID)
        self.assertNotIn("999999", str(entry.get("取样节点")))

        detail = sample_service.node_detail(int(sample["id"]))
        self.assertEqual(detail["当前取样节点"], "萎凋#9")
        self.assertTrue(detail["更正记录"][0]["effective"])

    def test_register_rejected_when_node_unmatched(self):
        """没有修正、旧标签又匹配不到工序时，登记留样被拒绝。"""
        sample = _new_sample("SAMP-REGISTER-BLOCKED", 取样节点="不明标签")
        entry, message = sample_service.run_action(int(sample["id"]), "登记留样")
        self.assertIsNone(entry)
        self.assertIn("待核", message)


class TestRecheckClaimAndCorrection(unittest.TestCase):
    def _registered_sample(self, no: str) -> dict:
        sample = _new_sample(no, 取样节点="萎凋#9")
        entry, message = sample_service.run_action(int(sample["id"]), "登记留样")
        self.assertIsNotNone(entry, message)
        return sample

    def test_same_sample_cannot_be_claimed_by_two_processes(self):
        """同一瓶样品不能被两个工序同时领取。"""
        sample = self._registered_sample("SAMP-RECHECK-DOUBLE")
        task, message = rechecks.claim("withering", WITHERING_NODE_ID, int(sample["id"]),
                                       operator="品控员甲")
        self.assertIsNotNone(task, message)
        self.assertEqual(task["取样节点"], "萎凋#9")

        # 从另一条工序领取应被拒绝
        other, message2 = rechecks.claim("withering", WITHERING_OTHER_ID, int(sample["id"]),
                                         operator="品控员乙")
        self.assertIsNone(other)
        self.assertIn("不能", message2)
        # 同工序重复领取返回同一任务，不新建
        again, _ = rechecks.claim("withering", WITHERING_NODE_ID, int(sample["id"]))
        self.assertEqual(again["id"], task["id"])
        self.assertEqual(len(rechecks.list_tasks(sample_id=int(sample["id"]))), 1)

    def test_correction_invalidates_task_and_blocks_old_process(self):
        """进行中任务遇到节点更正后失效，原工序不能再领取，新工序可以领取。"""
        sample = self._registered_sample("SAMP-RECHECK-CORRECT")
        task, _ = rechecks.claim("withering", WITHERING_NODE_ID, int(sample["id"]),
                                 operator="品控员甲")
        correction, message = sample_service.correct_node(
            int(sample["id"]), "withering", WITHERING_OTHER_ID, operator="品控员乙")
        self.assertIsNotNone(correction, message)
        self.assertTrue(correction["effective"])
        self.assertIn("不受理（取样节点已更正，原任务失效）",
                      correction["原复检任务受理结果"])

        # 原工序（萎凋 9）已无有效关联，不能领取
        old_claim, old_msg = rechecks.claim("withering", WITHERING_NODE_ID, int(sample["id"]))
        self.assertIsNone(old_claim)
        self.assertIn("不属于", old_msg)
        self.assertEqual(
            [i["sample_id"] for i in rechecks.available_samples("withering", WITHERING_NODE_ID)
             if i["sample_id"] == sample["id"]], [])

        # 新工序（萎凋 90）可以领取新任务
        new_claim, new_msg = rechecks.claim("withering", WITHERING_OTHER_ID, int(sample["id"]),
                                            operator="品控员丙")
        self.assertIsNotNone(new_claim, new_msg)
        self.assertEqual(new_claim["取样节点"], "萎凋#90")
        self.assertNotEqual(new_claim["id"], task["id"])

        # 持之前的任务提交结果：不受理，不会落在萎凋90
        record, msg = rechecks.submit_result(task["id"], "感官复检合格", operator="品控员甲")
        self.assertIsNotNone(record)
        self.assertFalse(record["有效"])
        self.assertIn("不受理", msg)
        self.assertEqual(record["取样节点"], "萎凋#9")
        results_on_90 = [r for r in rechecks.list_results(sample_id=int(sample["id"]))
                         if r["工序模块"] == "withering"
                         and int(r["记录ID"]) == WITHERING_OTHER_ID]
        self.assertEqual(results_on_90, [])

        # 留样工作台能看到更正生效与原任务受理结果
        trace = sample_service.node_detail(int(sample["id"]))
        self.assertEqual(trace["当前取样节点"], "萎凋#90")
        latest = trace["更正记录"][-1]
        self.assertTrue(latest["effective"])
        self.assertIn("原任务失效", latest["原复检任务受理结果"])
        self.assertTrue(any(t["status"] == "已失效" for t in trace["复检任务"]))

    def test_completed_result_keeps_node_and_deduplicates(self):
        """已完成复检保留当时节点；重复提交不增加有效记录，也不改记到另一工序。"""
        sample = self._registered_sample("SAMP-RECHECK-COMPLETE")
        task, _ = rechecks.claim("withering", WITHERING_NODE_ID, int(sample["id"]),
                                 operator="品控员甲")
        record, msg = rechecks.submit_result(task["id"], "复检合格", operator="品控员甲")
        self.assertIsNotNone(record, msg)
        self.assertTrue(record["有效"])
        self.assertEqual(record["取样节点"], "萎凋#9")
        valid_before = sum(1 for r in rechecks.list_results(sample_id=int(sample["id"]))
                           if r["有效"])

        # 完成后又把样品改挂到萎凋90：已完成任务的结果仍保留原节点
        correction, message = sample_service.correct_node(
            int(sample["id"]), "withering", WITHERING_OTHER_ID, operator="品控员乙")
        self.assertIsNotNone(correction, message)
        stored = [r for r in rechecks.list_results(task_id=int(task["id"])) if r["有效"]][0]
        self.assertEqual(stored["取样节点"], "萎凋#9")
        self.assertEqual(stored["工序模块"], "withering")
        self.assertEqual(int(stored["记录ID"]), WITHERING_NODE_ID)

        # 重新提交同一结果：不增加有效记录
        duplicate, dup_msg = rechecks.submit_result(task["id"], "复检合格", operator="品控员甲")
        self.assertIsNotNone(duplicate)
        self.assertFalse(duplicate["有效"])
        self.assertIn("不再增加有效记录", dup_msg)
        valid_after = sum(1 for r in rechecks.list_results(sample_id=int(sample["id"]))
                          if r["有效"])
        self.assertEqual(valid_after, valid_before)

        # 旧任务的结果不会出现在萎凋90
        results_on_90 = [r for r in rechecks.list_results(sample_id=int(sample["id"]))
                         if r["工序模块"] == "withering"
                         and int(r["记录ID"]) == WITHERING_OTHER_ID]
        self.assertEqual(results_on_90, [])

        # 留样工作台可查询：当前节点为萎凋90，有效复检记录 1 条且节点是萎凋9
        trace = rechecks.sample_trace(int(sample["id"]))
        self.assertEqual(trace["当前取样节点"], "萎凋#90")
        self.assertTrue(trace["更正是否生效"])
        self.assertEqual(trace["有效复检记录数"], 1)
        self.assertEqual(trace["复检结果"][0]["取样节点"], "萎凋#9")


if __name__ == "__main__":
    unittest.main()
