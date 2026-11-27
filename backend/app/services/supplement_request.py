"""竣工备案补件领域服务。

编制人在竣工备案阶段，从修缮日志中挑选已归档证据提交补件：

- 只有「本竣工报告施工范围内 + 已归档」的日志能直接作为证据；
- 同一份日志针对同一份竣工报告的补件请求重复提交只记一次（核销幂等），
  重复提交返回原请求，不再新增待办；
- 提交时快照日志的班次与版本，日志清单与补件审批使用同一套班次/版本口径；
- 现场发起更正后引用变为「适用性待确认」，更正发布后按新版本恢复适用；
- 补件证据同步写入竣工报告的「备案待办」，备案入口据此核对引用版本。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.restoration_log import RestorationLogService
from app.store import store


class SupplementRequestService(BaseModuleService):
    MODULE = "supplement_request"
    ENTITY = "补件请求"
    OPERATION_TERM = "提交补件"
    LIST_FIELDS = [
        "竣工总结ID", "施工日志ID", "施工区域", "对应工序", "班次",
        "引用版本", "引用状态", "编制人", "补件说明", "核销状态",
    ]
    REQUIRED_FIELDS = ["竣工总结ID", "施工日志ID"]
    STATUS_ORDER = ["待核销", "已核销"]
    ACTION_RULES = {"核销补件": "已核销"}
    NEGATIVE_ACTIONS = []

    # ── 提交补件（带业务校验的专用入口，不走通用 create_entry） ──
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """补件必须走 submit_supplement，以保证范围/归档校验与核销幂等不被绕过。"""
        return None, ["请通过竣工备案补件入口 /api/evidence/supplements 提交补件"]

    def submit_supplement(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        try:
            summary_id = int(values.get("竣工总结ID"))
            log_id = int(values.get("施工日志ID"))
        except (TypeError, ValueError):
            return None, "竣工总结ID与施工日志ID必须为数字"

        summary = store.find("completion_summary", summary_id)
        if summary is None:
            return None, f"竣工报告 {summary_id} 不存在"
        log = store.find("restoration_log", log_id)
        if log is None:
            return None, f"施工日志 {log_id} 不存在"

        RestorationLogService.ensure_log_defaults(log)

        # 幂等核销：同一份日志对同一份竣工报告的补件请求只记一次
        existing = self._find_existing(summary_id, log_id)
        if existing is not None:
            ref_status, ref_reason = RestorationLogService.reference_applicability(log)
            existing["引用状态"] = ref_status
            existing["引用适用性说明"] = ref_reason
            self._sync_summary_todo(summary)
            return existing, f"该日志的补件请求已存在（#{existing['id']}），重复提交只记一次核销"

        # 施工范围校验
        scope_areas = [
            part.strip() for part in str(summary.get("施工范围", "")).split(",") if part.strip()
        ]
        if scope_areas and not any(
            area in str(log.get("施工区域", "")) for area in scope_areas
        ):
            return None, (
                f"日志施工区域「{log.get('施工区域', '')}」不在本报告施工范围"
                f"（{ '、'.join(scope_areas) }）内，不能作为备案证据"
            )

        # 归档校验：仅已归档日志可直接使用；未完成日志提示补提路径
        if log.get("status") != "已归档":
            return None, (
                f"日志尚未归档（当前：{log.get('status')}），"
                "请先经提交、审核、归档后再补提，不能直接作为备案证据"
            )

        ref_status, ref_reason = RestorationLogService.reference_applicability(log)
        rows = store.rows(self.MODULE)
        entry = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "待核销",
            "pending": True,
            "abnormal": False,
            "竣工总结ID": summary_id,
            "施工日志ID": log_id,
            "施工区域": log.get("施工区域", ""),
            "对应工序": log.get("对应工序", ""),
            "班次": log.get("班次", ""),
            "施工日期": log.get("施工日期", ""),
            "引用版本": log.get("日志版本", "V1"),
            "引用状态": ref_status,
            "引用适用性说明": ref_reason,
            "编制人": values.get("编制人", "") or "",
            "补件说明": values.get("补件说明", "") or "",
            "核销状态": "待核销",
        }
        rows.append(entry)
        self._sync_summary_todo(summary)
        return entry, "补件证据已提交并同步到竣工备案待办"

    def _find_existing(self, summary_id: int, log_id: int) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if int(row.get("竣工总结ID", 0)) == summary_id and int(row.get("施工日志ID", 0)) == log_id:
                return row
        return None

    # ── 现场更正联动：刷新引用该日志的全部补件与备案待办 ──
    def refresh_log_references(
        self,
        log_id: int,
        *,
        applicable: bool,
        current_version: str,
        published_version: str | None = None,
    ) -> None:
        touched_summaries: set[int] = set()
        for row in store.rows(self.MODULE):
            if int(row.get("施工日志ID", 0)) != log_id:
                continue
            if applicable:
                row["引用状态"] = "适用"
                row["引用版本"] = published_version or current_version
                row["引用适用性说明"] = (
                    f"现场更正已发布，引用更新为{published_version or current_version}，可继续用于备案"
                )
            else:
                row["引用状态"] = "适用性待确认"
                row["引用适用性说明"] = "现场正在更正该组日志，原引用是否仍适用待确认"
            touched_summaries.add(int(row.get("竣工总结ID", 0)))

        for summary_id in touched_summaries:
            summary = store.find("completion_summary", summary_id)
            if summary is not None:
                self._sync_summary_todo(summary)

    # ── 竣工报告备案待办同步 ──
    def _sync_summary_todo(self, summary: dict[str, Any]) -> None:
        summary_id = int(summary.get("id", 0))
        todo_items: list[dict[str, Any]] = []
        for row in store.rows(self.MODULE):
            if int(row.get("竣工总结ID", 0)) != summary_id:
                continue
            todo_items.append({
                "补件ID": row.get("id"),
                "施工日志ID": row.get("施工日志ID"),
                "施工区域": row.get("施工区域", ""),
                "对应工序": row.get("对应工序", ""),
                "班次": row.get("班次", ""),
                "施工日期": row.get("施工日期", ""),
                "引用版本": row.get("引用版本", ""),
                "引用状态": row.get("引用状态", ""),
                "核销状态": row.get("核销状态", ""),
            })
        summary["备案待办"] = todo_items
        summary["待办补件数"] = sum(1 for item in todo_items if item["核销状态"] != "已核销")

    def summary_references(self, summary_id: int) -> dict[str, Any]:
        """竣工总结入口：查看上次补件使用的日志版本及当前引用适用性。"""
        summary = store.find("completion_summary", summary_id)
        if summary is None:
            return {"exists": False, "items": []}
        self._sync_summary_todo(summary)
        items: list[dict[str, Any]] = []
        for row in store.rows(self.MODULE):
            if int(row.get("竣工总结ID", 0)) != summary_id:
                continue
            log = store.find("restoration_log", int(row.get("施工日志ID", 0)))
            current_version = ""
            correction_state = ""
            if log is not None:
                RestorationLogService.ensure_log_defaults(log)
                current_version = str(log.get("日志版本", "V1"))
                correction_state = str(log.get("更正状态", "无更正"))
            items.append({
                "补件ID": row.get("id"),
                "施工日志ID": row.get("施工日志ID"),
                "施工区域": row.get("施工区域", ""),
                "班次": row.get("班次", ""),
                "对应工序": row.get("对应工序", ""),
                "引用版本": row.get("引用版本", ""),
                "日志当前版本": current_version,
                "版本是否一致": row.get("引用版本", "") == current_version,
                "引用状态": row.get("引用状态", ""),
                "现场更正状态": correction_state,
                "核销状态": row.get("核销状态", ""),
            })
        return {
            "exists": True,
            "竣工总结ID": summary_id,
            "施工范围": summary.get("施工范围", ""),
            "items": items,
            "备案待办": summary.get("备案待办", []),
        }

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is not None and action == "核销补件":
            entry["核销状态"] = "已核销"
            summary = store.find("completion_summary", int(entry.get("竣工总结ID", 0)))
            if summary is not None:
                self._sync_summary_todo(summary)
        return entry, message
