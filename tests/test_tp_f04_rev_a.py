# -*- coding: utf-8 -*-
"""TP-F04 rev_a（red archive）· moisture_svc 抽检闸口。

事故：PILE-南糯04 温湿栏仍是「未巡」，水分席却能落下抽检行；
两名化验员同刻抽同一批会叠双份测次。

本档只核 moisture_svc：
  - 未巡偷抽必须拒写，测次行数不得变多（失败测甲）
  - 同批已有测次必须拒写（同批测次只许一条）
  - 同批两端并发抽检只许一端成功（争用失败测）
  - 账实联剔：遗留的未巡抽检行可被对账识别
"""
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
from seed import seed_data  # noqa: E402
from services import climate_svc, moisture_svc  # noqa: E402

PILE = "PILE-南糯04"


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    """每个用例一套独立账册，避免旧夹具污染。"""
    monkeypatch.setattr(dbmod, "DATA", tmp_path)
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "teapile.sqlite3")
    dbmod.ensure_db()
    seed_data()
    return dbmod


def _count(pile_no: str) -> int:
    with dbmod.connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM moisture_test WHERE pile_no=?", (pile_no,)
            ).fetchone()["c"]
        )


def _draw_payload(test_no: str = "MS-南糯-99") -> dict:
    return {
        "test_no": test_no,
        "pile_no": PILE,
        "moisture_pct": 19.4,
        "status": "未测",
        "note": "未巡偷抽复现",
    }


def test_unpatrolled_draw_refused_and_row_count_stable(fresh):
    """失败测甲：温湿未巡仍写出测次且行数变多。"""
    before = _count(PILE)
    assert before == 0
    with pytest.raises(ValueError) as ei:
        moisture_svc.create_item(_draw_payload(), "lab-甲")
    assert "未巡" in str(ei.value)
    assert _count(PILE) == before, "未巡抽检不得新增测次行"


def test_duplicate_batch_refused(fresh):
    """同批测次只许一条：已存在 MS-01 的 PILE-勐海01 不得再抽。"""
    assert _count("PILE-勐海01") == 1
    with pytest.raises(ValueError) as ei:
        moisture_svc.create_item(
            {
                "test_no": "MS-勐海-98",
                "pile_no": "PILE-勐海01",
                "moisture_pct": 18.2,
                "status": "未测",
            },
            "lab-乙",
        )
    assert "测次" in str(ei.value)
    assert _count("PILE-勐海01") == 1


def test_same_batch_concurrent_draw_only_one_wins(fresh):
    """争用失败测：同一批两端同时抽检不得都成功。"""
    # 先给南糯04补一条合法已巡凭证（读数在工艺带内），闸口只拦未巡。
    climate_svc.create_item(
        {
            "patrol_no": "CL-南糯-04A",
            "pile_no": PILE,
            "temp_c": 52.0,
            "rh_pct": 78.0,
            "status": "已巡",
        },
        "dispatcher",
    )
    assert _count(PILE) == 0

    started = threading.Barrier(4)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(idx: int) -> None:
        payload = _draw_payload(f"MS-南糯-R{idx}")
        try:
            started.wait(timeout=10)
            moisture_svc.create_item(payload, f"lab-{idx}")
            out = "ok"
        except Exception as exc:  # noqa: BLE001 - 争用端任何拒绝都算未赢
            out = f"refused:{exc}"
        with lock:
            outcomes.append(out)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert len(outcomes) == 4
    successes = [o for o in outcomes if o == "ok"]
    assert len(successes) == 1, f"同批并发只许一端成功，实际 {outcomes}"
    assert _count(PILE) == 1


def test_reconcile_flags_legacy_unpatrolled_draw(fresh):
    """账实联剔：徇旧账册里遗留的未巡抽检行必须被对账点出。"""
    with dbmod.connect() as conn:
        conn.execute(
            "INSERT INTO moisture_test(test_no, pile_no, moisture_pct, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("MS-南糯-legacy", PILE, 19.0, "未测", "遗留未巡抽检", "legacy", dbmod.now_iso(), dbmod.now_iso()),
        )
        conn.commit()
    report = moisture_svc.reconcile()
    assert report["ok"] is False
    kinds = [v["kind"] for v in report["violations"]]
    assert "未巡抽检" in kinds
