// HARP pages: the few helpers every page uses. Every change goes through
// `post`, which sends the X-HARP header the server requires on anything that
// is not a read (a cross-site form cannot set it).
const HARP = {
  async post(url, body, isForm) {
    const opts = {method: "POST", headers: {"X-HARP": "1"}, credentials: "same-origin"};
    if (isForm) opts.body = body;
    else { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body || {}); }
    const r = await fetch(url, opts);
    let doc = {};
    try { doc = await r.json(); } catch (e) { doc = {error: r.statusText}; }
    if (!r.ok) throw new Error(doc.error || doc.detail || r.statusText);
    return doc;
  },
  async get(url) {
    const r = await fetch(url, {credentials: "same-origin"});
    if (!r.ok) throw new Error(r.statusText);
    return r.json();
  },
  toast(msg, err) {
    let t = document.querySelector(".toast");
    if (!t) { t = document.createElement("div"); t.className = "toast"; document.body.appendChild(t); }
    t.textContent = msg; t.className = "toast on" + (err ? " err" : "");
    clearTimeout(HARP._t); HARP._t = setTimeout(() => t.className = "toast", err ? 9000 : 4000);
  },
  // A button that posts and then reloads or follows the reply.
  async act(btn, url, body, ask) {
    if (ask && !confirm(ask)) return;
    btn.disabled = true;
    try {
      const doc = await HARP.post(url, body);
      HARP.toast(doc.message || "Done");
      if (doc.go) location.href = doc.go; else setTimeout(() => location.reload(), 700);
    } catch (e) { HARP.toast(e.message, true); btn.disabled = false; }
  },
  // Copy a log to the clipboard; falls back to selecting it for Ctrl+C.
  async copyLog(btn, pre) {
    const text = pre ? pre.textContent : "";
    try { await navigator.clipboard.writeText(text); HARP.toast("Log copied (" + text.split("\n").length + " lines shown)"); }
    catch (e) { const r = document.createRange(); r.selectNodeContents(pre); const s = getSelection(); s.removeAllRanges(); s.addRange(r); HARP.toast("Selected - press Ctrl+C to copy"); }
  },
  open(id) { document.getElementById(id).classList.add("open"); },
  close(id) { document.getElementById(id).classList.remove("open"); },
  esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); },
  // Follow a job execution: status line, stages and log tail.
  watch(url, el, every) {
    const tick = async () => {
      try {
        const d = await HARP.get(url);
        const st = d.status || {}, meta = d.meta || {};
        const wait = document.getElementById("waitnote");
        if (wait && d.found) wait.remove();
        const stages = Object.entries(st.stages || {}).map(([k, v]) =>
          `<span class="${HARP.esc(v.state)}">${HARP.esc(k)}</span>`).join("");
        const state = meta.state === "finished" ? (meta.exit === 0 ? "finished" : "failed (exit " + meta.exit + ")") : (meta.state || "waiting to start");
        el.querySelector("[data-state]").textContent = state;
        el.querySelector("[data-message]").textContent = st.message || "";
        el.querySelector("[data-stages]").innerHTML = stages;
        const log = el.querySelector("[data-log]");
        if (log) { const end = log.scrollTop + log.clientHeight >= log.scrollHeight - 20; log.textContent = d.log || ""; if (end) log.scrollTop = log.scrollHeight; }
        if (meta.state === "finished") { el.dispatchEvent(new CustomEvent("finished", {detail: d})); return; }
      } catch (e) { /* try again */ }
      setTimeout(tick, every || 5000);
    };
    tick();
  },
};
document.addEventListener("keydown", e => { if (e.key === "Escape") document.querySelectorAll(".modal.open").forEach(m => m.classList.remove("open")); });
// Sortable tables: click a <th class="sort"> to sort by that column, again to
// reverse. A cell's data-sort wins over its text; m/d/yyyy dates and numbers
// sort as such. The header row stays where it is.
document.addEventListener("click", e => {
  const th = e.target.closest("th.sort");
  if (!th) return;
  const table = th.closest("table"), head = th.parentElement;
  const col = [...head.children].indexOf(th);
  const dir = th.classList.contains("asc") ? -1 : 1;
  head.querySelectorAll("th").forEach(h => h.classList.remove("asc", "desc"));
  th.classList.add(dir === 1 ? "asc" : "desc");
  const key = tr => {
    const td = tr.children[col];
    if (!td) return "";
    let v = td.dataset.sort !== undefined ? td.dataset.sort : td.textContent.trim();
    const d = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(v);
    if (d) v = d[3] + "-" + d[1].padStart(2, "0") + "-" + d[2].padStart(2, "0");
    return v;
  };
  const rows = [...table.querySelectorAll("tr")].filter(r => r !== head && !r.querySelector("th"));
  const body = rows.length ? rows[0].parentElement : null;
  if (!body) return;
  rows.sort((a, b) => {
    const x = key(a), y = key(b), nx = parseFloat(x), ny = parseFloat(y);
    if (x === "" && y !== "") return 1;
    if (y === "" && x !== "") return -1;
    if (!isNaN(nx) && !isNaN(ny) && /^-?[\d.,]+$/.test(x) && /^-?[\d.,]+$/.test(y)) return (nx - ny) * dir;
    return x.localeCompare(y, undefined, {numeric: true}) * dir;
  }).forEach(r => body.appendChild(r));
});
