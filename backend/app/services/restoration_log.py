"""修缮日志领域服务：每日记录施工内容和材料用量，与工序编排、质量检查联动。

在原日志流转之外，本服务承担竣工备案补件的证据检索与现场更正版本管理：

- 日志按「施工区域 + 工序 + 班次 + 施工日期」唯一标识一组现场记录，
  不同施工区的同名班次不做合并；
- 现场更正以版本为单位（发起更正 -> 发布更正），发布后日志版本递增，
  正在更正期间引用该组日志的补件/备案入口会看到「适用性待确认」；
- 仅本报告施工范围内且已归档的日志可直接作为证据，未完成日志返回是否可补提。
历史归档日志（无班次/区域/版本字段）通过 ``ensure_log_defaults`` 兼容。
"""
from __future__ import annotations

import time
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 不参与通用状态机的现场更正动作（不改变日志主状态，只改变更正状态与版本）
CORRECTION_ACTIONS = ("发起现场更正", "发布现场更正")


class RestorationLogService(BaseModuleService):
    MODULE = "restoration_log"
    ENTITY = "施工日志"
    OPERATION_TERM = "提交日志"
    LIST_FIELDS = [
        "施工日期", "对应工序", "施工区域", "班次", "施工内容", "用工数量",
        "材料用量", "存在问题", "记录人", "日志版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["施工日期", "对应工序", "施工内容"]
    STATUS_ORDER = ["待填写", "已填写", "已审核", "已归档"]
    ACTION_RULES = {"提交日志": "已填写", "审核通过": "已审核", "归档日志": "已归档"}
    NEGATIVE_ACTIONS = []

    # ── 历史数据兼容与版本工具 ──
    @staticmethod
    def ensure_log_defaults(log: dict[str, Any]) -> dict[str, Any]:
        """为历史归档日志补齐班次/区域/版本/更正字段，不改变其原有状态。"""
        log.setdefault("施工区域", "历史归档区域")
        log.setdefault("班次", "未分班")
        log.setdefault("日志版本", "V1")
        log.setdefault("更正状态", "无更正")
        log.setdefault("更正批次", 0)
        log.setdefault("版本历史", [
            {"版本": log.get("日志版本", "V1"), "更正时间": "", "更正说明": "历史归档原始版本"}
        ])
        return log

    @staticmethod
    def bump_version(version: Any) -> str:
        """V2 -> V3；纯数字 2 -> 3；无法解析时按新整数版本递增。"""
        text = str(version or "V1").strip()
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            return f"V{int(digits) + 1}"
        return "V2"

    # ── 通用动作入口：现场更正走独立流程，其余沿用基类状态机 ──
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action in CORRECTION_ACTIONS:
            return self._run_correction(entry_id, action)
        return super().run_action(entry_id, action)

    def _run_correction(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if store.check_idempotent(self.MODULE, entry_id, action):
            entry = store.find(self.MODULE, entry_id)
            if entry:
                return entry, f"操作「{action}」已执行过，当前更正状态：{entry.get('更正状态', '')}"
            return None, "操作已执行但记录可能已变更"

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        self.ensure_log_defaults(entry)
        resource_key = f"{self.MODULE}:{entry_id}"
        if not store.acquire_resource(resource_key):
            return None, "该组日志正在被其他操作处理，请稍后重试"
        try:
            if action == "发起现场更正":
                if entry.get("更正状态") == "更正中":
                    return None, "该组日志已在现场更正中，不能重复发起"
                entry["更正状态"] = "更正中"
                entry["更正批次"] = int(entry.get("更正批次", 0)) + 1
                # 更正挂起：引用这组日志的备案入口需确认引用是否仍适用
                self._refresh_references(entry, applicable=False)
                store.mark_idempotent(self.MODULE, entry_id, action)
                return entry, "已发起现场更正，该组日志的备案引用标记为适用性待确认"

            # 发布现场更正：版本递增并保留版本历史，引用恢复适用
            if entry.get("更正状态") != "更正中":
                return None, "该组日志没有进行中的现场更正，无法发布"
            old_version = str(entry.get("日志版本", "V1"))
            new_version = self.bump_version(old_version)
            entry["日志版本"] = new_version
            entry["更正状态"] = "无更正"
            history = entry.setdefault("版本历史", [])
            history.append({
                "版本": new_version,
                "更正时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "更正说明": f"现场更正发布，由{old_version}升级为{new_version}",
            })
            self._refresh_references(entry, applicable=True, published_version=new_version)
            store.mark_idempotent(self.MODULE, entry_id, action)
            return entry, f"现场更正已发布，日志版本由{old_version}更新为{new_version}"
        finally:
            store.release_resource(resource_key)

    # ── 补件/备案引用联动 ──
    def _refresh_references(
        self, log: dict[str, Any], *, applicable: bool, published_version: str | None = None
    ) -> None:
        """现场更正后刷新所有引用该日志的补件请求及竣工报告备案待办。"""
        from app.services.supplement_request import SupplementRequestService
        SupplementRequestService().refresh_log_references(
            int(log.get("id", 0)),
            applicable=applicable,
            current_version=str(log.get("日志版本", "V1")),
            published_version=published_version,
        )

    @staticmethod
    def reference_applicability(log: dict[str, Any]) -> tuple[str, str]:
        """返回备案入口对该日志当前引用的适用性（状态码, 说明）。"""
        RestorationLogService.ensure_log_defaults(log)
        if log.get("更正状态") == "更正中":
            return "适用性待确认", "现场正在更正该组日志，引用是否仍适用待更正发布后确认"
        return "适用", f"当前版本{log.get('日志版本', 'V1')}可用于备案引用"

    # ── 竣工备案证据检索 ──
    def search_evidence(
        self,
        *,
        施工区域: str | None = None,
        对应工序: str | None = None,
        班次: str | None = None,
        施工日期: str | None = None,
        竣工总结ID: int | None = None,
        page: int = 1,
        size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        """按区域/工序/班次/日期检索可用于复核的日志证据。

        每条日志独立成行（不同施工区的同名班次不合并），并带上：
        - 归档可用性（范围内+已归档才能直接使用）；
        - 未完成日志的「能否补提」提示；
        - 现场更正导致的引用适用性；
        - 所属班次与当前版本，供补件审批保持班次/版本一致。
        """
        scope_areas: list[str] | None = None
        if 竣工总结ID is not None:
            summary = store.find("completion_summary", int(竣工总结ID))
            if summary is not None:
                scope_areas = [
                    part.strip()
                    for part in str(summary.get("施工范围", "")).split(",")
                    if part.strip()
                ]

        rows: list[dict[str, Any]] = []
        for raw in store.rows(self.MODULE):
            log = self.ensure_log_defaults(dict(raw))
            if 施工区域 and 施工区域.casefold() not in str(log.get("施工区域", "")).casefold():
                continue
            if 对应工序 and 对应工序.casefold() not in str(log.get("对应工序", "")).casefold():
                continue
            if 班次 and 班次.casefold() not in str(log.get("班次", "")).casefold():
                continue
            if 施工日期 and str(log.get("施工日期", "")) != str(施工日期):
                continue

            in_scope = scope_areas is None or (
                bool(scope_areas)
                and any(area in str(log.get("施工区域", "")) for area in scope_areas)
            )
            archived = log.get("status") == "已归档"
            ref_status, ref_reason = self.reference_applicability(log)

            if archived and in_scope:
                availability, can_supplement, reason = "可直接使用", False, "本报告施工范围内已归档日志"
            elif archived and not in_scope:
                availability, can_supplement, reason = "不可使用", False, "日志不在本报告施工范围内，不能直接引用"
            else:
                # 未完成日志：范围内显示能否补提（走完 提交->审核->归档 即可补提）；
                # 范围外的未完成日志即使补归档也不能被本报告引用，不显示可补提
                can_supplement = in_scope and log.get("status") in ("待填写", "已填写", "已审核")
                if can_supplement:
                    availability = "可补提"
                    reason = f"日志尚未归档（当前：{log.get('status')}），可经提交、审核、归档后补提"
                elif not in_scope:
                    availability = "不可使用"
                    reason = "日志不在本报告施工范围内，补归档后也不能由本报告直接引用"
                else:
                    availability = "不可使用"
                    reason = "日志当前状态不支持补提"

            log.update({
                "在报告范围内": in_scope,
                "归档可用": archived and in_scope,
                "可否补提": can_supplement,
                "证据可用性": availability,
                "可用性说明": reason,
                "引用适用性": ref_status,
                "引用适用性说明": ref_reason,
                "所属班次键": f"{log.get('施工区域', '')}|{log.get('班次', '')}|{log.get('施工日期', '')}",
            })
            rows.append(log)

        # 稳定排序：区域 -> 日期 -> 班次 -> 工序，保证同名班次按施工区分开呈现
        rows.sort(key=lambda r: (
            str(r.get("施工区域", "")), str(r.get("施工日期", "")),
            str(r.get("班次", "")), str(r.get("对应工序", "")),
        ))
        total = len(rows)
        start = (max(page, 1) - 1) * size
        return rows[start:start + size], total

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        if action == "提交日志":
            process = entry.get("对应工序", "")
            # 关联工序必须已发布或施工中
            ws_rows = store.query_by_field("work_sequence", "工序名称", process)
            if ws_rows and all(r.get("status") not in ("已发布", "施工中", "已完成") for r in ws_rows):
                return False, f"关联工序「{process}」状态不允许提交日志"
        if action == "审核通过":
            process = entry.get("对应工序", "")
            # 如果日志提到材料用量，对应材料核验单需已签认
            material_used = entry.get("材料用量", "")
            if material_used and material_used not in ("", "无", "0"):
                verified = [
                    r for r in store.rows("material_verify")
                    if r.get("材料名称", "") in material_used and r.get("status") == "已签认"
                ]
                if material_used and not verified:
                    return False, f"日志中材料「{material_used}」未经过核验签认"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        effects = []
        if action == "审核通过":
            process = entry.get("对应工序", "")
            # 日志审核通过后联动排期执行中
            for sched in store.rows("construction_schedule"):
                if sched.get("计划工序", "") == process and sched.get("status") == "已发布":
                    sched["status"] = "执行中"
                    effects.append(dict(sched))
        if action == "归档日志":
            # 检查是否可以联动工序完成
            process = entry.get("对应工序", "")
            logs_for_process = [
                r for r in store.rows(self.MODULE)
                if r.get("对应工序", "") == process
            ]
            if all(l.get("status") == "已归档" for l in logs_for_process):
                for ws_row in store.rows("work_sequence"):
                    if ws_row.get("工序名称", "") == process and ws_row.get("status") == "施工中":
                        ws_row["status"] = "已完成"
                        ws_row["pending"] = False
                        effects.append(dict(ws_row))
        return effects

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        # 返回按工序聚合的日志状态
        all_rows = store.rows(self.MODULE)
        by_process: dict[str, list] = {}
        for row in all_rows:
            process = row.get("对应工序", "")
            by_process.setdefault(process, []).append({
                "id": row.get("id"),
                "status": row.get("status"),
                "date": row.get("施工日期"),
            })
        base["by_process"] = by_process
        return base
