"""竣工备案补件场景测试。

覆盖：
1. 按施工区域/工序/班次检索日志证据，同名班次跨施工区不合并；
2. 仅报告范围内已归档日志可直接使用，未完成日志显示可补提，跨区日志拒绝引用；
3. 补件提交同步备案待办，重复提交同一份日志只记一次核销；
4. 提交证据后发起/发布现场更正，备案入口能识别引用适用性并核对版本；
5. 下次补件可继续检索更正后的版本及其归属班次；
6. 历史归档日志（无班次/版本字段）兼容；
7. 证据接口 HTTP 层可用。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store
from app.services.restoration_log import RestorationLogService
from app.services.supplement_request import SupplementRequestService


@pytest.fixture(autouse=True)
def reset_store():
    store._idempotent_log.clear()
    store._resource_locks.clear()
    from app.seed import SEED_ROWS
    for name in list(store._tables.keys()):
        if name in SEED_ROWS:
            store._tables[name] = [dict(row) for row in SEED_ROWS[name]]
        else:
            store._tables[name] = []
    yield


log_service = RestorationLogService()
supplement_service = SupplementRequestService()
client = TestClient(app)

NORTH_SUMMARY_ID = 4  # 北屋面修缮竣工报告（施工范围：北屋面）
NORTH_AM_LOG_ID = 4   # 北屋面 3月15日 上午班 排水验收 已归档 V1
NORTH_PM_LOG_ID = 5   # 北屋面 同日 下午班
SOUTH_AM_LOG_ID = 6   # 南屋面 同日 上午班（同名班次跨区）
NORTH_UNARCHIVED_ID = 7   # 北屋面 已审核未归档 -> 可补提
EAST_OUT_OF_SCOPE_ID = 8  # 东配殿 未归档且跨区


# ── 1. 证据检索：区域 + 工序 + 班次 ──

def test_search_evidence_by_area_process_shift():
    items, total = log_service.search_evidence(
        施工区域="北屋面", 对应工序="排水验收", 班次="上午班",
        施工日期="2026-03-15", 竣工总结ID=NORTH_SUMMARY_ID,
    )
    assert total == 1
    row = items[0]
    assert row["id"] == NORTH_AM_LOG_ID
    assert row["班次"] == "上午班"
    assert row["施工区域"] == "北屋面"
    assert row["归档可用"] is True
    assert row["证据可用性"] == "可直接使用"
    assert row["引用适用性"] == "适用"


def test_same_shift_name_different_areas_not_merged():
    # 同一天、同名「上午班」，分属北屋面与南屋面，必须各自独立成行
    items, total = log_service.search_evidence(
        对应工序="排水验收", 班次="上午班", 施工日期="2026-03-15",
    )
    assert total == 2
    areas = sorted(row["施工区域"] for row in items)
    assert areas == ["北屋面", "南屋面"]
    shift_keys = {row["所属班次键"] for row in items}
    assert len(shift_keys) == 2  # 区域不同，班次键不同，没有收成一条


def test_afternoon_shift_separate_from_morning():
    items, total = log_service.search_evidence(
        施工区域="北屋面", 班次="下午班", 施工日期="2026-03-15",
    )
    assert total == 1
    assert items[0]["id"] == NORTH_PM_LOG_ID


# ── 2. 范围与归档规则 ──

def test_unarchived_log_shows_can_supplement():
    items, _ = log_service.search_evidence(
        施工区域="北屋面", 竣工总结ID=NORTH_SUMMARY_ID,
    )
    by_id = {row["id"]: row for row in items}
    unarchived = by_id[NORTH_UNARCHIVED_ID]
    assert unarchived["归档可用"] is False
    assert unarchived["可否补提"] is True
    assert unarchived["证据可用性"] == "可补提"
    assert "归档" in unarchived["可用性说明"]


def test_out_of_scope_archived_log_cannot_be_used():
    # 先把东配殿日志归档，再以北屋面报告检索：跨区仍不可直接使用
    east_log = store.find("restoration_log", EAST_OUT_OF_SCOPE_ID)
    east_log["status"] = "已归档"
    east_log["pending"] = False
    items, _ = log_service.search_evidence(竣工总结ID=NORTH_SUMMARY_ID)
    east_row = next(row for row in items if row["id"] == EAST_OUT_OF_SCOPE_ID)
    assert east_row["在报告范围内"] is False
    assert east_row["归档可用"] is False
    assert east_row["证据可用性"] == "不可使用"


def test_submit_out_of_scope_log_rejected():
    entry, message = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": SOUTH_AM_LOG_ID,
        "编制人": "林编制", "补件说明": "尝试引用南屋面",
    })
    assert entry is None
    assert "施工范围" in message
    # 被拒绝的请求不得产生补件记录或待办
    assert store.rows("supplement_request") == []
    assert store.find("completion_summary", NORTH_SUMMARY_ID)["备案待办"] == []


def test_submit_unarchived_log_rejected_with_supplement_hint():
    entry, message = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_UNARCHIVED_ID,
    })
    assert entry is None
    assert "尚未归档" in message


# ── 3. 补件提交、待办同步与幂等核销 ──

def test_submit_supplement_syncs_filing_todo():
    entry, message = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
        "编制人": "林编制", "补件说明": "排水验收证据",
    })
    assert entry is not None and entry["引用版本"] == "V1"
    assert entry["班次"] == "上午班"  # 班次与日志清单一致
    summary = store.find("completion_summary", NORTH_SUMMARY_ID)
    assert summary["待办补件数"] == 1
    todo = summary["备案待办"][0]
    assert todo["施工日志ID"] == NORTH_AM_LOG_ID
    assert todo["班次"] == "上午班"
    assert todo["引用版本"] == "V1"


def test_duplicate_supplement_for_same_log_counted_once():
    supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
        "编制人": "林编制",
    })
    again, message = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
        "编制人": "林编制", "补件说明": "重复提交",
    })
    assert again is not None
    assert "只记一次" in message
    assert len(store.rows("supplement_request")) == 1
    summary = store.find("completion_summary", NORTH_SUMMARY_ID)
    assert summary["待办补件数"] == 1


def test_same_log_for_different_report_is_separate_request():
    # 不同竣工报告引用同一份日志属于不同补件，不应被误核销
    supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
    })
    other, _ = supplement_service.submit_supplement({
        "竣工总结ID": 1, "施工日志ID": NORTH_AM_LOG_ID,
    })
    # 报告1范围是历史归档区域，北屋面不在其范围内 -> 拒绝
    assert other is None
    assert len(store.rows("supplement_request")) == 1


# ── 4. 现场更正：引用适用性与版本核对（完整用户路径） ──

def test_full_path_correction_then_version_check_and_re_search():
    # ① 用北屋面 3月15日上午班排水验收日志筛选并提交证据
    items, total = log_service.search_evidence(
        施工区域="北屋面", 对应工序="排水验收", 班次="上午班",
        施工日期="2026-03-15", 竣工总结ID=NORTH_SUMMARY_ID,
    )
    assert total == 1 and items[0]["id"] == NORTH_AM_LOG_ID
    supplement, _ = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
        "编制人": "林编制",
    })
    assert supplement["引用版本"] == "V1"

    # ② 提交证据后现场发起更正：备案入口应知道引用适用性待确认
    log_service.run_action(NORTH_AM_LOG_ID, "发起现场更正")
    pending = supplement_service.summary_references(NORTH_SUMMARY_ID)
    item = pending["items"][0]
    assert item["引用状态"] == "适用性待确认"
    assert item["现场更正状态"] == "更正中"
    todo = pending["备案待办"][0]
    assert todo["引用状态"] == "适用性待确认"

    # 更正中再次提交同一日志：仍是同一条补件（不新增），且状态保持待确认
    again, msg = supplement_service.submit_supplement({
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
    })
    assert "只记一次" in msg
    assert again["引用状态"] == "适用性待确认"
    assert len(store.rows("supplement_request")) == 1

    # ③ 发布现场更正：日志版本 V1 -> V2，引用恢复适用并指向新版本
    updated, msg = log_service.run_action(NORTH_AM_LOG_ID, "发布现场更正")
    assert updated["日志版本"] == "V2"
    assert updated["更正状态"] == "无更正"
    assert any(h["版本"] == "V2" for h in updated["版本历史"])

    # ④ 进竣工总结检查上次补件使用的日志版本
    result = supplement_service.summary_references(NORTH_SUMMARY_ID)
    item = result["items"][0]
    assert item["引用版本"] == "V2"
    assert item["日志当前版本"] == "V2"
    assert item["版本是否一致"] is True
    assert item["引用状态"] == "适用"

    # ⑤ 下一次补件应能继续检索更正及其归属班次（仍是北屋面上午班，版本 V2）
    re_items, re_total = log_service.search_evidence(
        施工区域="北屋面", 对应工序="排水验收", 班次="上午班",
        施工日期="2026-03-15", 竣工总结ID=NORTH_SUMMARY_ID,
    )
    assert re_total == 1
    assert re_items[0]["日志版本"] == "V2"
    assert re_items[0]["班次"] == "上午班"
    assert re_items[0]["施工区域"] == "北屋面"
    assert re_items[0]["引用适用性"] == "适用"


def test_cannot_publish_correction_without_starting():
    entry, message = log_service.run_action(NORTH_AM_LOG_ID, "发布现场更正")
    assert entry is None
    assert "没有进行中的现场更正" in message


def test_cannot_start_correction_twice():
    first, _ = log_service.run_action(NORTH_AM_LOG_ID, "发起现场更正")
    assert first["更正批次"] == 1
    # 第二次发起被幂等保护拦截，不得新开一轮更正
    entry, message = log_service.run_action(NORTH_AM_LOG_ID, "发起现场更正")
    assert entry is not None
    assert "已执行过" in message
    assert entry["更正状态"] == "更正中"
    assert entry["更正批次"] == 1


# ── 5. 历史归档日志兼容 ──

def test_legacy_archived_log_without_shift_fields_is_compatible(monkeypatch):
    # 模拟更老的归档数据：没有班次/区域/版本字段
    legacy = {
        "id": 99, "status": "已归档", "pending": False, "abnormal": False,
        "施工日期": "2025-12-01", "对应工序": "旧工序", "施工内容": "历史记录",
    }
    store.rows("restoration_log").append(legacy)
    items, total = log_service.search_evidence(
        施工区域="历史归档区域", 竣工总结ID=1,
    )
    row = next(r for r in items if r["id"] == 99)
    assert row["班次"] == "未分班"
    assert row["日志版本"] == "V1"
    assert row["证据可用性"] == "可直接使用"
    # 兼容后可正常提交补件
    entry, _ = supplement_service.submit_supplement({
        "竣工总结ID": 1, "施工日志ID": 99,
    })
    assert entry is not None and entry["引用版本"] == "V1"


# ── 6. HTTP 接口层 ──

def test_http_evidence_search_and_submit_and_correction_flow():
    r = client.get("/api/evidence/search", params={
        "施工区域": "北屋面", "对应工序": "排水验收", "班次": "上午班",
        "施工日期": "2026-03-15", "竣工总结ID": NORTH_SUMMARY_ID,
    })
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == NORTH_AM_LOG_ID

    r = client.post("/api/evidence/supplements", json={
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID,
        "编制人": "林编制",
    })
    assert r.status_code == 200 and r.json()["ok"] is True

    r = client.post(f"/api/restoration_log/{NORTH_AM_LOG_ID}/correction", json={
        "action": "发起现场更正",
    })
    assert r.status_code == 200 and r.json()["entry"]["更正状态"] == "更正中"

    r = client.get(f"/api/evidence/completions/{NORTH_SUMMARY_ID}/references")
    assert r.status_code == 200
    assert r.json()["items"][0]["引用状态"] == "适用性待确认"

    r = client.post(f"/api/restoration_log/{NORTH_AM_LOG_ID}/correction", json={
        "action": "发布现场更正",
    })
    assert r.status_code == 200 and r.json()["entry"]["日志版本"] == "V2"

    r = client.get(f"/api/evidence/completions/{NORTH_SUMMARY_ID}/references")
    refs = r.json()["items"][0]
    assert refs["引用版本"] == "V2" and refs["版本是否一致"] is True


def test_http_supplement_rejects_out_of_scope():
    r = client.post("/api/evidence/supplements", json={
        "竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": SOUTH_AM_LOG_ID,
    })
    body = r.json()
    assert body["ok"] is False
    assert "施工范围" in body["message"]


def test_http_references_unknown_report_404():
    r = client.get("/api/evidence/completions/9999/references")
    assert r.status_code == 404


def test_http_generic_create_endpoint_blocked_for_supplement():
    # 通用登记入口不得绕过范围/归档校验与核销幂等
    r = client.post("/api/supplement_request", json={
        "values": {"竣工总结ID": NORTH_SUMMARY_ID, "施工日志ID": NORTH_AM_LOG_ID},
    })
    body = r.json()
    assert body["ok"] is False
    assert "/api/evidence/supplements" in body["message"]
    assert store.rows("supplement_request") == []
