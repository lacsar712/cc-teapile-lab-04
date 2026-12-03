# -*- coding: utf-8 -*-
"""TP-F04 rev_b（red archive）· climate_svc 巡检灯。

假绿：巡检灯若只看「有没有一条已巡行」，会把未巡影/越带读数标成可抽绿。
本档只核 climate_svc：
  - 巡检灯逐堆给出最新巡检态，南糯04 必须红灯、未巡
  - 已巡必须带工艺带内读数，越带读数不得点绿
  - 已巡凭证写入切流账册；凭证不得回刷为未巡，也不得重复回刷
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
from seed import seed_data  # noqa: E402
from services import climate_svc  # noqa: E402

PILE = "PILE-南糯04"


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DATA", tmp_path)
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "teapile.sqlite3")
    dbmod.ensure_db()
    seed_data()
    return dbmod


def _light(pile_no: str) -> dict:
    out = climate_svc.patrol_light()
    items = out["items"]
    hit = [i for i in items if i["pile_no"] == pile_no]
    assert hit, f"巡检灯缺少 {pile_no}"
    return hit[0]


def test_patrol_light_unpatrolled_is_red(fresh):
    light = _light(PILE)
    assert light["status"] == "未巡"
    assert light["light"] == "red"
    assert light["credential"] is False
    assert "未巡" in light["text"]


def test_patrol_light_patrolled_is_green_with_credential(fresh):
    light = _light("PILE-景迈03")
    assert light["status"] == "已巡"
    assert light["light"] == "green"
    assert light["credential"] is True


def test_patrolled_with_out_of_band_reading_is_refused(fresh):
    """越带读数（0℃/0%）不得被点成已巡绿。"""
    with pytest.raises(ValueError):
        climate_svc.create_item(
            {
                "patrol_no": "CL-南糯-BAD",
                "pile_no": PILE,
                "temp_c": 0.0,
                "rh_pct": 0.0,
                "status": "已巡",
            },
            "dispatcher",
        )


def test_status_flip_to_patrolled_requires_band(fresh):
    """把 0℃/0% 的未巡行直接改已巡，也是假绿，须拒。"""
    with pytest.raises(ValueError):
        climate_svc.update_status(2, "已巡", "dispatcher")


def test_patrol_credential_cannot_be_reflushed(fresh):
    item = climate_svc.create_item(
        {
            "patrol_no": "CL-南糯-04B",
            "pile_no": PILE,
            "temp_c": 52.0,
            "rh_pct": 78.0,
            "status": "已巡",
        },
        "dispatcher",
    )
    # 已巡凭证入账后，回刷为未巡必须拒绝。
    with pytest.raises(ValueError) as ei:
        climate_svc.update_status(item["id"], "未巡", "dispatcher")
    assert "回刷" in str(ei.value)
