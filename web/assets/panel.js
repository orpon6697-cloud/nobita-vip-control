/* NOBITA · NB24 Control Center — dashboard + login logic */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  function toast(msg, ok) {
    var wrap = $("toasts");
    if (!wrap) { alert(msg); return; }
    var el = document.createElement("div");
    el.className = "toast" + (ok ? " ok" : " err");
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(function () { el.remove(); }, 3400);
  }

  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401) { location.href = "/login"; throw new Error("unauthorized"); }
        if (!r.ok || d.ok === false) throw new Error(d.error || ("HTTP " + r.status));
        return d;
      });
    });
  }

  /* ---------------- login page ---------------- */
  var loginForm = $("login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var err = $("login-error"); err.hidden = true;
      var btn = $("login-btn"); btn.disabled = true; btn.textContent = "SIGNING IN…";
      fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: $("password").value })
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (r.ok && d.ok) { location.href = "/dashboard"; return; }
          err.textContent = d.error || "Wrong password";
          err.hidden = false;
          btn.disabled = false; btn.textContent = "SIGN IN";
        });
      }).catch(function () {
        err.textContent = "Cannot reach the server. Try again.";
        err.hidden = false; btn.disabled = false; btn.textContent = "SIGN IN";
      });
    });
    return;
  }

  /* ---------------- dashboard ---------------- */
  if (!$("st-online")) return;

  var logFilter = "all";
  document.querySelectorAll(".tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      document.querySelectorAll(".tab").forEach(function (t) { t.classList.remove("active"); });
      document.querySelectorAll(".section").forEach(function (s) { s.classList.remove("active"); });
      tab.classList.add("active");
      var sec = $("section-" + tab.dataset.tab);
      if (sec) sec.classList.add("active");
      if (tab.dataset.tab === "logs") loadLogs();
      if (tab.dataset.tab === "squads") loadTeams();
    });
  });

  function fmtUptime(s) {
    s = Math.max(0, parseInt(s || 0, 10));
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (h) return h + "h " + m + "m";
    if (m) return m + "m " + sec + "s";
    return sec + "s";
  }

  function serverLabel(r) {
    r = String(r || "BD").toUpperCase();
    if (r === "IND" || r === "IN") return "🇮🇳 IND";
    if (r === "BD") return "🇧🇩 BD";
    return r;
  }

  function statusClass(st) {
    st = String(st || "").toUpperCase();
    if (st === "ONLINE" || st === "IN_MATCH" || st === "IN_TEAM" || st === "SEARCHING") return "online";
    if (st === "CONNECTING") return "connecting";
    if (st === "PAUSED") return "paused";
    return "offline";
  }

  function loadStatus() {
    return api("/api/status").then(function (d) {
      $("st-online").textContent = d.online;
      $("st-online-note").textContent = "of " + d.accounts + " accounts · " + d.workers + " workers";
      $("st-accounts").textContent = d.accounts;
      $("st-matches").textContent = d.matches;
      $("st-matches-note").textContent = d.matches_started + " started";
      $("st-glory").textContent = d.glory;
      var hours = Math.max(d.uptime / 3600, 1 / 360);
      $("st-exp").textContent = Math.round((d.exp || 0) / hours);
      $("st-uptime").textContent = fmtUptime(d.uptime);
      var pill = $("engine-pill");
      pill.className = "live-pill " + (d.workers > 0 ? "online" : "offline");
      $("engine-text").textContent = d.workers > 0 ? "LIVE" : "STANDBY";
      $("uptime").textContent = "UP " + fmtUptime(d.uptime);
      $("tab-accounts-count").textContent = d.accounts;
      $("engine-facts").innerHTML =
        '<div class="mini-row"><b>Engine</b><span class="grow">' + esc(d.engine) + "</span></div>" +
        '<div class="mini-row"><b>Release</b><span class="grow">' + esc(d.release) + "</span></div>" +
        '<div class="mini-row"><b>Python</b><span class="grow">' + esc(d.python) + "</span></div>" +
        '<div class="mini-row"><b>Devices</b><span class="grow">' + esc(d.devices || 0) + " profiles</span></div>" +
        '<div class="mini-row"><b>Servers</b><span class="grow">' + esc(serverLabel("BD") + ": " + ((d.servers || {}).BD || 0)) + "</span><span class=\"grow\">" + esc(serverLabel("IND") + ": " + ((d.servers || {}).IND || 0)) + "</span></div>" +
        '<div class="mini-row"><b>Guild ID</b><span class="grow">' + esc(d.guild_id || "not set") + "</span></div>";
      return d;
    }).catch(function () {
      var pill = $("engine-pill");
      pill.className = "live-pill offline";
      $("engine-text").textContent = "OFFLINE";
    });
  }

  function loadAccounts() {
    return api("/api/accounts").then(function (d) {
      var grid = $("accounts-grid");
      var list = d.accounts || [];
      $("tab-accounts-count").textContent = list.length;
      if (!list.length) {
        grid.innerHTML = '<div class="empty">NO ACCOUNTS YET<br>Add one above, or use START ALL to load saved accounts.</div>';
        return;
      }
      grid.innerHTML = list.map(function (a) {
        var action = a.paused
          ? '<button class="btn btn-green" data-act="resume" data-uid="' + esc(a.uid) + '">RESUME</button>'
          : '<button class="btn" data-act="pause" data-uid="' + esc(a.uid) + '">PAUSE</button>';
        return '<div class="account-card">' +
          '<div class="account-head"><div class="avatar">◆</div>' +
          '<div class="account-id"><strong>' + esc(a.nickname || a.uid) + '</strong><span>UID ' + esc(a.uid) + "</span></div>" +
          '<span class="status ' + statusClass(a.status) + '">' + esc(a.status) + "</span></div>" +
          '<div class="account-meta"><span>' + esc(serverLabel(a.region)) + " · LV " + esc(a.level) + "</span>" +
          "<span>" + esc(a.matches) + " matches</span><span>+" + esc(a.gained_exp) + " EXP</span>" +
          (a.group_id ? "<span>" + esc(a.group_id) + "</span>" : "") +
          (a.clan_id ? "<span>clan " + esc(a.clan_id) + "</span>" : "") + "</div>" +
          '<div class="account-actions">' + action +
          '<button class="btn btn-cyan" data-act="join-clan" data-uid="' + esc(a.uid) + '">JOIN CLAN</button>' +
          '<button class="btn btn-danger" data-act="delete" data-uid="' + esc(a.uid) + '">DELETE</button></div></div>';
      }).join("");
      grid.querySelectorAll("button[data-act]").forEach(function (b) {
        b.addEventListener("click", function () {
          var uid = b.dataset.uid, act = b.dataset.act;
          if (act === "join-clan") {
            var guildInput = $("guild-id-input");
            var clan = (guildInput && guildInput.value.trim())
              ? guildInput.value.trim()
              : prompt("Clan / Guild ID (numbers only):");
            if (!clan || !clan.trim()) return;
            api("/api/accounts/" + encodeURIComponent(uid) + "/join-clan", {
              method: "POST", body: JSON.stringify({ clan_id: clan.trim() })
            }).then(function (d) {
              toast(d.joined ? ("Joined clan as " + (d.nickname || uid)) : ("Join failed: " + (d.error || "check LOGS")), d.joined);
              loadLogs();
            }).catch(function (e) { toast(e.message, false); });
            return;
          }
          if (act === "delete" && !confirm("Delete this account worker?")) return;
          api("/api/accounts/" + encodeURIComponent(uid) + "/" + act, { method: "POST", body: "{}" })
            .then(function () { toast(act + " done", true); refresh(); })
            .catch(function (e) { toast(e.message, false); });
        });
      });
    }).catch(function (e) { toast(e.message, false); });
  }

  function loadTeams() {
    return api("/api/teams").then(function (d) {
      var grid = $("teams-grid");
      var teams = d.teams || [];
      $("tab-squads-count").textContent = teams.length;
      if (!teams.length) {
        grid.innerHTML = '<div class="empty">NO SQUADS SAVED<br>Saved team files will appear here.</div>';
        return;
      }
      grid.innerHTML = teams.map(function (t) {
        var chips = (t.accounts || []).map(function (a) {
          return '<span class="chip">' + esc(a.nickname || ("NB_" + String(a.uid || "").slice(-4))) + " · LV " + esc(a.level || 0) + "</span>";
        }).join("");
        return '<div class="team-card"><div class="team-name">' + esc(t.group_id) + "</div>" +
          '<div class="team-sub">' + esc(serverLabel(t.region)) + (t.clan_id ? " · clan " + esc(t.clan_id) : "") +
          " · " + (t.accounts || []).length + " bots</div>" +
          '<div class="team-accounts">' + chips + "</div></div>";
      }).join("");
    }).catch(function (e) { toast(e.message, false); });
  }

  function loadLogs() {
    return api("/api/logs").then(function (d) {
      var box = $("log-list");
      var logs = (d.logs || []).filter(function (l) { return logFilter === "all" || l.level === logFilter; });
      box.innerHTML = logs.length
        ? logs.map(function (l) {
            return '<div class="log-row ' + esc(l.level || "info") + '"><span class="log-time">' +
              esc(l.time || "") + '</span><span class="log-msg">' + esc(l.message || "") + "</span></div>";
          }).join("")
        : '<div class="empty">NO LOGS</div>';
      box.scrollTop = box.scrollHeight;
    }).catch(function (e) { toast(e.message, false); });
  }

  function refresh() { loadStatus(); loadAccounts(); }

  document.querySelectorAll(".chip-btn").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll(".chip-btn").forEach(function (x) { x.classList.remove("active"); });
      b.classList.add("active");
      logFilter = b.dataset.level;
      loadLogs();
    });
  });

  var createForm = $("create-form");
  if (createForm) {
    createForm.addEventListener("submit", function (e) {
      e.preventDefault();
      api("/api/create-accounts", {
        method: "POST",
        body: JSON.stringify({
          count: parseInt($("create-count").value, 10),
          server: ($("create-server") ? $("create-server").value : "BD"),
          region: ($("create-server") ? $("create-server").value : "BD"),
          clan_id: ($("create-clan") ? $("create-clan").value.trim() : "")
        })
      }).then(function (d) {
        toast("Creating " + d.count + " account(s) on " + (d.server || "BD") + " server - watch LOGS tab", true);
      }).catch(function (er) { toast(er.message, false); });
    });
  }

  $("btn-start-all").addEventListener("click", function () {
    api("/api/start-all", { method: "POST", body: "{}" })
      .then(function (d) { toast("Started " + (d.started || 0) + " account(s)", true); setTimeout(refresh, 800); })
      .catch(function (e) { toast(e.message, false); });
  });
  $("btn-stop-all").addEventListener("click", function () {
    api("/api/stop-all", { method: "POST", body: "{}" })
      .then(function (d) { toast("Stopped " + (d.stopped || 0) + " worker(s)", true); setTimeout(refresh, 800); })
      .catch(function (e) { toast(e.message, false); });
  });
  $("btn-refresh").addEventListener("click", function () { refresh(); loadTeams(); toast("Refreshed", true); });
  $("logout-btn").addEventListener("click", function () {
    fetch("/api/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function () { location.href = "/login"; });
  });

  $("account-add-form").addEventListener("submit", function (e) {
    e.preventDefault();
    api("/api/accounts/add", {
      method: "POST",
      body: JSON.stringify({
        uid: $("add-uid").value.trim(),
        password: $("add-password").value,
        region: $("add-region").value,
        clan_id: $("add-clan").value.trim()
      })
    }).then(function () {
      toast("Account added & started", true);
      $("add-uid").value = ""; $("add-password").value = ""; $("add-clan").value = "";
      setTimeout(refresh, 800);
    }).catch(function (er) { toast(er.message, false); });
  });

  refresh();
  loadTeams();
  setInterval(function () {
    loadStatus();
    if ($("section-accounts").classList.contains("active")) loadAccounts();
    if ($("section-logs").classList.contains("active")) loadLogs();
  }, 4000);
})();
