# 渥堆发酵仓 · cc-teapile-lab

普洱熟茶渥堆发酵合规台（其他垂类 · 茶叶渥堆发酵）。

- 端口：**13500**
- 栈：Bottle + Waitress；多 HTML 真翻页 + 顶栏赭石茶青胶囊
- 主链：鲜叶入仓 → 渥堆批 → 翻堆 → 温湿巡检 → 水分抽检 → 发酵终点 → 出堆干仓 → 拼配封存
- 登录：`dispatcher` / `teapile`（最高权限，登录页已预填）；`observer` / `teapile`（只读）
- 禁止做成窑火/冷链扣留贯验/色牢度/矿样化验换皮

## TP-F04 抽检闸口（已落定工程形态）

本链只拦「温湿未巡禁抽水分」，其余工序闸口不动。

- **已巡凭证切流**：温湿巡检落「已巡」时，双写一条凭证进渥堆切流账册 `patrol_credential`（唯一被选边）；
  `climate_patrol` 旧轨降为只读明细/归档。应用启动时 `climate_svc.backfill_credentials()` 把旧轨
  历史已巡且读数在工艺带内的行迁入新轨，越带读数不入册。
- **抽检只认被选边**：`moisture_svc.create_item()` 先读切流账册已巡集合，未巡/无凭证拒写且不落行；
  同批测次事务内互斥（`BEGIN IMMEDIATE`），两端同刻抢抽只一端成功。
- **拒回刷**：已巡凭证不得改回未巡；未巡行改已巡须再过工艺带读数校验。
- **巡检灯**：`GET /api/climates/patrol_light` 按每堆最新巡检态点灯，绿=切流账册有凭证。
- **联读锁**：`GET /api/gate/snapshot` 返回 `draw{sampleable,reason}` 与 `patrol{...}`，水分页先看再抽。
- **账实联剔**：`GET /api/moistures/reconcile` 点出旧轨遗留的未巡抽检与同批多测次。

复现夹具（先红后改）：`tests/test_tp_f04_rev_a.py`（moisture_svc）、`tests/test_tp_f04_rev_b.py`
（climate_svc）、`tests/test_tp_f04_rev_c.py`（pile_gate）；双请求抢抽 `tests/race_tp_moist_04.py`。

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-teapile-lab --keep-up
```
