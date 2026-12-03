# -*- coding: utf-8 -*-
"""TP-F04 rev_c（red archive）· pile_gate 联读锁。

失败测乙：水分对账把未巡影标成可抽绿；已有测次的批也被点绿。
本档只核 pile_gate 联读：
  - 最新未巡 => 不可抽（红灯理由留在联读快照）
  - 已有测次 => 不可再抽（同批测次只许一条）
  - 新的未巡行出现后，旧已巡凭证不得让影子继续绿
  - 阻断队列按「每堆最新巡检态」判，不被历史未巡影骗
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
from seed import seed_data  # noqa: E402
from services import climate_svc, pile_gate  # noqa: E402


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DATA", tmp_path)
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "teapile.sqlite3")
    dbmod.ensure_db()
    seed_data()


def _check(snap: dict, code: str) -> dict:
    return next(c for c in snap["readiness"]["checks"] if c["code"] == code)


def test_existing_test_blocks_redraw_green(tmp_path, monkeypatch):
    """PILE-景迈03 已有 MS-02，联读不得再标「可抽水分」绿。"""
    _fresh(tmp_path, monkeypatch)
    snap = pile_gate.snapshot("PILE-景迈03")
    draw = _check(snap, "draw_moisture")
    assert draw["ok"] is False, "已有测次的批不得再点可抽绿"
    assert "测次" in draw["detail"]


def test_unpatrolled_snapshot_has_red_gate_and_reason(tmp_path, monkeypatch):
    """PILE-南糯04 最新巡检态未巡：联读闸口须红灯并给出理由。"""
    _fresh(tmp_path, monkeypatch)
    snap = pile_gate.snapshot("PILE-南糯04")
    assert snap["draw"]["sampleable"] is False
    assert "未巡" in snap["draw"]["reason"]
    assert snap["patrol"]["light"] == "red"
    assert snap["patrol"]["credential"] is False


def test_snapshot_patrol_detail_is_latest_item(tmp_path, monkeypatch):
    """水分表对巡检详情逐项读：快照里的巡检详情是最新一条。"""
    _fresh(tmp_path, monkeypatch)
    snap = pile_gate.snapshot("PILE-勐海01")
    assert snap["patrol"]["patrol_no"] == "CL-01"
    assert snap["patrol"]["status"] == "已巡"
    assert snap["patrol"]["credential"] is True
    draw = snap["draw"]
    assert draw["sampleable"] is False
    assert "测次" in draw["reason"]


def test_newer_unpatrolled_row_revokes_old_credential_green(tmp_path, monkeypatch):
    """未巡影：旧已巡凭证不得让后来的未巡行继续被标可抽。"""
    _fresh(tmp_path, monkeypatch)
    climate_svc.create_item(
        {
            "patrol_no": "CL-南糯-04C",
            "pile_no": "PILE-南糯04",
            "temp_c": 52.0,
            "rh_pct": 78.0,
            "status": "已巡",
        },
        "dispatcher",
    )
    climate_svc.create_item(
        {
            "patrol_no": "CL-南糯-04D",
            "pile_no": "PILE-南糯04",
            "temp_c": 0.0,
            "rh_pct": 0.0,
            "status": "未巡",
        },
        "dispatcher",
    )
    snap = pile_gate.snapshot("PILE-南糯04")
    assert snap["patrol"]["patrol_no"] == "CL-南糯-04D"
    assert snap["patrol"]["light"] == "red"
    assert snap["draw"]["sampleable"] is False
    assert "未巡" in snap["draw"]["reason"]


def test_triage_uses_latest_patrol_state_not_history(tmp_path, monkeypatch):
    """阻断队列不得被历史未巡影骗：南糯04 已补新已巡凭证后应撤警。"""
    _fresh(tmp_path, monkeypatch)
    climate_svc.create_item(
        {
            "patrol_no": "CL-南糯-04E",
            "pile_no": "PILE-南糯04",
            "temp_c": 52.0,
            "rh_pct": 78.0,
            "status": "已巡",
        },
        "dispatcher",
    )
    triage = pile_gate.triage()
    stale = [
        i
        for i in triage["items"]
        if i["kind"] == "温湿未巡" and i["ref"] == "PILE-南糯04"
    ]
    assert not stale, "最新巡检态已巡时，历史未巡行不得继续报阻断"
