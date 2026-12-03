# -*- coding: utf-8 -*-
"""TP-F04 双请求抢抽复现脚本 · race_tp_moist_04

两名化验员同刻对同一渥堆批点「抽检」。期望：恰好一条请求成功，
另一条收到 400（同批测次只许一条 / 温湿未巡等拒因）。
用前先把该批温湿补为已巡（--prepare）。

用法：
  python tests/race_tp_moist_04.py --base http://127.0.0.1:13503
  python tests/race_tp_moist_04.py --base http://127.0.0.1:13503 --prepare
退出码：0=恰好一端成功（或未巡时两端被拦）；1=两端都成功（红）；2=已巡却两端都失败；3=准备步骤失败。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.request

PILE = "PILE-南糯04"
PILOT = "CL-南糯-04R"


def _request(base: str, method: str, path: str, body: dict | None, token: str | None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Teapile-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            payload = {}
        return exc.code, payload
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:13503")
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="teapile")
    ap.add_argument("--prepare", action="store_true", help="先为南糯04补一条已巡凭证")
    args = ap.parse_args()

    status, payload = _request(args.base, "POST", "/api/login",
                               {"username": args.user, "password": args.password}, None)
    token = (payload or {}).get("token")
    if status != 200 or not token:
        print(f"[race] 登录失败 status={status} payload={payload}")
        return 3

    if args.prepare:
        status, payload = _request(args.base, "POST", "/api/climates", {
            "patrol_no": PILOT,
            "pile_no": PILE,
            "temp_c": 52.0,
            "rh_pct": 78.0,
            "status": "已巡",
        }, token)
        print(f"[race] 已巡凭证 status={status} payload={payload}")
        if status != 200:
            return 3

    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []

    def draw(lab: str) -> None:
        body = {
            "test_no": f"MS-南糯-R-{lab}",
            "pile_no": PILE,
            "moisture_pct": 19.2,
            "status": "未测",
            "note": f"抢抽-{lab}",
        }
        try:
            barrier.wait(timeout=10)
            results.append(_request(args.base, "POST", "/api/moistures", body, token))
        except threading.BrokenBarrierError:
            results.append((0, {"error": "barrier 超时"}))

    threads = [threading.Thread(target=draw, args=(lab,)) for lab in ("甲", "乙")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    for idx, (st, body) in enumerate(results):
        print(f"[race] 端点{idx + 1} status={st} body={body}")

    ok = sum(1 for st, _ in results if st == 200)
    if len(results) != 2:
        print("[race] 结果数异常")
        return 2
    if ok == 1:
        print("[race] PASS：一端成功、一端被拒")
        return 0
    if ok == 2:
        print("[race] FAIL：两端都成功（叠了双份测次）")
        return 1
    if not args.prepare and all("未巡" in str(body.get("error", "")) for _, body in results):
        print("[race] PASS：未巡时两端都被闸口拦下，未落测次")
        return 0
    print("[race] FAIL：两端都失败（已巡时本应一端成功）")
    return 2


if __name__ == "__main__":
    sys.exit(main())
