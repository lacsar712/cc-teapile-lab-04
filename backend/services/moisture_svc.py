# -*- coding: utf-8 -*-
"""渥堆发酵仓 · 水分抽检（茶叶主链，非窑火/冷链/色牢度同骨）。

TP-F04 抽检闸口：只认温湿切流账册的已巡凭证（climate_svc 写入侧）。
  * 最新巡检态未巡、或切流账册无该条凭证 -> 拒抽，测次不落行；
  * 同一渥堆批只许一条测次，事务内互斥，同名两端抢抽只一端成功；
  * reconcile 为账实联剔：旧轨遗留的未巡抽检行逐条点出。
"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM moisture_test ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM moisture_test WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _gate_reason(conn, pile_no: str) -> str | None:
    """抽检闸口（在事务内读切流账册）：可抽返回 None，否则返回中文拒因。"""
    latest = conn.execute(
        "SELECT * FROM climate_patrol WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)
    ).fetchone()
    if not latest or str(latest["status"]) != "已巡":
        return "温湿未巡不得抽水分"
    cred = conn.execute(
        "SELECT * FROM patrol_credential WHERE pile_no=? AND patrol_no=?",
        (pile_no, latest["patrol_no"]),
    ).fetchone()
    if not cred:
        return "温湿未巡不得抽水分（切流账册无已巡凭证）"
    return None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未测')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("test_no") in (None, ""):
        raise ValueError("test_no不能为空")
    if data.get("pile_no") in (None, ""):
        raise ValueError("pile_no不能为空")
    if data.get("moisture_pct") in (None, ""):
        raise ValueError("moisture_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["moisture_pct"] = float(data["moisture_pct"])

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['test_no', 'pile_no', 'moisture_pct', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        # 事务内互斥：闸口读取与插入同批原子化，双端同刻只一端拿得到写权。
        conn.execute("BEGIN IMMEDIATE")
        reason = _gate_reason(conn, str(data["pile_no"]))
        if reason:
            raise ValueError(reason)
        dup = conn.execute(
            "SELECT COUNT(*) AS c FROM moisture_test WHERE pile_no=?", (data["pile_no"],)
        ).fetchone()["c"]
        if dup:
            raise ValueError("该渥堆批已有测次，同批测次只许一条")
        cur = conn.execute(
            "INSERT INTO moisture_test (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("moisture_test", item_id, "create", "水分抽检写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def reconcile() -> dict[str, Any]:
    """账实联剔：逐条对账，点出「未巡抽检」与「同批多测次」。

    未巡抽检判定：按时间戳取该批抽检落行前最近一条巡检态；
    若非已巡（或根本没有巡检行），即为未巡偷抽。跨表 id 不可比，故只用时间戳。
    """
    violations: list[dict[str, Any]] = []
    with connect() as conn:
        rows = conn.execute("SELECT * FROM moisture_test ORDER BY id").fetchall()
        for row in rows:
            at_that_time = conn.execute(
                "SELECT status FROM climate_patrol WHERE pile_no=? AND created_at<=? "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (row["pile_no"], row["created_at"]),
            ).fetchone()
            if not at_that_time or str(at_that_time["status"]) != "已巡":
                violations.append({
                    "kind": "未巡抽检",
                    "ref": row["test_no"],
                    "pile_no": row["pile_no"],
                    "text": "温湿未巡仍落水分测次，须按账实联剔处理",
                })
        for pile_no in conn.execute("SELECT DISTINCT pile_no FROM moisture_test").fetchall():
            p = pile_no["pile_no"]
            n = conn.execute("SELECT COUNT(*) AS c FROM moisture_test WHERE pile_no=?", (p,)).fetchone()["c"]
            if n > 1:
                violations.append({
                    "kind": "同批多测次",
                    "ref": p,
                    "pile_no": p,
                    "text": f"同批测次 {n} 条，只许一条",
                })
    return {"ok": not violations, "count": len(violations), "violations": violations}



def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("moisture_test", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE moisture_test SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("moisture_test", item_id, "status", transition_note("moisture_test", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "水分抽检", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "moisture_svc.py",
        "title": "水分抽检",
        "table": "moisture_test",
        "summary": summarize(),
        "note": "水分抽检写口只服务本工序；下游可读须走 pile_gate 联读。",
    }


def pile_snapshot(pile_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = conn.execute("SELECT * FROM pile_batch WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        intake = None
        if pile:
            intake = conn.execute("SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1", (pile["intake_no"],)).fetchone()
        turn = conn.execute("SELECT * FROM turn_log WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        climate = conn.execute("SELECT * FROM climate_patrol WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_test WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        judge = conn.execute("SELECT * FROM ferment_judge WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        store = conn.execute("SELECT * FROM dry_store WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        blend = conn.execute("SELECT * FROM blend_seal WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
    return {
        "pile_no": pile_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "moisture": dict(moisture) if moisture else None,
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
    }


def tea_check_01() -> str:
    """茶仓值班核对 1：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_02() -> str:
    """茶仓值班核对 2：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_03() -> str:
    """茶仓值班核对 3：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_04() -> str:
    """茶仓值班核对 4：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_05() -> str:
    """茶仓值班核对 5：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_06() -> str:
    """茶仓值班核对 6：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_07() -> str:
    """茶仓值班核对 7：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_08() -> str:
    """茶仓值班核对 8：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_09() -> str:
    """茶仓值班核对 9：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_10() -> str:
    """茶仓值班核对 10：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_11() -> str:
    """茶仓值班核对 11：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_12() -> str:
    """茶仓值班核对 12：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_13() -> str:
    """茶仓值班核对 13：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_14() -> str:
    """茶仓值班核对 14：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_15() -> str:
    """茶仓值班核对 15：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_16() -> str:
    """茶仓值班核对 16：水分抽检与邻工序对照。"""
    s = summarize()
    return '水分抽检核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def tea_bundle() -> list[str]:
    return [fn() for fn in [tea_check_01, tea_check_02, tea_check_03, tea_check_04, tea_check_05, tea_check_06, tea_check_07, tea_check_08, tea_check_09, tea_check_10, tea_check_11, tea_check_12, tea_check_13, tea_check_14, tea_check_15, tea_check_16]]
