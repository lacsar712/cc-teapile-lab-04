/* 渥堆发酵仓 · 水分抽检 */
(function () {
  const api = "/api/moistures";
  const title = "水分抽检";

  function setFlash(msg, err) { TP.flash(msg, err); }

  function gateHtml(gate, patrol) {
    const light = patrol && patrol.light === "green"
      ? '<span class="chip ok">已巡</span>'
      : '<span class="chip warn">未巡</span>';
    const cred = patrol && patrol.credential
      ? '<span class="chip ok">切流账册已巡凭证</span>'
      : '<span class="chip warn">无已巡凭证</span>';
    const rows = [
      ["巡检号", patrol && patrol.patrol_no || "—"],
      ["巡检态", (patrol && patrol.status) || "无巡检"],
      ["堆温℃", patrol && patrol.temp_c != null ? patrol.temp_c : "—"],
      ["相对湿度%", patrol && patrol.rh_pct != null ? patrol.rh_pct : "—"],
    ];
    const detail = rows.map(([k, v]) => `<li><b>${k}</b>：${v}</li>`).join("");
    return `<p>${light}${cred}<span class="chip ${gate.sampleable ? "ok" : "warn"}">${gate.sampleable ? "可抽" : "拒抽"}</span>${gate.reason || ""}</p><ul class="hint-list">${detail}</ul>`;
  }

  async function loadGate(pileNo) {
    const box = document.getElementById("gate-box");
    if (!box) return;
    pileNo = (pileNo || "").trim();
    if (!pileNo) {
      box.innerHTML = '<span class="chip warn">温湿未巡不得抽水分</span> 先填渥堆批号，抽检前核对巡检态。';
      return;
    }
    try {
      const snap = await TP.get("/api/gate/snapshot?pile_no=" + encodeURIComponent(pileNo));
      box.innerHTML = gateHtml(snap.draw || { sampleable: false, reason: "温湿未巡不得抽水分" }, snap.patrol || {});
      const submit = document.querySelector("#action-form button[type=submit]");
      if (submit) submit.disabled = !(snap.draw && snap.draw.sampleable);
    } catch (ex) {
      setFlash(ex, true);
    }
  }

  async function refresh() {
    const rows = await TP.get(api);
    TP.renderTable(document.getElementById("data-table"), rows.items || [], ["test_no", "pile_no", "moisture_pct", "status", "note"]);
    const sum = await TP.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    try {
      const rec = await TP.get(api + "/reconcile");
      const box = document.getElementById("reconcile-box");
      if (box) {
        box.innerHTML = rec.ok
          ? '<span class="chip ok">账实相符</span>'
          : '<p class="muted">共 ' + rec.count + ' 条待剔</p><ul class="hint-list">' +
            rec.violations.map(v => `<li><span class="chip warn">${v.kind}</span> ${v.ref} · ${v.text}</li>`).join("") +
            "</ul>";
      }
    } catch (ex) {
      setFlash(ex, true);
    }
  }

  function bind() {
    TP.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => setFlash(e, true));
    const pileInput = document.querySelector('#action-form input[name="pile_no"]');
    if (pileInput) {
      pileInput.addEventListener("input", () => { loadGate(pileInput.value).catch((e) => setFlash(e, true)); });
      pileInput.addEventListener("change", () => { loadGate(pileInput.value).catch((e) => setFlash(e, true)); });
    }
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        // 先核温湿未巡再看抽检，闸口不放行不落行。
        const snap = await TP.get("/api/gate/snapshot?pile_no=" + encodeURIComponent(body.pile_no || ""));
        if (!snap.draw || !snap.draw.sampleable) {
          throw new Error((snap.draw && snap.draw.reason) || "温湿未巡不得抽水分");
        }
        await TP.post(api, body);
        setFlash(title + "已写入", false);
        e.target.reset();
        await refresh();
        await loadGate("");
      } catch (ex) {
        setFlash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const pile = document.getElementById("cross-pile").value.trim();
        const out = await TP.get("/api/gate/snapshot?pile_no=" + encodeURIComponent(pile));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) TP.renderReadiness(readyBox, out.readiness);
      } catch (ex) {
        setFlash(ex, true);
      }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await TP.boot(title);
        await refresh();
        await loadGate("");
      } catch (e) {
        setFlash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
