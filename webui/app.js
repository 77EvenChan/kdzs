/* 肯度网工作助手 v6.1 前端逻辑 · 当前仅开放 CNCA 检测机构采集 */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDuration = (sec) => {
  sec = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m >= 60) { const h = Math.floor(m / 60); return `${h}:${String(m % 60).padStart(2, "0")}:${String(s).padStart(2, "0")}`; }
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
};
const basename = (p) => String(p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || String(p || "");
function updateStrip() {
  const st = state.settings || {};
  const exportMode = st.auto_export === false ? "手动勾选导出" : "自动导出";
  const exportDir = st.export_dir || "肯度网工作助手采集结果";
  const pm = $("#panelExportMode"); if (pm) pm.textContent = exportMode;
  const pd = $("#panelExportDir"); if (pd) pd.textContent = exportDir;
  const rec = state.history && state.history[0];
  const bottom = $("#bottomLeft");
  if (bottom) {
    if (state.running) bottom.textContent = "正在采集…";
    else if (state.customRunning) bottom.textContent = "正在执行自定义网站采集…";
    else bottom.textContent = rec
      ? `就绪 · 上次任务 ${(rec.time || "").split(" ")[1] || rec.time || ""} · ${rec.province || "多省"} · 命中 ${rec.hits || 0} · ${exportMode} · ${basename(exportDir)}`
      : `就绪 · ${exportMode} · ${basename(exportDir)}`;
  }
}

const state = {
  boot: null,
  settings: {},
  presets: {},
  provinces: [],
  cities: ["全部"],
  counties: ["全部"],
  batchProvinces: [],
  keywords: [],
  advAnd: [],
  advNot: [],
  page: "new",
  running: false,
  hits: [],
  hitsBy: {},
  logs: [],
  checked: new Set(),
  logFrom: 0,
  hitsFrom: 0,
  finishSeq: 0,
  pollTimer: null,
  pollBusy: false,
  live: {},
  finish: null,
  history: [],
  histSelected: null,
  customSites: [],
  customLogFrom: 0,
  customItemFrom: 0,
  customFinishSeq: 0,
  customRunning: false,
  customPoll: null,
  customItems: [],
  failedItems: [],
  retryRunning: false,
  retryPoll: null,
};

async function api(path, method = "GET", body = null) {
  const opt = { method, headers: {} };
  if (body !== null) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const res = await fetch(path, opt);
  const text = await res.text();
  try { return JSON.parse(text); } catch (e) { throw new Error(text.slice(0, 160) || ("HTTP " + res.status)); }
}
function toast(msg, type = "") {
  const wrap = $("#toastWrap");
  const div = document.createElement("div");
  div.className = "toast " + type;
  div.textContent = msg;
  wrap.appendChild(div);
  setTimeout(() => { div.style.opacity = "0"; div.style.transition = "opacity .25s"; setTimeout(() => div.remove(), 260); }, 3200);
}
function openModal(id) { const m = $("#" + id); if (m) m.classList.remove("hidden"); }
function closeModal(id) { const m = $("#" + id); if (m) m.classList.add("hidden"); }
function openInfo({ title, desc = "", body = "", actions = [] }) {
  $("#infoTitle").textContent = title;
  $("#infoDesc").textContent = desc;
  $("#infoBody").innerHTML = body || "";
  const foot = $("#infoFooter");
  foot.innerHTML = "";
  actions.forEach(a => {
    const b = document.createElement("button");
    b.className = "btn " + (a.kind || "btn-secondary");
    b.textContent = a.label;
    b.onclick = () => { if (a.keepOpen !== true) closeModal("infoModal"); if (a.onClick) a.onClick(); };
    foot.appendChild(b);
  });
  openModal("infoModal");
}
const parseList = (text) => Array.from(new Set(String(text || "").split(/[,，、;；\n\r\t]+/).map(s => s.trim()).filter(Boolean)));

/* ================= 页面 / 输出区 / 菜单 ================= */
const PAGE_META = {
  new: { title: "新建采集任务", subtitle: "配置采集范围与筛选规则，右侧“运行摘要”实时联动" },
  results: { title: "采集结果", subtitle: "实时查看扫描进度与命中统计，命中机构显示在下方输出区" },
  history: { title: "任务历史", subtitle: "历次采集条件、数量与导出文件；选中详情见下方输出区" },
  custom: { title: "自定义网站采集", subtitle: "为其他公开网站配置 CSS 选择器抓取规则" },
};
const OUT_TABS = { new: "hits", results: "hits", history: "detail", custom: "custom_results" };
const LOCK_NOTICE = "该功能暂时未解锁，当前版本仅开放检测机构采集。";
const LOCK_TARGETS = [
  { sel: '.nav-item[data-page="custom"]', compact: true },
  { sel: "#view-custom", title: "暂时未解锁", sub: "当前版本仅开放 CNCA 检测机构采集，其余功能暂未开放" },
  { sel: "#panelCustomCard", title: "暂时未解锁", sub: "自定义网站采集暂未开放" },
  { sel: "#monitorSection", title: "暂时未解锁", sub: "定时增量监控暂未开放" },
];
function applyUnlockMasks() {
  const icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';
  LOCK_TARGETS.forEach(t => {
    const el = $(t.sel);
    if (!el || el.querySelector(".unlock-mask")) return;
    el.classList.add("lock-host");
    const mask = document.createElement("span");
    mask.className = "unlock-mask" + (t.compact ? " mask-compact" : "");
    mask.innerHTML = `<span class="lock-icon">${icon}</span><span class="lock-title">${esc(t.title || "暂时未解锁")}</span>` +
      (t.sub ? `<span class="lock-sub">${esc(t.sub)}</span>` : "");
    el.appendChild(mask);
  });
  const om = $("#outputUnlockMask");
  if (om && !om.querySelector(".unlock-mask")) {
    om.innerHTML = `<span class="lock-icon">${icon}</span><span class="lock-title">暂时未解锁</span><span class="lock-sub">当前版本仅开放检测机构采集</span>`;
    om.classList.add("hidden");
  }
}
function switchOutTab(which) {
  $$(".tab[data-out]").forEach(t => t.classList.toggle("active", t.dataset.out === which));
  ["hits", "failed", "log", "detail", "custom_results", "custom_log"].forEach(k => {
    const pane = $("#pane-" + k);
    if (pane) pane.classList.toggle("hidden", k !== which);
  });
  if (which === "detail") renderHistoryDetail();
  if (which === "failed") renderFailed();
}
function switchPage(name) {
  state.page = name;
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + name));
  $$(".nav-item[data-page]").forEach(b => b.classList.toggle("active", b.dataset.page === name));
  const meta = PAGE_META[name] || PAGE_META.new;
  const title = $("#mainTitle"); if (title) title.textContent = meta.title;
  const sub = $("#mainSub"); if (sub) sub.textContent = meta.subtitle || "";
  $$(".panel-card[data-for]").forEach(card => {
    const list = (card.dataset.for || "").split(/\s+/);
    card.classList.toggle("show", list.includes("all") || list.includes(name));
  });
  ["outTabsMain", "outTabsHistory", "outTabsCustom"].forEach(id => {
    const el = $("#" + id); if (el) el.classList.add("hidden");
  });
  const tabsId = name === "history" ? "outTabsHistory" : (name === "custom" ? "outTabsCustom" : "outTabsMain");
  const tabs = $("#" + tabsId); if (tabs) tabs.classList.remove("hidden");
  const output = $("#outputArea");
  if (output) output.classList.toggle("lock-now", name === "custom");
  const om = $("#outputUnlockMask");
  if (om) om.classList.toggle("hidden", name !== "custom");
  if (name === "custom") toast(LOCK_NOTICE);
  switchOutTab(OUT_TABS[name] || "hits");
  const ab = $(".area-body"); if (ab) ab.scrollTop = 0;
  closeMenu();
  if (name === "history") loadHistory();
  if (name === "custom") loadCustomSites();
  if (name === "new") updateSummary();
}
function closeMenu() {
  const dd = $("#menuDropdown");
  if (dd) dd.classList.add("hidden");
  $$(".menu-btn.open").forEach(b => b.classList.remove("open"));
}
function openMenu(btn) {
  const dd = $("#menuDropdown");
  const key = btn.dataset.menu;
  const menu = MENUS[key];
  if (!dd || !menu) return;
  const wasOpen = !dd.classList.contains("hidden") && btn.classList.contains("open");
  dd.innerHTML = "";
  menu.forEach(item => {
    if (item.sep) { const s = document.createElement("div"); s.className = "menu-sep"; dd.appendChild(s); return; }
    const row = document.createElement("button");
    row.className = "menu-item";
    row.type = "button";
    row.innerHTML = `<span>${esc(item.label)}</span>${item.accel ? `<span class="accel">${esc(item.accel)}</span>` : ""}`;
    row.addEventListener("click", () => { closeMenu(); if (item.run) item.run(); });
    dd.appendChild(row);
  });
  if (wasOpen) { closeMenu(); return; }
  $$(".menu-btn.open").forEach(b => b.classList.remove("open"));
  btn.classList.add("open");
  dd.style.left = Math.max(6, btn.offsetLeft + $(".menubar-left").offsetLeft) + "px";
  dd.classList.remove("hidden");
}
function showAbout() {
  openInfo({
    title: "关于肯度网工作助手",
    desc: "v6.1 · 传统菜单栏 + 现代三栏工作台",
    body: `<div class="panel-line">面向肯度网招投标 / 检测机构业务的本机采集、筛选与导出工具。</div>
      <div class="panel-line" style="margin-top:6px">当前版本专注 CNCA 检测机构采集（条件试跑、异常机构重跑、实时速率）；自定义网站采集与定时增量监控暂时未解锁。</div>
      <div class="panel-line muted" style="margin-top:6px">所有数据仅在本机处理，不上传任何服务器；支持断点续跑与失败自动重跑。</div>`,
    actions: [{ label: "知道了", kind: "btn-primary" }],
  });
}
async function clearCurrentCheckpoint() {
  if (state.running || state.customRunning) { toast("请先停止当前任务再清理断点", "error"); return; }
  openInfo({
    title: "清理断点缓存",
    desc: "按当前“新建采集”条件清除对应的未完成进度，下次启动将从头采集。已导出的文件不受影响。",
    actions: [
      { label: "取消", kind: "btn-ghost" },
      { label: "确认清理", kind: "btn-primary", onClick: async () => {
        try {
          const r = await api("/api/checkpoints/clear", "POST", currentFormPayload());
          if (r.ok) toast(r.count ? `已清理 ${r.count} 个断点缓存` : "当前条件没有断点缓存", "success");
          else toast(r.error || "清理失败", "error");
        } catch (e) { toast("清理失败：" + e.message, "error"); }
      } },
    ],
  });
}
function resetSplitter() {
  const main = $("#mainArea");
  if (main) main.style.flex = "0 0 56%";
}
const MENUS = {
  file: [
    { label: "新建采集任务", accel: "F5", run: () => switchPage("new") },
    { label: "多省批量队列…", run: openBatch },
    { label: "检测官网连通性", run: probeSite },
    { sep: true },
    { label: "打开导出文件夹", run: () => openPath(state.settings.export_dir || (state.boot && state.boot.export_dir) || "", "folder") },
    { label: "打开程序数据目录", run: () => openPath((state.boot && state.boot.data_dir) || "", "folder") },
    { label: "清理当前条件断点", run: clearCurrentCheckpoint },
    { sep: true },
    { label: "退出", run: async () => { try { await api("/api/quit", "POST", {}); } catch (e) { window.close(); } } },
  ],
  edit: [
    { label: "高级筛选条件…", run: openAdvanced },
    { label: "清空关键词", run: () => { state.keywords = []; state.advAnd = []; state.advNot = []; renderKeywords(); updateKwMeta(); } },
    { sep: true },
    { label: "设置…", run: openSettings },
  ],
  window: [
    { label: "新建采集", run: () => switchPage("new") },
    { label: "采集结果", run: () => switchPage("results") },
    { label: "任务历史", run: () => switchPage("history") },
    { label: "自定义网站（未解锁）", run: () => { switchPage("custom"); toast(LOCK_NOTICE); } },
    { sep: true },
    { label: "重置主 / 输出区比例", run: resetSplitter },
  ],
  help: [
    { label: "使用说明", run: () => openModal("helpModal") },
    { label: "关于肯度网工作助手", run: showAbout },
  ],
};

/* ================= 新建采集表单 ================= */
function fillSelect(sel, values, value) {
  sel.innerHTML = values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  if (value != null && values.includes(value)) sel.value = value;
  else if (values.length) sel.value = values[0];
}
function presetCfg() { return state.presets[$("#fPreset").value] || { keywords: [], filtering: true }; }

async function loadCities(province, keepValue) {
  try {
    const r = await api("/api/regions?province=" + encodeURIComponent(province));
    state.cities = r.cities && r.cities.length ? r.cities : ["全部"];
    fillSelect($("#fCity"), state.cities, keepValue || "全部");
    await loadCounties(province, $("#fCity").value, "全部");
  } catch (e) { toast("加载地区失败：" + e.message, "error"); }
}
async function loadCounties(province, city, keepValue) {
  try {
    const r = await api("/api/regions?province=" + encodeURIComponent(province) + "&city=" + encodeURIComponent(city));
    state.counties = r.counties && r.counties.length ? r.counties : ["全部"];
    const dl = $("#countyList");
    dl.innerHTML = state.counties.filter(x => x !== "全部").map(x => `<option value="${esc(x)}"></option>`).join("");
    if (keepValue == null) $("#fCounty").value = "全部";
  } catch (e) { /* ignore */ }
}
function onProvinceChange() {
  if (state.batchProvinces.length) return;
  loadCities($("#fProvince").value);
  updateSummary();
}
function onCityChange() {
  if (state.batchProvinces.length) return;
  loadCounties($("#fProvince").value, $("#fCity").value, null);
  updateSummary();
}
function renderKeywords() {
  const box = $("#kwChips");
  const chipBox = $("#kwChipBox");
  const inp = $("#kwInput");
  const disabled = $("#fPreset").value === "全部（不筛选）";
  chipBox.classList.toggle("disabled", disabled);
  inp.disabled = disabled;
  $("#btnAddKw").disabled = disabled;
  if (disabled) {
    box.innerHTML = '<span class="kw-empty">当前为“全部（不筛选）”，不按能力关键词筛选</span>';
    return;
  }
  if (!state.keywords.length) {
    box.innerHTML = '<span class="kw-empty">尚未添加关键词。在下方输入后按回车或逗号添加，也可点击“高级条件”组合条件。</span>';
    return;
  }
  box.innerHTML = state.keywords.map((k, i) => `<span class="kw-chip">${esc(k)}<button type="button" data-kw="${i}" title="移除该关键词">×</button></span>`).join("");
}
function setKeywords(list) {
  state.keywords = parseList(Array.isArray(list) ? list.join("、") : list);
  renderKeywords();
  updateKwMeta();
}
function addKeywordsFromInput() {
  const inp = $("#kwInput");
  const parts = parseList(inp.value);
  if (!parts.length) return;
  parts.forEach(p => { if (!state.keywords.includes(p)) state.keywords.push(p); });
  inp.value = "";
  renderKeywords();
  updateKwMeta();
}
function applyPresetKeywords(preset) {
  if (preset === "全部（不筛选）") {
    state.keywords = [];
  } else if (preset === "自定义关键词") {
    state.keywords = [];
  } else {
    state.keywords = ((state.presets[preset] || {}).keywords || []).slice();
  }
  renderKeywords();
  updateKwMeta();
}
function updateKwMeta() {
  const preset = $("#fPreset").value;
  const kws = state.keywords;
  $("#kwCount").textContent = preset === "全部（不筛选）" ? "不筛选" : `共 ${kws.length} 个`;
  const a = state.advAnd.length, n = state.advNot.length;
  if (preset === "全部（不筛选）") $("#advSummary").textContent = "高级条件：当前为“全部（不筛选）”，不生效";
  else if (a || n) $("#advSummary").textContent = `高级条件：同时具备 ${a} 项 ｜ 排除词 ${n} 项（点击“高级条件”修改）`;
  else $("#advSummary").textContent = "高级条件：未设置同时具备 / 排除项";
  updateSummary();
}
function updateBatchUI() {
  const on = state.batchProvinces.length > 0;
  const sum = $("#batchSummary");
  if (on) {
    const names = state.batchProvinces.slice(0, 6).map(p => p.replace(/省|市|自治区|壮族|回族|维吾尔/g, "")).join("、");
    sum.innerHTML = `批量：${esc(names)}${state.batchProvinces.length > 6 ? " 等" : ""}（${state.batchProvinces.length} 省） · 点击修改`;
    sum.classList.remove("hidden");
  } else {
    sum.classList.add("hidden");
  }
  $("#fProvince").disabled = on;
  $("#fCity").disabled = on;
  $("#fCounty").disabled = on;
  updateSummary();
}
function updateSummary() {
  if (!$("#sumScope")) return;
  const prov = $("#fProvince").value;
  let scope;
  if (state.batchProvinces.length) {
    const names = state.batchProvinces.slice(0, 6).map(p => p.replace(/省|市|自治区|壮族|回族|维吾尔/g, "")).join("、");
    scope = `多省批量（${state.batchProvinces.length} 省）：${names}${state.batchProvinces.length > 6 ? " 等" : ""}`;
  } else {
    const parts = [prov];
    const c = $("#fCity").value, ct = $("#fCounty").value.trim();
    if (c && c !== "全部") parts.push(c);
    if (ct && ct !== "全部") parts.push(ct);
    scope = parts.join(" · ");
  }
  $("#sumScope").textContent = scope;
  const preset = $("#fPreset").value;
  $("#sumPreset").textContent = preset;
  if (preset === "全部（不筛选）") $("#sumKw").textContent = "不筛选，导出范围内全部机构";
  else {
    let t = `任一命中 ${state.keywords.length} 项`;
    if (state.advAnd.length) t += `；同时具备 ${state.advAnd.length} 项`;
    if (state.advNot.length) t += `；排除词 ${state.advNot.length} 项`;
    $("#sumKw").textContent = t;
  }
  let mc = parseInt($("#fMaxCount").value || "0", 10);
  if (isNaN(mc) || mc < 0) mc = 0;
  $("#sumQuota").textContent = mc <= 0 ? "全部候选机构" : `${mc} 家符合条件（采满即停）`;
  $("#sumCert").textContent = $("#fOnlyValid").checked ? "仅有效证书" : "全部证书状态";
  const st = state.settings || {};
  const folder = basename(st.export_dir || "肯度网工作助手采集结果");
  $("#sumExport").textContent = `${st.auto_export === false ? "手动勾选导出" : "自动导出"} · ${folder}`;
  updateStrip();
}
function applySettingsToForm() {
  const s = state.settings || {};
  fillSelect($("#fProvince"), state.provinces, s.province || "山东省");
  $("#fProvince").disabled = false;
  state.batchProvinces = Array.isArray(s.batch_provinces) ? s.batch_provinces.filter(p => state.provinces.includes(p)) : [];
  if (state.batchProvinces.length === 1) state.batchProvinces = [];
  fillSelect($("#fPreset"), Object.keys(state.presets), s.preset || "环境检测（默认）");
  state.advAnd = Array.isArray(s.and_keywords) ? s.and_keywords.slice() : [];
  state.advNot = Array.isArray(s.not_keywords) ? s.not_keywords.slice() : [];
  $("#fOnlyValid").checked = s.only_valid !== false;
  $("#fMaxCount").value = s.max_count != null ? String(s.max_count) : "10";
  loadCities($("#fProvince").value, s.city || "全部").then(() => {
    if (s.county && s.county !== "全部") $("#fCounty").value = s.county;
    updateBatchUI();
  });
  const recKw = typeof s.keywords === "string" ? parseList(s.keywords) : (Array.isArray(s.keywords) ? s.keywords.slice() : []);
  if ($("#fPreset").value === "全部（不筛选）") applyPresetKeywords("全部（不筛选）");
  else if (recKw.length) setKeywords(recKw);
  else applyPresetKeywords($("#fPreset").value);
  updateBatchUI();
  updateSummary();
}

/* ================= 高级条件 / 多省 / 设置 弹窗 ================= */
function openAdvanced() {
  if ($("#fPreset").value === "全部（不筛选）") { toast("当前为“全部（不筛选）”，高级条件不生效。请先切换筛选类型。"); return; }
  $("#advOr").value = state.keywords.join("、");
  $("#advAnd").value = state.advAnd.join("、");
  $("#advNot").value = state.advNot.join("、");
  openModal("advancedModal");
}
function saveAdvanced() {
  const or = parseList($("#advOr").value), and = parseList($("#advAnd").value), not = parseList($("#advNot").value);
  if (!or.length && !and.length) { toast("请至少填写“任一命中”或“同时具备”中的一项。", "error"); return; }
  state.advAnd = and; state.advNot = not;
  setKeywords(or);
  closeModal("advancedModal");
}
function openBatch() {
  const grid = $("#batchGrid");
  const checked = state.batchProvinces.length ? new Set(state.batchProvinces) : new Set([$("#fProvince").value]);
  grid.innerHTML = state.provinces.map(p => `
    <label class="batch-item check">
      <input type="checkbox" value="${esc(p)}" ${checked.has(p) ? "checked" : ""}>
      <span class="check-box"></span><span>${esc(p)}</span>
    </label>`).join("");
  openModal("batchModal");
}
function setBatchChecks(val) { $$("#batchGrid input[type=checkbox]").forEach(i => i.checked = val); }
function confirmBatch() {
  const selected = $$("#batchGrid input[type=checkbox]:checked").map(i => i.value);
  if (!selected.length) { state.batchProvinces = []; }
  else if (selected.length === 1) {
    state.batchProvinces = [];
    $("#fProvince").value = selected[0];
    loadCities(selected[0]);
  } else state.batchProvinces = selected; // 按省份列表顺序
  updateBatchUI();
  closeModal("batchModal");
}
function openSettings() {
  const s = state.settings || {};
  $("#sAutoExport").checked = s.auto_export !== false;
  $("#sExportDir").value = s.export_dir || "";
  $("#sSplitCity").checked = !!s.split_city;
  const labels = (state.boot && state.boot.column_labels) || {};
  const opts = (state.boot && state.boot.optional_columns) || [];
  const chosen = new Set(Array.isArray(s.export_columns) ? s.export_columns : opts);
  $("#sColumns").innerHTML = opts.map(k => `
    <label class="check"><input type="checkbox" value="${esc(k)}" ${chosen.has(k) ? "checked" : ""}>
    <span class="check-box"></span><span>${esc(labels[k] || k)}</span></label>`).join("");
  const mc = (state.boot && state.boot.monitor_config) || {};
  $("#sMonitorTime").value = mc.time || "08:00";
  $("#monitorStatus").textContent = (state.boot && state.boot.monitor_created) ? "当前状态：已创建每日计划任务" : "当前状态：未创建计划任务";
  $("#monitorStatus").style.color = "";
  openModal("settingsModal");
}
async function saveSettings(close = true) {
  const payload = {
    auto_export: $("#sAutoExport").checked,
    export_dir: $("#sExportDir").value.trim(),
    split_city: $("#sSplitCity").checked,
    export_columns: $$("#sColumns input:checked").map(i => i.value),
  };
  try {
    const r = await api("/api/settings", "POST", payload);
    if (r.ok) {
      state.settings = Object.assign({}, state.settings, r.settings || payload);
      updateSummary();
      if (close) { closeModal("settingsModal"); toast("设置已保存", "success"); }
    } else toast(r.error || "保存失败", "error");
  } catch (e) { toast("保存失败：" + e.message, "error"); }
}
async function pickFolder() {
  try {
    const r = await api("/api/pick_folder", "POST", { initial: $("#sExportDir").value || "" });
    if (r.ok && r.path) $("#sExportDir").value = r.path;
    else if (r.error) toast("无法打开文件夹选择器：" + r.error, "error");
  } catch (e) { toast("选择失败：" + e.message, "error"); }
}
function currentFormPayload() {
  return {
    province: $("#fProvince").value,
    provinces: state.batchProvinces.slice(),
    city: state.batchProvinces.length ? "全部" : $("#fCity").value,
    county: state.batchProvinces.length ? "全部" : $("#fCounty").value,
    preset: $("#fPreset").value,
    keywords: $("#fPreset").value === "全部（不筛选）" ? [] : state.keywords.slice(),
    and_keywords: $("#fPreset").value === "全部（不筛选）" ? [] : state.advAnd.slice(),
    not_keywords: $("#fPreset").value === "全部（不筛选）" ? [] : state.advNot.slice(),
    only_valid: $("#fOnlyValid").checked,
    max_count: $("#fMaxCount").value,
  };
}
async function monitorCreate() {
  await saveSettings(false);
  const payload = Object.assign(currentFormPayload(), { time: $("#sMonitorTime").value.trim() });
  try {
    const r = await api("/api/monitor/create", "POST", payload);
    const el = $("#monitorStatus");
    if (r.ok) {
      el.textContent = `当前状态：已创建每日定时任务（每天 ${r.time}）`;
      el.style.color = "#047857";
      toast("已创建每日定时任务", "success");
    } else {
      el.textContent = `创建失败：${r.error || r.message || "未知错误"}`;
      el.style.color = "#DC2626";
      toast("创建定时任务失败", "error");
    }
  } catch (e) { toast("创建失败：" + e.message, "error"); }
}
async function monitorDelete() {
  try {
    const r = await api("/api/monitor/delete", "POST", {});
    const el = $("#monitorStatus");
    if (r.ok) { el.textContent = "当前状态：已删除计划任务"; el.style.color = ""; toast("已删除定时任务"); }
    else { el.textContent = "删除失败：" + (r.message || "未知错误"); el.style.color = "#DC2626"; }
  } catch (e) { toast("删除失败：" + e.message, "error"); }
}

/* ================= 采集运行 ================= */
function resetRunUI() {
  state.hits = []; state.hitsBy = {}; state.logs = [];
  state.checked = new Set(); state.logFrom = 0; state.hitsFrom = 0; state.finishSeq = 0; state.finish = null;
  $("#hitsBody").innerHTML = "";
  $("#logBox").innerHTML = "";
  $("#searchInput").value = "";
  $("#fCityFilter").innerHTML = "<option>全部地市</option>";
  $("#fCatFilter").innerHTML = "<option>全部类别</option>";
  $("#fSort").value = "按序号";
  $("#mScanned").textContent = "0"; $("#mScannedSub").textContent = "共 0 家";
  $("#mHits").textContent = "0"; $("#mHitsSub").textContent = "命中率 0.0%";
  $("#mRate").textContent = "0.0%"; $("#mTime").textContent = "00:00"; $("#mTimeSub").textContent = "预计剩余 --:--";
  $("#progressStatus").textContent = "正在启动采集…";
  $("#progressPct").textContent = "0%";
  $("#progressFill").style.width = "0%";
  $("#progressCurrent").textContent = "正在初始化后台会话，请稍候…";
  $("#tabHitsCount").textContent = "0";
  $("#tabFailedCount").textContent = "0";
  $("#failedBody").innerHTML = "";
  $("#failedEmpty").classList.remove("show");
  $("#btnRetryFailed").disabled = true;
  $("#failedTip").textContent = "能力明细查询失败的机构；任务结束前已自动重跑一次，仍失败的可手动重跑。";
  state.failedItems = [];
  const pm = $("#progressMeta");
  if (pm) pm.textContent = "12 线程并发 · 失败自动重跑";
  $("#btnExportSelected").innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg> 导出所选 (0)';
  $("#navResultBadge").classList.add("hidden");
  updateHitsEmpty();
  renderHits();
}
function updateRunningUI(running) {
  state.running = running;
  $("#btnStart").disabled = running;
  $("#btnStart").innerHTML = running
    ? '<span class="spinner"></span> 采集中…'
    : '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l11-6.5a1 1 0 0 0 0-1.72l-11-6.5A1 1 0 0 0 8 5.5z"/></svg> 开始采集';
  $("#btnStopNew").disabled = !running;
  $("#btnStopResults").classList.toggle("hidden", !running);
  const dot = $("#sideDot");
  dot.classList.toggle("busy", running);
  const pf = $("#progressFill");
  if (pf) pf.classList.toggle("running", running);
  const pv = $("#btnPreview"); if (pv) pv.disabled = running;
  if ($("#btnRetryFailed")) renderFailed();
  $("#sideStatus").textContent = running ? "采集中…" : "就绪 · 本机运行";
  updateStrip();
}
function startPolling() {
  stopPolling();
  state.pollTimer = setInterval(pollStatus, 320);
  pollStatus();
}
function stopPolling() {
  if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
}
async function pollStatus() {
  if (state.pollBusy) return;
  if (!state.running && !state.pollTimer) return;
  state.pollBusy = true;
  try {
    const r = await api(`/api/status?log_from=${state.logFrom}&hits_from=${state.hitsFrom}`);
    if (r.logs && r.logs.length) {
      r.logs.forEach(l => appendLog(l));
      state.logFrom = r.new_logs_total;
    }
    if (r.hits && r.hits.length) {
      r.hits.forEach(h => { state.hits.push(h); state.hitsBy[String(h.certId)] = h; });
      state.hitsFrom = r.hits_total;
      $("#tabHitsCount").textContent = String(state.hits.length);
      const badge = $("#navResultBadge");
      badge.textContent = String(state.hits.length);
      badge.classList.toggle("hidden", !state.hits.length);
      rebuildFilterOptions();
      renderHits();
    }
    state.live = r.live || {};
    if (Array.isArray(r.failed_items)) { state.failedItems = r.failed_items; renderFailed(); }
    updateLiveView(r);
    if (r.finish && r.finish.seq > state.finishSeq) {
      state.finishSeq = r.finish.seq;
      state.finish = r.finish;
      if (!r.running) {
        updateRunningUI(false);
        stopPolling();
        handleFinish(r.finish);
      }
    } else if (!r.running && state.running) {
      updateRunningUI(false);
      stopPolling();
    }
  } catch (e) {
    // 忽略轮询偶发错误
  } finally { state.pollBusy = false; }
}
function appendLog(l) {
  state.logs.push(l);
  const box = $("#logBox");
  const div = document.createElement("div");
  div.className = "log-line " + (l.level || "");
  div.innerHTML = `<span class="log-time">[${esc(l.t || "")}]</span>${esc(l.msg || "")}`;
  box.appendChild(div);
  if (state.logs.length > 2500) { box.removeChild(box.firstChild); }
  box.scrollTop = box.scrollHeight;
}
function updateLiveView(r) {
  const live = r.live || {};
  const running = r.running;
  const n = live.batch_n || 1, idx = live.batch_idx || 0;
  const prefix = n > 1 ? `第 ${idx + 1}/${n} 个省份 · ` : "";
  const ls = live.local_scanned || 0, lt = live.local_total || 0, lh = live.local_hits || 0;
  const bs = live.base_scanned || 0, bh = live.base_hits || 0;
  const quota = live.quota || 0;
  const phase = live.phase || "idle";
  const scanned = bs + ls;
  const hitsCount = state.hits.length;
  $("#mScanned").textContent = String(scanned);
  $("#mScannedSub").textContent = lt ? `共 ${lt} 家${n > 1 ? "（本省）" : ""}` : "共 0 家";
  $("#mHits").textContent = String(hitsCount);
  const rate = scanned ? (hitsCount / scanned * 100) : 0;
  if (n > 1) $("#mHitsSub").textContent = `已累计命中 ${hitsCount} 家`;
  else if (quota > 0) $("#mHitsSub").textContent = `目标 ${quota} 家（${Math.min(lh, quota)}/${quota}）`;
  else $("#mHitsSub").textContent = `命中率 ${rate.toFixed(1)}%`;
  $("#mRate").textContent = `${rate.toFixed(1)}%`;
  const pm = $("#progressMeta");
  if (pm) {
    const speed = Number(live.speed || 0);
    pm.textContent = `12 线程并发 · ${speed ? "速率 " + speed + " 家/秒 · " : ""}异常 ${state.failedItems.length} 家`;
  }
  if (running) {
    const now = Date.now() / 1000;
    const start = live.start || now;
    $("#mTime").textContent = fmtDuration(now - start);
    if (phase === "list") {
      const pct = lt ? Math.min(100, ls / lt * 100) : 0;
      $("#progressStatus").textContent = prefix + (quota > 0 ? "正在加载候选列表" : "正在读取企业列表");
      $("#progressPct").textContent = prefix.includes("省份") ? "" : `加载列表 ${ls}/${lt} 页`;
      if (n === 1) $("#progressPct").textContent = `加载列表 ${ls}/${lt} 页`;
      $("#progressFill").style.width = pct + "%";
      $("#progressCurrent").textContent = `已加载 ${ls}/${lt} 页${lt ? `，共 ${lt} 家机构` : ""}`;
      $("#mTimeSub").textContent = "预计剩余 --:--";
    } else if (phase === "detail") {
      let pct, pctLabel;
      if (quota > 0) {
        pct = Math.min(100, lh / Math.max(1, quota) * 100);
        pctLabel = `目标 ${Math.min(lh, quota)}/${quota}`;
      } else {
        pct = lt ? Math.min(100, ls / Math.max(1, lt) * 100) : 0;
        pctLabel = pct.toFixed(0) + "%";
      }
      $("#progressStatus").textContent = prefix + (quota > 0 ? "正在采集符合条件机构" : "正在核验场所能力");
      $("#progressPct").textContent = pctLabel;
      $("#progressFill").style.width = pct + "%";
      $("#progressCurrent").textContent = live.current ? `正在核验：${live.current}` : "正在核验场所能力…";
      const elapsedJob = Math.max(0.1, now - (live.job_start || start));
      let remainSec = null;
      if (quota > 0) {
        if (lh >= quota) remainSec = 0;
        else if (lh > 0 && ls >= 3) { const est = ls / lh * quota; remainSec = elapsedJob / Math.max(1, ls) * Math.max(0, est - ls); }
      } else if (lt && ls >= 3) remainSec = elapsedJob / ls * Math.max(0, lt - ls);
      $("#mTimeSub").textContent = remainSec == null ? "预计剩余 --:--" : "预计剩余 " + fmtDuration(remainSec);
    } else {
      $("#progressStatus").textContent = prefix + "正在启动采集…";
      $("#progressPct").textContent = "0%";
      $("#progressFill").style.width = "0%";
      $("#progressCurrent").textContent = "正在初始化后台会话，请稍候…";
    }
  }
}
async function startRun(resume = null) {
  if (state.running) { switchPage("results"); return; }
  const payload = Object.assign(currentFormPayload(), {});
  if (resume) payload.resume = resume;
  try {
    const r = await api("/api/start", "POST", payload);
    if (!r.ok) {
      if (r.needs_confirm) {
        const lines = (r.existing || []).slice(0, 8).map(x => `<div class="info-file">${esc(x.province)}：已扫描 ${x.scanned} / 候选 ${x.total}，已命中 ${x.hits}</div>`).join("");
        openInfo({
          title: "发现未完成任务", desc: "以下任务存在未完成进度，是否继续上次进度？",
          body: lines,
          actions: [
            { label: "重新开始", kind: "btn-secondary", onClick: () => startRun("fresh") },
            { label: "继续上次进度", kind: "btn-primary", onClick: () => startRun("continue") },
          ],
        });
        return;
      }
      toast(r.error || "启动失败", "error");
      return;
    }
    resetRunUI();
    state.running = true;
    updateRunningUI(true);
    switchPage("results");
    startPolling();
    toast("采集任务已启动");
  } catch (e) { toast("启动失败：" + e.message, "error"); }
}
async function stopRun() {
  try {
    await api("/api/stop", "POST", {});
    $("#btnStopNew").disabled = true;
    $("#btnStopResults").disabled = true;
    $("#progressStatus").textContent = "正在停止并保存进度…";
    $("#progressCurrent").textContent = "正在结束当前请求，通常 1–4 秒内完成";
  } catch (e) { toast("停止失败：" + e.message, "error"); }
}
function handleFinish(f) {
  state.finish = f;
  renderFailed();
  const auto = f.auto_export !== false;
  if (f.type === "error") {
    $("#progressStatus").textContent = "采集失败";
    openInfo({
      title: "采集失败", desc: "任务中断，已完成的进度会保留，可再次点击开始继续。",
      body: `<div class="info-file">${esc(f.error || "未知错误")}</div>`,
      actions: [{ label: "知道了", kind: "btn-primary" }],
    });
    loadHistory();
    return;
  }
  if (f.type === "cancelled") {
    $("#progressStatus").textContent = "已停止，进度已保存";
    $("#progressPct").textContent = "已停止";
    openInfo({
      title: "已停止", desc: "采集已停止，当前进度已保存；下次相同条件启动可选择继续上次进度。",
      body: `<div class="info-summary-grid"><div class="info-stat"><div class="k">已扫描</div><div class="v">${f.scanned}</div></div><div class="info-stat"><div class="k">已命中</div><div class="v">${f.hits}</div></div><div class="info-stat"><div class="k">查询失败</div><div class="v">${f.failed || 0}</div></div></div>`,
      actions: [{ label: "知道了", kind: "btn-primary" }],
    });
    loadHistory();
    return;
  }
  $("#progressStatus").textContent = "采集完成";
  $("#progressPct").textContent = "完成";
  $("#progressFill").style.width = "100%";
  const outputs = f.outputs || [];
  const quotaNote = (f.quota_reached && f.quota_target > 0)
    ? `<div class="field-hint" style="margin-top:10px">已达采集上限（${f.quota_target} 家符合条件），后续机构未扫描。</div>` : "";
  const statHtml = `<div class="info-summary-grid">
      <div class="info-stat"><div class="k">扫描机构</div><div class="v">${f.scanned}</div></div>
      <div class="info-stat"><div class="k">符合条件</div><div class="v" style="color:#059669">${f.hits}</div></div>
      <div class="info-stat"><div class="k">查询失败</div><div class="v">${f.failed || 0}</div></div>
    </div>${quotaNote}`;
  if (auto) {
    const fileHtml = outputs.length
      ? outputs.slice(0, 10).map(p => `<div class="info-file">${esc(p)}</div>`).join("")
      : `<div class="info-file">未生成输出文件</div>`;
    const actions = [];
    if (outputs.length) actions.push({ label: "打开文件", kind: "btn-primary", keepOpen: false, onClick: () => openPath(outputs[0], "file") });
    const folder = outputs.length ? outputs[0] : (state.settings.export_dir || "");
    actions.push({ label: "打开导出文件夹", kind: "btn-secondary", onClick: () => openPath(folder, "folder") });
    actions.push({ label: "完成", kind: "btn-ghost" });
    openInfo({ title: "采集完成", desc: `共扫描 ${f.scanned} 家机构，符合条件 ${f.hits} 家。`, body: statHtml + `<div class="card-sub" style="margin-top:12px">导出文件：</div>` + fileHtml, actions });
  } else {
    openInfo({
      title: "采集完成", desc: `共扫描 ${f.scanned} 家机构，符合条件 ${f.hits} 家。`,
      body: statHtml + `<div class="tip-box" style="margin-top:12px">当前为“手动勾选导出”模式：请在结果页勾选需要导出的机构，然后点击“导出所选”。</div>`,
      actions: [{ label: "去勾选导出", kind: "btn-primary", onClick: () => switchPage("results") }, { label: "完成", kind: "btn-ghost" }],
    });
  }
  loadHistory();
}
async function openPath(path, kind = "file") {
  if (!path) { toast("路径为空", "error"); return; }
  try { const r = await api("/api/open_path", "POST", { path, kind }); if (!r.ok) toast(r.error || "打开失败", "error"); }
  catch (e) { toast("打开失败：" + e.message, "error"); }
}

/* ================= 结果表格 ================= */
function rebuildFilterOptions() {
  const cities = Array.from(new Set(state.hits.map(h => h.city).filter(Boolean))).sort();
  const cats = Array.from(new Set(state.hits.flatMap(h => h.subcats || []))).sort();
  const curC = $("#fCityFilter").value || "全部地市";
  const curK = $("#fCatFilter").value || "全部类别";
  $("#fCityFilter").innerHTML = ["全部地市"].concat(cities).map(x => `<option>${esc(x)}</option>`).join("");
  $("#fCityFilter").value = cities.includes(curC) ? curC : "全部地市";
  $("#fCatFilter").innerHTML = ["全部类别"].concat(cats).map(x => `<option>${esc(x)}</option>`).join("");
  $("#fCatFilter").value = cats.includes(curK) ? curK : "全部类别";
}
function hitBlob(h) {
  return [h.entName, h.cerCode, h.city, h.county, h.addr, h.contactName, h.contactTel, h.scopeText, h.hitSummary, (h.subcats || []).join(" "), h.basis].join(" ").toLowerCase();
}
function visibleHits() {
  const q = ($("#searchInput").value || "").trim().toLowerCase();
  const fc = $("#fCityFilter").value || "全部地市";
  const fk = $("#fCatFilter").value || "全部类别";
  const sort = $("#fSort").value || "按序号";
  let arr = state.hits.filter(h => {
    if (fc !== "全部地市" && h.city !== fc) return false;
    if (fk !== "全部类别" && !(h.subcats || []).includes(fk)) return false;
    if (q && !hitBlob(h).includes(q)) return false;
    return true;
  });
  if (sort === "按企业名称") arr = arr.slice().sort((a, b) => String(a.entName || "").localeCompare(String(b.entName || ""), "zh"));
  else if (sort === "按地市") arr = arr.slice().sort((a, b) => String(a.city || "").localeCompare(String(b.city || ""), "zh") || String(a.entName || "").localeCompare(String(b.entName || ""), "zh"));
  else if (sort === "按命中项数") arr = arr.slice().sort((a, b) => (b.hitCount || 0) - (a.hitCount || 0));
  else arr = arr.slice().sort((a, b) => (a._seq || 0) - (b._seq || 0));
  return arr;
}
function updateHitsEmpty() {
  const box = $("#hitsEmpty");
  const has = state.hits.length > 0;
  const rows = visibleHits().length;
  if (rows > 0) { box.classList.remove("show"); return; }
  box.classList.add("show");
  const go = $("#emptyGoNew");
  if (has) {
    $("#hitsEmptyTitle").textContent = "没有匹配的机构";
    $("#hitsEmptyDesc").innerHTML = "请调整搜索词、地市或类别筛选条件";
    if (go) go.classList.add("hidden");
  } else {
    $("#hitsEmptyTitle").textContent = "暂无采集结果";
    $("#hitsEmptyDesc").innerHTML = "在左侧“新建采集”配置条件并开始采集<br>符合条件的企业会实时显示在这里";
    if (go) go.classList.remove("hidden");
  }
}
function renderHits() {
  const rows = visibleHits();
  const body = $("#hitsBody");
  body.innerHTML = rows.map((h, i) => {
    const cid = String(h.certId || "");
    const checked = state.checked.has(cid);
    const loc = [h.city, h.county].filter(Boolean).join("·");
    const summary = h.scopeText || h.hitSummary || "";
    return `<tr data-id="${esc(cid)}" class="${checked ? "checked" : ""}">
      <td class="col-check"><button class="row-check ${checked ? "checked" : ""}" data-check="${esc(cid)}" title="勾选"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg></button></td>
      <td class="col-idx">${h._seq || i + 1}</td>
      <td class="cell-name" title="${esc(h.entName || "")}">${esc(h.entName || "")}</td>
      <td class="col-city">${esc(loc)}</td>
      <td class="col-cert">${esc(h.cerCode || "")}</td>
      <td class="col-cnt">${escapeHtml(String(h.hitCount || 0))}</td>
      <td class="ellipsis" title="${esc(summary)}">${esc(summary)}</td>
    </tr>`;
  }).join("");
  $("#tabHitsCount").textContent = String(state.hits.length);
  $("#showCount").textContent = state.hits.length ? `显示 ${rows.length} / 共 ${state.hits.length} 家` : "";
  updateHitsEmpty();
  updateExportBtn();
}
function escapeHtml(s) { return esc(s); }
function updateExportBtn() {
  const n = state.checked.size;
  $("#btnExportSelected").innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg> 导出所选 (${n})`;
  $("#btnCheckAll").textContent = (() => {
    const vis = visibleHits().map(h => String(h.certId));
    return vis.length && vis.every(id => state.checked.has(id)) ? "取消全选" : "全选";
  })();
}
function toggleCheck(cid) {
  if (state.checked.has(cid)) state.checked.delete(cid); else state.checked.add(cid);
  renderHits();
}
function toggleCheckAll() {
  const vis = visibleHits().map(h => String(h.certId));
  if (!vis.length) return;
  const all = vis.every(id => state.checked.has(id));
  vis.forEach(id => { if (all) state.checked.delete(id); else state.checked.add(id); });
  renderHits();
}
function openExportModal() {
  if (!state.checked.size) { toast("请先在结果列表中勾选需要导出的机构（点击每行第一列）。"); return; }
  let desc = `已选择 ${state.checked.size} 家机构。`;
  if (state.settings.auto_export !== false) desc += " 注意：当前已开启“自动导出”，任务完成后会自动导出全部结果；仍要手动导出所选吗？";
  $("#exportDesc").textContent = desc;
  const r = document.querySelector('input[name="expFmt"][value="xlsx"]');
  if (r) r.checked = true;
  openModal("exportModal");
}
async function confirmExport() {
  const fmt = (document.querySelector('input[name="expFmt"]:checked') || {}).value || "xlsx";
  const ids = Array.from(state.checked);
  try {
    const r = await api("/api/export_selected", "POST", { cert_ids: ids, format: fmt });
    if (!r.ok) { toast(r.error || "导出失败", "error"); return; }
    closeModal("exportModal");
    openInfo({
      title: "导出完成", desc: `已导出 ${r.count} 家机构（${fmt.toUpperCase()}）。`,
      body: `<div class="info-file">${esc(r.path)}</div>`,
      actions: [
        { label: "打开文件", kind: "btn-primary", onClick: () => openPath(r.path, "file") },
        { label: "打开文件夹", kind: "btn-secondary", onClick: () => openPath(r.path, "folder") },
        { label: "完成", kind: "btn-ghost" },
      ],
    });
    loadHistory();
  } catch (e) { toast("导出失败：" + e.message, "error"); }
}

/* ================= 异常机构 / 试跑 / 自检 ================= */
function renderFailed() {
  const items = state.failedItems || [];
  const body = $("#failedBody");
  if (body) {
    body.innerHTML = items.map((r, i) => `<tr>
      <td class="col-idx">${i + 1}</td>
      <td class="cell-name" title="${esc(r.entName || "")}">${esc(r.entName || "")}</td>
      <td class="col-city">${esc(r.city || "")}</td>
      <td class="col-cert">${esc(r.cerCode || "")}</td>
      <td class="ellipsis" title="${esc(r.queryError || "")}">${esc((r.queryError || "").slice(0, 120))}</td>
    </tr>`).join("");
  }
  const el = $("#tabFailedCount"); if (el) el.textContent = String(items.length);
  const empty = $("#failedEmpty"); if (empty) empty.classList.toggle("show", !items.length);
  const btn = $("#btnRetryFailed");
  if (btn) btn.disabled = !items.length || state.running || state.retryRunning;
  const tip = $("#failedTip");
  if (tip) tip.textContent = items.length
    ? `共 ${items.length} 家异常机构；任务结束前已自动重跑一次，仍失败的可点击“重跑失败机构”。`
    : "能力明细查询失败的机构；任务结束前已自动重跑一次，仍失败的可手动重跑。";
}
function stopRetryPoll() { if (state.retryPoll) { clearInterval(state.retryPoll); state.retryPoll = null; } }
async function pollRetry() {
  if (state.retryRunning) return;
  try {
    const r = await api(`/api/status?log_from=${state.logFrom}&hits_from=${state.hitsFrom}`);
    if (r.logs && r.logs.length) { r.logs.forEach(l => appendLog(l)); state.logFrom = r.new_logs_total; }
    if (r.hits && r.hits.length) {
      r.hits.forEach(h => { state.hits.push(h); state.hitsBy[String(h.certId)] = h; });
      state.hitsFrom = r.hits_total;
      $("#tabHitsCount").textContent = String(state.hits.length);
      const badge = $("#navResultBadge");
      badge.textContent = String(state.hits.length);
      badge.classList.toggle("hidden", !state.hits.length);
      rebuildFilterOptions(); renderHits();
    }
    state.failedItems = r.failed_items || [];
    renderFailed();
    state.retryRunning = !!r.retry_running;
    if (!state.retryRunning) {
      stopRetryPoll();
      const pm = $("#progressMeta");
      if (pm) pm.textContent = `12 线程并发 · 异常 ${state.failedItems.length} 家`;
      toast(`重跑完成：仍失败 ${state.failedItems.length} 家`, state.failedItems.length ? "" : "success");
      renderFailed();
    }
  } catch (e) { /* ignore */ }
}
function retryFailed() {
  if (!state.failedItems.length) { toast("当前没有可重跑的异常机构"); return; }
  openInfo({
    title: "重跑失败机构",
    desc: `共 ${state.failedItems.length} 家能力明细查询失败的机构，将重新建立会话逐一核验；恢复命中的机构会并入当前结果表。`,
    actions: [
      { label: "取消", kind: "btn-ghost" },
      { label: "开始重跑", kind: "btn-primary", onClick: async () => {
        try {
          const r = await api("/api/retry_failed", "POST", {});
          if (!r.ok) { toast(r.error || "启动失败", "error"); return; }
          state.retryRunning = true;
          renderFailed();
          stopRetryPoll();
          state.retryPoll = setInterval(pollRetry, 450);
          toast("已开始重跑异常机构");
        } catch (e) { toast("重跑失败：" + e.message, "error"); }
      } },
    ],
  });
}
async function previewRun() {
  if (state.running) { toast("采集运行中，不能试跑", "error"); return; }
  const btn = $("#btnPreview");
  const old = btn.textContent;
  btn.disabled = true; btn.textContent = "试跑中，请稍候…";
  try {
    const r = await api("/api/preview", "POST", Object.assign(currentFormPayload(), { sample: 20 }));
    if (!r.ok) { toast(r.error || "试跑失败", "error"); return; }
    const rate = `${r.scanned} 家 / ${r.elapsed}s（约 ${r.rate} 家/秒）`;
    const sampleHtml = (r.samples || []).length
      ? `<div class="card-sub" style="margin-top:12px">命中样例（前 ${r.samples.length} 家）：</div>` +
        r.samples.map(x => `<div class="info-file">${esc(x.entName)} · ${esc(x.cerCode || "—")} · 命中 ${x.hitCount} 项：${esc(x.hitSummary || "—")}</div>`).join("")
      : "";
    const advice = r.advice ? `<div class="tip-box" style="margin-top:10px">${esc(r.advice)}</div>` : "";
    openInfo({
      title: "条件试跑结果",
      desc: `按当前条件核验前 ${r.scanned} 家候选，命中 ${r.hits} 家，异常 ${r.failed} 家。`,
      body: `<div class="info-summary-grid">
          <div class="info-stat"><div class="k">试跑机构</div><div class="v">${r.scanned}</div></div>
          <div class="info-stat"><div class="k">命中机构</div><div class="v" style="color:#059669">${r.hits}</div></div>
          <div class="info-stat"><div class="k">名单总数</div><div class="v">${r.total || "—"}</div></div>
        </div><div class="field-hint" style="margin-top:10px">用时与速率：${esc(rate)}；试跑不写入正式进度，也不导出文件。</div>${advice}${sampleHtml}`,
      actions: [
        { label: "知道了", kind: "btn-primary" },
        { label: "开始正式采集", kind: "btn-secondary", onClick: () => startRun(null) },
      ],
    });
  } catch (e) { toast("试跑失败：" + e.message, "error"); }
  finally { btn.disabled = state.running; btn.textContent = old; }
}
async function probeSite() {
  toast("正在检测官网连通性…");
  try {
    const r = await api("/api/probe", "POST", {});
    if (!r.ok) {
      openInfo({ title: "官网连通性自检", desc: "当前无法访问认证平台接口。",
        body: `<div class="info-file">${esc(r.error || "未知错误")}</div><div class="tip-box" style="margin-top:10px">请检查网络或稍后重试；官网限流时程序会自动冷却重建会话。</div>`,
        actions: [{ label: "知道了", kind: "btn-primary" }] });
      return;
    }
    openInfo({ title: "官网连通性自检", desc: "连接正常，可开始采集。",
      body: `<div class="info-summary-grid">
          <div class="info-stat"><div class="k">省份机构总数</div><div class="v">${r.total}</div></div>
          <div class="info-stat"><div class="k">总页数</div><div class="v">${r.page_count}</div></div>
          <div class="info-stat"><div class="k">响应耗时</div><div class="v">${r.elapsed}s</div></div>
        </div>`,
      actions: [{ label: "知道了", kind: "btn-primary" }, { label: "去新建采集", kind: "btn-secondary", onClick: () => switchPage("new") }] });
  } catch (e) { toast("自检失败：" + e.message, "error"); }
}

/* ================= 任务历史 ================= */
async function loadHistory() {
  try {
    const r = await api("/api/history");
    state.history = r.records || [];
    renderHistory();
    updateStrip();
  } catch (e) { toast("加载历史失败：" + e.message, "error"); }
}
function renderHistory() {
  const body = $("#historyBody");
  body.innerHTML = state.history.map((rec, i) => {
    const reg = [rec.province, rec.city, rec.county].filter(x => x && x !== "全部").join(" / ");
    const kws = rec.keywords || [];
    const cond = (rec.preset || "") + (kws.length ? "：" + kws.slice(0, 2).join("、") + (kws.length > 2 ? "…" : "") : "");
    const out = rec.output ? (rec.output.split(/[\\/]/).pop() || rec.output) : "（未自动导出）";
    const status = rec.status || "";
    return `<tr data-hid="${esc(rec.id || i)}" class="${state.histSelected && state.histSelected.id === rec.id ? "checked" : ""}">
      <td class="col-time">${esc(rec.time || "")}</td>
      <td class="col-type">${esc(rec.type || "常规")}</td>
      <td>${esc(reg || rec.province || "")}</td>
      <td class="ellipsis" title="${esc(cond)}">${esc(cond)}</td>
      <td class="col-num">${rec.scanned || 0}</td>
      <td class="col-num">${rec.hits || 0}</td>
      <td class="col-status">${esc(status)}</td>
      <td class="ellipsis" title="${esc(rec.output || "")}">${esc(out)}</td>
    </tr>`;
  }).join("");
  const empty = $("#historyEmpty");
  empty.classList.toggle("show", !state.history.length);
  if (state.histSelected) {
    const sel = state.history.find(r => r.id === state.histSelected.id);
    if (sel) state.histSelected = sel;
  }
  renderHistoryDetail();
}
function renderHistoryDetail() {
  const box = $("#historyDetail");
  const info = $("#panelHistInfo");
  const rec = state.histSelected;
  const openBtn = $("#btnPanelHistOpen"), applyBtn = $("#btnPanelHistApply");
  if (openBtn) openBtn.disabled = !(rec && rec.output);
  if (applyBtn) applyBtn.disabled = !rec || rec.type === "自定义网站";
  if (info) info.textContent = rec
    ? `${rec.time || ""} · ${rec.province || "多省"} · 命中 ${rec.hits || 0}`
    : "请在左侧列表选择一条历史记录。";
  if (!box) return;
  if (!rec) { box.innerHTML = '<div class="empty-title">请选择一条历史记录</div>'; return; }
  const row = (k, v) => `<dt>${esc(k)}</dt><dd>${esc(v == null || v === "" ? "—" : v)}</dd>`;
  const kws = Array.isArray(rec.keywords) ? rec.keywords.join("、") : (rec.keywords || "—");
  box.innerHTML = `<dl style="margin:0">
    ${row("任务时间", rec.time)}
    ${row("类型 / 状态", (rec.type || "常规") + " · " + (rec.status || "完成"))}
    ${row("采集范围", [rec.province, rec.city, rec.county].filter(x => x && x !== "全部").join(" / ") || rec.province)}
    ${row("筛选条件", rec.preset || "—")}
    ${row("关键词", kws)}
    ${row("扫描 / 命中", (rec.scanned || 0) + " / " + (rec.hits || 0))}
    ${row("导出文件", rec.output || "（未自动导出）")}
  </dl>`;
}
function selectedHistory() {
  if (!state.histSelected) { toast("请先选择一条历史记录"); return null; }
  return state.histSelected;
}
function selectHistoryRow(tr) {
  const hid = tr.dataset.hid;
  state.histSelected = state.history.find(r => String(r.id) === hid) || null;
  renderHistory();
  if (state.page === "history") switchOutTab("detail");
}
async function histOpenFile() {
  const rec = selectedHistory(); if (!rec) return;
  if (!rec.output) { openInfo({ title: "提示", desc: "该记录没有可打开的导出文件（未开启自动导出或文件已移动）。", actions: [{ label: "知道了", kind: "btn-primary" }] }); return; }
  openPath(rec.output, "file");
}
function histOpenFolder() {
  const rec = selectedHistory(); if (!rec) return;
  openPath(rec.output || state.settings.export_dir || "", "folder");
}
async function histApply() {
  const rec = selectedHistory(); if (!rec) return;
  if (rec.type === "自定义网站") { toast("自定义网站记录请到“自定义网站”页配置；这里仅回填认证平台任务条件。"); return; }
  const prov = state.provinces.includes(rec.province) ? rec.province : "山东省";
  state.batchProvinces = [];
  $("#fProvince").value = prov;
  await loadCities(prov, rec.city || "全部");
  if (rec.county && rec.county !== "全部") $("#fCounty").value = rec.county;
  $("#fPreset").value = Object.prototype.hasOwnProperty.call(state.presets, rec.preset) ? rec.preset : "环境检测（默认）";
  state.advAnd = (rec.and_keywords || []).slice();
  state.advNot = (rec.not_keywords || []).slice();
  $("#fOnlyValid").checked = rec.only_valid !== false;
  $("#fMaxCount").value = rec.max_count != null ? String(rec.max_count) : "0";
  setKeywords(rec.keywords || []);
  updateBatchUI();
  switchPage("new");
  toast("已载入历史条件，点击“开始采集”即可运行。", "success");
}
async function histDelete() {
  const rec = selectedHistory(); if (!rec) return;
  if (!confirm("确定删除这条历史记录吗？（不会删除已导出的文件）")) return;
  await api("/api/history/delete", "POST", { id: rec.id });
  state.histSelected = null;
  loadHistory();
  toast("已删除记录");
}
async function histClear() {
  if (!state.history.length) return;
  if (!confirm("确定清空全部任务历史吗？")) return;
  await api("/api/history/clear", "POST", {});
  state.histSelected = null;
  loadHistory();
  toast("历史已清空");
}

/* ================= 自定义网站 ================= */
function renderCustomSites(selectId) {
  const sel = $("#cSaved");
  const sites = state.customSites || [];
  sel.innerHTML = '<option value="">－ 新建配置 －</option>' + sites.map(s => `<option value="${esc(s.id)}">${esc(s.name || "未命名站点")}</option>`).join("");
  if (selectId) sel.value = selectId;
}
async function loadCustomSites() {
  try {
    const r = await api("/api/custom/sites");
    state.customSites = r.sites || [];
    renderCustomSites();
  } catch (e) { /* ignore */ }
}
const CUSTOM_FIELDS = [
  ["cName", "name"], ["cUrl", "url_template"], ["cStart", "page_start"], ["cEnd", "page_end"],
  ["cList", "list_selector"], ["cTitle", "title_selector"], ["cLink", "link_selector"],
  ["cDate", "date_selector"], ["cDetail", "detail_selector"], ["cEncoding", "encoding"],
];
function fillCustomForm(site) {
  site = site || {};
  CUSTOM_FIELDS.forEach(([id, key]) => {
    let v = site[key];
    if (v == null) v = id === "cStart" || id === "cEnd" ? 1 : (id === "cEncoding" ? "auto" : "");
    if (id === "cStart" || id === "cEnd") v = parseInt(v || 1, 10) || 1;
    $("#" + id).value = v;
  });
}
function collectCustomForm() {
  const cfg = {};
  CUSTOM_FIELDS.forEach(([id, key]) => { cfg[key] = $("#" + id).value.trim(); });
  cfg.id = $("#cSaved").value || "";
  cfg.page_start = parseInt(cfg.page_start || "1", 10) || 1;
  cfg.page_end = parseInt(cfg.page_end || "1", 10) || 1;
  if (!cfg.name) cfg.name = "未命名站点";
  return cfg;
}
async function customSave() {
  const cfg = collectCustomForm();
  try {
    const r = await api("/api/custom/save", "POST", cfg);
    if (!r.ok) { toast(r.error || "保存失败", "error"); return; }
    state.customSites = r.sites || [];
    renderCustomSites(r.site.id);
    toast("站点配置已保存", "success");
    $("#customStatusText").textContent = `已保存配置：${r.site.name}`;
  } catch (e) { toast("保存失败：" + e.message, "error"); }
}
async function customDelete() {
  const id = $("#cSaved").value;
  if (!id) { toast("请选择一个已保存站点"); return; }
  if (!confirm("确定删除这个站点配置吗？")) return;
  const r = await api("/api/custom/delete", "POST", { id });
  state.customSites = r.sites || [];
  renderCustomSites();
  fillCustomForm({});
  toast("已删除站点配置");
}
function customLogLine(msg, level = "") {
  const box = $("#customLog");
  const div = document.createElement("div");
  div.className = "log-line " + level;
  div.textContent = `[${new Date().toLocaleTimeString("zh-CN", { hour12: false })}] ${msg}`;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}
function renderCustomItems(items) {
  const body = $("#customBody");
  body.innerHTML = items.map((it, i) => `<tr>
    <td class="col-idx">${i + 1}</td>
    <td><a href="${esc(it.url || "#")}" ${it.url ? 'target="_blank" rel="noopener"' : ""} style="color:var(--primary);text-decoration:none;font-weight:600">${esc(it.title || "")}</a></td>
    <td class="col-date">${esc(it.date || "")}</td>
    <td class="ellipsis" title="${esc(it.summary || "")}">${esc((it.summary || "").slice(0, 90))}</td>
  </tr>`).join("");
  const has = items.length > 0;
  $("#customEmpty").classList.toggle("show", !has);
  $("#customCount") && ($("#customCount").textContent = items.length + " 条");
  $("#btnCustomExportXlsx").disabled = !has;
  $("#btnCustomExportCsv").disabled = !has;
}
async function customTest() {
  const cfg = collectCustomForm();
  $("#customLog").innerHTML = "";
  switchOutTab("custom_results");
  $("#customStatusText").textContent = "正在测试解析第 1 页…";
  try {
    const r = await api("/api/custom/test", "POST", cfg);
    if (!r.ok) { toast(r.error || "测试失败", "error"); customLogLine("测试失败：" + (r.error || ""), "err"); switchOutTab("custom_log"); $("#customStatusText").textContent = "测试失败：" + (r.error || ""); return; }
    state.customItems = r.items || [];
    renderCustomItems(state.customItems);
    customLogLine(`测试成功：第 1 页解析到 ${r.count} 条，以下预览前 ${state.customItems.length} 条。`);
    $("#customStatusText").textContent = `测试成功：第 1 页解析到 ${r.count} 条（预览前 ${state.customItems.length} 条）`;
    toast(`测试成功，解析到 ${r.count} 条`, "success");
  } catch (e) { toast("测试失败：" + e.message, "error"); }
}
function stopCustomPolling() { if (state.customPoll) { clearInterval(state.customPoll); state.customPoll = null; } }
async function customStart() {
  const cfg = collectCustomForm();
  $("#customLog").innerHTML = "";
  switchOutTab("custom_results");
  state.customItems = []; state.customLogFrom = 0; state.customItemFrom = 0; state.customFinishSeq = 0;
  renderCustomItems([]);
  $("#btnCustomExportXlsx").disabled = true; $("#btnCustomExportCsv").disabled = true;
  try {
    const r = await api("/api/custom/start", "POST", cfg);
    if (!r.ok) { toast(r.error || "启动失败", "error"); return; }
    state.customRunning = true;
    $("#btnCustomStart").disabled = true; $("#btnCustomStop").disabled = false;
    $("#customProgress").textContent = "正在启动自定义采集…";
    $("#customStatusText").textContent = "正在采集，实时日志见右侧…";
    stopCustomPolling();
    state.customPoll = setInterval(pollCustom, 350);
    pollCustom();
  } catch (e) { toast("启动失败：" + e.message, "error"); }
}
async function pollCustom() {
  try {
    const r = await api(`/api/custom/status?log_from=${state.customLogFrom}&item_from=${state.customItemFrom}`);
    if (r.logs && r.logs.length) {
      r.logs.forEach(l => customLogLine(l.msg, l.level || ""));
      state.customLogFrom = r.logs_total;
    }
    if (r.items && r.items.length) {
      state.customItems = state.customItems.concat(r.items);
      state.customItemFrom += r.items.length;
      renderCustomItems(state.customItems);
    }
    const live = r.live || {};
    if (r.running) {
      if (live.phase === "list") {
        $("#customProgress").textContent = `正在抓取第 ${live.page || 0}/${live.pages || 0} 页，已解析 ${live.count || 0} 条`;
      } else if (live.phase === "detail") {
        $("#customProgress").textContent = `正在抓取详情摘要 ${live.detail_done || 0}/${live.detail_total || 0}`;
      } else {
        $("#customProgress").textContent = "正在启动自定义采集…";
      }
    }
    if (r.finish && r.finish.seq > state.customFinishSeq) {
      state.customFinishSeq = r.finish.seq;
      if (!r.running) {
        state.customRunning = false;
        $("#btnCustomStart").disabled = false; $("#btnCustomStop").disabled = true;
        stopCustomPolling();
        if (r.finish.type === "error") {
          $("#customProgress").textContent = "采集失败";
          toast("自定义采集失败：" + (r.finish.error || ""), "error");
        } else if (r.finish.type === "cancelled") {
          $("#customProgress").textContent = "已停止";
        } else {
          $("#customProgress").textContent = `采集完成，共 ${r.finish.count || state.customItems.length} 条`;
          $("#customStatusText").textContent = `采集完成，共 ${r.finish.count || state.customItems.length} 条；可导出 Excel / CSV。`;
          toast(`自定义采集完成，共 ${r.finish.count || state.customItems.length} 条`, "success");
        }
        loadHistory();
      }
    }
  } catch (e) { /* ignore */ }
}
async function customStop() {
  $("#btnCustomStop").disabled = true;
  try { await api("/api/stop", "POST", {}); toast("正在停止自定义采集…"); } catch (e) { /* ignore */ }
}
async function customExport(fmt) {
  try {
    const r = await api("/api/custom/export", "POST", { format: fmt });
    if (!r.ok) { toast(r.error || "导出失败", "error"); return; }
    openInfo({
      title: "导出完成", desc: `已导出 ${r.count} 条（${fmt.toUpperCase()}）。`,
      body: `<div class="info-file">${esc(r.path)}</div>`,
      actions: [
        { label: "打开文件", kind: "btn-primary", onClick: () => openPath(r.path, "file") },
        { label: "打开文件夹", kind: "btn-secondary", onClick: () => openPath(r.path, "folder") },
        { label: "完成", kind: "btn-ghost" },
      ],
    });
    loadHistory();
  } catch (e) { toast("导出失败：" + e.message, "error"); }
}

function initSplitter() {
  const sp = $("#splitter"), center = $(".center"), main = $("#mainArea");
  if (!sp || !center || !main) return;
  let dragging = false;
  sp.addEventListener("mousedown", e => { e.preventDefault(); dragging = true; sp.classList.add("dragging"); });
  document.addEventListener("mousemove", e => {
    if (!dragging) return;
    const r = center.getBoundingClientRect();
    const h = Math.max(220, Math.min(r.height - 150, e.clientY - r.top));
    main.style.flex = "0 0 " + h + "px";
  });
  document.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false; sp.classList.remove("dragging");
  });
}

/* ================= 初始化 / 事件绑定 ================= */
async function init() {
  applyUnlockMasks();
  try {
    const boot = await api("/api/bootstrap");
    state.boot = boot;
    state.settings = boot.settings || {};
    state.presets = boot.presets || {};
    state.provinces = boot.provinces || [];
    applySettingsToForm();
  } catch (e) {
    toast("初始化失败：" + e.message, "error");
    return;
  }

  $$(".nav-item[data-page]").forEach(b => b.addEventListener("click", () => switchPage(b.dataset.page)));
  $$(".menu-btn[data-menu]").forEach(b => b.addEventListener("click", e => { e.stopPropagation(); openMenu(b); }));
  $$("[data-action]").forEach(b => b.addEventListener("click", () => {
    const a = b.dataset.action;
    if (a === "settings") openSettings();
    else if (a === "help") openModal("helpModal");
    else if (a === "about") showAbout();
    closeMenu();
  }));
  document.addEventListener("click", e => { if (!e.target.closest(".menubar")) closeMenu(); });
  const quickHelp = $("#btnSettingsHelp");
  if (quickHelp) quickHelp.addEventListener("click", () => { closeModal("settingsModal"); openModal("helpModal"); });

  $("#fProvince").addEventListener("change", onProvinceChange);
  $("#fCity").addEventListener("change", onCityChange);
  $("#fCounty").addEventListener("input", updateSummary);
  $("#fPreset").addEventListener("change", () => applyPresetKeywords($("#fPreset").value));
  $("#btnAddKw").addEventListener("click", addKeywordsFromInput);
  $("#kwInput").addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === "," || e.key === "，" || e.key === "、") { e.preventDefault(); addKeywordsFromInput(); }
    else if (e.key === "Backspace" && !e.target.value && state.keywords.length) { state.keywords.pop(); renderKeywords(); updateKwMeta(); }
  });
  $("#kwInput").addEventListener("blur", addKeywordsFromInput);
  $("#kwChips").addEventListener("click", e => {
    const b = e.target.closest("[data-kw]");
    if (!b) return;
    state.keywords.splice(parseInt(b.dataset.kw, 10), 1);
    renderKeywords(); updateKwMeta();
  });
  $("#emptyGoNew").addEventListener("click", () => switchPage("new"));
  $("#fOnlyValid").addEventListener("change", updateSummary);
  $("#fMaxCount").addEventListener("input", updateSummary);
  $("#btnBatch").addEventListener("click", openBatch);
  $("#batchSummary").addEventListener("click", openBatch);
  $("#btnAdvanced").addEventListener("click", openAdvanced);
  $("#advSummary").addEventListener("click", openAdvanced);
  $("#btnStart").addEventListener("click", () => startRun(null));
  $("#btnPreview").addEventListener("click", previewRun);
  $("#btnRetryFailed").addEventListener("click", retryFailed);
  $("#btnStopNew").addEventListener("click", stopRun);
  $("#btnStopResults").addEventListener("click", stopRun);
  $("#btnQuickSettings").addEventListener("click", openSettings);
  $("#btnPanelHistory").addEventListener("click", () => switchPage("history"));
  $("#btnPanelHistOpen").addEventListener("click", histOpenFile);
  $("#btnPanelHistApply").addEventListener("click", histApply);

  $$("[data-close]").forEach(b => b.addEventListener("click", () => closeModal(b.dataset.close)));
  $$(".modal-overlay").forEach(ov => ov.addEventListener("mousedown", e => { if (e.target === ov) closeModal(ov.id); }));
  $("#btnAdvSave").addEventListener("click", saveAdvanced);
  $("#btnBatchAll").addEventListener("click", () => setBatchChecks(true));
  $("#btnBatchClear").addEventListener("click", () => setBatchChecks(false));
  $("#btnBatchOk").addEventListener("click", confirmBatch);
  $("#sAutoExport").addEventListener("change", () => {});
  $("#btnPickFolder").addEventListener("click", pickFolder);
  $("#btnOpenExportDir").addEventListener("click", () => openPath($("#sExportDir").value.trim(), "folder"));
  $("#btnSettingsSave").addEventListener("click", () => saveSettings(true));
  $("#btnMonitorCreate").addEventListener("click", monitorCreate);
  $("#btnMonitorDelete").addEventListener("click", monitorDelete);

  // 输出区页签与分隔条
  $$(".tab[data-out]").forEach(t => t.addEventListener("click", () => switchOutTab(t.dataset.out)));
  initSplitter();

  // results toolbar
  $("#searchInput").addEventListener("input", () => { renderHits(); });
  $("#fCityFilter").addEventListener("change", renderHits);
  $("#fCatFilter").addEventListener("change", renderHits);
  $("#fSort").addEventListener("change", renderHits);
  $("#btnCheckAll").addEventListener("click", toggleCheckAll);
  $("#btnExportSelected").addEventListener("click", openExportModal);
  $("#btnExportConfirm").addEventListener("click", confirmExport);
  $("#hitsBody").addEventListener("click", e => {
    const td = e.target.closest("td.col-check");
    if (td) { e.stopPropagation(); toggleCheck(td.parentElement.dataset.id); }
  });
  $("#hitsBody").addEventListener("dblclick", e => {
    const tr = e.target.closest("tr[data-id]");
    if (tr) {
      const rec = state.hitsBy[tr.dataset.id];
      if (rec && rec.sourceUrl) window.open(rec.sourceUrl, "_blank");
    }
  });

  // history
  $("#btnHistoryRefresh").addEventListener("click", loadHistory);
  $("#historyBody").addEventListener("click", e => { const tr = e.target.closest("tr[data-hid]"); if (tr) selectHistoryRow(tr); });
  $("#historyBody").addEventListener("dblclick", e => { const tr = e.target.closest("tr[data-hid]"); if (tr) { selectHistoryRow(tr); histOpenFile(); } });
  $("#btnHistOpenFile").addEventListener("click", histOpenFile);
  $("#btnHistOpenFolder").addEventListener("click", histOpenFolder);
  $("#btnHistApply").addEventListener("click", histApply);
  $("#btnHistDelete").addEventListener("click", histDelete);
  $("#btnHistClear").addEventListener("click", histClear);

  // custom
  $("#cSaved").addEventListener("change", () => {
    const id = $("#cSaved").value;
    const site = (state.customSites || []).find(s => s.id === id);
    fillCustomForm(site || {});
  });
  $("#btnCustomSave").addEventListener("click", customSave);
  $("#btnCustomDelete").addEventListener("click", customDelete);
  $("#btnCustomTest").addEventListener("click", customTest);
  $("#btnCustomStart").addEventListener("click", customStart);
  $("#btnCustomStop").addEventListener("click", customStop);
  $("#btnCustomExportXlsx").addEventListener("click", () => customExport("xlsx"));
  $("#btnCustomExportCsv").addEventListener("click", () => customExport("csv"));
  fillCustomForm({});
  state.settings = state.settings || boot.settings || {};
  renderHits();
  updateHitsEmpty();
  renderCustomItems([]);
  renderFailed();
  updateExportBtn();

  // keyboard shortcuts: modals take priority over global actions
  document.addEventListener("keydown", e => {
    const open = $$(".modal-overlay:not(.hidden)");
    if (e.key === "Escape" && open.length) { open.forEach(m => m.classList.add("hidden")); return; }
    if (e.key === "F5") {
      e.preventDefault();
      if (!open.length) startRun(null);
      return;
    }
    if (e.key === "Escape" && (state.running || state.customRunning)) stopRun();
  });
  loadHistory();
  switchPage("new");

  // 实时计时器
  setInterval(() => {
    if (state.running && state.live && state.live.start) {
      $("#mTime").textContent = fmtDuration(Date.now() / 1000 - state.live.start);
    }
  }, 500);
  updateRunningUI(false);
}

document.addEventListener("DOMContentLoaded", init);
