"""竣工备案补件证据接口：日志证据检索、补件提交、备案引用版本核对。

与通用资源路由分开挂载，路径均在两段以上，不会被 ``/api/{module}`` 抢占。
班次与版本口径直接取自修缮日志服务，保证日志清单和补件审批一致。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, SupplementSubmitPayload
from app.services.completion_summary import CompletionSummaryService
from app.services.restoration_log import RestorationLogService
from app.services.supplement_request import SupplementRequestService

router = APIRouter(prefix="/api", tags=["竣工备案补件"])

log_service = RestorationLogService()
supplement_service = SupplementRequestService()
completion_service = CompletionSummaryService()


@router.get("/evidence/search")
def search_evidence(
    施工区域: str | None = Query(default=None),
    对应工序: str | None = Query(default=None),
    班次: str | None = Query(default=None),
    施工日期: str | None = Query(default=None),
    竣工总结ID: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """按施工区域、工序、班次（可叠加日期/竣工报告）检索可复核日志证据。"""
    items, total = log_service.search_evidence(
        施工区域=施工区域,
        对应工序=对应工序,
        班次=班次,
        施工日期=施工日期,
        竣工总结ID=竣工总结ID,
        page=page,
        size=size,
    )
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/evidence/supplements", response_model=ActionResult)
def submit_supplement(payload: SupplementSubmitPayload) -> ActionResult:
    """编制人保存补件：校验范围与归档状态，幂等核销并同步竣工备案待办。"""
    entry, message = supplement_service.submit_supplement(payload.model_dump())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/evidence/completions/{summary_id}/references")
def completion_references(summary_id: int) -> dict[str, Any]:
    """竣工总结入口：核对上次补件引用的日志版本与现场更正后的当前版本。"""
    result = supplement_service.summary_references(summary_id)
    if not result.get("exists"):
        raise HTTPException(status_code=404, detail=f"竣工报告 {summary_id} 不存在")
    return result


@router.post("/restoration_log/{entry_id}/correction")
def run_correction(entry_id: int, payload: dict[str, Any]) -> ActionResult:
    """现场更正入口：action 仅支持「发起现场更正」「发布现场更正」。"""
    action = str(payload.get("action", "")).strip()
    if action not in ("发起现场更正", "发布现场更正"):
        raise HTTPException(status_code=400, detail="现场更正动作不合法")
    entry, message = log_service.run_action(entry_id, action)
    return ActionResult(ok=entry is not None, message=message, entry=entry)
