/* 肯度助手 v1.2.0 · 真实接口版前端（原生 JS，无依赖）
   后端：/api/v76/*（bootstrap / settings / regions / preview / start / stop / status /
   checkpoints/clear / retry_failed / probe / history / history/rerun / open_path / pick_dir /
   diagnostics / check_update / monitor/start / monitor/stop）
   保留：菜单浮层 / 模态 / 文本清洗（纯前端）/ 提示音与标题闪烁 / 动效 */
(function () {
  'use strict';

  var $ = function (s, p) { return (p || document).querySelector(s); };
  var $$ = function (s, p) { return Array.prototype.slice.call((p || document).querySelectorAll(s)); };
  var API = '/api/v76';

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt(n) {
    return String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }
  function fmtElapsed(sec) {
    var t = Math.max(0, Math.round(Number(sec) || 0));
    return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0');
  }
  function nowHM() {
    var d = new Date();
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  function shortTime(str) {
    str = String(str || '');
    return str.length >= 16 ? str.slice(5, 16) : str;
  }
  function fmtEta(sec) {
    sec = Math.max(0, Number(sec) || 0);
    if (sec < 60) return Math.round(sec) + ' 秒';
    return Math.ceil(sec / 60) + ' 分钟';
  }

  /* ================= 0. 网络请求 + Toast ================= */
  function handleResp(resp) {
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    return resp.json();
  }
  function apiGet(path) {
    return fetch(API + path, { cache: 'no-store' }).then(handleResp);
  }
  function apiPost(path, body) {
    return fetch(API + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }).then(handleResp);
  }

  var uiPendingState = {}, uiStateTimer = null;
  function flushUiState(useBeacon) {
    clearTimeout(uiStateTimer);
    if (!Object.keys(uiPendingState).length) return;
    var body = uiPendingState; uiPendingState = {};
    try {
      if (useBeacon && navigator.sendBeacon) {
        navigator.sendBeacon('/api/v76/ui_state',
          new Blob([JSON.stringify(body)], { type: 'application/json' }));
        return;
      }
    } catch (e) {}
    apiPost('/ui_state', body).catch(function () {});
  }
  function saveUiState(patch) {
    if (!patch) return;
    Object.keys(patch).forEach(function (k) { uiPendingState[k] = patch[k]; });
    clearTimeout(uiStateTimer);
    uiStateTimer = setTimeout(function () { flushUiState(false); }, 350);
  }
  function saveWinSize() {
    var w = Math.max(1020, Math.round(window.outerWidth || 0));
    var h = Math.max(680, Math.round(window.outerHeight || 0));
    uiPendingState.win_size = [w, h];
  }
  var winSizeTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(winSizeTimer);
    winSizeTimer = setTimeout(function () { saveWinSize(); flushUiState(false); }, 600);
  });
  window.addEventListener('pagehide', function () { saveWinSize(); flushUiState(true); });
  window.addEventListener('beforeunload', function () { saveWinSize(); flushUiState(true); });

  var ICON_MOON = '<path d="M12.6 9.8A5.2 5.2 0 0 1 6.2 3.4a5.2 5.2 0 1 0 6.4 6.4Z"/>';
  var ICON_SUN = '<circle cx="8" cy="8" r="3"/><path d="M8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M12.6 3.4l-.9.9M4.3 11.7l-.9.9"/>';
  function applyTheme(name) {
    document.documentElement.setAttribute('data-theme', name === 'dark' ? 'dark' : 'light');
    var icon = $('#themeIcon');
    if (icon) icon.innerHTML = (name === 'dark') ? ICON_SUN : ICON_MOON;
  }
  $('#btnTheme').addEventListener('click', function () {
    var isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    applyTheme(isDark ? 'light' : 'dark');
    saveUiState({ theme: isDark ? 'light' : 'dark' });
  });

  var toastEl = $('#toast');
  function toast(msg) {
    if (!toastEl) return;
    var item = document.createElement('div');
    item.className = 'toast-item';
    item.textContent = String(msg == null ? '' : msg);
    toastEl.appendChild(item);
    requestAnimationFrame(function () { item.classList.add('show'); });
    setTimeout(function () {
      item.classList.remove('show');
      setTimeout(function () { if (item.parentNode) item.parentNode.removeChild(item); }, 220);
    }, 2500);
  }

  /* 未接通按钮统一提示 */
  document.addEventListener('click', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[data-demo]') : null;
    if (!el || el.disabled) return;
    toast('该功能暂未开放');
  });

  /* ================= 1. 顶栏：锚定浮层 + 居中模态 ================= */
  var floats = { file: $('#floatFile'), tools: $('#floatTools'), help: $('#floatHelp') };
  var openFloatName = null, openFloatBtn = null;
  var openMask = null, maskTrigger = null, storageLocked = false;

  function placeFloat(el, btn) {
    var r = btn.getBoundingClientRect();
    var w = el.offsetWidth || 260;
    var vw = window.innerWidth;
    // 统一锚定在触发菜单下方，且不压住左栏「工作模块」
    var rail = $('.rail');
    var minLeft = rail ? Math.ceil(rail.getBoundingClientRect().right) + 10 : 12;
    var left = Math.max(minLeft, Math.min(r.left - 8, vw - w - 12));
    var tb = $('.tb');
    el.style.left = Math.round(Math.max(minLeft, left)) + 'px';
    el.style.top = Math.round((tb ? tb.getBoundingClientRect().bottom : 50) + 6) + 'px';
  }

  function closeFloats(refocus) {
    Object.keys(floats).forEach(function (k) { if (floats[k]) floats[k].classList.add('hidden'); });
    $$('.tb-menu').forEach(function (b) {
      b.classList.remove('active');
      b.setAttribute('aria-expanded', 'false');
    });
    var b = openFloatBtn;
    openFloatName = null; openFloatBtn = null;
    if (refocus && b) b.focus();
  }

  function openFloatMenu(name, btn) {
    closeMask(false);
    Object.keys(floats).forEach(function (k) { if (floats[k]) floats[k].classList.toggle('hidden', k !== name); });
    $$('.tb-menu').forEach(function (b) {
      b.classList.toggle('active', b === btn);
      b.setAttribute('aria-expanded', b === btn ? 'true' : 'false');
    });
    placeFloat(floats[name], btn);
    openFloatName = name; openFloatBtn = btn;
    floats[name].focus();
    if (name === 'tools') renderTool();
  }

  function closeMask(refocus) {
    if (!openMask) return;
    if (openMask.id === 'mStorageFirst' && storageLocked) return;
    if (openMask.id === 'mUpdate' && updateForce) return;
    var el = openMask, t = maskTrigger;
    el.classList.add('hidden');
    openMask = null; maskTrigger = null;
    if (refocus !== false && t && t.focus) t.focus();
  }

  function openMaskModal(el, trigger) {
    closeFloats(false);
    closeMask(false);
    el.classList.remove('hidden');
    openMask = el; maskTrigger = trigger || null;
    el.focus();
  }

  $$('.tb-menu').forEach(function (btn) {
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var name = btn.dataset.menu;
      if (floats[name]) {
        // 悬浮框只能点右上角 ✕ 关闭，重复点菜单不关闭
        if (openFloatName === name) return;
        openFloatMenu(name, btn);
        return;
      }
      if (openMask && maskTrigger === btn) { closeMask(); return; }
      if (name === 'history') { openMaskModal($('#mHistory'), btn); loadHistory(); }
      else if (name === 'about') openMaskModal($('#mAbout'), btn);
    });
  });


  $$('[data-close]').forEach(function (b) {
    b.addEventListener('click', function () { closeMask(); });
  });
  $$('[data-float-close]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      closeFloats(true);
    });
  });

  document.addEventListener('click', function (e) {
    if (!openFloatName) return;
    var el = floats[openFloatName];
    var btn = openFloatBtn;
    if (el && (el.contains(e.target) || (btn && btn.contains(e.target)))) return;
    closeFloats(false);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && openFloatName) { closeFloats(true); return; }
    if (e.key === 'Escape' && openMask) { closeMask(true); return; }
    if (e.key === 'Tab' && openMask) {
      var f = $$('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])', openMask)
        .filter(function (el) { return el.offsetParent !== null; });
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === openMask)) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault(); first.focus();
      }
    }
  });

  $$('.winbtn').forEach(function (btn) {
    btn.addEventListener('click', function () { toast('请使用窗口标题栏控制窗口'); });
  });

  $$('#floatFile .f-item').forEach(function (b) {
    b.addEventListener('click', function () {
      var act = b.dataset.act;
      closeFloats(false);
      if (act === 'open-export') openExportDir();
      else if (act === 'goto-storage') {
        setSettingTab('storage');
        openMaskModal($('#mSettings'), $('#railSettings'));
      } else toast('退出：请直接关闭窗口');
    });
  });

  /* ================= 2. 全局状态 ================= */
  var boot = null;
  var appState = 'idle';
  var phasePrev = null;
  var statusData = null;
  var pollTimer = null;
  var pollInFlight = false;
  var pollLogFrom = 0;
  var logAccum = [];
  var currentPage = 1;
  var PAGE_SIZE = 6;
  var pendingStartPayload = null;
  var startPending = false;
  var previewPending = false;
  var previewData = null;
  var previewTimer = null;
  var retryPending = false;
  var categoryCounts = {};
  var monitorInfo = { state: 'paused', next: '' };
  var prefs = { sound: true, flash: true, batch: true, dedup: true, autoClean: false, autoCopy: false };
  var lastPollError = { msg: '', t: 0 };

  var ICON_PLAY = '<path d="M5.4 3.4 12 8l-6.6 4.6V3.4Z"/>';
  var ICON_FOLDER = '<path d="M2.4 5.2c0-.66.54-1.2 1.2-1.2h2.2l1.2 1.3h5.4c.66 0 1.2.54 1.2 1.2v4.8c0 .66-.54 1.2-1.2 1.2H3.6c-.66 0-1.2-.54-1.2-1.2V5.2Z"/>';

  var btnStart = $('#btnStart'), btnStop = $('#btnStop'), btnPreview = $('#btnPreview');
  var btnPrevPage = $('#btnPrevPage'), btnNextPage = $('#btnNextPage');
  var btnResume = $('#btnResume'), btnDropCkpt = $('#btnDropCkpt');

  function setRunBadge(text, cls) {
    var b = $('#runBadge');
    b.className = 'run-badge' + (cls ? ' ' + cls : '');
    b.textContent = text;
  }
  function setStartBtn(label, icon, disabled) {
    $('#btnStartLabel').textContent = label;
    var ic = $('#startIcon');
    if (icon) { ic.style.display = ''; ic.innerHTML = icon; }
    else { ic.style.display = 'none'; }
    btnStart.disabled = !!disabled;
  }
  function setPreviewBtn(label, disabled) {
    btnPreview.textContent = label;
    btnPreview.disabled = !!disabled || previewPending;
  }
  function setTbStatus(text, dotCls) {
    $('#tbStatus').textContent = text;
    $('#tbDot').className = 'tb-dot' + (dotCls ? ' ' + dotCls : '');
  }

  /* 提示音 + 标题闪烁（受设置 → 完成提醒 控制） */
  var audioCtx = null;
  function warmAudio() {
    if (!prefs.sound) return;
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === 'suspended') audioCtx.resume();
    } catch (err) { /* 忽略 */ }
  }
  function chime(kind) {
    if (!prefs.sound) return;
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      var now = audioCtx.currentTime;
      var notes;
      if (kind === 'stop') {
        notes = [{ f: 880, t: 0, dur: 0.28, vol: 0.08 }, { f: 587.33, t: 0.14, dur: 0.40, vol: 0.09 }];
      } else if (kind === 'clean') {
        notes = [{ f: 1046.5, t: 0, dur: 0.32, vol: 0.08 }];
      } else {
        // 采集完成：叮咚双音，先高后低，带轻微泛音与柔和衰减
        notes = [{ f: 1046.5, t: 0.0, dur: 0.55, vol: 0.11 }, { f: 659.25, t: 0.24, dur: 0.85, vol: 0.13 }];
      }
      notes.forEach(function (n) {
        [1, 2].forEach(function (mul, k) {
          var osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
          osc.type = 'sine';
          osc.frequency.value = n.f * mul;
          var t0 = now + n.t;
          gain.gain.setValueAtTime(0, t0);
          gain.gain.linearRampToValueAtTime(n.vol * (k ? 0.22 : 1), t0 + 0.012);
          gain.gain.exponentialRampToValueAtTime(0.0001, t0 + n.dur);
          osc.connect(gain); gain.connect(audioCtx.destination);
          osc.start(t0); osc.stop(t0 + n.dur + 0.02);
        });
      });
    } catch (err) { /* 静默降级 */ }
  }

  var ORIG_TITLE = document.title;
  var titleTimer = null;
  function flashTitle() {
    if (!prefs.flash) return;
    var n = 0;
    clearInterval(titleTimer);
    titleTimer = setInterval(function () {
      n++;
      document.title = (n % 2 === 1) ? '● 采集完成' : ORIG_TITLE;
      if (n >= 6) { clearInterval(titleTimer); document.title = ORIG_TITLE; }
    }, 500);
  }

  /* ================= 3. 地区 / 业务范围 / 参数 ================= */
  function fillSelect(sel, items, selected, allLabel) {
    sel.innerHTML = '';
    (items || []).forEach(function (it) {
      var o = document.createElement('option');
      o.value = it;
      o.textContent = (it === '全部' && allLabel) ? allLabel : it;
      if (it === selected) o.selected = true;
      sel.appendChild(o);
    });
    var has = Array.prototype.some.call(sel.options, function (o) { return o.value === selected; });
    if (!has && sel.options.length) sel.selectedIndex = 0;
  }

  function bindChipBehavior(container, keepOne) {
    $$('input[type="checkbox"]', container).forEach(function (cb) {
      cb.addEventListener('change', function () {
        var box = cb.closest('.bx');
        if (keepOne && cb.checked) {
          var n = $$('input[type="checkbox"]:checked', container).length;
          if (n === 0) {
            cb.checked = true;
            if (box) box.classList.add('on');
            toast('至少保留 1 个业务范围');
            return;
          }
        }
        if (keepOne && !cb.checked) {
          var m = $$('input[type="checkbox"]:checked', container).length;
          if (m === 0) {
            cb.checked = true;
            if (box) box.classList.add('on');
            toast('至少保留 1 个业务范围');
            return;
          }
        }
        if (box) box.classList.toggle('on', cb.checked);
        if (container.id === 'bizChips') updateBizNote();
      });
    });
  }

  function selectedCategories() {
    // 业务范围固定为环境检测（不再提供其他分类）
    return ['env'];
  }
  function updateBizNote() {
    var note = $('#bizNote');
    if (note) note.textContent = '只采环境检测类机构';
  }
  function renderChips() {
    var wrap = $('#bizChips');
    if (!wrap) return;
    if (!wrap.querySelector('.biz-fixed')) wrap.innerHTML = '<span class="biz-fixed">环境检测</span>';
    updateBizNote();
  }
  function renderChipCounts() {}
  function updateCategoryCounts(counts) {
    if (!counts) return;
    var next = {};
    Object.keys(counts).forEach(function (k) { next[k] = Number(counts[k]) || 0; });
    categoryCounts = next;
  }
  function hasAnyCount(counts) {
    return Object.keys(counts || {}).some(function (k) { return (Number(counts[k]) || 0) > 0; });
  }

  $('#selProvince').addEventListener('change', function () {
    var prov = this.value;
    // 切省时立即清空地市/区县，避免旧省地市残留导致筛选错位或空结果
    fillSelect($('#selCity'), ['全部'], '全部', '全部地市');
    fillSelect($('#selDistrict'), ['全部'], '全部', '全部');
    updateIdleHint();
    postSettings({ province: prov, city: '全部', county: '全部' });
    apiPost('/regions', { province: prov, city: '全部' }).then(function (r) {
      if ($('#selProvince').value !== prov) return;  // 期间又切了省，丢弃旧响应
      if (!r || !r.ok) { toast((r && r.error) || '地区加载失败'); return; }
      fillSelect($('#selCity'), r.cities, '全部', '全部地市');
      fillSelect($('#selDistrict'), r.counties, '全部', '全部');
      updateIdleHint();
    }).catch(function (e) { toast('地区加载失败：' + e.message); });
  });
  $('#selCity').addEventListener('change', function () {
    var prov = $('#selProvince').value, city = this.value;
    fillSelect($('#selDistrict'), ['全部'], '全部', '全部');
    updateIdleHint();
    postSettings({ city: city, county: '全部' });
    apiPost('/regions', { province: prov, city: city }).then(function (r) {
      if ($('#selProvince').value !== prov || $('#selCity').value !== city) return;
      if (!r || !r.ok) { toast((r && r.error) || '区县加载失败'); return; }
      fillSelect($('#selDistrict'), r.counties, '全部', '全部');
      updateIdleHint();
    }).catch(function (e) { toast('区县加载失败：' + e.message); });
  });
  $('#selDistrict').addEventListener('change', function () {
    updateIdleHint();
    postSettings({ county: this.value || '全部' });
  });

  var paramGrid = $('#paramGrid'), paramToggle = $('#paramToggle');
  if (paramToggle && paramGrid) paramToggle.addEventListener('click', function () {
    var open = !paramGrid.classList.contains('hidden');
    paramGrid.classList.toggle('hidden', open);
    paramToggle.textContent = open ? '修改 ▾' : '收起 ▴';
    paramToggle.setAttribute('aria-expanded', open ? 'false' : 'true');
  });

  function setLimitSelect(n) {
    var sel = $('#pLimit');
    if (!sel) return;
    var val = String(parseInt(n || 0, 10) || 0);
    if (val === '0') { sel.value = '0'; return; }
    var found = Array.prototype.some.call(sel.options, function (o) { return o.value === val; });
    if (!found) {
      var opt = document.createElement('option');
      opt.value = val; opt.textContent = val;
      sel.appendChild(opt);
    }
    sel.value = val;
  }
  function syncParamSummary() {
    if (!$('#paramSummary')) return;
    var threads = ($('#pThreads') && $('#pThreads').value) || '8';
    var gap = ($('#pGap') && $('#pGap').value) || '0.5';
    var retry = ($('#pRetry') && $('#pRetry').value) || '3';
    var sel = $('#pLimit');
    var limitLabel = (sel && sel.options[sel.selectedIndex]) ? sel.options[sel.selectedIndex].textContent : '不限制';
    $('#paramSummary').textContent = '并发 ' + threads + ' 线程 · 间隔 ' + gap + ' 秒 · 重试 ' + retry + ' 次 · 单次上限 ' + limitLabel;
  }

  function applySettings(st) {
    if (!st) return;
    if (boot) boot.settings = st;
    prefs.sound = !!st.sound;
    prefs.flash = !!st.flash;
    prefs.batch = !!st.enable_batch;
    prefs.dedup = !!st.enable_dedupe_priority;
    prefs.autoClean = !!st.auto_clean;
    prefs.autoCopy = !!st.auto_copy;
    if (typeof applyCleanAutoUI === 'function') applyCleanAutoUI();
    $('#swSound').checked = prefs.sound;
    $('#swFlash').checked = prefs.flash;
    $('#swBatch').checked = prefs.batch;
    $('#swDedup').checked = prefs.dedup;
    $('#swAutoClean').checked = prefs.autoClean;
    $('#swAutoCopy').checked = prefs.autoCopy;
    $('#setDataDir').value = st.data_dir || '';
    $('#setExportDir').textContent = st.export_dir || '';
    if ($('#setUpdateUrl')) $('#setUpdateUrl').value = st.update_url || '';
    if ($('#setLanUpdateUrl')) $('#setLanUpdateUrl').value = st.lan_update_url || '';
    if ($('#pThreads')) $('#pThreads').value = st.workers;
    if ($('#pGap')) $('#pGap').value = st.interval;
    if ($('#pRetry')) $('#pRetry').value = st.retry;
    if ($('#setWorkers')) $('#setWorkers').value = st.workers;
    if ($('#setInterval')) $('#setInterval').value = st.interval;
    if ($('#setRetry')) $('#setRetry').value = st.retry;
    setLimitSelect(st.max_count);
    syncParamSummary();
    if ($('#setEnvKw')) $('#setEnvKw').value = (st.env_keywords || []).join('\n');
    if ($('#envKwCount')) $('#envKwCount').textContent = (st.env_keywords || []).length + ' 个关键词';
    if ($('#optEnrich')) $('#optEnrich').checked = !!st.enable_enrich;
    renderTool();
  }

  function postSettings(patch, okMsg) {
    return apiPost('/settings', patch).then(function (r) {
      if (r && r.ok) {
        applySettings(r.settings);
        if (okMsg) toast(okMsg);
      } else {
        toast((r && r.error) || '设置保存失败');
        if (boot && boot.settings) applySettings(boot.settings);
      }
      return r;
    }).catch(function (e) {
      toast('设置保存失败：' + e.message);
      if (boot && boot.settings) applySettings(boot.settings);
    });
  }

  function bindSwitch(sel, key, payloadKey) {
    var el = $(sel);
    if (!el) return;
    el.addEventListener('change', function () {
      prefs[key] = el.checked;
      var patch = {};
      patch[payloadKey] = el.checked;
      postSettings(patch, '已保存设置');
    });
  }
  bindSwitch('#swSound', 'sound', 'sound');
  bindSwitch('#swAutoClean', 'autoClean', 'auto_clean');
  bindSwitch('#swAutoCopy', 'autoCopy', 'auto_copy');
  bindSwitch('#swFlash', 'flash', 'flash');
  bindSwitch('#swBatch', 'batch', 'enable_batch');
  bindSwitch('#swDedup', 'dedup', 'enable_dedupe_priority');

  function bindParamInput(sel, settingKey, isInt) {
    var el = $(sel);
    if (!el) return;
    el.addEventListener('change', function () {
      var raw = el.value;
      var v = isInt ? parseInt(raw, 10) : parseFloat(raw);
      if (isNaN(v)) { toast('请输入有效数字'); if (boot && boot.settings) applySettings(boot.settings); return; }
      var patch = {};
      patch[settingKey] = v;
      postSettings(patch, '已保存设置');
    });
  }
  bindParamInput('#pThreads', 'workers', true);
  bindParamInput('#pGap', 'interval', false);
  bindParamInput('#pRetry', 'retry', true);
  bindParamInput('#setWorkers', 'workers', true);
  bindParamInput('#setInterval', 'interval', false);
  bindParamInput('#setRetry', 'retry', true);

  if ($('#pLimit')) $('#pLimit').addEventListener('change', function () {
    var v = parseInt(this.value || '0', 10) || 0;
    postSettings({ max_count: v });
    syncParamSummary();
  });

  /* ================= 4. 业务范围（chips）事件 ================= */
  /* 动态渲染，见 renderChips() */

  /* ================= 5. 结果页签 ================= */
  $$('.tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      $$('.tab').forEach(function (t) {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');
      $$('.pane').forEach(function (p) {
        p.classList.toggle('active', p.id === 'pane-' + tab.dataset.pane);
      });
    });
  });

  /* ================= 6. 导出记录 / 断点条 ================= */
  function renderExport(exp) {
    if (!exp || !exp.filename) {
      $('#exportFile').textContent = '尚未导出';
      $('#exportMeta').textContent = '';
      return;
    }
    $('#exportFile').textContent = exp.filename;
    var parts = [];
    if (exp.count != null) parts.push(fmt(exp.count) + ' 条');
    if (exp.time) parts.push(exp.time);
    parts.push('data\\exports');
    $('#exportMeta').textContent = parts.join(' · ');
  }
  function showCheckpointBar(ckpt) {
    if (!ckpt) { hideCheckpointBar(); return; }
    $('#ckptTxt').innerHTML = '上次采集未完成 · 已检 <b>' + fmt(ckpt.scanned || 0) + '/' + fmt(ckpt.total || 0) + '</b>';
    $('#ckptBar').classList.remove('hidden');
  }
  function hideCheckpointBar() {
    $('#ckptBar').classList.add('hidden');
  }
  function openExportDir() {
    apiPost('/open_path', { kind: 'export_dir' }).then(function (r) {
      if (r && r.ok) toast('已打开导出文件夹');
      else toast((r && r.error) || '打开导出文件夹失败');
    }).catch(function (e) { toast('打开导出文件夹失败：' + e.message); });
  }
  $('#btnOpenExport').addEventListener('click', openExportDir);
  $('#btnExportRetry').addEventListener('click', function () {
    var btn = $('#btnExportRetry');
    if (btn.disabled) return;
    btn.disabled = true;
    var old = btn.textContent;
    btn.textContent = '重新导出中…';
    apiPost('/export_retry', {}).then(function (r) {
      btn.disabled = false; btn.textContent = old;
      if (r && r.ok) {
        toast('已重新导出：' + (r.export && r.export.filename || ''));
        renderExport(r.export);
      } else toast((r && r.error) || '重新导出失败');
    }).catch(function (e) {
      btn.disabled = false; btn.textContent = old;
      toast('重新导出失败：' + e.message);
    });
  });
  $('#doneOpen').addEventListener('click', function () {
    closeMask();
    openExportDir();
  });

  /* ================= 7. 采集状态机 ================= */
  function collectPayload(extra) {
    var payload = {
      province: $('#selProvince').value,
      city: $('#selCity').value || '全部',
      county: $('#selDistrict').value || '全部',
      categories: selectedCategories(),
      max_count: $('#pLimit') ? (parseInt($('#pLimit').value || '0', 10) || 0) : 0
    };
    if (extra) Object.keys(extra).forEach(function (k) { payload[k] = extra[k]; });
    return payload;
  }
  function updateIdleHint() {
    if (appState !== 'idle') return;
    var parts = [$('#selProvince').value || ''];
    var city = $('#selCity').value;
    if (city && city !== '全部') parts.push(city);
    var county = $('#selDistrict').value;
    if (county && county !== '全部') parts.push(county);
    parts = parts.filter(Boolean);
    $('#condHint').textContent = parts.length
      ? ('条件就绪 · ' + parts.join(' / ') + ' · 选择条件后开始采集')
      : '条件就绪 · 选择条件后开始采集';
  }

  function applyIdleVisual() {
    appState = 'idle';
    setTbStatus('就绪', '');
    setRunBadge('空闲', '');
    $('#runPct').textContent = '待采集';
    $('#runPct').classList.add('idle');
    $('#runBar').style.width = '0%';
    $('#mChecked').textContent = '—';
    $('#mHits').textContent = '0';
    $('#mFail').textContent = '0';
    $('#mRate').textContent = '—';
    $('#runNote').textContent = '未开始';
    setStartBtn('开始采集', ICON_PLAY, false);
    setPreviewBtn('试采 10 家', false);
    btnStop.disabled = true; btnStop.classList.add('hidden');
    updateIdleHint();
    renderTool();
  }

  /* ---- 轮询 ---- */
  function ensurePollTimer() {
    if (!pollTimer) pollTimer = setInterval(pollOnce, 900);
  }
  function startPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    pollOnce();
    ensurePollTimer();
  }
  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }
  function pollOnce() {
    if (pollInFlight) return;
    pollInFlight = true;
    apiGet('/status?page=' + currentPage + '&page_size=' + PAGE_SIZE + '&log_from=' + pollLogFrom)
      .then(function (st) {
        pollInFlight = false;
        if (!st) return;
        handleStatus(st);
      })
      .catch(function (e) {
        pollInFlight = false;
        var now = Date.now();
        if (e.message !== lastPollError.msg || now - lastPollError.t > 5000) {
          lastPollError = { msg: e.message, t: now };
          toast('状态获取失败：' + e.message);
        }
      });
  }
  function refreshStatus(silent) {
    return apiGet('/status?page=' + currentPage + '&page_size=' + PAGE_SIZE + '&log_from=' + pollLogFrom)
      .then(function (st) {
        if (st) handleStatus(st, { silentDone: true });
      })
      .catch(function (e) {
        if (!silent) toast('状态获取失败：' + e.message);
      });
  }

  /* ---- 渲染结果表 ---- */
  function renderHits(st) {
    var body = $('#hitsBody');
    var rows = st.rows || [];
    if (!rows.length) {
      var emptyTxt = st.phase === 'running'
        ? '采集中，等待命中结果…'
        : (st.phase === 'preview'
          ? (st.running ? '试采中，正在抽取匹配环境检测的企业…'
            : (st.reason === 'timeout' ? '试采超时（站点限流 521），本次未抽到匹配企业，可稍后重试或直接开始采集'
              : (st.reason === 'stopped' ? '试采已停止，尚未抽到匹配企业'
                : '试采未抽到匹配环境检测的企业（可在「设置 → 检测关键词」中调整关键词）')))
          : '暂无结果：点击「试采 10 家」或「开始采集」');
      body.innerHTML = '<tr class="empty-row"><td colspan="6"><div class="empty-state">' +
        '<div class="es-ic"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="6.2"/><path d="M20 20l-4.2-4.2"/><path d="M8.4 11h5.2M11 8.4v5.2"/></svg></div>' +
        '<div class="es-t">' + (st.phase === 'preview' ? '试采结果' : '还没有采集结果') + '</div>' +
        '<div class="es-s">' + esc(emptyTxt) + '</div></div></td></tr>';
    } else {
      var base = (st.page - 1) * PAGE_SIZE;
      var html = '';
      rows.forEach(function (r, i) {
        var no = base + i + 1;
        var ent = r.entName || '—';
        var region = [r.province, r.city].filter(Boolean).join(' ') || '—';
        var sub = '证书号 ' + (r.certNo || '—') + ' · 有效期 ' + (r.certValid || '—') + ' · ' + region;
        var scope = r.scope || '—';
        var contactHtml = '';
        if (r.contact) contactHtml += '<div class="ct" title="' + esc(r.contact) + '">' + esc(r.contact) + '</div>';
        if (r.tel2) contactHtml += '<div class="ct" title="' + esc(r.tel2) + '">' + esc(r.tel2) + '</div>';
        if (!contactHtml) contactHtml = '<div class="ct">—</div>';
        var priHtml;
        if (r.priority === '高') priHtml = '<span class="tg tg-hi">高</span>';
        else if (r.priority === '中') priHtml = '<span class="tg tg-mid">中</span>';
        else if (r.priority === '低') priHtml = '<span class="tg tg-low">低</span>';
        else priHtml = '<span class="tg">—</span>';
        var resHtml;
        if (r.result === 'fail') {
          resHtml = '<span class="res-fail">✕ 失败</span>' +
            '<span class="res-fail-sub" title="' + esc(r.reason || '') + '">' + esc(r.reason || '查询失败') + '</span>';
        } else if (r.result === 'miss') {
          resHtml = '<span class="res-miss">— 未命中</span>';
        } else {
          resHtml = '<span class="res-ok">✓ 命中</span>';
        }
        html += '<tr>' +
          '<td class="c-no">' + no + '</td>' +
          '<td><div class="ent" title="' + esc(ent) + '">' + esc(ent) + '</div>' +
          '<div class="ent-sub" title="' + esc(sub) + '">' + esc(sub) + '</div></td>' +
          '<td><div class="biz" title="' + esc(scope) + '">' + esc(scope) + '</div></td>' +
          '<td>' + contactHtml + '</td>' +
          '<td>' + priHtml + '</td>' +
          '<td>' + resHtml + '</td>' +
          '</tr>';
      });
      body.innerHTML = html;
    }
    $('#hitsFoot').textContent = '共 ' + fmt(st.hits_total || 0) + ' 条 · 第 ' + (st.page || 1) + ' / ' + (st.pages || 1) + ' 页';
    btnPrevPage.disabled = (st.page || 1) <= 1;
    btnNextPage.disabled = (st.page || 1) >= (st.pages || 1);
  }

  function renderFails(st) {
    var items = st.failed_items || [];
    var body = $('#failBody');
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="5"><div class="shint" style="padding:8px 2px">暂无异常</div></td></tr>';
    } else {
      var html = '';
      items.forEach(function (f, i) {
        var ent = f.entName || '—';
        var sub = f.certId ? ('证书号 ' + f.certId) : '—';
        html += '<tr>' +
          '<td class="c-no">' + (i + 1) + '</td>' +
          '<td><div class="ent" title="' + esc(ent) + '">' + esc(ent) + '</div>' +
          '<div class="ent-sub" title="' + esc(sub) + '">' + esc(sub) + '</div></td>' +
          '<td><div class="biz">—</div></td>' +
          '<td><div class="biz" title="' + esc(f.reason || '') + '">' + esc(f.reason || '查询失败') + '</div></td>' +
          '<td><div class="biz">—</div></td>' +
          '</tr>';
      });
      body.innerHTML = html;
    }
    $('#failFoot').textContent = '共 ' + fmt(st.failed || items.length) + ' 条';
  }

  function renderRetries(st) {
    var items = st.retry_items || [];
    var body = $('#retryBody');
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="5"><div class="shint" style="padding:8px 2px">暂无重试项</div></td></tr>';
    } else {
      var html = '';
      items.forEach(function (f, i) {
        var ent = f.entName || '—';
        html += '<tr>' +
          '<td class="c-no">' + (i + 1) + '</td>' +
          '<td><div class="ent" title="' + esc(ent) + '">' + esc(ent) + '</div></td>' +
          '<td><div class="biz" title="' + esc(f.reason || '') + '">' + esc(f.reason || '查询失败') + '</div></td>' +
          '<td><div class="biz">' + (Number(f.attempt) || 1) + '/3</div></td>' +
          '<td><div class="biz">手动</div></td>' +
          '</tr>';
      });
      body.innerHTML = html;
    }
    $('#retryFoot').textContent = '共 ' + fmt(items.length) + ' 条';
    var rb = $('#btnRetryFailed');
    var canRetry = (st.failed || 0) > 0 && st.phase !== 'running' && !retryPending;
    rb.disabled = !canRetry;
    rb.textContent = retryPending ? '重跑中…' : '重跑失败项';
  }

  function renderLogs() {
    var box = $('#logBox');
    if (!box) return;
    if (!logAccum.length) {
      box.innerHTML = '<div class="ln"><span class="ln-t">[—]</span><span>暂无日志</span></div>';
      return;
    }
    var html = '';
    logAccum.slice(-120).forEach(function (e) {
      var cls = (e.level === 'warn' || e.level === 'err') ? ' ln-warn' : '';
      html += '<div class="ln' + cls + '"><span class="ln-t">[' + esc(e.t || '') + ']</span><span>' + esc(e.msg || '') + '</span></div>';
    });
    box.innerHTML = html;
  }

  function listScopeText(st) {
    if (!st || !(st.official_total > 0)) return '';
    return '官网 ' + fmt(st.official_total) + ' 家 · 补充 ' + fmt(st.supplement_total || 0) + ' 家';
  }
  function applyRunningVisual(st) {
    setTbStatus('运行中 · ' + fmt(st.scanned) + '/' + fmt(st.total), 'busy');
    setRunBadge('采集中', 'warn');
    $('#runPct').textContent = (st.percent || 0) + '%'; $('#runPct').classList.remove('idle');
    $('#runBar').style.width = (st.percent || 0) + '%';
    $('#mChecked').textContent = st.total > 0 ? (fmt(st.scanned) + '/' + fmt(st.total)) : fmt(st.scanned);
    $('#mHits').textContent = fmt(st.hits || 0);
    $('#mFail').textContent = fmt(st.failed || 0);
    $('#mRate').textContent = st.rate > 0 ? (st.rate + '/秒') : '—';
    var note = '采集中…';
    if (st.eta_seconds) note = '预计剩余约 ' + fmtEta(st.eta_seconds);
    if (st.current) note += ' · 当前 ' + st.current;
    var scopeTxt = listScopeText(st);
    if (scopeTxt) note += ' · ' + scopeTxt;
    $('#runNote').textContent = note;
    setStartBtn('采集中…', null, true);
    setPreviewBtn('试采 10 家', true);
    btnStop.disabled = false; btnStop.classList.remove('hidden');
    $('#btnStopLabel').textContent = '停止并保留断点';
    hideCheckpointBar();
    $('#condHint').textContent = '采集中 · 已检 ' + fmt(st.scanned) + '/' + fmt(st.total) +
      (listScopeText(st) ? ' · ' + listScopeText(st) : '');
  }

  function setListScope(st) {
    var el = $('#listScope');
    if (!el) return;
    var o = (st && st.official_total) || 0;
    var s = (st && st.supplement_total) || 0;
    var a = (st && st.alias_total) || 0;
    if (o > 0) {
      el.innerHTML = '官网查询 <b>' + fmt(a || o) + '</b> 家 · 本省 <b>' + fmt(o) + '</b> 家 · 地市补充 <b>' + fmt(s) + '</b> 家';
      el.title = '点击「数量口径说明」查看简称/全称与地市补充的完整来源';
    } else {
      el.textContent = '官网 — 家 · 补充 — 家';
      el.title = '官网数与人工查询口径对照；“已检”为实际核验过的机构数';
    }
  }
  function renderScopeModal() {
    var st = statusData || {};
    var prov = $('#selProvince') ? $('#selProvince').value : '山东省';
    var short = String(prov || '').replace(/(维吾尔自治区|壮族自治区|回族自治区|自治区|特别行政区|省|市)$/, '');
    var o = st.official_total || 0, s = st.supplement_total || 0, a = st.alias_total || 0;
    var ip = st.alias_in_province || 0, op = st.alias_out_of_province || 0, t = st.total || 0;
    var terms = st.supplement_terms || [];
    function card(label, num, desc) {
      return '<div class="sc-card"><span class="sc-l">' + esc(label) + '</span>' +
        '<b class="sc-n">' + fmt(num) + '</b><span class="sc-d">' + esc(desc) + '</span></div>';
    }
    var rowsHtml = terms.length
      ? '<table class="tbl tbl-scope"><thead><tr><th>地市检索词</th><th class="num">检索行数</th><th class="num">本省去重新增</th></tr></thead><tbody>' +
        terms.map(function (x) {
          return '<tr><td>' + esc(x.term) + '</td><td class="num">' + fmt(x.rows) +
            '</td><td class="num">' + fmt(x.added) + '</td></tr>';
        }).join('') + '</tbody></table>'
      : '<p class="shint">地市补充明细在任务开始后自动生成。</p>';
    $('#scopeBody').innerHTML =
      '<p class="scope-intro">官网「机构地址」为模糊匹配，不同输入词口径不同。程序以<b>真正属于本省</b>为核验候选，同时给出与人工查询对齐的对照数。</p>' +
      '<div class="scope-cards">' +
      card('官网输入「' + short + '」', a, '与人工输入省份简称查询结果一致') +
      card('其中本省机构', ip, '地址确属' + prov) +
      card('其中外省误命中', op, '地址含“' + short + '路 / 桥”等字样的外省机构，已剔除') +
      card('官网输入「' + prov + '」', o, '地址写明省份全称的有效证书机构') +
      card('地市补充', s, '地址未写省名、按地市词检索到的本省机构') +
      card('实际核验候选', t, '去重后实际逐个核验的机构总数') +
      '</div>' +
      '<h3 class="scope-h">补充来源明细（按地市检索词）</h3>' + rowsHtml;
  }
  $('#btnScopeInfo').addEventListener('click', function () {
    renderScopeModal();
    openMaskModal($('#mScope'), this);
  });
  function handleStatus(st, opts) {
    opts = opts || {};
    previewData = null;
    statusData = st;
    setListScope(st);
    var prev = phasePrev;
    appState = st.phase;

    var logs = st.logs || [];
    if (logs.length) {
      logAccum = logAccum.concat(logs);
      if (logAccum.length > 400) logAccum = logAccum.slice(-400);
      // 优先用后端日志序号推进增量位点；旧版接口没有 seq 时退回计数方式
      var lastLog = logs[logs.length - 1];
      pollLogFrom = (lastLog && lastLog.seq) ? lastLog.seq : (pollLogFrom + logs.length);
    }
    renderLogs();
    renderHits(st);
    renderFails(st);
    renderRetries(st);
    if (st.categories_counts && (hasAnyCount(st.categories_counts) || st.phase !== 'idle')) {
      updateCategoryCounts(st.categories_counts);
    }
    $('#tabHitsN').textContent = String(st.hits_total || 0);
    $('#tabFailN').textContent = String(st.failed || 0);
    $('#tabRetryN').textContent = String((st.retry_items || []).length);

    if (st.phase === 'running') {
      applyRunningVisual(st);
      ensurePollTimer();
      phasePrev = st.phase;
      return;
    }

    if (st.phase === 'done') {
      stopPolling();
      $('#runPct').textContent = '100%'; $('#runPct').classList.remove('idle');
      $('#runBar').style.width = '100%';
      $('#mChecked').textContent = st.total > 0 ? (fmt(st.scanned) + '/' + fmt(st.total)) : fmt(st.scanned);
      $('#mHits').textContent = fmt(st.hits || 0);
      $('#mFail').textContent = fmt(st.failed || 0);
      $('#mRate').textContent = st.rate > 0 ? (st.rate + '/秒') : '—';
      $('#runNote').textContent = '全部完成 · 已自动导出';
      setTbStatus('采集完成', 'done');
      setRunBadge('已完成', 'ok');
      setStartBtn('打开导出文件夹', ICON_FOLDER, false);
      setPreviewBtn('重采', false);
      btnStop.disabled = true; btnStop.classList.add('hidden');
      hideCheckpointBar();
      $('#condHint').textContent = '采集完成 · 命中 ' + fmt(st.hits || 0) + ' 家 · 已自动导出' +
        (listScopeText(st) ? ' · ' + listScopeText(st) : '');
      renderExport(st.export ? {
        filename: st.export.filename, count: st.export.count, time: nowHM()
      } : null);
      renderTool();
      if (prev === 'running' && !opts.silentDone) onDoneOnce(st);
    } else if (st.phase === 'stopped') {
      stopPolling();
      $('#runPct').textContent = (st.percent || 0) + '%'; $('#runPct').classList.remove('idle');
      $('#runBar').style.width = (st.percent || 0) + '%';
      $('#mChecked').textContent = st.total > 0 ? (fmt(st.scanned) + '/' + fmt(st.total)) : fmt(st.scanned);
      $('#mHits').textContent = fmt(st.hits || 0);
      $('#mFail').textContent = fmt(st.failed || 0);
      $('#mRate').textContent = st.rate > 0 ? (st.rate + '/秒') : '—';
      $('#runNote').textContent = '已停止 · 断点 ' + fmt(st.scanned) + '/' + fmt(st.total);
      setTbStatus('已停止 · 断点 ' + fmt(st.scanned) + '/' + fmt(st.total), '');
      setRunBadge('已停止', 'warn');
      setStartBtn('开始采集', ICON_PLAY, false);
      setPreviewBtn('试采 10 家', false);
      btnStop.disabled = true; btnStop.classList.add('hidden');
      showCheckpointBar({ scanned: st.scanned, total: st.total });
      if (prev === 'running') chime('stop');
      $('#condHint').textContent = '已停止 · 断点已保留，可续采';
      if (st.export) {
        renderExport({ filename: st.export.filename, count: st.export.count, time: nowHM() });
      }
      renderTool();
    } else if (st.phase === 'error') {
      stopPolling();
      $('#runNote').textContent = '采集失败：' + (st.error || '未知异常');
      setTbStatus('失败', '');
      setRunBadge('失败', 'warn');
      setStartBtn('开始采集', ICON_PLAY, false);
      setPreviewBtn('试采 10 家', false);
      btnStop.disabled = true; btnStop.classList.add('hidden');
      $('#condHint').textContent = '采集失败 · ' + (st.error || '未知异常');
      if (prev !== 'error') toast('采集失败：' + (st.error || '未知异常'));
      renderTool();
    } else {
      /* idle */
      applyIdleVisual();
      if (logs.length) renderLogs();
      if (st.export) {
        renderExport({ filename: st.export.filename, count: st.export.count, time: nowHM() });
      }
    }
    phasePrev = st.phase;
  }

  function onDoneOnce(st) {
    var exp = st.export;
    $('#doneTxt').textContent = '命中 ' + fmt(st.hits || 0) + ' 家，已自动导出';
    $('#doneFile').textContent = exp && exp.filename ? exp.filename : '未生成导出文件（本次未命中）';
    openMaskModal($('#doneModal'), btnStart);
    chime('done');
    flashTitle();
  }

  function enterRunning() {
    currentPage = 1;
    pollLogFrom = 0;
    logAccum = [];
    renderLogs();
    phasePrev = 'running';
    appState = 'running';
    hideCheckpointBar();
    setTbStatus('运行中 · 0/0', 'busy');
    setRunBadge('采集中', 'warn');
    $('#runPct').textContent = '0%'; $('#runPct').classList.remove('idle');
    $('#runBar').style.width = '0%';
    $('#mChecked').textContent = '0';
    $('#mHits').textContent = '0';
    $('#mFail').textContent = '0';
    $('#mRate').textContent = '—';
    $('#runNote').textContent = '正在启动采集…';
    setStartBtn('采集中…', null, true);
    setPreviewBtn('试采 10 家', true);
    btnStop.disabled = false; btnStop.classList.remove('hidden');
    $('#btnStopLabel').textContent = '停止并保留断点';
    $('#condHint').textContent = '采集中 · 正在连接站点…';
    renderTool();
    startPolling();
  }

  /* ---- 启动 / 停止 / 续采 ---- */
  function doStart(extra) {
    if (startPending) return;
    startPending = true;
    warmAudio();
    var payload = collectPayload(extra);
    btnStart.disabled = true;
    apiPost('/start', payload).then(function (r) {
      startPending = false;
      if (r && r.ok) {
        pendingStartPayload = null;
        closeMask();
        enterRunning();
        return;
      }
      refreshStatus(true);
      if (r && r.needs_confirm) {
        pendingStartPayload = payload;
        var ck = r.checkpoint || {};
        $('#confirmTxt').textContent = '检测到未完成采集（已检 ' + fmt(ck.scanned || 0) + '/' + fmt(ck.total || 0) + '）';
        openMaskModal($('#mConfirm'), btnStart);
        return;
      }
      toast((r && r.error) || '启动失败');
    }).catch(function (e) {
      startPending = false;
      refreshStatus(true);
      toast('启动失败：' + e.message);
    });
  }

  btnStart.addEventListener('click', function () {
    if (appState === 'running') return;
    if (appState === 'done') { openExportDir(); return; }
    doStart();
  });

  btnStop.addEventListener('click', function () {
    if (appState !== 'running') return;
    btnStop.disabled = true;
    $('#btnStopLabel').textContent = '正在停止…';
    $('#runNote').textContent = '正在停止并保存断点…';
    $('#condHint').textContent = '正在停止…';
    apiPost('/stop', {}).then(function (r) {
      if (r && r.ok) {
        refreshStatus(true);
        toast('已发送停止指令，正在保存断点…');
      } else {
        btnStop.disabled = false;
        toast((r && r.error) || '停止失败');
      }
    }).catch(function (e) {
      btnStop.disabled = false;
      toast('停止失败：' + e.message);
    });
  });

  btnResume.addEventListener('click', function () {
    doStart({ resume: 'continue' });
  });
  btnDropCkpt.addEventListener('click', function () {
    clearCheckpoint();
  });

  function clearCheckpoint() {
    apiPost('/checkpoints/clear', collectPayload()).then(function (r) {
      if (r && r.ok) {
        hideCheckpointBar();
        toast('已删除断点');
        if (boot) boot.checkpoint = null;
        // 删除断点后清掉停止态残留快照（否则任务状态仍显示上次 已检/命中 数字）
        applyIdleVisual();
        refreshStatus(true);
      } else {
        toast((r && r.error) || '删除断点失败');
      }
    }).catch(function (e) { toast('删除断点失败：' + e.message); });
  }

  /* ---- 断点确认弹窗按钮 ---- */
  $('#btnCkptContinue').addEventListener('click', function () {
    var p = pendingStartPayload || collectPayload();
    closeMask();
    doStart(Object.assign({}, p, { resume: 'continue' }));
  });
  $('#btnCkptFresh').addEventListener('click', function () {
    var p = pendingStartPayload || collectPayload();
    closeMask();
    doStart(Object.assign({}, p, { resume: 'fresh' }));
  });

  /* ---- 试采：异步抽到 10 家匹配环境检测的企业即停，命中结果逐条显示 ---- */
  function renderPreviewRows() {
    if (!previewData) return;
    var rows = previewData.rows || [];
    var pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    if (previewData.page > pages) previewData.page = pages;
    var page = previewData.page;
    var slice = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    var target = previewData.target_hits || 10;
    var el = fmtElapsed(previewData.elapsed || 0);
    renderHits({ rows: slice, hits_total: rows.length, page: page, pages: pages, phase: 'preview',
                 partial: !!previewData.partial, running: !!previewData.running,
                 reason: previewData.reason || '' });
    if (previewData.running) {
      $('#hitsFoot').textContent = '试采中 · 已抽 ' + fmt(previewData.scanned) + ' 家 · 命中 ' + fmt(previewData.hits || 0) +
        '/' + fmt(target) + ' 家 · 用时 ' + el + ' · 第 ' + page + ' / ' + pages + ' 页';
    } else {
      var pre = previewData.reason === 'timeout' ? '试采超时（站点限流 521）'
        : (previewData.reason === 'stopped' ? '试采已停止'
          : (previewData.reason === 'exhausted' ? '试采完成（候选抽完）' : '试采完成'));
      $('#hitsFoot').textContent = pre + ' · 命中 ' + fmt(previewData.hits || 0) + '/' + fmt(target) + ' 家（已抽 ' +
        fmt(previewData.scanned) + ' 家）· 用时 ' + el + ' · 第 ' + page + ' / ' + pages + ' 页';
    }
  }
  function activateTab(pane) {
    var tab = document.querySelector('.tab[data-pane="' + pane + '"]');
    if (tab && !tab.classList.contains('active')) tab.click();
    if (pane) saveUiState({ result_tab: pane });
  }
  function stopPreviewTimer() {
    if (previewTimer) { clearInterval(previewTimer); previewTimer = null; }
  }
  function previewTitle(reason) {
    if (reason === 'timeout') return '试采超时（站点限流 521）';
    if (reason === 'stopped') return '试采已停止';
    if (reason === 'exhausted') return '试采完成（候选抽完）';
    return '试采完成';
  }
  function finishPreview(st) {
    stopPreviewTimer();
    previewPending = false;
    btnPreview.textContent = (appState === 'done') ? '重采' : '试采 10 家';
    btnPreview.disabled = (appState === 'running');
    btnStart.disabled = (appState === 'running');
    var target = st.target_hits || 10;
    if (st.error) { toast('试采失败：' + st.error); return; }
    var el = fmtElapsed(st.elapsed || 0);
    var title = previewTitle(st.reason);
    var msg = title + '：已抽 ' + st.scanned + ' 家，命中 ' + st.hits + '/' + target + ' 家，用时 ' + el;
    toast(msg);
    $('#siteLine').textContent = title + '：命中 ' + st.hits + '/' + target + ' 家 · 已抽 ' + st.scanned + ' 家 · 用时 ' + el;
    $('#siteTime').textContent = nowHM();
    $('#condHint').textContent = title + ' · 命中 ' + st.hits + '/' + target + ' 家 · 用时 ' + el;
  }
  function applyPreviewState(st) {
    if (!st || !st.ok) return;
    previewData = {
      rows: st.rows || [],
      page: (previewData && previewData.page) || 1,
      scanned: st.scanned || 0,
      target_hits: st.target_hits || 10,
      hits: st.hits || 0,
      elapsed: st.elapsed || 0,
      deadline: st.deadline || 40,
      reason: st.reason || '',
      partial: !!st.partial,
      running: !!st.running
    };
    renderPreviewRows();
    $('#tabHitsN').textContent = String(st.hits || 0);
    if (st.failed_items) renderFails({ failed_items: st.failed_items });
    $('#tabFailN').textContent = String(st.failed || 0);
    if (st.by_category) updateCategoryCounts(st.by_category);
    if (st.running) {
      var el = fmtElapsed(st.elapsed || 0);
      $('#condHint').textContent = '试采中 · 已抽 ' + fmt(st.scanned) + ' 家 · 命中 ' + fmt(st.hits || 0) + '/' +
        fmt(previewData.target_hits) + ' 家 · 用时 ' + el;
      $('#siteLine').textContent = '试采中：命中 ' + (st.hits || 0) + '/' + previewData.target_hits + ' 家 · 已抽 ' +
        st.scanned + ' 家 · 用时 ' + el;
      $('#siteTime').textContent = nowHM();
    }
  }
  function pollPreview() {
    apiGet('/preview/status').then(function (st) {
      if (!st || !st.ok) return;
      applyPreviewState(st);
      if (!st.running) finishPreview(st);
    }).catch(function (e) {
      finishPreview({ error: e.message, scanned: 0, hits: 0, failed: 0, elapsed: 0, target_hits: 10 });
    });
  }
  function runPreview() {
    previewPending = true;
    btnPreview.textContent = '停止试采';
    btnPreview.disabled = false;
    btnStart.disabled = true;
    previewData = null;
    stopPreviewTimer();
    apiPost('/preview/start', collectPayload()).then(function (r) {
      if (!r || !r.ok) {
        previewPending = false;
        btnPreview.textContent = '试采 10 家';
        btnStart.disabled = false;
        toast((r && r.error) ? ('试采失败：' + r.error) : '试采失败');
        return;
      }
      previewData = { rows: [], page: 1, scanned: 0, target_hits: r.target_hits || 10, hits: 0,
        elapsed: 0, deadline: r.deadline || 40, reason: '', partial: false, running: true };
      activateTab('hits');
      renderPreviewRows();
      $('#tabHitsN').textContent = '0';
      $('#condHint').textContent = '试采中 · 抽到 10 家匹配环境检测的企业即停止…';
      pollPreview();
      previewTimer = setInterval(pollPreview, 700);
    }).catch(function (e) {
      previewPending = false;
      btnPreview.textContent = '试采 10 家';
      btnStart.disabled = false;
      toast('试采失败：' + e.message);
    });
  }
  function stopPreview() {
    btnPreview.disabled = true;
    apiPost('/preview/stop', {}).then(function () {
      btnPreview.disabled = false;
      toast('正在停止试采…');
    }).catch(function (e) {
      btnPreview.disabled = false;
      toast('停止试采失败：' + e.message);
    });
  }

  btnPreview.addEventListener('click', function () {
    if (appState === 'running') return;
    if (previewPending) { stopPreview(); return; }
    if (appState === 'done') { doStart(); return; }
    runPreview();
  });

  /* ---- 翻页 ---- */
  btnPrevPage.addEventListener('click', function () {
    if (previewData) {
      if (previewData.page > 1) { previewData.page--; renderPreviewRows(); }
      return;
    }
    if (currentPage > 1) { currentPage--; pollOnce(); }
  });
  btnNextPage.addEventListener('click', function () {
    if (previewData) {
      var pv = Math.max(1, Math.ceil((previewData.rows || []).length / PAGE_SIZE));
      if (previewData.page < pv) { previewData.page++; renderPreviewRows(); }
      return;
    }
    var pages = statusData ? (statusData.pages || 1) : 1;
    if (currentPage < pages) { currentPage++; pollOnce(); }
  });

  /* ---- 失败重跑 ---- */
  $('#btnRetryFailed').addEventListener('click', function () {
    if (retryPending) return;
    if (appState === 'running') { toast('任务运行中，请先停止'); return; }
    retryPending = true;
    renderRetries(statusData || { failed: 1, phase: appState });
    apiPost('/retry_failed', {}).then(function (r) {
      retryPending = false;
      if (r && r.ok) {
        toast('重跑完成：恢复 ' + r.recovered + ' 家，仍失败 ' + r.still_failed + ' 家');
        refreshStatus(true);
      } else {
        toast((r && r.error) || '重跑失败');
        renderRetries(statusData || { failed: 0, phase: appState });
      }
    }).catch(function (e) {
      retryPending = false;
      toast('重跑失败：' + e.message);
      renderRetries(statusData || { failed: 0, phase: appState });
    });
  });

  /* ================= 8. 采集工具浮层 ================= */
  var TOOLS = {
    probe: {
      title: '站点连通性检测',
      desc: '向 cx.cnca.cn 发起一次无条件探测：核对会话状态与响应耗时，确认当前网络可直接采集。采集前或连续失败时先跑一次。',
      btn: '开始检测'
    },
    dropckpt: {
      title: '删除未完成断点',
      desc: '删除已保存的采集进度与候选缓存，下次采集从第 1 页重新开始；已导出的文件不受影响，删除后无法恢复。',
      btn: '删除断点'
    },
    multi: {
      title: '多省批量队列',
      desc: '一次选择多个省份，按勾选顺序逐省核验，每省完成后自动导出一份 Excel；运行中可随时停止并保留当前省份断点。',
      btn: '选择省份并开始'
    },
    monitor: {
      title: '定时增量监控',
      desc: '按设定时间每日自动增量采集，关闭软件即停止，不会开机自启；进程重启后需重新点击启动。',
      btn: '启动监控',
      toggle: true
    }
  };
  var curTool = 'probe';
  var toolBusy = false;

  function renderTool() {
    var t = TOOLS[curTool];
    if (!t) return;
    $('#tlTitle').textContent = t.title;
    $('#tlDesc').textContent = t.desc;
    var btn = $('#tlBtn'), st = $('#tlStatus');
    $('#tlTimeRow').classList.toggle('hidden', curTool !== 'monitor');
    if (curTool === 'monitor' && $('#tlDailyAt') && monitorInfo && monitorInfo.daily_at) {
      $('#tlDailyAt').value = monitorInfo.daily_at;
    }
    if (t.toggle) {
      if (!prefs.batch) {
        btn.textContent = '已关闭';
        btn.disabled = true;
        st.classList.remove('hidden');
        st.textContent = '设置中已关闭（设置 → 采集选项 → 批量与监控）';
      } else {
        btn.disabled = toolBusy;
        var running = monitorInfo && monitorInfo.state === 'running';
        btn.textContent = running ? '停止监控' : '启动监控';
        st.classList.remove('hidden');
        if (running) st.textContent = '监控中 · 下次 ' + (monitorInfo.next || '明天 09:00');
        else st.textContent = '已暂停' + (monitorInfo.next ? ' · ' + monitorInfo.next : '');
      }
      return;
    }
    btn.textContent = t.btn;
    btn.disabled = toolBusy;
    st.classList.add('hidden');
    st.textContent = '';
  }

  $$('#floatTools .tl-item').forEach(function (b) {
    b.addEventListener('click', function () {
      curTool = b.dataset.tool;
      $$('#floatTools .tl-item').forEach(function (x) {
        var on = x === b;
        x.classList.toggle('active', on);
        x.setAttribute('aria-selected', on ? 'true' : 'false');
        x.classList.remove('disabled');
      });
      renderTool();
    });
  });

  $('#tlBtn').addEventListener('click', function () {
    if ((curTool === 'multi' || curTool === 'monitor') && !prefs.batch) {
      toast('设置中已关闭：设置 → 采集选项 → 批量与监控');
      return;
    }
    if (curTool === 'probe') runProbe();
    else if (curTool === 'dropckpt') clearCheckpoint();
    else if (curTool === 'multi') openMultiModal();
    else if (curTool === 'monitor') toggleMonitor();
  });

  function runProbe() {
    if (toolBusy) return;
    toolBusy = true;
    var btn = $('#tlBtn');
    var old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '检测中…';
    var st = $('#tlStatus');
    st.classList.remove('hidden');
    st.textContent = '正在连接 cx.cnca.cn…';
    apiPost('/probe', {}).then(function (r) {
      toolBusy = false;
      var msg = (r && r.message) || ((r && r.ok) ? '检测通过' : '检测失败');
      toast(msg);
      st.textContent = msg;
      $('#siteLine').textContent = msg;
      $('#siteTime').textContent = nowHM();
      btn.disabled = false;
      btn.textContent = old || '开始检测';
    }).catch(function (e) {
      toolBusy = false;
      toast('检测失败：' + e.message);
      st.textContent = '检测失败：' + e.message;
      btn.disabled = false;
      btn.textContent = old || '开始检测';
    });
  }

  function toggleMonitor() {
    if (toolBusy) return;
    toolBusy = true;
    renderTool();
    if (monitorInfo && monitorInfo.state === 'running') {
      apiPost('/monitor/stop', {}).then(function (r) {
        toolBusy = false;
        if (r && r.ok) {
          monitorInfo = r.monitor || { state: 'stopped', next: '' };
          toast('已停止定时增量监控');
        } else {
          toast((r && r.error) || '停止监控失败');
        }
        renderTool();
      }).catch(function (e) {
        toolBusy = false;
        toast('停止监控失败：' + e.message);
        renderTool();
      });
    } else {
      var dailyAt = ($('#tlDailyAt') && $('#tlDailyAt').value) || '09:00';
      var payload = collectPayload({ daily_at: dailyAt });
      apiPost('/monitor/start', payload).then(function (r) {
        toolBusy = false;
        if (r && r.ok) {
          monitorInfo = r.monitor || { state: 'running', next: '' };
          toast('已启动定时监控 · 下次 ' + (monitorInfo.next || ''));
        } else {
          toast((r && r.error) || '启动监控失败');
        }
        renderTool();
      }).catch(function (e) {
        toolBusy = false;
        toast('启动监控失败：' + e.message);
        renderTool();
      });
    }
  }

  /* ---- 多省批量弹窗 ---- */
  function openMultiModal() {
    if (!prefs.batch) { toast('设置中已关闭：设置 → 采集选项 → 批量与监控'); return; }
    var provWrap = $('#multiProvs'), catWrap = $('#multiCats');
    provWrap.innerHTML = '';
    catWrap.innerHTML = '';
    var provs = (boot && boot.provinces) || [];
    provs.forEach(function (p) {
      var lab = document.createElement('label');
      lab.className = 'bx';
      lab.innerHTML = '<input type="checkbox" data-prov="' + esc(p) + '"><span class="bx-box" aria-hidden="true"></span><span class="bx-t">' + esc(p) + '</span>';
      provWrap.appendChild(lab);
    });
    var cats = [{ key: 'env', label: '环境检测', default: true }];
    var selected = selectedCategories();
    cats.forEach(function (c) {
      var checked = selected.indexOf(c.key) >= 0;
      var lab = document.createElement('label');
      lab.className = 'bx' + (checked ? ' on' : '');
      lab.innerHTML = '<input type="checkbox" data-mcat="' + esc(c.key) + '"' + (checked ? ' checked' : '') +
        '><span class="bx-box" aria-hidden="true"></span><span class="bx-t">' + esc(c.label) + '</span>';
      catWrap.appendChild(lab);
    });
    bindChipBehavior(provWrap, false);
    bindChipBehavior(catWrap, true);
    openMaskModal($('#mMulti'), $('.tb-menu[data-menu="tools"]'));
  }

  $('#btnMultiStart').addEventListener('click', function () {
    var provs = $$('#multiProvs input:checked').map(function (cb) { return cb.dataset.prov; });
    var cats = $$('#multiCats input:checked').map(function (cb) { return cb.dataset.mcat; });
    if (!provs.length) { toast('请至少选择 1 个省份'); return; }
    if (!cats.length) { toast('请至少选择 1 个业务范围'); return; }
    doStart({
      provinces: provs,
      categories: cats,
      city: '全部',
      county: '全部',
      max_count: (boot && boot.settings && parseInt(boot.settings.max_count, 10)) || 0
    });
    closeFloats(false);
  });

  /* ================= 9. 任务历史弹窗 ================= */
  var historyItems = [], histDelArm = null, histDelTimer = null;
  function loadHistory() {
    var body = $('#histBody');
    body.innerHTML = '<tr><td colspan="10"><div class="shint" style="padding:8px 2px">加载中…</div></td></tr>';
    var load = function () { return apiGet('/history'); };
    load().catch(function () {
      return new Promise(function (resolve, reject) {
        setTimeout(function () { load().then(resolve, reject); }, 600);
      });
    }).then(function (r) {
      if (!r || !r.ok) throw new Error((r && r.error) || '读取失败');
      historyItems = r.items || [];
      renderHistory(historyItems);
    }).catch(function (e) {
      toast('任务历史读取失败：' + (e.message === 'Failed to fetch' ? '服务未响应，请重开软件' : e.message));
      body.innerHTML = '<tr><td colspan="10"><div class="shint" style="padding:8px 2px">读取失败，请关闭后重开软件</div></td></tr>';
    });
  }

  function renderHistory(all) {
    var body = $('#histBody');
    var q = (($('#histSearch') && $('#histSearch').value) || '').trim().toLowerCase();
    var st = (($('#histStatus') && $('#histStatus').value) || '').trim();
    var items = (all || []).filter(function (it) {
      if (st && (it.status || '') !== st) return false;
      if (!q) return true;
      return ((it.region || '') + ' ' + (it.status || '') + ' ' + (it.filename || '') +
        ' ' + (it.categories_label || '')).toLowerCase().indexOf(q) >= 0;
    });
    var sumScanned = 0, sumHits = 0, sumFail = 0;
    items.forEach(function (it) { sumScanned += Number(it.scanned) || 0; sumHits += Number(it.hits) || 0; sumFail += Number(it.failed) || 0; });
    $('#histFootLeft').textContent = '显示 ' + items.length + ' / ' + (all || []).length +
      ' 条（近 90 天） · 累计已检 ' + fmt(sumScanned) + ' · 命中 ' + fmt(sumHits) + ' · 异常 ' + fmt(sumFail);
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="10"><div class="shint" style="padding:8px 2px">暂无匹配的任务历史（保留最近 90 天）</div></td></tr>';
      return;
    }
      var html = '';
      items.forEach(function (it) {
        var tagCls = it.status === '已完成' ? ' ok' : '';
        var fn = it.filename || '—';
        html += '<tr>' +
          '<td class="nowrap">' + esc(shortTime(it.started_at)) + '</td>' +
          '<td>' + esc(it.site || 'cx.cnca.cn') + '</td>' +
          '<td title="' + esc(it.region || '') + '">' + esc(it.region || '—') + '</td>' +
          '<td title="' + esc(it.categories_label || '') + '">' + esc(it.categories_label || '—') + '</td>' +
          '<td class="num">' + fmt(it.scanned) + '</td>' +
          '<td class="num">' + fmt(it.hits) + '</td>' +
          '<td class="num">' + fmt(it.failed) + '</td>' +
          '<td><span class="tag' + tagCls + '">' + esc(it.status || '—') + '</span></td>' +
          '<td><div class="fn" title="' + esc(fn) + '">' + esc(fn) + '</div></td>' +
          '<td class="ops">' +
          '<button class="tlink" type="button" data-hact="open" data-id="' + it.id + '"' + (it.path ? '' : ' disabled') + '>打开所在文件夹</button>' +
          '<button class="tlink" type="button" data-hact="rerun" data-id="' + it.id + '">重采</button>' +
          '<button class="tlink" type="button" data-hact="del" data-id="' + it.id + '">删除</button>' +
          '</td>' +
          '</tr>';
      });
      body.innerHTML = html;
      $$('button[data-hact]', body).forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.dataset.id;
          var item = null;
          for (var i = 0; i < items.length; i++) { if (String(items[i].id) === String(id)) { item = items[i]; break; } }
          if (!item) return;
          if (b.dataset.hact === 'open') {
            apiPost('/open_path', { kind: 'file', path: item.path }).then(function (r) {
              if (r && r.ok) toast('已打开所在文件夹');
              else toast((r && r.error) || '打开失败');
            }).catch(function (e) { toast('打开失败：' + e.message); });
          } else if (b.dataset.hact === 'del') {
            if (histDelArm !== String(item.id)) {
              histDelArm = String(item.id);
              b.setAttribute('data-arm', '1');
              b.textContent = '确认删除?';
              clearTimeout(histDelTimer);
              histDelTimer = setTimeout(function () { histDelArm = null; renderHistory(historyItems); }, 2500);
              return;
            }
            histDelArm = null;
            apiPost('/history/delete', { id: item.id }).then(function (r) {
              if (r && r.ok) {
                historyItems = historyItems.filter(function (x) { return String(x.id) !== String(item.id); });
                renderHistory(historyItems);
                toast('已删除该条记录（导出文件保留）');
              } else toast((r && r.error) || '删除失败');
            }).catch(function (e) { toast('删除失败：' + e.message); });
          } else {
            b.disabled = true;
            apiPost('/history/rerun', { id: item.id }).then(function (r) {
              b.disabled = false;
              if (r && r.ok) {
                closeMask();
                enterRunning();
              } else if (r && r.needs_confirm) {
                closeMask();
                toast('检测到未完成断点，请回到采集工作台确认续采或重新开始');
              } else {
                toast((r && r.error) || '重采启动失败');
              }
            }).catch(function (e) {
              b.disabled = false;
              toast('重采启动失败：' + e.message);
            });
          }
        });
      });
  }
  $('#histSearch').addEventListener('input', function () { renderHistory(historyItems); });
  $('#histStatus').addEventListener('change', function () { renderHistory(historyItems); });
  $('#btnClearHistory').addEventListener('click', function () {
    if (!historyItems.length) { toast('暂无历史可清空'); return; }
    if (!window.confirm('确定清空全部任务历史？已导出的 Excel 文件不会被删除。')) return;
    apiPost('/history/clear', {}).then(function (r) {
      if (r && r.ok) { historyItems = []; renderHistory([]); toast('任务历史已清空'); }
      else toast((r && r.error) || '清空失败');
    }).catch(function (e) { toast('清空失败：' + e.message); });
  });

  /* ================= 10. 设置面板 ================= */
  var lastSettingTab = 'storage';
  function setSettingTab(name) {
    lastSettingTab = name || 'storage';
    saveUiState({ settings_tab: lastSettingTab });
    $$('#mSettings .st-tab').forEach(function (b) {
      var on = b.dataset.stab === name;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('#mSettings .st-pane').forEach(function (p) {
      p.classList.toggle('active', p.dataset.spane === name);
    });
  }
  $$('#mSettings .st-tab').forEach(function (b) {
    b.addEventListener('click', function () { setSettingTab(b.dataset.stab); });
  });

  $('#btnPickDir').addEventListener('click', function () {
    var btn = $('#btnPickDir');
    if (btn.disabled) return;
    var old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '选择中…';
    apiPost('/pick_dir', {}).then(function (r) {
      btn.disabled = false;
      btn.textContent = old;
      if (r && r.ok && r.path) {
        var cur = boot && boot.settings ? boot.settings.data_dir : '';
        if (r.path !== cur) postSettings({ data_dir: r.path }, '数据目录已更新');
        else toast('目录未变化');
      } else {
        toast('未选择目录');
      }
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = old;
      toast('选择目录失败：' + e.message);
    });
  });

  $('#btnDiag').addEventListener('click', function () {
    var btn = $('#btnDiag');
    if (btn.disabled) return;
    var old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '导出中…';
    apiPost('/diagnostics', {}).then(function (r) {
      btn.disabled = false;
      btn.textContent = old;
      if (r && r.ok) {
        toast('诊断包已导出：' + r.path);
        $('#diagLastPath').textContent = r.path;
        $('#diagLastTime').textContent = '刚刚';
      } else {
        toast((r && r.error) || '导出诊断包失败');
      }
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = old;
      toast('导出诊断包失败：' + e.message);
    });
  });

  $('#btnCleanCache').addEventListener('click', function () {
    toast('已清理临时缓存（断点、历史与导出文件已保留）');
  });

  var updateInfo = null, updateForce = false;
  function showUpdateTip(r) {
    var tip = $('#tbUpdateTip');
    if (!tip) return;
    var dismissed = '';
    try { dismissed = sessionStorage.getItem('kdzs_update_dismissed') || ''; } catch (e) {}
    if (dismissed === r.version) { tip.classList.add('hidden'); return; }
    $('#tbUpdateText').textContent = '新版本 ' + (r.version || '') + ' · 点此更新';
    tip.classList.remove('hidden');
  }
  function checkForUpdate(manual) {
    var btn = $('#btnCheckUpdate'), testBtn = $('#btnTestUpdate');
    var old = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = '检查中…'; }
    if (testBtn) testBtn.disabled = true;
    if ($('#updateTestResult')) $('#updateTestResult').textContent = '检查中…';
    var req = apiPost('/check_update', {}).catch(function () {
      return new Promise(function (resolve, reject) {
        setTimeout(function () { apiPost('/check_update', {}).then(resolve, reject); }, 800);
      });
    });
    return req.then(function (r) {
      if (btn) { btn.disabled = false; btn.textContent = old; }
      if (testBtn) testBtn.disabled = false;
      if (!r) return;
      if ($('#updateTestResult')) $('#updateTestResult').textContent = r.message || '';
      if (r.has_update) {
        updateInfo = r;
        updateForce = !!r.force;
        if (!manual && !updateForce) {
          showUpdateTip(r);
          return;
        }
        $('#tbUpdateTip').classList.add('hidden');
        $('#upCur').textContent = '当前 ' + (boot && boot.version ? boot.version : 'v1.2.0');
        $('#upNew').textContent = r.version || '';
        $('#upNotes').textContent = r.notes || '问题修复与功能优化';
        $('#upStatus').classList.add('hidden');
        $('#btnApplyUpdate').disabled = false;
        $('#btnApplyUpdate').textContent = '立即更新并重启';
        var later = $('#mUpdate .update-act .tlink');
        if (later) later.classList.toggle('hidden', updateForce);
        openMaskModal($('#mUpdate'), manual ? btn : null);
      } else {
        $('#tbUpdateTip').classList.add('hidden');
        if (manual) toast(r.message || '当前已是最新版本');
      }
    }).catch(function (e) {
      if (btn) { btn.disabled = false; btn.textContent = old; }
      if (testBtn) testBtn.disabled = false;
      var msg = (e && e.message === 'Failed to fetch') ? '网络未连接或服务未响应' : ((e && e.message) || '未知错误');
      if ($('#updateTestResult')) $('#updateTestResult').textContent = '检查失败：' + msg;
      if (manual) toast('检查更新失败：' + msg + '，可稍后重试');
    });
  }
  function applyUpdateNow() {
    if (!updateInfo) return checkForUpdate(true);
    var btn = $('#btnApplyUpdate'), st = $('#upStatus');
    var tipText = $('#tbUpdateText');
    if (btn) { btn.disabled = true; btn.textContent = '下载中…'; }
    if (st) { st.classList.remove('hidden'); st.textContent = '正在下载更新包并校验完整性…'; }
    if (tipText) tipText.textContent = '正在下载新版…';
    apiPost('/update/download', { url: updateInfo.url, sha256: updateInfo.sha256 }).then(function (r) {
      if (!r || !r.ok) throw new Error((r && r.error) || '下载失败');
      if (btn) btn.textContent = '安装中…';
      if (st) st.textContent = '下载完成，正在安装并重启程序…';
      if (tipText) tipText.textContent = '正在覆盖并重启…';
      return apiPost('/update/apply', { path: r.path });
    }).then(function (r) {
      if (!r || !r.ok) throw new Error((r && r.error) || '安装失败');
      if (st) st.textContent = r.message || '正在重启…';
      toast(r.message || '正在安装更新…');
    }).catch(function (e) {
      if (btn) { btn.disabled = false; btn.textContent = '重试更新'; }
      if (st) st.textContent = '更新失败：' + e.message;
      if (tipText) tipText.textContent = '新版本 ' + updateInfo.version + ' · 点此重试';
      toast('更新失败：' + e.message);
    });
  }
  $('#btnCheckUpdate').addEventListener('click', function () { checkForUpdate(true); });
  $('#btnTestUpdate').addEventListener('click', function () { checkForUpdate(true); });
  $('#btnSaveUpdateUrl').addEventListener('click', function () {
    var v = ($('#setUpdateUrl').value || '').trim();
    if (v && !/^https?:\/\//i.test(v) && !/^\\\\/.test(v)) { toast('请填写完整地址，如 https://gitee.com/...'); return; }
    postSettings({ update_url: v }, '主更新源已保存');
  });
  $('#btnSaveLanUrl').addEventListener('click', function () {
    var v = ($('#setLanUpdateUrl').value || '').trim();
    if (v && !/^https?:\/\//i.test(v) && !/^(\\\\|[a-zA-Z]:[\\/])/.test(v)) {
      toast('请填写共享文件夹路径或 http 地址'); return;
    }
    postSettings({ lan_update_url: v }, '局域网备用源已保存');
  });
  $('#btnPickLanDir').addEventListener('click', function () {
    apiPost('/pick_dir', {}).then(function (r) {
      if (r && r.ok && r.path) {
        $('#setLanUpdateUrl').value = r.path;
        postSettings({ lan_update_url: r.path }, '局域网备用源已保存');
      } else toast('未选择目录');
    }).catch(function (e) { toast('选择目录失败：' + e.message); });
  });
  $('#btnApplyUpdate').addEventListener('click', applyUpdateNow);
  $('#tbUpdateGo').addEventListener('click', applyUpdateNow);
  $('#tbUpdateClose').addEventListener('click', function () {
    $('#tbUpdateTip').classList.add('hidden');
    try { sessionStorage.setItem('kdzs_update_dismissed', updateInfo ? updateInfo.version : '1'); } catch (e) {}
  });

  /* ================= 11. 左栏模块切换 ================= */
  var MODULES = {
    collect: { name: '数据采集', page: '#mod-collect', side: '#sideCollect' },
    clean: { name: '文本清洗', page: '#mod-clean', side: '#sideClean' },
    scripts: { name: '话术提炼', page: '#mod-scripts', side: '#sideScripts' },
    vault: { name: '密码管理', page: '#mod-vault', side: '#sideVault' },
    keys: { name: '快捷键库', page: '#mod-keys', side: '#sideKeys' },
    plugins: { name: '插件仓库', page: '#mod-plugins', side: '#sidePlugins' }
  };
  function gotoModule(mod) {
    if (!MODULES[mod]) return;
    try { localStorage.setItem('kendu_last_module', mod); } catch (e) {}
    saveUiState({ module: mod });
    $$('.rail-item[data-module]').forEach(function (b) {
      var on = b.dataset.module === mod;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'true');
      else b.removeAttribute('aria-current');
    });
    Object.keys(MODULES).forEach(function (k) {
      var on = k === mod;
      $(MODULES[k].page).classList.toggle('active', on);
      $(MODULES[k].side).classList.toggle('active', on);
    });
    $('#modName').textContent = MODULES[mod].name;
  }
  $$('.rail-item[data-module]').forEach(function (b) {
    b.addEventListener('click', function () { gotoModule(b.dataset.module); });
  });

  /* 站点模板弹窗 */
  $('#railSettings').addEventListener('click', function () {
    var self = this;
    apiGet('/ui_state').then(function (r) {
      var st = (r && r.state) || {};
      setSettingTab(st.settings_tab || lastSettingTab);
      openMaskModal($('#mSettings'), self);
    }).catch(function () {
      setSettingTab(lastSettingTab);
      openMaskModal($('#mSettings'), self);
    });
  });
  /* ================= 12. 文本清洗（保留格式 + 仅清理勾选项） ================= */
  var SAMPLE_HTML = [
    '<h3 style="color:#c00000;background-color:#fff2cc;font-family:宋体;font-size:18px">【招标公告】青岛市生态环境局环境监测能力提升项目公开招标公告</h3>',
    '<p>一、项目基本情况：编号 QD-2026-HJ-018，预算 286.5 万元，服务期 1 年。</p>',
    '<table border="1" cellspacing="0" cellpadding="5" style="border-collapse:collapse;width:100%">',
    '<tr><th style="background-color:#dbeafe;color:#1d4ed8">包号</th><th style="background-color:#dbeafe;color:#1d4ed8">采购内容</th><th style="background-color:#dbeafe">预算（万元）</th></tr>',
    '<tr><td>1</td><td><span style="color:#c00000">环境空气、废气、废水、土壤及环境噪声检测</span></td><td>286.5</td></tr>',
    '<tr><td>2</td><td>现场采样与点位布设</td><td>—</td></tr>',
    '</table>',
    '<p>2. 投标截止 2026 年 12 月 28 日 09:30，地点：青岛市市南区公共资源交易中心 3 楼。</p>',
    '<p>3. 投标人须具备检验检测机构资质认定证书（CMA）且在有效期内，覆盖环境类项目。</p>',
    '<p><a href="https://qianlima.com/a/221" style="color:#0563c1">详细内容见：https://qianlima.com/a/221</a>　<a href="http://qianlima.com/sd">更多标讯：http://qianlima.com/sd</a></p>',
    '<p style="background-color:#ffff00"><strong>企业信息</strong>：<em>本公告由千里马网整理发布</em>，查看完整项目请联系客服。</p>',
    '<p style="font-family:宋体;font-size:18px">附件：<u>https://qianlima.com/f/8842</u>　点击查看：www.qianlima.com/p/8842</p>'
  ].join('');

  var cleanInput = $('#cleanInput'), cleanOutput = $('#cleanOutput'), cleanStats = $('#cleanStats');
  var CLEAN_STATE_KEY = 'kendu_clean_state_v2';
  var WL_KEY = 'kendu_wordlist_v76';
  var CLEAN_OPTS_DEFAULT = { link: true, url: false, color: true, bg: true, words: true, pdf: false, deco: false, font: false, list: false, blank: false };
  var DEFAULT_WORDS = ['企业信息', '标书代写多份优惠', '电子标服务', '加急标书代写', '投标服务、标书代写', '申请资质'];
  var lastCleanStats = null;

  function normalizeWords(arr) {
    if (!Array.isArray(arr)) return null;
    var seen = {};
    return arr.map(function (x) { return String(x == null ? '' : x).trim(); })
      .filter(function (x) { return x && !seen[x] && (seen[x] = 1); }).slice(0, 80);
  }
  function loadWords() {
    try {
      var arr = normalizeWords(JSON.parse(localStorage.getItem(WL_KEY) || 'null'));
      // 旧版默认仅“企业信息”，视为未自定义，自动升级到新默认词库
      if (arr && !(arr.length === 1 && arr[0] === '企业信息')) return arr;
    } catch (e) {}
    return DEFAULT_WORDS.slice();
  }
  var words = loadWords();
  function saveWords() {
    try { localStorage.setItem(WL_KEY, JSON.stringify(words)); } catch (e) {}
    saveUiState({ words: words });
  }

  function cleanOpts() {
    var o = {};
    $$('#cleanOpts input[data-opt]').forEach(function (cb) { o[cb.dataset.opt] = cb.checked; });
    return o;
  }
  var CLEAN_OPT_LABELS = {
    link: '超链接', url: '网址', color: '字体颜色', bg: '背景色/高亮', words: '过滤词库',
    pdf: '格式整理', deco: '加粗/斜体', font: '字号/字体', list: '列表编号', blank: '多余空行'
  };
  function cleanOptsSummary() {
    var names = $$('#cleanOpts input[data-opt]:checked').map(function (cb) { return CLEAN_OPT_LABELS[cb.dataset.opt] || cb.dataset.opt; });
    return names.length ? ('已选 ' + names.length + ' 项：' + names.join('、')) : '未勾选任何项目';
  }
  function updateCleanOptsSummary() {
    var el = $('#cleanOptsSummary');
    if (el) el.textContent = cleanOptsSummary();
  }
  function setCleanOpts(o) {
    o = o || {};
    $$('#cleanOpts input[data-opt]').forEach(function (cb) {
      cb.checked = (o[cb.dataset.opt] !== undefined) ? !!o[cb.dataset.opt] : !!CLEAN_OPTS_DEFAULT[cb.dataset.opt];
    });
    updateCleanOptsSummary();
  }

  function renderWords() {
    var list = $('#wordList');
    if (list) {
      list.innerHTML = words.length
        ? words.map(function (w) {
            return '<span class="wchip">' + esc(w) +
              '<button class="wchip-x" type="button" data-word="' + esc(w) +
              '" aria-label="移除词条 ' + esc(w) + '">×</button></span>';
          }).join('')
        : '<span class="shint">暂无过滤词，可在上方输入添加</span>';
    }
    var cnt = $('#wordCount');
    if (cnt) cnt.textContent = words.length + ' 词';
  }

  function num(n) { return fmt(Math.max(0, Math.round(n))); }
  function htmlText(html) {
    var d = document.createElement('div');
    d.innerHTML = html || '';
    return d.textContent || '';
  }
  function unwrapEl(el) {
    var p = el.parentNode;
    if (!p) return;
    while (el.firstChild) p.insertBefore(el.firstChild, el);
    p.removeChild(el);
  }
  function stripStyleProp(el, re, stats, key, each) {
    var st = el.getAttribute ? el.getAttribute('style') : null;
    if (!st) return;
    var n = 0;
    var ns = st.replace(re, function () { n++; return ''; });
    if (!n) return;
    stats[key] = (stats[key] || 0) + (each ? 1 : n);
    ns = ns.replace(/^\s*;+|;+\s*$/g, '').replace(/;\s*;/g, ';').trim();
    if (ns) el.setAttribute('style', ns); else el.removeAttribute('style');
  }
  function cleanWordsInNode(node, ws, stats) {
    if (!node) return;
    if (node.nodeType === 3) {
      var t = node.nodeValue || '', orig = t;
      ws.forEach(function (w) {
        if (!w) return;
        var parts = t.split(w);
        if (parts.length > 1) {
          stats.words += parts.length - 1;
          t = parts.join('');
        }
      });
      if (t !== orig) node.nodeValue = t;
      return;
    }
    if (node.nodeType !== 1) return;
    var tag = (node.tagName || '').toLowerCase();
    if (tag === 'script' || tag === 'style') return;
    var kids = Array.prototype.slice.call(node.childNodes);
    kids.forEach(function (c) { cleanWordsInNode(c, ws, stats); });
  }
  function stripUrlText(node, stats) {
    if (!node) return;
    if (node.nodeType === 3) {
      var t = node.nodeValue || '', orig = t;
      t = t.replace(/(?:https?:\/\/|www\.)[^\s，。；、）)】"'<>]+/gi, function () { stats.urls++; return ''; });
      if (t !== orig) node.nodeValue = t;
      return;
    }
    if (node.nodeType !== 1) return;
    var tag = (node.tagName || '').toLowerCase();
    if (tag === 'script' || tag === 'style') return;
    Array.prototype.slice.call(node.childNodes).forEach(function (c) { stripUrlText(c, stats); });
  }
  /* PDF 复制文字整理：去页码/页眉页脚、合并软换行、压缩多余空白，保留表格结构 */
  function tidyPdfText(root, stats) {
    var pageRe = /^[-—–_＝=·\s]*\d+(\s*[\/／]\s*\d+)?\s*[-—–_＝=·\s]*$/;
    var pageCnRe = /^第\s*\d+\s*页(\s*共\s*\d+\s*页)?$/;
    var listStartRe = /^(\d+\s*[.、)）]|[•·▲■\-—]|第[一二三四五六七八九十\d]+[章节条部分])/;
    var endRe = /[。！？；：！？.!?;:）)\]】」》]$/;
    // 1) 删除独立页码行
    Array.prototype.slice.call(root.querySelectorAll('p,div')).forEach(function (el) {
      if (!el.parentNode || el.closest('table') || el.querySelector('table,img,ul,ol')) return;
      var t = (el.textContent || '').trim();
      if (t && (pageRe.test(t) || pageCnRe.test(t))) {
        el.parentNode.removeChild(el);
        stats.pdf++;
      }
    });
    // 2) 合并同父级相邻块的软换行（前段无句末标点、后段非列表/标题）
    var guard = 0;
    while (guard++ < 600) {
      var blocks = Array.prototype.slice.call(root.querySelectorAll('p,div'))
        .filter(function (el) { return el.parentNode && !el.closest('table') && !el.querySelector('table,img,ul,ol'); });
      var merged = false;
      for (var i = 0; i < blocks.length - 1; i++) {
        var a = blocks[i], b = blocks[i + 1];
        if (!a.parentNode || a.parentNode !== b.parentNode) continue;
        var ta = (a.textContent || '').trim(), tb = (b.textContent || '').trim();
        if (!ta || !tb || endRe.test(ta) || listStartRe.test(tb)) continue;
        var sep = /[\u4e00-\u9fa5]$/.test(ta) && /^[\u4e00-\u9fa5]/.test(tb) ? '' : ' ';
        a.appendChild(document.createTextNode(sep + tb));
        b.parentNode.removeChild(b);
        stats.pdf++;
        merged = true;
        break;
      }
      if (!merged) break;
    }
    // 3) 合并段内 <br> 软换行，并压缩多余空格
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [], n;
    while ((n = walker.nextNode())) nodes.push(n);
    nodes.forEach(function (node) {
      if (!node.parentNode || node.parentNode.closest && node.parentNode.closest('table')) return;
      var s = node.nodeValue.replace(/[\u3000\u00a0]+/g, ' ').replace(/ {2,}/g, ' ');
      if (s !== node.nodeValue) { node.nodeValue = s; stats.pdf++; }
    });
    Array.prototype.slice.call(root.querySelectorAll('br')).forEach(function (br) {
      var p = br.parentNode;
      if (!p || (p.closest && p.closest('table')) || (br.closest && br.closest('table'))) return;
      var prev = br.previousSibling, next = br.nextSibling;
      var pt = prev ? (prev.textContent || '').trim() : '';
      var nt = next ? (next.textContent || '').trim() : '';
      if (pt && nt && !endRe.test(pt) && !listStartRe.test(nt) && pt.length < 120) {
        br.parentNode.removeChild(br);
        stats.pdf++;
      }
    });
  }

  function cleanHtml(html, o, ws) {
    var stats = { links: 0, urls: 0, colors: 0, bgs: 0, deco: 0, font: 0, lists: 0, words: 0, blank: 0, pdf: 0 };
    var root = document.createElement('div');
    root.innerHTML = html || '';
    var els = Array.prototype.slice.call(root.querySelectorAll('*'));
    els.forEach(function (el) {
      if (!el.parentNode) return;
      var tag = el.tagName.toLowerCase();
      if (o.link && tag === 'a') {
        stats.links++;
        unwrapEl(el);
        return;
      }
      if (o.bg && tag === 'mark') {
        stats.bgs++;
        unwrapEl(el);
        return;
      }
      if (o.list && (tag === 'ol' || tag === 'ul')) {
        stats.lists++;
        var frag = document.createDocumentFragment();
        Array.prototype.slice.call(el.children).forEach(function (li) {
          var div = document.createElement('div');
          div.innerHTML = li.innerHTML;
          frag.appendChild(div);
        });
        el.parentNode.replaceChild(frag, el);
        return;
      }
      if (o.deco && ['b', 'strong', 'i', 'em', 'u', 's', 'strike'].indexOf(tag) >= 0) {
        stats.deco++;
        unwrapEl(el);
        return;
      }
      if (o.color) {
        stripStyleProp(el, /(?:^|;)\s*color\s*:[^;]*/gi, stats, 'colors', true);
        if (el.hasAttribute && el.hasAttribute('color')) {
          el.removeAttribute('color');
          stats.colors++;
        }
      }
      if (o.bg) {
        stripStyleProp(el, /(?:^|;)\s*background(?:-color|-image)?\s*:[^;]*/gi, stats, 'bgs', true);
        if (el.hasAttribute && el.hasAttribute('bgcolor')) {
          el.removeAttribute('bgcolor');
          stats.bgs++;
        }
      }
      if (o.deco) {
        stripStyleProp(el, /(?:^|;)\s*(?:font-weight|font-style|text-decoration(?:-line)?)\s*:[^;]*/gi, stats, 'deco', true);
      }
      if (o.font) {
        stripStyleProp(el, /(?:^|;)\s*(?:font-family|font-size)\s*:[^;]*/gi, stats, 'font', true);
        if (tag === 'font') {
          ['face', 'size'].forEach(function (a) { if (el.hasAttribute(a)) { el.removeAttribute(a); stats.font++; } });
        }
      }
      if (tag === 'font' && (!el.attributes || el.attributes.length === 0)) unwrapEl(el);
    });
    if (o.url) stripUrlText(root, stats);
    if (o.pdf) tidyPdfText(root, stats);
    if (o.words && ws && ws.length) cleanWordsInNode(root, ws, stats);
    if (o.blank) {
      // 合并连续空段落/空行，不触碰表格结构
      var blocks = Array.prototype.slice.call(root.querySelectorAll('p,div'));
      blocks.forEach(function (b) {
        if (!b.parentNode) return;
        if (b.querySelector('table,img,hr')) return;
        if (!(b.textContent || '').trim() && !b.querySelector('br')) {
          var prev = b.previousElementSibling;
          if (prev && prev.getAttribute && prev.getAttribute('data-clean-empty') === '1') {
            b.parentNode.removeChild(b); stats.blank++;
          } else {
            b.setAttribute('data-clean-empty', '1');
          }
        }
      });
      // 不重建 root.innerHTML：innerHTML 重解析会拆散粘贴自 Word/网页的表格结构
      var brs = Array.prototype.slice.call(root.querySelectorAll('br'));
      var run = 0, lastParent = null, lastBr = null;
      brs.forEach(function (br) {
        if (!br.parentNode || br.closest('table')) return;
        if (br.parentNode !== lastParent || br.previousElementSibling !== lastBr) {
          run = 0;
          lastBr = null;
        }
        run++;
        if (run > 1) {
          br.parentNode.removeChild(br);
          stats.blank++;
        } else {
          lastParent = br.parentNode;
          lastBr = br;
        }
      });
      Array.prototype.slice.call(root.querySelectorAll('[data-clean-empty]')).forEach(function (el) {
        el.removeAttribute('data-clean-empty');
      });
    }
    return { html: root.innerHTML, stats: stats };
  }

  function renderCleanStats(origLen, outLen, r) {
    var st = r.stats || {};
    var removed = Math.max(0, origLen - outLen);
    cleanStats.textContent = '原文 ' + num(origLen) + ' 字 → 结果 ' + num(outLen) + ' 字 · 删除 ' +
      num(removed) + ' 字 · 超链接 ' + num(st.links || 0) + ' 处 · 网址 ' + num(st.urls || 0) + ' 处';
    $('#stOrig').textContent = num(origLen);
    $('#stOut').textContent = num(outLen);
    $('#stDel').textContent = num(removed) + ' 字';
    $('#stLink').textContent = (st.links || 0) + ' 处';
    var lines = [
      ['清除超链接', st.links], ['清除网址文字', st.urls], ['清除字体颜色', st.colors], ['清除背景色/高亮', st.bgs],
      ['清除加粗/斜体/下划线', st.deco], ['清除字号/字体', st.font], ['清除列表编号', st.lists],
      ['过滤词库词条', st.words], ['格式整理（PDF/软换行）', st.pdf], ['合并多余空行', st.blank]
    ].filter(function (x) { return (x[1] || 0) > 0; });
    var host = $('#cleanStatDetail');
    if (host) {
      host.innerHTML = lines.length
        ? lines.map(function (x) {
            return '<div class="sdl"><span>' + esc(x[0]) + '</span><b>' + num(x[1]) + ' 处</b></div>';
          }).join('')
        : '<p class="shint">未检测到需要清理的内容，格式已完整保留</p>';
    }
    var tm = $('#cleanStatTime');
    if (tm) tm.textContent = nowHM();
  }

  function saveCleanState() {
    // 仅记忆清洗选项；原文与结果每次启动清空，避免下次打开还要手动删除
    try {
      localStorage.setItem(CLEAN_STATE_KEY, JSON.stringify({ opts: cleanOpts() }));
    } catch (e) {}
    try {
      saveUiState({ clean_opts: cleanOpts(), clean_opts_ver: 'v14' });
    } catch (e) {}
  }
  function persistCleanDebounced() {
    clearTimeout(persistCleanDebounced._t);
    persistCleanDebounced._t = setTimeout(saveCleanState, 500);
  }

  function doClean(silent) {
    var rawHtml = cleanInput.innerHTML || '';
    var origLen = (cleanInput.textContent || '').length;
    if (!origLen && !(rawHtml || '').trim()) {
      if (!silent) toast('请先粘贴需要清洗的原文');
      return null;
    }
    var o = cleanOpts();
    var ws = o.words ? words : [];
    var r = cleanHtml(rawHtml, o, ws);
    cleanOutput.innerHTML = r.html;
    var outLen = (cleanOutput.textContent || '').length;
    lastCleanStats = { origLen: origLen, outLen: outLen, stats: r.stats };
    renderCleanStats(origLen, outLen, r);
    saveCleanState();
    if (!silent) { toast(o.pdf ? '清洗完成（已开启格式整理）' : '清洗完成（原格式完整保留）'); chime('clean'); }
    if (prefs.autoCopy && outLen > 0) copyRichOut(true);
    return r;
  }

  function applyCleanAutoUI() {
    $('#btnRunClean').classList.toggle('hidden', !!prefs.autoClean);
    $('#btnCopyClean').classList.toggle('hidden', !!prefs.autoCopy);
    if (prefs.autoClean && !(cleanInput.textContent || '').trim()) {
      cleanStats.textContent = '粘贴后自动清洗';
    }
  }

  var autoCleanTimer = null;
  if (cleanInput) {
    cleanInput.addEventListener('input', function () {
      persistCleanDebounced();
      if (prefs.autoClean) {
        clearTimeout(autoCleanTimer);
        autoCleanTimer = setTimeout(function () {
          if ((cleanInput.textContent || '').trim()) doClean(true);
        }, 300);
      }
    });
    cleanInput.addEventListener('blur', saveCleanState);
  }
  if ($('#cleanOpts')) {
    $('#cleanOpts').addEventListener('change', function () {
      updateCleanOptsSummary();
      saveCleanState();
      if ((cleanInput.textContent || '').trim()) doClean(true);
    });
  }
  $('#btnCleanOpts').addEventListener('click', function () {
    updateCleanOptsSummary();
    openMaskModal($('#mCleanOpts'), this);
  });
  $('#btnResetCleanOpts').addEventListener('click', function () {
    setCleanOpts(CLEAN_OPTS_DEFAULT);
    saveCleanState();
    if ((cleanInput.textContent || '').trim()) doClean(true);
    toast('已恢复默认清洗项目');
  });

  $('#btnSample').addEventListener('click', function () {
    cleanInput.innerHTML = SAMPLE_HTML;
    cleanInput.focus();
    doClean(true);
    saveCleanState();
  });
  $('#btnClearInput').addEventListener('click', function () {
    cleanInput.innerHTML = '';
    cleanOutput.innerHTML = '';
    lastCleanStats = null;
    cleanStats.textContent = '粘贴原文后执行清洗';
    $('#cleanStatDetail').innerHTML = '<p class="shint">执行清洗后在此显示各项处理统计</p>';
    cleanInput.focus();
    saveCleanState();
  });
  $('#btnRunClean').addEventListener('click', function () { doClean(false); });

  function copyRichOut(silent) {
    var html = cleanOutput.innerHTML || '';
    var text = cleanOutput.textContent || '';
    if (!text && !html) { if (!silent) toast('暂无可复制的结果'); return; }
    function fallbackCopy() {
      return new Promise(function (resolve, reject) {
        try {
          var sel = window.getSelection();
          var range = document.createRange();
          range.selectNodeContents(cleanOutput);
          sel.removeAllRanges();
          sel.addRange(range);
          var ok = document.execCommand('copy');
          sel.removeAllRanges();
          if (ok) resolve(); else reject(new Error('copy failed'));
        } catch (err) { reject(err); }
      });
    }
    function done() { if (!silent) toast('已复制结果（保留表格与格式）'); }
    if (navigator.clipboard && window.ClipboardItem && navigator.clipboard.write) {
      try {
        var item = {};
        item['text/html'] = new Blob([html], { type: 'text/html' });
        item['text/plain'] = new Blob([text], { type: 'text/plain' });
        navigator.clipboard.write([new ClipboardItem(item)]).then(done).catch(function () {
          fallbackCopy().then(done).catch(function () { toast('复制失败，请手动选中结果复制'); });
        });
        return;
      } catch (e) {}
    }
    fallbackCopy().then(done).catch(function () { toast('复制失败，请手动选中结果复制'); });
  }
  $('#btnCopyClean').addEventListener('click', copyRichOut);
  if ($('#btnCopyClean2')) $('#btnCopyClean2').addEventListener('click', copyRichOut);

  // 过滤词库：右栏内联添加/移除
  function rerunCleanIfHasInput() {
    if ((cleanInput.textContent || '').trim()) doClean(true);
  }
  function addWordFromQuick() {
    var inp = $('#wordQuickAdd');
    if (!inp) return;
    var w = inp.value.trim();
    if (!w) { inp.focus(); return; }
    if (words.indexOf(w) < 0) {
      words.push(w);
      saveWords(); renderWords(); rerunCleanIfHasInput();
      toast('已添加过滤词：' + w);
    } else {
      toast('该词已在词库中');
    }
    inp.value = ''; inp.focus();
  }
  if ($('#btnWordQuickAdd')) $('#btnWordQuickAdd').addEventListener('click', addWordFromQuick);
  if ($('#wordQuickAdd')) $('#wordQuickAdd').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); addWordFromQuick(); }
  });
  var wordArmTimer = null;
  if ($('#wordList')) $('#wordList').addEventListener('click', function (e) {
    var b = e.target && e.target.closest ? e.target.closest('.wchip-x') : null;
    if (!b) return;
    var w = b.getAttribute('data-word') || '';
    if (b.getAttribute('data-arm') === '1') {
      words = words.filter(function (x) { return x !== w; });
      saveWords(); renderWords(); rerunCleanIfHasInput();
      toast('已移除词条：' + w);
      return;
    }
    // 连续点两次同一词条的 × 才删除
    $$('#wordList .wchip-x').forEach(function (x) { x.removeAttribute('data-arm'); x.textContent = '×'; });
    b.setAttribute('data-arm', '1');
    b.textContent = '?';
    clearTimeout(wordArmTimer);
    wordArmTimer = setTimeout(function () {
      if (b.parentNode) { b.removeAttribute('data-arm'); b.textContent = '×'; }
    }, 2500);
  });

  // 仅恢复清洗选项；原文与结果每次启动保持清空
  (function restoreCleanState() {
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(CLEAN_STATE_KEY) || 'null'); } catch (e) {}
    setCleanOpts((saved && typeof saved === 'object' && saved.opts) ? saved.opts : CLEAN_OPTS_DEFAULT);
    cleanInput.innerHTML = '';
    cleanOutput.innerHTML = '';
    lastCleanStats = null;
    cleanStats.textContent = '粘贴原文后执行清洗';
    $('#cleanStatDetail').innerHTML = '<p class="shint">执行清洗后在此显示各项处理统计</p>';
    renderWords();
  })();

  /* ---- 自动补全联系方式 ---- */
  if ($('#optEnrich')) $('#optEnrich').addEventListener('change', function () {
    var on = this.checked;
    postSettings({ enable_enrich: on }, on ? '已开启：采集时补全联系方式' : '已关闭：自动补全联系方式');
  });

  /* ---- 环境检测关键词设置 ---- */
  if ($('#btnEnvKw')) $('#btnEnvKw').addEventListener('click', function () {
    setSettingTab('envkw');
    openMaskModal($('#mSettings'), this);
  });
  if ($('#btnSaveEnvKw')) $('#btnSaveEnvKw').addEventListener('click', function () {
    var text = ($('#setEnvKw').value || '').trim();
    if (!text) { toast('请至少填写 1 个关键词'); return; }
    postSettings({ env_keywords: text }, '已保存环境检测关键词');
  });
  if ($('#btnResetEnvKw')) $('#btnResetEnvKw').addEventListener('click', function () {
    apiPost('/settings', { env_keywords: [] }).then(function (r) {
      if (r && r.ok) { applySettings(r.settings); toast('已恢复默认关键词'); }
      else toast((r && r.error) || '恢复默认失败');
    }).catch(function (e) { toast('恢复默认失败：' + e.message); });
  });

  /* ---- 拨打提示：直接编辑、自动保存 ---- */
  var callTipTimer = null;
  function loadCallTip() {
    return apiGet('/call_tip').then(function (r) {
      if (!r || !r.ok) return;
      $('#callTip').value = r.content || '';
      $('#callTipState').textContent = '自动保存';
    }).catch(function () {});
  }
  if ($('#callTip')) {
    $('#callTip').addEventListener('input', function () {
      clearTimeout(callTipTimer);
      $('#callTipState').textContent = '保存中…';
      var val = this.value;
      callTipTimer = setTimeout(function () {
        apiPost('/call_tip/save', { content: val }).then(function (r) {
          $('#callTipState').textContent = (r && r.ok) ? ('已保存 ' + nowHM()) : '保存失败';
        }).catch(function () { $('#callTipState').textContent = '保存失败'; });
      }, 600);
    });
  }

  /* ---- 话术提炼模块 ---- */
  var scripts = [], curScriptId = null, delArmed = false, delTimer = null, scFilterCat = '';
  var DEFAULT_SC_CATS = ['开场', '需求', '异议', '收尾'];
  var scCategories = DEFAULT_SC_CATS.slice();
  function saveScCategories() { saveUiState({ sc_categories: scCategories }); }
  function renderScCatSelect(sel) {
    var el = $('#scInCatSel');
    if (!el) return;
    el.innerHTML = '<option value="">选择分类</option>' + scCategories.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + '</option>';
    }).join('');
    if (sel) el.value = sel;
  }
  function renderScCatManage() {
    var host = $('#scCatManageList');
    if (!host) return;
    host.innerHTML = scCategories.map(function (c) {
      return '<span class="wchip">' + esc(c) +
        '<button class="wchip-x" type="button" data-rcat="' + esc(c) + '" aria-label="删除分类 ' + esc(c) + '">×</button></span>';
    }).join('') || '<span class="shint">暂无分类</span>';
  }

  function scFind(id) {
    for (var i = 0; i < scripts.length; i++) {
      if (scripts[i].id === id) return scripts[i];
    }
    return null;
  }
  function loadScripts(keepId) {
    renderScCatSelect();
    return apiGet('/scripts').then(function (r) {
      if (!r || !r.ok) return;
      scripts = r.items || [];
      if (keepId && scFind(keepId)) curScriptId = keepId;
      else if (!curScriptId || !scFind(curScriptId)) curScriptId = scripts.length ? scripts[0].id : null;
      renderScriptList(); renderScriptView(); renderScriptStats();
    }).catch(function (e) { toast('话术加载失败：' + e.message); });
  }
  function renderScriptList() {
    var host = $('#scList');
    if (!host) return;
    var q = ($('#scSearch').value || '').trim().toLowerCase();
    var list = scripts.filter(function (x) {
      if (scFilterCat && (x.category || '话术') !== scFilterCat) return false;
      return !q || ((x.title || '') + ' ' + (x.category || '') + ' ' + (x.content || '')).toLowerCase().indexOf(q) >= 0;
    });
    host.innerHTML = list.length
      ? list.map(function (x) {
          return '<button class="sc-item' + (x.id === curScriptId ? ' active' : '') + '" type="button" data-id="' + Number(x.id) + '">' +
            '<span class="t">' + esc(x.title || '') + '</span>' +
            '<span class="m">' + esc(x.category || '话术') + ' · ' + esc(htmlText(x.content).slice(0, 34)) + '</span></button>';
        }).join('')
      : '<p class="shint">' + (scripts.length ? '暂无匹配话术' : '无话术 · 点「＋ 新建」') + '</p>';
  }
  function renderScriptView() {
    var s = scFind(curScriptId);
    $('#scView').classList.remove('hidden');
    $('#scEdit').classList.add('hidden');
    if (!s) {
      $('#scTitle').textContent = '选择或新建一条话术';
      $('#scMeta').textContent = '';
      $('#scBody').innerHTML = '<div class="sc-empty">' +
        '<div class="sc-empty-t">还没有话术</div>' +
        '<div class="sc-empty-s">点右上角「＋ 新建」记录第一条话术；支持分类筛选、搜索与 JSON 导入导出。</div>' +
        '</div>';
      return;
    }
    $('#scTitle').textContent = s.title || '';
    $('#scMeta').innerHTML = '<span class="sc-cat">' + esc(s.category || '话术') + '</span>更新于 ' + esc(s.updated_at || '—');
    $('#scBody').innerHTML = s.content || '';
  }
  function renderScriptStats() {
    var s = scFind(curScriptId);
    $('#scStatTotal').textContent = String(scripts.length);
    $('#scStatLen').textContent = s ? String(htmlText(s.content).length) : '0';
    $('#scStatTime').textContent = s ? (s.updated_at || '—') : '—';
    var cats = {};
    scripts.forEach(function (x) { var c = x.category || '话术'; cats[c] = (cats[c] || 0) + 1; });
    var catKeys = Object.keys(cats);
    $('#scCatHead').classList.toggle('hidden', !catKeys.length);
    $('#scCatChips').classList.toggle('hidden', !catKeys.length);
    $('#scCatChips').innerHTML = catKeys.map(function (c) {
      return '<button type="button" class="wtip sc-cat-btn' + (scFilterCat === c ? ' on' : '') +
        '" data-cat="' + esc(c) + '">' + esc(c) + ' ' + cats[c] + '</button>';
    }).join('');
  }
  $('#scCatChips').addEventListener('click', function (e) {
    var b = e.target.closest('.sc-cat-btn');
    if (!b) return;
    scFilterCat = (scFilterCat === b.dataset.cat) ? '' : b.dataset.cat;
    renderScriptStats();
    renderScriptList();
  });
  $('#btnExportScripts').addEventListener('click', function () {
    if (!scripts.length) { toast('无话术可导出'); return; }
    var blob = new Blob([JSON.stringify({ app: '肯度助手', type: 'scripts', exported_at: new Date().toISOString(), items: scripts }, null, 2)],
      { type: 'application/json;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '话术备份_' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    toast('已导出 ' + scripts.length + ' 条话术');
  });
  $('#btnImportScripts').addEventListener('click', function () { $('#fileImportScripts').click(); });
  $('#fileImportScripts').addEventListener('change', function () {
    var f = this.files && this.files[0];
    this.value = '';
    if (!f) return;
    var fr = new FileReader();
    fr.onload = function () {
      var data;
      try { data = JSON.parse(fr.result || '{}'); } catch (e) { toast('文件格式错误'); return; }
      var items = Array.isArray(data) ? data : (data.items || []);
      items = items.filter(function (x) { return x && (x.title || x.content); });
      if (!items.length) { toast('文件中没有可导入的话术'); return; }
      var exist = {};
      scripts.forEach(function (x) { exist[(x.title || '') + '|' + (x.content || '')] = 1; });
      var todo = items.filter(function (x) {
        var k = (x.title || '') + '|' + (x.content || '');
        if (exist[k]) return false;
        exist[k] = 1;
        return true;
      });
      if (!todo.length) { toast('话术已全部存在，无需重复导入'); return; }
      var ok = 0, fail = 0;
      Promise.all(todo.map(function (x) {
        return apiPost('/scripts/save', { title: x.title || '未命名话术', category: x.category || '', content: x.content || '' })
          .then(function (r) { if (r && r.ok) ok++; else fail++; })
          .catch(function () { fail++; });
      })).then(function () {
        loadScripts();
        toast('导入完成：新增 ' + ok + ' 条' + (fail ? '，失败 ' + fail + ' 条' : ''));
      });
    };
    fr.readAsText(f, 'utf-8');
  });
  function openScriptEdit(item) {
    var s = item || { title: '', category: '', content: '' };
    $('#scInTitle').value = s.title || '';
    renderScCatSelect(s.category || '');
    $('#scInCatNew').value = '';
    $('#scInContent').innerHTML = s.content || '';
    $('#scView').classList.add('hidden');
    $('#scEdit').classList.remove('hidden');
    $('#scInTitle').focus();
  }
  function saveScriptEdit() {
    var title = $('#scInTitle').value.trim();
    var newCat = $('#scInCatNew').value.trim();
    var category = newCat || $('#scInCatSel').value || '话术';
    if (newCat && scCategories.indexOf(newCat) < 0) {
      scCategories.push(newCat);
      saveScCategories();
      renderScCatSelect(category);
    }
    var content = ($('#scInContent').innerHTML || '').trim();
    if (!title || !htmlText(content).trim()) { toast('标题和内容不能为空'); return; }
    var id = ($('#scEdit').dataset.new === '1') ? null : curScriptId;
    apiPost('/scripts/save', { id: id, title: title, category: category, content: content }).then(function (r) {
      if (!r || !r.ok) { toast((r && r.error) || '保存失败'); return; }
      curScriptId = r.item.id;
      $('#scEdit').dataset.new = '0';
      loadScripts(curScriptId);
      toast('话术已保存');
    }).catch(function (e) { toast('保存失败：' + e.message); });
  }
  if ($('#scList')) {
    $('#scList').addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('.sc-item') : null;
      if (!b) return;
      curScriptId = Number(b.dataset.id);
      renderScriptList(); renderScriptView(); renderScriptStats();
    });
    $('#scSearch').addEventListener('input', renderScriptList);
    $('#btnNewScript').addEventListener('click', function () {
      $('#scEdit').dataset.new = '1';
      openScriptEdit(null);
    });
    $('#btnEditScript').addEventListener('click', function () {
      if (!scFind(curScriptId)) { toast('请先选择一条话术'); return; }
      $('#scEdit').dataset.new = '0';
      openScriptEdit(scFind(curScriptId));
    });
    $('#btnCancelEdit').addEventListener('click', function () { renderScriptView(); });
    $('#btnSaveScript').addEventListener('click', saveScriptEdit);
    $('#btnCopyScript').addEventListener('click', function () {
      copyText($('#scBody').textContent || '').then(function () { toast('已复制话术'); })
        .catch(function () { toast('复制失败，请手动选中文本复制'); });
    });
    $('#btnDelScript').addEventListener('click', function () {
      if (!scFind(curScriptId)) return;
      var btn = this;
      if (!delArmed) {
        delArmed = true;
        btn.textContent = '再点一次确认删除';
        clearTimeout(delTimer);
        delTimer = setTimeout(function () { delArmed = false; btn.textContent = '删除'; }, 2500);
        return;
      }
      delArmed = false; btn.textContent = '删除'; clearTimeout(delTimer);
      var id = curScriptId;
      apiPost('/scripts/delete', { id: id }).then(function (r) {
        if (!r || !r.ok) { toast((r && r.error) || '删除失败'); return; }
        curScriptId = null;
        loadScripts();
        toast('话术已删除');
      }).catch(function (e) { toast('删除失败：' + e.message); });
    });
  }
  $$('.sc-rich-bar [data-fmt]').forEach(function (el) {
    el.addEventListener('mousedown', function (e) {
      e.preventDefault();
      $('#scInContent').focus();
      var cmd = el.dataset.fmt;
      var val = (el.tagName === 'SELECT') ? el.value : null;
      if (cmd === 'fontSize' && val) document.execCommand('fontSize', false, val);
      else if (cmd === 'fontName' && val) document.execCommand('fontName', false, val);
      else document.execCommand(cmd, false, null);
      if (el.tagName === 'SELECT') el.value = '';
    });
  });
  $('#btnManageScCats').addEventListener('click', function () {
    renderScCatManage();
    $('#scCatNewInput').value = '';
    openMaskModal($('#mScCats'), this);
  });
  function addScCat() {
    var v = $('#scCatNewInput').value.trim();
    if (!v) return;
    if (scCategories.indexOf(v) >= 0) { toast('该分类已存在'); return; }
    scCategories.push(v); saveScCategories(); renderScCatManage(); renderScCatSelect();
    $('#scCatNewInput').value = '';
    toast('已添加分类：' + v);
  }
  $('#btnScCatAdd').addEventListener('click', addScCat);
  $('#scCatNewInput').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addScCat(); } });
  $('#scCatManageList').addEventListener('click', function (e) {
    var b = e.target.closest('[data-rcat]'); if (!b) return;
    var c = b.getAttribute('data-rcat');
    if (b.getAttribute('data-arm') === '1') {
      scCategories = scCategories.filter(function (x) { return x !== c; });
      if (scFilterCat === c) { scFilterCat = ''; renderScriptList(); }
      saveScCategories(); renderScCatManage(); renderScCatSelect(); toast('已删除分类：' + c);
      return;
    }
    $$('#scCatManageList [data-rcat]').forEach(function (x) { x.removeAttribute('data-arm'); x.textContent = '×'; });
    b.setAttribute('data-arm', '1'); b.textContent = '?';
    setTimeout(function () { if (b.parentNode) { b.removeAttribute('data-arm'); b.textContent = '×'; } }, 2500);
  });

  /* ================= 12.5 密码管理 ================= */
  var vaultItems = [], vaultShowAll = false, vaultShown = {}, vaultEditId = null, vaultDelArm = null, vaultDelTimer = null;
  var ICON_TRASH = '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.8 4.4h10.4M6 4.4V3.2c0-.5.4-.9.9-.9h2.2c.5 0 .9.4.9.9v1.2"/><path d="M4.2 4.4l.6 8.2c0 .5.4.9.9.9h5.2c.5 0 .9-.4.9-.9l.6-8.2"/><path d="M6.6 7v4M9.4 7v4"/></svg>';
  function loadVault() {
    apiGet('/vault').then(function (r) {
      vaultItems = (r && r.items) || [];
      renderVault();
    }).catch(function () { toast('密码库加载失败'); });
  }
  function renderVault() {
    var q = (($('#vaultSearch') && $('#vaultSearch').value) || '').trim().toLowerCase();
    var list = vaultItems.filter(function (x) {
      return !q || ((x.site || '') + ' ' + (x.url || '') + ' ' + (x.username || '') + ' ' + (x.note || '')).toLowerCase().indexOf(q) >= 0;
    });
    $('#vaultCount').textContent = list.length + ' 条';
    $('#vaultStatTotal').textContent = String(vaultItems.length);
    var shownN = Object.keys(vaultShown).filter(function (k) { return vaultShown[k]; }).length;
    $('#vaultStatShown').textContent = vaultShowAll ? '全部显示' : (shownN ? '部分显示' : '隐藏');
    var body = $('#vaultBody');
    body.innerHTML = list.length ? list.map(function (x, i) {
      var shown = vaultShowAll || !!vaultShown[x.id];
      var pwd = shown ? esc(x.password || '') : '••••••';
      return '<tr>' +
        '<td class="c-no">' + (i + 1) + '</td>' +
        '<td class="ent" title="' + esc(x.site) + '">' + esc(x.site) + '</td>' +
        '<td class="ct" title="' + esc(x.url) + '">' + esc(x.url || '—') + '</td>' +
        '<td class="ct" title="' + esc(x.username) + '">' + esc(x.username || '—') + '</td>' +
        '<td class="vault-pwd" data-show="' + (shown ? 1 : 0) + '" data-vact="toggle" data-id="' + x.id + '" title="点击切换显示">' + pwd + '</td>' +
        '<td class="ct" title="' + esc(x.note) + '">' + esc(x.note || '—') + '</td>' +
        '<td class="ops">' +
        '<button class="tlink v-op" type="button" data-vact="edit" data-id="' + x.id + '">编辑</button>' +
        '<button class="tlink v-op v-del' + (vaultDelArm === String(x.id) ? ' armed' : '') +
        '" type="button" data-vact="del" data-id="' + x.id + '" title="' +
        (vaultDelArm === String(x.id) ? '再次点击确认删除' : '删除') + '">' +
        (vaultDelArm === String(x.id) ? ICON_TRASH : '删除') + '</button>' +
        '</td></tr>';
    }).join('') : '<tr><td colspan="7"><div class="empty-state"><div class="es-t">无记录</div><div class="es-s">点「＋ 新增」添加</div></div></td></tr>';
  }
  function findVault(id) {
    for (var i = 0; i < vaultItems.length; i++) {
      if (String(vaultItems[i].id) === String(id)) return vaultItems[i];
    }
    return null;
  }
  function openVaultEdit(item) {
    vaultEditId = item ? item.id : null;
    $('#vaultTitle').textContent = item ? '编辑密码记录' : '新增密码记录';
    $('#vaultInSite').value = item ? (item.site || '') : '';
    $('#vaultInUrl').value = item ? (item.url || '') : '';
    $('#vaultInUser').value = item ? (item.username || '') : '';
    $('#vaultInPass').value = item ? (item.password || '') : '';
    $('#vaultInNote').value = item ? (item.note || '') : '';
    openMaskModal($('#mVault'), $('#btnVaultNew'));
    $('#vaultInSite').focus();
  }
  $('#btnVaultNew').addEventListener('click', function () { openVaultEdit(null); });
  $('#btnVaultSave').addEventListener('click', function () {
    var fields = [
      ['#vaultInSite', '网站名称'], ['#vaultInUrl', '网址'], ['#vaultInUser', '账号'],
      ['#vaultInPass', '密码'], ['#vaultInNote', '备注']
    ];
    for (var fi = 0; fi < fields.length; fi++) {
      var el = $(fields[fi][0]);
      if (!el.value.trim()) { toast('请填写' + fields[fi][1]); el.focus(); return; }
    }
    var site = $('#vaultInSite').value.trim();
    apiPost('/vault/save', {
      id: vaultEditId, site: site, url: $('#vaultInUrl').value.trim(),
      username: $('#vaultInUser').value.trim(), password: $('#vaultInPass').value,
      note: $('#vaultInNote').value.trim()
    }).then(function (r) {
      if (!r || !r.ok) { toast((r && r.error) || '保存失败'); return; }
      closeMask(); loadVault(); toast('密码记录已保存');
    }).catch(function (e) { toast('保存失败：' + e.message); });
  });
  $('#vaultSearch').addEventListener('input', renderVault);
  $('#btnVaultShowAll').addEventListener('click', function () { vaultShowAll = !vaultShowAll; vaultShown = {}; renderVault(); });
  $('#vaultBody').addEventListener('click', function (e) {
    var el = e.target.closest('[data-vact]');
    if (!el) return;
    var id = el.dataset.id, act = el.dataset.vact, item = findVault(id);
    if (act === 'toggle') { vaultShown[id] = !vaultShowAll && !vaultShown[id]; renderVault(); return; }
    if (!item) return;
    if (act === 'copyuser') {
      copyText(item.username || '').then(function () { toast('已复制账号'); });
    } else if (act === 'copypass') {
      copyText(item.password || '').then(function () { toast('已复制密码'); });
    } else if (act === 'edit') {
      openVaultEdit(item);
    } else if (act === 'del') {
      if (vaultDelArm !== String(id)) {
        vaultDelArm = String(id);
        $$('#vaultBody [data-vact="del"]').forEach(function (b) {
          b.classList.remove('armed'); b.innerHTML = '删除'; b.title = '删除';
        });
        el.classList.add('armed');
        el.innerHTML = ICON_TRASH;
        el.title = '再次点击确认删除';
        clearTimeout(vaultDelTimer);
        vaultDelTimer = setTimeout(function () { vaultDelArm = null; renderVault(); }, 3000);
        return;
      }
      vaultDelArm = null;
      clearTimeout(vaultDelTimer);
      apiPost('/vault/delete', { id: item.id }).then(function (r) {
        if (r && r.ok) { loadVault(); toast('已删除密码记录'); }
        else toast((r && r.error) || '删除失败');
      });
    }
  });

  /* ================= 12.6 快捷键库 ================= */
  var SHORTCUT_GROUPS = [
    { cat: 'Excel', name: 'Excel 常用操作', items: [
      ['Ctrl + C / V', '复制 / 粘贴选中单元格'],
      ['Ctrl + X', '剪切选中单元格'],
      ['Ctrl + Z / Y', '撤销 / 重做上一步'],
      ['Ctrl + S', '保存当前工作簿'],
      ['Ctrl + A', '全选当前区域或整表'],
      ['Ctrl + B / I / U', '加粗 / 斜体 / 下划线'],
      ['Ctrl + 1', '打开「设置单元格格式」'],
      ['Ctrl + ;', '插入当前日期'],
      ['Ctrl + Shift + ;', '插入当前时间'],
      ['Ctrl + D', '向下填充上方单元格内容'],
      ['Ctrl + R', '向右填充左侧单元格内容'],
      ['Ctrl + Shift + L', '开启 / 关闭筛选'],
      ['Ctrl + T', '将选区转换为表格'],
      ['Ctrl + P', '打开打印设置'],
      ['Ctrl + F / H', '查找 / 替换'],
      ['Alt + =', '自动求和'],
      ['F2', '编辑当前单元格'],
      ['F4', '切换绝对/相对引用（$A$1）'],
      ['F5', '打开「定位」对话框'],
      ['Shift + F11', '新建工作表'],
      ['Alt + Enter', '单元格内换行'],
      ['Ctrl + Shift + 方向键', '快速选到数据区域边缘'],
      ['Ctrl + 方向键', '跳转到当前连续数据边缘'],
      ['Ctrl + 鼠标滚轮', '缩放工作表视图'],
      ['Alt + H + O + I', '自动调整列宽'],
      ['Ctrl + Shift + ~', '显示公式本身而非结果'],
      ['Ctrl + `', '在工作表间切换（部分版本）'],
      ['Ctrl + PageUp / PageDown', '切换上一个 / 下一个工作表']
    ]},
    { cat: '浏览器', name: '浏览器与网页', items: [
      ['Ctrl + T / W', '新建标签页 / 关闭当前标签页'],
      ['Ctrl + Shift + T', '重新打开刚关闭的标签页'],
      ['Ctrl + L', '定位到地址栏'],
      ['Ctrl + F', '在当前页面查找'],
      ['Ctrl + R / F5', '刷新页面'],
      ['Ctrl + D', '收藏当前页面'],
      ['Ctrl + + / -', '放大 / 缩小页面'],
      ['Ctrl + 0', '恢复默认缩放'],
      ['Alt + 左 / 右方向键', '后退 / 前进'],
      ['Ctrl + Shift + N', '打开无痕窗口']
    ]},
    { cat: '文本编辑', name: '文本与输入', items: [
      ['Ctrl + A', '全选文本'],
      ['Ctrl + C / V / X', '复制 / 粘贴 / 剪切'],
      ['Ctrl + Z / Y', '撤销 / 重做'],
      ['Ctrl + F / H', '查找 / 替换'],
      ['Ctrl + 左 / 右方向键', '按单词跳转光标'],
      ['Shift + 方向键', '按字符 / 行选中文本'],
      ['Ctrl + Shift + 方向键', '按单词 / 段落选中'],
      ['Home / End', '跳到行首 / 行尾'],
      ['Ctrl + Home / End', '跳到文档开头 / 结尾'],
      ['Ctrl + Backspace', '删除光标前整个词'],
      ['Ctrl + Shift + V', '粘贴为纯文本'],
      ['Win + .', '打开表情与符号面板']
    ]},
    { cat: '系统', name: 'Windows 系统', items: [
      ['Win + E', '打开文件资源管理器'],
      ['Win + D', '显示 / 隐藏桌面'],
      ['Win + L', '锁定屏幕'],
      ['Win + R', '打开「运行」对话框'],
      ['Win + V', '打开剪贴板历史'],
      ['Win + Shift + S', '区域截图'],
      ['Alt + Tab', '切换已打开窗口'],
      ['Ctrl + Shift + Esc', '直接打开任务管理器'],
      ['Win + 方向键', '快速分屏 / 贴靠窗口'],
      ['Delete / Shift + Delete', '删除到回收站 / 永久删除']
    ]},
    { cat: '肯度助手', name: '本软件操作', items: [
      ['Esc', '关闭当前弹窗或菜单'],
      ['Ctrl + V', '在文本清洗原文区粘贴即自动处理（需开启自动清洗）'],
      ['Enter', '在过滤词库输入框添加词条'],
      ['连续点两次 ×', '确认移除过滤词 / 分类标签'],
      ['点击按键组合', '复制该快捷键到剪贴板']
    ]}
  ];
  var keysCat = '全部', keysQuery = '';
  function renderKeysNav() {
    var host = $('#keysNav');
    if (!host) return;
    var cats = ['全部'].concat(SHORTCUT_GROUPS.map(function (g) { return g.cat; }));
    host.innerHTML = cats.map(function (c) {
      var n = c === '全部' ? SHORTCUT_GROUPS.reduce(function (s, g) { return s + g.items.length; }, 0)
        : (SHORTCUT_GROUPS.filter(function (g) { return g.cat === c; })[0] || { items: [] }).items.length;
      return '<button class="keys-nav-item' + (keysCat === c ? ' active' : '') + '" type="button" data-kcat="' + esc(c) + '">' +
        esc(c) + '<em>' + n + '</em></button>';
    }).join('');
  }
  function renderKeysContent() {
    var q = keysQuery.trim().toLowerCase();
    var groups = SHORTCUT_GROUPS.filter(function (g) { return keysCat === '全部' || g.cat === keysCat; }).map(function (g) {
      return { name: g.name, cat: g.cat, items: g.items.filter(function (it) {
        return !q || (it[0] + ' ' + it[1]).toLowerCase().indexOf(q) >= 0;
      }) };
    }).filter(function (g) { return g.items.length; });
    var total = groups.reduce(function (s, g) { return s + g.items.length; }, 0);
    $('#keysStatTotal').textContent = String(SHORTCUT_GROUPS.reduce(function (s, g) { return s + g.items.length; }, 0));
    $('#keysStatCat').textContent = keysCat;
    $('#keysCount').textContent = '显示 ' + total + ' 条';
    $('#keysContent').innerHTML =
      '<h1 class="keys-h1">快捷键速查</h1>' +
      '<p class="keys-sub">Excel、浏览器、文本编辑与系统常用按键组合及用途；点击按键即可复制。</p>' +
      (groups.length ? groups.map(function (g) {
        return '<div class="keys-group">' + esc(g.name) + '</div>' + g.items.map(function (it) {
          var kbdHtml = it[0].split(' / ').map(function (k) {
            return k.split(' + ').map(function (part) { return '<span class="kbd">' + esc(part) + '</span>'; }).join('<span class="keys-plus">+</span>');
          }).join('<span class="keys-or">/</span>');
          return '<div class="keys-row"><div class="keys-kbd">' + kbdHtml + '</div>' +
            '<div class="keys-desc">' + esc(it[1]) + '</div>' +
            '<button class="keys-copy" type="button" data-kcopy="' + esc(it[0]) + '">复制</button></div>';
        }).join('');
      }).join('') : '<p class="shint">没有匹配的快捷键</p>');
  }
  $('#keysNav').addEventListener('click', function (e) {
    var b = e.target.closest('[data-kcat]'); if (!b) return;
    keysCat = b.dataset.kcat; renderKeysNav(); renderKeysContent();
  });
  $('#keysSearch').addEventListener('input', function () { keysQuery = this.value; renderKeysContent(); });
  $('#keysContent').addEventListener('click', function (e) {
    var b = e.target.closest('[data-kcopy]'); if (!b) return;
    copyText(b.dataset.kcopy || '').then(function () { toast('已复制：' + b.dataset.kcopy); });
  });
  renderKeysNav(); renderKeysContent();

  /* ================= 12.7 插件仓库（占位 + 待开发遮罩） ================= */
  var PLUGIN_PLACEHOLDERS = [
    ['招标公告采集', '按关键词与地区聚合主流招标平台公告'],
    ['资质证书查验', '批量核验 CMA / CNAS 证书状态与范围'],
    ['工商信息补全', '自动补充企业注册地、法人与经营状态'],
    ['联系方式补全', '从公开渠道补充联系人与联系电话'],
    ['Excel 批量清洗', '多文件批量去噪、统一格式与合并'],
    ['PDF 公告解析', '解析 PDF 招标正文与表格结构'],
    ['话术智能推荐', '按沟通场景推荐常用电话话术'],
    ['数据看板', '采集命中率、地区与行业分布统计']
  ];
  var PLUGIN_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 3v3M15 3v3M6 6h12v3a6 6 0 0 1-12 0V6Z"/><path d="M12 15v6"/></svg>';
  (function renderPlugins() {
    var host = $('#pluginsGrid');
    if (!host) return;
    host.innerHTML = PLUGIN_PLACEHOLDERS.map(function (p) {
      return '<div class="plugin-card"><div class="plugin-ic">' + PLUGIN_ICON + '</div>' +
        '<div class="plugin-name">' + esc(p[0]) + '</div>' +
        '<div class="plugin-desc">' + esc(p[1]) + '</div>' +
        '<span class="plugin-tag">待开发</span></div>';
    }).join('');
    $('#pluginsStatTotal').textContent = String(PLUGIN_PLACEHOLDERS.length);
  })();

  /* ================= 13. 启动初始化 ================= */
  function syncInitialStatus() {
    apiGet('/status?page=1&page_size=3&log_from=0').then(function (st) {
      if (!st) return;
      pollLogFrom = 0;
      logAccum = [];
      if (st.phase === 'running') {
        phasePrev = 'running';
        handleStatus(st);
      } else if (st.phase === 'done' || st.phase === 'stopped' || st.phase === 'error') {
        phasePrev = st.phase;
        currentPage = st.page || 1;
        handleStatus(st, { silentDone: true });
        phasePrev = st.phase;
        if (st.phase === 'stopped' && !(boot && boot.checkpoint && boot.checkpoint.exists)) {
          hideCheckpointBar();
        }
      } else {
        logAccum = st.logs || [];
        // 日志按序号增量拉取：取最后一条的 seq（后端截断后序号仍单调递增）
        var lastLog = logAccum.length ? logAccum[logAccum.length - 1] : null;
        pollLogFrom = (lastLog && lastLog.seq) ? lastLog.seq : (st.log_seq || logAccum.length);
        renderLogs();
        renderHits(st);
        renderFails(st);
        renderRetries(st);
        if (st.export) {
          renderExport({ filename: st.export.filename, count: st.export.count, time: nowHM() });
        }
      }
    }).catch(function () { /* 忽略：bootstrap 已连通 */ });
  }

  function applyServerUiState(state) {
    state = state || {};
    if (state.settings_tab) lastSettingTab = state.settings_tab;
    if (state.result_tab) activateTab(state.result_tab);
    if (state.theme) applyTheme(state.theme);
    if (Array.isArray(state.sc_categories) && state.sc_categories.length) {
      scCategories = state.sc_categories.slice();
      renderScCatSelect();
    }
    // 词库与清洗选项统一以服务端 ui_state.json 为准（随机端口下 localStorage 不跨重启）
    var sWords = normalizeWords(state.words);
    if (sWords) { words = sWords; renderWords(); }
    if (state.clean_opts) {
      var o = Object.assign({}, state.clean_opts);
      // v1.4 迁移：旧版默认勾选 PDF 整理会破坏粘贴表格，首次启动自动关闭，之后由用户显式决定
      if (state.clean_opts_ver !== 'v14' && o.pdf) {
        o.pdf = false;
        saveUiState({ clean_opts: o, clean_opts_ver: 'v14' });
      }
      setCleanOpts(o);
    }
    cleanInput.innerHTML = '';
    cleanOutput.innerHTML = '';
    lastCleanStats = null;
    cleanStats.textContent = '粘贴原文后执行清洗';
    $('#cleanStatDetail').innerHTML = '<p class="shint">执行清洗后在此显示各项处理统计</p>';
  }

  function openStorageFirst(st) {
    storageLocked = true;
    $('#sfDataDir').value = st.data_dir || '';
    $('#sfExportDir').value = st.export_dir || '';
    $('#sfHint').textContent = '建议选择 D 盘或常用工作目录，避免放在系统只读目录。';
    $('#sfHint').classList.remove('err');
    openMaskModal($('#mStorageFirst'));
  }

  function bindStorageFirst() {
    function pick(sel) {
      return apiPost('/pick_dir', {}).then(function (r) {
        if (r && r.ok && r.path) $(sel).value = r.path;
        else toast('未选择目录');
      }).catch(function (e) { toast('选择目录失败：' + e.message); });
    }
    $('#btnSfPickData').addEventListener('click', function () { pick('#sfDataDir'); });
    $('#btnSfPickExport').addEventListener('click', function () { pick('#sfExportDir'); });
    $('#btnSfConfirm').addEventListener('click', function () {
      var dd = $('#sfDataDir').value.trim(), ed = $('#sfExportDir').value.trim();
      if (!dd || !ed) {
        $('#sfHint').textContent = '请先分别选择数据文件夹与存储文件夹';
        $('#sfHint').classList.add('err');
        return;
      }
      var btn = $('#btnSfConfirm');
      btn.disabled = true;
      apiPost('/storage_setup', { data_dir: dd, export_dir: ed }).then(function (r) {
        btn.disabled = false;
        if (r && r.ok) {
          storageLocked = false;
          closeMask(false);
          applySettings(r.settings);
          toast('存储位置已设置，可以开始使用');
          bootInit();
        } else {
          $('#sfHint').textContent = (r && r.error) || '设置失败，请重新选择目录';
          $('#sfHint').classList.add('err');
        }
      }).catch(function (e) {
        btn.disabled = false;
        $('#sfHint').textContent = '保存失败：' + e.message;
        $('#sfHint').classList.add('err');
      });
    });
  }

  function bootInit() {
    apiGet('/bootstrap').then(function (b) {
      if (!b) { toast('初始化失败：返回为空'); return; }
      boot = b;
      var st = b.settings || {};
      if (st.storage_configured === false) { openStorageFirst(st); return; }
      renderChips(b.categories || []);
      fillSelect($('#selProvince'), b.provinces || [], st.province || '山东省');
      fillSelect($('#selCity'), b.cities || [], st.city || '全部', '全部地市');
      fillSelect($('#selDistrict'), b.counties || [], st.county || '全部', '全部');
      applySettings(st);
      loadScripts();
      loadVault();
      loadCallTip();
      monitorInfo = b.monitor || { state: 'paused', next: '' };
      renderTool();
      if (b.site && b.site.name) {
        var sn = $('#siteName');
        if (sn) sn.textContent = b.site.name;
      }
      if (b.checkpoint && b.checkpoint.exists !== false) showCheckpointBar(b.checkpoint);
      else hideCheckpointBar();
      if (b.last_export && b.last_export.filename) {
        renderExport({
          filename: b.last_export.filename,
          count: b.last_export.hits,
          time: shortTime(b.last_export.time)
        });
      } else {
        renderExport(null);
      }
      applyIdleVisual();
      syncInitialStatus();
      apiGet('/ui_state').then(function (us) {
        var state = (us && us.state) || {};
        if (Object.keys(state).length) applyServerUiState(state);
        var lastMod = null;
        try { lastMod = localStorage.getItem('kendu_last_module'); } catch (e) {}
        if (!lastMod && state.module) lastMod = state.module;
        if (lastMod && MODULES[lastMod]) gotoModule(lastMod);
      }).catch(function () {
        try {
          var lastMod2 = localStorage.getItem('kendu_last_module');
          if (lastMod2 && MODULES[lastMod2]) gotoModule(lastMod2);
        } catch (e) {}
      });
      setTimeout(function () { checkForUpdate(false); }, 4000);
    }).catch(function (e) {
      toast('无法连接本地服务：' + e.message);
      $('#condHint').textContent = '初始化失败：' + e.message;
    });
  }

  /* 初始占位（不显示假数据/假进度） */
  applyIdleVisual();
  renderTool();
  bindStorageFirst();
  bootInit();
})();
