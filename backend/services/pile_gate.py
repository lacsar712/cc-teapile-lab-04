# -*- coding: utf-8 -*-
"""渥堆联读闸：跨表只读拼装，不替代各工序写口。

TP-F04：抽检闸口只读温湿切流账册（patrol_credential）的已巡集合；
climate_patrol 旧轨仅作巡检明细，不再单独放行。联读锁给出可抽/拒因与巡检灯。
"""
from __future__ import annotations
from typing import Any
from db import connect
from services import climate_svc
from services.ferment_rules import readiness_from_snapshot


def _row(conn, sql: str, args: tuple = ()) -> Any:
    return conn.execute(sql, args).fetchone()


def _patrol_detail(pile_no: str) -> dict[str, Any]:
    """水分表对巡检详情逐项读：最新巡检行 + 切流账册凭证态。"""
    latest = climate_svc.latest_patrol(pile_no)
    cred = climate_svc.latest_credential(pile_no)
    if not latest:
        return {
            "pile_no": pile_no,
            "patrol_no": None,
            "status": "无巡检",
            "light": "red",
            "credential": False,
            "text": "温湿未巡不得抽水分",
        }
    green = str(latest.get("status")) == "已巡" and cred is not None
    return {
        "pile_no": pile_no,
        "patrol_no": latest.get("patrol_no"),
        "status": latest.get("status"),
        "temp_c": latest.get("temp_c"),
        "rh_pct": latest.get("rh_pct"),
        "note": latest.get("note"),
        "light": "green" if green else "red",
        "credential": cred is not None,
        "text": "已巡，可抽水分" if green else "温湿未巡不得抽水分",
    }


def _draw_gate(patrol: dict[str, Any], moisture: Any) -> dict[str, Any]:
    """联读锁：最新巡检态 + 已巡凭证 + 同批测次，给出可抽/拒因。"""
    if patrol["status"] != "已巡" or not patrol["credential"]:
        return {"sampleable": False, "reason": "温湿未巡不得抽水分"}
    if moisture is not None:
        return {"sampleable": False, "reason": "该渥堆批已有测次，同批测次只许一条"}
    return {"sampleable": True, "reason": "可抽水分"}


def snapshot(pile_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = _row(conn, "SELECT * FROM pile_batch WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        intake = None
        if pile:
            intake = _row(
                conn,
                "SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1",
                (pile["intake_no"],),
            )
        turn = _row(conn, "SELECT * FROM turn_log WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        climate = _row(conn, "SELECT * FROM climate_patrol WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        moisture = _row(conn, "SELECT * FROM moisture_test WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        judge = _row(conn, "SELECT * FROM ferment_judge WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        store = _row(conn, "SELECT * FROM dry_store WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        blend = _row(conn, "SELECT * FROM blend_seal WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,))
        turn_count = conn.execute(
            "SELECT COUNT(*) AS c FROM turn_log WHERE pile_no=? AND status='已翻'", (pile_no,)
        ).fetchone()["c"]
    patrol = _patrol_detail(pile_no)
    snap = {
        "pile_no": pile_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "patrol": patrol,
        "moisture": dict(moisture) if moisture else None,
        "draw": _draw_gate(patrol, moisture),
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
        "turn_count": int(turn_count or 0),
    }
    snap["readiness"] = readiness_from_snapshot(snap)
    return snap


def triage() -> dict[str, Any]:
    """只读阻断提示队列（页面可见中文）。温湿按每堆最新巡检态判，不被历史未巡影骗。"""
    hints: list[dict[str, str]] = []
    with connect() as conn:
        for row in conn.execute("SELECT * FROM leaf_intake WHERE status='待验收'").fetchall():
            hints.append({"kind": "鲜叶待验收", "ref": row["intake_no"], "text": "待验收鲜叶不得立正式渥堆批、不得开温湿巡检"})
        for row in conn.execute("SELECT * FROM pile_batch WHERE status='试堆'").fetchall():
            hints.append({"kind": "试堆", "ref": row["pile_no"], "text": "试堆禁开翻堆"})
        for row in conn.execute("SELECT * FROM pile_batch WHERE status='正式渥堆'").fetchall():
            hints.append({"kind": "正式渥堆", "ref": row["pile_no"], "text": "正式渥堆档禁回改试堆；进行中禁改目标含水工艺档"})
        for row in conn.execute("SELECT * FROM pile_batch WHERE status='已出堆'").fetchall():
            hints.append({"kind": "已出堆", "ref": row["pile_no"], "text": "已出堆禁回退渥堆中"})
        piles = [r["pile_no"] for r in conn.execute("SELECT DISTINCT pile_no FROM pile_batch").fetchall()]
    for pile_no in piles:
        patrol = _patrol_detail(pile_no)
        if patrol["status"] != "已巡" or not patrol["credential"]:
            hints.append({"kind": "温湿未巡", "ref": pile_no, "text": "温湿未巡不得抽水分"})
    with connect() as conn:
        for row in conn.execute("SELECT * FROM moisture_test WHERE status='未测'").fetchall():
            hints.append({"kind": "水分未测", "ref": row["pile_no"], "text": "水分未测不得判发酵终点"})
        for row in conn.execute("SELECT * FROM ferment_judge WHERE status='退堆'").fetchall():
            hints.append({"kind": "退堆", "ref": row["pile_no"], "text": "退堆判定不得封存拼配样"})
        for row in conn.execute("SELECT * FROM ferment_judge WHERE status!='已达终点' OR status IS NULL").fetchall():
            if row["status"] == "退堆":
                continue
            hints.append({"kind": "终点未达", "ref": row["pile_no"], "text": "发酵未达终点禁出堆干仓"})
        for row in conn.execute("SELECT * FROM dry_store WHERE status!='已干仓'").fetchall():
            hints.append({"kind": "未干仓", "ref": row["pile_no"], "text": "未干仓禁立拼配样"})
        for row in conn.execute("SELECT * FROM blend_seal WHERE status='草稿拼配'").fetchall():
            hints.append({"kind": "草稿拼配", "ref": row["blend_no"], "text": "草稿拼配不得冒充已封存"})
        for row in conn.execute("SELECT * FROM blend_seal WHERE status='已封存'").fetchall():
            hints.append({"kind": "已封存", "ref": row["blend_no"], "text": "已封存禁回改草稿拼配"})
    return {"count": len(hints), "items": hints[:80]}


def board() -> dict[str, Any]:
    """仓内主链看板：按渥堆批汇总 readiness。"""
    with connect() as conn:
        piles = conn.execute("SELECT pile_no, status FROM pile_batch ORDER BY id").fetchall()
    cards = []
    for p in piles:
        snap = snapshot(p["pile_no"])
        cards.append({
            "pile_no": p["pile_no"],
            "status": p["status"],
            "blocked_count": snap["readiness"]["blocked_count"],
            "summary_zh": snap["readiness"]["summary_zh"],
        })
    return {"count": len(cards), "items": cards}
