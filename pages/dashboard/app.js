(function () {
  "use strict";
  const PLUGIN = "astrbot_plugin_jingjing_world";
  const CFG_META = [
    ["enable", "总开关", "bool"],
    ["inject_enabled", "每轮注入世界", "bool"],
    ["inject_chars", "注入字数上限", "int"],
    ["recent_turns", "注入最近几轮", "int"],
    ["turn_chars", "每轮截断字数", "int"],
    ["diary_day", "注入最近日记", "bool"],
    ["review_hour", "每天几点写日记（-1 关）", "int"],
    ["self_max_chars", "我是谁注入上限", "int"],
    ["master_only_write", "只有主人能改", "bool"]
  ];

  function bridge() {
  // 同源时直接用注入的 SDK；跨源 iframe（origin="null"）访问 parent 会抛 SecurityError，必须兜住
  try {
    const direct = window.AstrBotPluginPage || window.AstrBotPluginView;
    if (direct && typeof direct.apiGet === "function") return direct;
  } catch (e) {}
  try {
    const p = window.parent;
    if (!p || p === window) return null;
    return p.AstrBotPluginPage || p.AstrBotPluginView || shimBridge();
  } catch (e) {
    return shimBridge();
  }
}

  function unwrap(p) {
  if (p === null || p === undefined) throw new Error("空响应");
  if (typeof p !== "object") return p;
  if (p.status === "error") throw new Error(p.message || "接口返回异常");
  var hasData = Object.prototype.hasOwnProperty.call(p, "data");
  var looksWrapped = p.status === "ok" || p.ok === true || p.success === true || p.code === 0;
  if (hasData && (looksWrapped || Object.keys(p).length <= 3)) return p.data;
  return p;
}

async function loadWorld() {
    const d = await apiGet("world");
    $("#plan-text").value = (d && d.plan) || "";
    $("#self-text").value = (d && d.self) || "";
    const m = (d && d.mood) || {};
    if (m && m.dominant) {
      setText("#mood-box", "此刻：" + (EMO_CN[m.dominant] || m.dominant || "") + " " + (m.intensity != null ? m.intensity : "") + (m.reason ? "（" + m.reason + "）" : ""));
    } else {
      setText("#mood-box", "此刻：平稳（情感插件还没记下心情）");
    }
    setText("#mood-text", (d && d.mood_text) || "—");
    return d;
  }
  function musicItem(r) {
    const secs = Math.round(Number(r.seconds) || 0);
    const mm = Math.floor(secs / 60), ss = String(secs % 60).padStart(2, "0");
    const div = document.createElement("div");
    div.className = "music-item";
    const left = document.createElement("div");
    const t = document.createElement("div");
    t.className = "t";
    t.textContent = r.title || "（没名字的音频）";
    const m = document.createElement("div");
    m.className = "m";
    m.textContent = [r.uploader, r.kind, r.mood ? "心情 " + r.mood : ""].filter(Boolean).join(" · ");
    left.appendChild(t);
    left.appendChild(m);
    const d = document.createElement("div");
    d.className = "d";
    d.textContent = (r.at || "").slice(5, 16) + " · " + mm + ":" + ss;
    div.appendChild(left);
    div.appendChild(d);
    return div;
  }

  let MUSIC_PERIOD = "week";

  function dayRow(d) {
    const div = document.createElement("div");
    div.className = "music-item";
    const left = document.createElement("div");
    const t = document.createElement("div");
    t.className = "t";
    t.textContent = d.day;
    const m = document.createElement("div");
    m.className = "m";
    m.textContent = (d.titles || []).slice(0, 3).join("、") || "（没记名字）";
    left.appendChild(t);
    left.appendChild(m);
    const r = document.createElement("div");
    r.className = "d";
    r.textContent = d.n + " 条 · " + Math.round((d.seconds || 0) / 60) + " 分钟";
    div.appendChild(left);
    div.appendChild(r);
    return div;
  }

  async function loadMusic(period) {
    if (period) MUSIC_PERIOD = period;
    const list = $("#music-list"), sum = $("#music-summary"), moods = $("#music-moods"), days = $("#music-days");
    try {
      const d = unwrap(await apiGet("music", { period: MUSIC_PERIOD }));
      list.innerHTML = "";
      days.innerHTML = "";
      const rows = d.rows || [];
      const label = { week: "本周", month: "本月", all: "全部" }[d.period || MUSIC_PERIOD] || "";
      sum.textContent = rows.length
        ? label + "共 " + d.total + " 条，累计 " + Math.round((d.seconds || 0) / 60) + " 分钟"
        : label + "还没有听过什么。让鲸鲸耳朵听一首歌就会记在这里。";
      moods.innerHTML = "";
      (d.by_mood || []).forEach((a) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = a.mood + " " + a.n;
        moods.appendChild(chip);
      });
      (d.by_day || []).forEach((x) => days.appendChild(dayRow(x)));
      rows.forEach((r) => list.appendChild(musicItem(r)));
      document.querySelectorAll("#music-period .seg").forEach((b) => {
        b.classList.toggle("active", b.dataset.period === MUSIC_PERIOD);
      });
    } catch (e) {
      sum.textContent = "读不出来：" + (e.message || e);
    }
  }

  async function loadDiary() {
    const d = await apiGet("diary");
    const sel = $("#diary-select");
    const items = (d && d.items) || [];
    sel.innerHTML = items.map((it) => '<option value="' + esc(it.day) + '">' + esc(it.day) + "</option>").join("");
    setText("#diary-count", "共 " + items.length + " 篇");
    if (items.length) {
      const dd = await apiGet("diary_day", { day: items[0].day });
      $("#diary-text").textContent = (dd && dd.text) || "（空）";
    }
  }
  async function loadDiag() {
    const d = await apiGet("diag");
    $("#diag-box").textContent = JSON.stringify(d, null, 2);
  }
  function renderCfg(cfg) {
    const box = $("#cfg-grid");
    box.innerHTML = CFG_META.map(([key, label, type]) => {
      const v = cfg && cfg[key];
      if (type === "bool") {
        return '<div class="cfg-item"><label>' + esc(label) + '</label><label class="row"><input type="checkbox" data-cfg="' + key + '" ' + (v ? "checked" : "") + '/> 开</label></div>';
      }
      return '<div class="cfg-item"><label>' + esc(label) + '</label><input data-cfg="' + key + '" type="number" value="' + esc(v == null ? "" : v) + '"/></div>';
    }).join("");
  }
  async function loadSettings() {
    const d = await apiGet("status");
    renderCfg((d && d.config) || {});
  }
  async function saveCfg() {
    const body = {};
    document.querySelectorAll("[data-cfg]").forEach((el) => {
      const k = el.getAttribute("data-cfg");
      body[k] = el.type === "checkbox" ? el.checked : Number(el.value);
    });
    const r = await apiPost("config", body);
    setText("#cfg-result", "已保存：" + JSON.stringify((r && r.changed) || {}));
    toast("设置已保存");
  }
  async function find() {
    const q = ($("#find-q").value || "").trim();
    if (!q) { toast("先给一个词"); return; }
    const d = await apiGet("find", { q });
    const convo = (d && d.conversations) || [];
    const diary = (d && d.diary) || [];
    if (!convo.length && !diary.length) { $("#find-out").textContent = "没找到「" + q + "」"; return; }
    const rows = [];
    convo.forEach((h) => rows.push('<div class="item muted">[' + esc(h.at) + "] " + esc(h.role) + "：" + esc(h.snippet) + "</div>"));
    diary.forEach((h) => rows.push('<div class="item muted">[日记 ' + esc(h.date) + "] " + esc(h.snippet) + "</div>"));
    $("#find-out").innerHTML = rows.join("");
  }

  const LOADERS = {
    music: loadMusic, home: loadWorld, diary: loadDiary, find: null, settings: loadSettings };
  function openTab(page) {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === page));
    document.querySelectorAll(".tabpage").forEach((p) => p.classList.toggle("active", p.dataset.page === page));
    const fn = LOADERS[page];
    if (fn) fn().catch((e) => toast("加载失败：" + e));
  }

  async function markSeen() {
    try {
      const r = unwrap(await apiPost("unread_seen", {}));
      toast("记下都看过了（" + (r.was || 0) + " 条）");
      await loadUnread();
    } catch (e) { toast("没成功：" + e); }
  }

  async function boot() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => openTab(btn.dataset.tab));
    });
    $("#btn-refresh").addEventListener("click", () => {
      loadStatus().catch(() => {});
      openTab(document.querySelector(".tab.active").dataset.tab);
    });
    $("#btn-plan-save").addEventListener("click", async () => {
      await apiPost("plan", { text: $("#plan-text").value });
      toast("计划已保存");
    });
    const bs = $("#btn-unread-seen");
    if (bs) bs.addEventListener("click", markSeen);
    $("#btn-self-save").addEventListener("click", async () => {
      await apiPost("self", { text: $("#self-text").value });
      toast("「我是谁」已保存");
    });
    $("#btn-diary-load").addEventListener("click", async () => {
      const day = $("#diary-select").value;
      if (!day) return;
      const d = await apiGet("diary_day", { day });
      $("#diary-text").textContent = (d && d.text) || "（空）";
    });
    $("#btn-find").addEventListener("click", () => find().catch((e) => toast(String(e))));
    $("#btn-cfg-save").addEventListener("click", () => saveCfg().catch((e) => toast(String(e))));
    const hash = (location.hash || "").replace(/^#/, "").trim();
    try { await loadStatus(); } catch (e) { /* ignore */ }
    try { await loadUnread(); } catch (e) { /* ignore */ }
    openTab((hash && LOADERS[hash]) ? hash : (new URLSearchParams(location.search).get("tab") || "home"));
    loadDiag().catch(() => {});
  }
  boot().catch((e) => toast("面板出错：" + e));
})();
