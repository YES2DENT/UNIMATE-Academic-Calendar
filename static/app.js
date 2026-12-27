/* UniMate: animations and small behaviors. Plain JavaScript, no libraries. */
(function () {
  "use strict";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrfMeta = $('meta[name="csrf-token"]');
  var CSRF = csrfMeta ? csrfMeta.getAttribute("content") : "";

  /* ---------- top loading bar ---------- */
  var bar = $("#topbar");
  function barTo(w) { if (!bar) return; bar.classList.add("on"); bar.style.width = w + "%"; }
  barTo(35);
  window.addEventListener("load", function () {
    barTo(100);
    setTimeout(function () { if (bar) { bar.classList.remove("on"); setTimeout(function () { bar.style.width = "0"; }, 400); } }, 450);
  });
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || a.target === "_blank") return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || a.hasAttribute("download") || a.origin !== location.origin) return;
    barTo(70);
    if (!reduce) {
      e.preventDefault();
      document.body.classList.add("leaving");
      setTimeout(function () { location.href = a.href; }, 170);
    }
  });
  window.addEventListener("pageshow", function (e) { if (e.persisted) document.body.classList.remove("leaving"); });
  document.addEventListener("submit", function () { barTo(70); });

  /* ---------- floating emoji shapes in the background ---------- */
  var shapes = $(".bg-shapes");
  if (shapes && !reduce) {
    var icons = ["📚", "🎓", "✏️", "⭐", "📝", "💡", "🔔", "🧪", "📅", "🚀"];
    for (var i = 0; i < 14; i++) {
      var s = document.createElement("span");
      s.className = "shape";
      s.textContent = icons[i % icons.length];
      s.style.left = (Math.random() * 96) + "%";
      s.style.fontSize = (18 + Math.random() * 26) + "px";
      s.style.animationDuration = (16 + Math.random() * 20) + "s";
      s.style.animationDelay = (-Math.random() * 30) + "s";
      shapes.appendChild(s);
    }
  }

  /* ---------- scroll reveal ---------- */
  function setupReveal() {
    var items = $$(".rv");
    if (!items.length) return;
    if (!("IntersectionObserver" in window) || reduce) { items.forEach(function (el) { el.classList.add("in"); }); return; }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          var el = en.target;
          var idx = items.indexOf(el);
          el.style.transitionDelay = ((idx % 6) * 70) + "ms";
          el.classList.add("in");
          io.unobserve(el);
          // after the animation, remove helper classes so hover effects work normally
          setTimeout(function () { el.classList.remove("rv", "in"); el.style.transitionDelay = ""; }, 1100);
        }
      });
    }, { threshold: 0.08 });
    items.forEach(function (el) { io.observe(el); });
  }
  setupReveal();

  /* ---------- count-up numbers ---------- */
  $$("[data-count]").forEach(function (el) {
    var target = parseInt(el.getAttribute("data-count"), 10) || 0;
    if (reduce || target === 0) { el.textContent = target; return; }
    var start = null, dur = 1000;
    function step(t) {
      if (start === null) start = t;
      var p = Math.min((t - start) / dur, 1);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  });

  /* ---------- 3D tilt on cards (mouse only) ---------- */
  if (!reduce && window.matchMedia("(hover: hover)").matches) {
    $$("[data-tilt]").forEach(function (card) {
      card.addEventListener("mousemove", function (e) {
        var r = card.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width - 0.5;
        var y = (e.clientY - r.top) / r.height - 0.5;
        card.style.transform = "perspective(800px) rotateY(" + (x * 6) + "deg) rotateX(" + (-y * 6) + "deg) translateY(-3px)";
      });
      card.addEventListener("mouseleave", function () { card.style.transform = ""; });
    });
  }

  /* ---------- button ripple ---------- */
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest && e.target.closest("button, .btn, .fchip");
    if (!b || reduce) return;
    var r = b.getBoundingClientRect();
    var size = Math.max(r.width, r.height);
    var d = document.createElement("span");
    d.className = "ripple";
    d.style.width = d.style.height = size + "px";
    d.style.left = (e.clientX - r.left - size / 2) + "px";
    d.style.top = (e.clientY - r.top - size / 2) + "px";
    b.appendChild(d);
    setTimeout(function () { d.remove(); }, 700);
  });

  /* ---------- rotating hero word ---------- */
  var rot = $("[data-rotate]");
  if (rot && !reduce) {
    var words = rot.getAttribute("data-rotate").split(",");
    var wi = 0;
    setInterval(function () {
      rot.classList.add("swap");
      setTimeout(function () {
        wi = (wi + 1) % words.length;
        rot.textContent = words[wi];
        rot.classList.remove("swap");
      }, 350);
    }, 2400);
  }

  /* ---------- confetti ---------- */
  function confetti() {
    var c = $("#confetti");
    if (!c || reduce) return;
    var ctx = c.getContext("2d");
    c.width = window.innerWidth; c.height = window.innerHeight;
    var colors = ["#ffd93d", "#ff5f9e", "#22d3ee", "#6d5dfc", "#12b886", "#ff8a3d"];
    var bits = [];
    for (var i = 0; i < 150; i++) {
      bits.push({
        x: Math.random() * c.width, y: -20 - Math.random() * c.height * 0.5,
        w: 6 + Math.random() * 8, h: 8 + Math.random() * 10,
        vx: -2 + Math.random() * 4, vy: 2 + Math.random() * 4,
        rot: Math.random() * 6, vr: -0.2 + Math.random() * 0.4,
        color: colors[i % colors.length]
      });
    }
    var frames = 0;
    (function draw() {
      ctx.clearRect(0, 0, c.width, c.height);
      bits.forEach(function (b) {
        b.x += b.vx; b.y += b.vy; b.rot += b.vr; b.vy += 0.03;
        ctx.save(); ctx.translate(b.x, b.y); ctx.rotate(b.rot);
        ctx.fillStyle = b.color; ctx.fillRect(-b.w / 2, -b.h / 2, b.w, b.h);
        ctx.restore();
      });
      frames++;
      if (frames < 220) requestAnimationFrame(draw); else ctx.clearRect(0, 0, c.width, c.height);
    })();
  }
  if (document.body.getAttribute("data-celebrate")) setTimeout(confetti, 350);

  /* ---------- flash messages fade away ---------- */
  $$(".flash").forEach(function (f) {
    setTimeout(function () { f.style.opacity = "0"; setTimeout(function () { f.remove(); }, 500); }, 6000);
  });

  /* ---------- password: show/hide, strength, match ---------- */
  $$(".eye").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = btn.parentNode.querySelector("input");
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.textContent = show ? "🙈" : "👁";
    });
  });
  var pw = $("#password");
  var meter = $("#pw-meter span");
  var pwHint = $("#pw-hint");
  var pw2 = $("#password2");
  var matchHint = $("#match-hint");
  if (pw && meter) {
    pw.addEventListener("input", function () {
      var v = pw.value, score = 0;
      if (v.length >= 6) score++;
      if (v.length >= 10) score++;
      if (/[A-Z]/.test(v) && /[a-z]/.test(v)) score++;
      if (/\d/.test(v)) score++;
      if (/[^A-Za-z0-9]/.test(v)) score++;
      var pct = v ? Math.max(12, score * 20) : 0;
      var colors = ["#ff6b6b", "#ff6b6b", "#ff922b", "#fcc419", "#51cf66", "#12b886"];
      var names = ["", "Too weak", "Weak", "Okay", "Good", "Strong"];
      meter.style.width = pct + "%";
      meter.style.background = colors[score];
      if (pwHint) pwHint.textContent = v ? names[score] || "Strong" : "";
      checkMatch();
    });
  }
  function checkMatch() {
    if (!pw2 || !matchHint) return;
    if (!pw2.value) { matchHint.textContent = ""; matchHint.className = "hint"; return; }
    var ok = pw.value === pw2.value;
    matchHint.textContent = ok ? "✔ Passwords match" : "Passwords do not match yet";
    matchHint.className = "hint " + (ok ? "ok" : "bad");
  }
  if (pw2) pw2.addEventListener("input", checkMatch);

  /* ---------- register: role cards show the teacher code box ---------- */
  var tbox = $(".teacher-code");
  $$('input[name="role"]').forEach(function (r) {
    r.addEventListener("change", function () {
      if (tbox) tbox.classList.toggle("show", r.value === "teacher" && r.checked);
    });
    if (r.checked && r.value === "teacher" && tbox) tbox.classList.add("show");
  });

  /* ---------- verify page: 6 code boxes ---------- */
  var codes = $$(".code-box");
  var hidden = $("#code");
  if (codes.length && hidden) {
    var form = hidden.form;
    var joinCode = function () {
      var v = codes.map(function (c) { return c.value; }).join("");
      hidden.value = v;
      return v;
    };
    codes.forEach(function (box, idx) {
      box.addEventListener("input", function () {
        box.value = box.value.replace(/\D/g, "").slice(-1);
        box.classList.toggle("filled", !!box.value);
        if (box.value && idx < codes.length - 1) codes[idx + 1].focus();
        if (joinCode().length === codes.length) form.requestSubmit ? form.requestSubmit() : form.submit();
      });
      box.addEventListener("keydown", function (e) {
        if (e.key === "Backspace" && !box.value && idx > 0) { codes[idx - 1].focus(); codes[idx - 1].value = ""; codes[idx - 1].classList.remove("filled"); }
        if (e.key === "ArrowLeft" && idx > 0) codes[idx - 1].focus();
        if (e.key === "ArrowRight" && idx < codes.length - 1) codes[idx + 1].focus();
      });
      box.addEventListener("paste", function (e) {
        var text = (e.clipboardData || window.clipboardData).getData("text").replace(/\D/g, "").slice(0, codes.length);
        if (!text) return;
        e.preventDefault();
        codes.forEach(function (c, i) { c.value = text[i] || ""; c.classList.toggle("filled", !!c.value); });
        joinCode();
        codes[Math.min(text.length, codes.length - 1)].focus();
        if (text.length === codes.length) form.requestSubmit ? form.requestSubmit() : form.submit();
      });
    });
    codes[0].focus();
    var codeRow = $(".codes");
    if (codeRow && codeRow.getAttribute("data-error")) codeRow.classList.add("shake");
  }

  /* ---------- timers: resend wait and code expiry ---------- */
  function fmt(sec) { sec = Math.max(0, sec); return Math.floor(sec / 60) + ":" + ("0" + (sec % 60)).slice(-2); }
  var expiry = $("[data-expires]");
  if (expiry) {
    var left = parseInt(expiry.getAttribute("data-expires"), 10);
    expiry.textContent = fmt(left);
    var ex = setInterval(function () { left--; expiry.textContent = fmt(left); if (left <= 0) { clearInterval(ex); expiry.textContent = "expired"; } }, 1000);
  }
  var wait = $("[data-wait]");
  var resendBtn = $("#resend-btn");
  if (wait && resendBtn) {
    var w = parseInt(wait.getAttribute("data-wait"), 10);
    var paint = function () {
      if (w > 0) { resendBtn.disabled = true; wait.textContent = " (wait " + w + "s)"; }
      else { resendBtn.disabled = false; wait.textContent = ""; }
    };
    paint();
    var wt = setInterval(function () { w--; paint(); if (w <= 0) clearInterval(wt); }, 1000);
  }

  /* ---------- live countdown on detail pages ---------- */
  var cd = $("[data-deadline]");
  if (cd) {
    var target = new Date(cd.getAttribute("data-deadline") + "T23:59:59").getTime();
    var cells = { d: $("[data-cd='d']", cd), h: $("[data-cd='h']", cd), m: $("[data-cd='m']", cd), s: $("[data-cd='s']", cd) };
    var note = $(".cd-note");
    var last = {};
    var set = function (k, v) {
      var text = ("0" + v).slice(-2);
      if (k === "d") text = String(v);
      if (cells[k] && last[k] !== text) {
        cells[k].textContent = text; last[k] = text;
        if (!reduce) { cells[k].classList.remove("tick"); void cells[k].offsetWidth; cells[k].classList.add("tick"); }
      }
    };
    var tickCd = function () {
      var diff = Math.floor((target - Date.now()) / 1000);
      if (diff < 0) {
        ["d", "h", "m", "s"].forEach(function (k) { set(k, 0); });
        if (note) note.textContent = "The deadline has passed.";
        return false;
      }
      set("d", Math.floor(diff / 86400));
      set("h", Math.floor((diff % 86400) / 3600));
      set("m", Math.floor((diff % 3600) / 60));
      set("s", diff % 60);
      return true;
    };
    if (tickCd()) setInterval(tickCd, 1000);
  }

  /* ---------- live updates: news and chat messages show up without reload ---------- */
  var pulseUrl = document.body.getAttribute("data-pulse");
  function setBadge(link, n) {
    if (!link) return;
    var badge = $(".badge", link);
    if (n > 0) {
      if (!badge) { badge = document.createElement("span"); badge.className = "badge"; link.appendChild(badge); }
      badge.textContent = n;
      link.classList.add("has-new");
    } else if (badge) { badge.remove(); link.classList.remove("has-new"); }
  }
  if (pulseUrl) {
    var lastId = null, lastChat = null;
    var poll = function () {
      fetch(pulseUrl, { credentials: "same-origin", headers: { "Accept": "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          setBadge($("a[data-notes]"), d.unread);
          setBadge($("a[data-chat]"), d.chat_unread);
          if (lastId !== null && d.latest > lastId && d.unread > 0) showToast({ title: "🔔 New update", text: d.message, url: "/notification/" + d.latest });
          lastId = d.latest;
          if (lastChat !== null && d.chat_latest > lastChat && d.chat_unread > 0 && location.pathname !== "/chat/" + d.chat_from_id) {
            showToast({ title: "💬 " + d.chat_from, text: d.chat_text, url: "/chat/" + d.chat_from_id });
          }
          lastChat = d.chat_latest;
        })
        .catch(function () {});
    };
    poll();
    // check every 30 seconds, and only while this tab is on screen (saves server time)
    setInterval(function () { if (!document.hidden) poll(); }, 30000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  }
  function showToast(n) {
    var t = document.createElement("div");
    t.className = "toast";
    var box = document.createElement("div");
    var b = document.createElement("b"); b.textContent = n.title || "New update";
    var sp = document.createElement("span"); sp.textContent = n.text || "";
    box.appendChild(b); box.appendChild(sp);
    var go = document.createElement("a");
    go.className = "btn"; go.href = n.url || "/notifications"; go.textContent = "Open";
    t.appendChild(box); t.appendChild(go);
    document.body.appendChild(t);
    setTimeout(function () { t.style.transition = "opacity .5s"; t.style.opacity = "0"; setTimeout(function () { t.remove(); }, 500); }, 9000);
  }

  /* ---------- times: the server sends UTC, the browser shows local time ---------- */
  function fmtTs(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === new Date().toDateString()) return t;
    return d.toLocaleDateString([], { day: "numeric", month: "short" }) + ", " + t;
  }
  $$("time.ts").forEach(function (el) { if (!el.textContent) el.textContent = fmtTs(el.getAttribute("datetime")); });

  /* ---------- people list: search and live online dots ---------- */
  var plist = $("#people-list");
  if (plist) {
    var search = $("#people-search");
    search.addEventListener("input", function () {
      var q = search.value.trim().toLowerCase(), any = false;
      $$(".person", plist).forEach(function (p) {
        var show = !q || p.getAttribute("data-name").indexOf(q) > -1;
        p.style.display = show ? "" : "none";
        if (show) any = true;
      });
      var none = $("#people-none");
      if (none) none.style.display = any ? "none" : "";
    });
    setInterval(function () {
      if (document.hidden) return;
      fetch(plist.getAttribute("data-status"), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          $$(".person", plist).forEach(function (p) {
            var u = d.users[p.getAttribute("data-id")];
            if (!u) return;
            $(".dot", p).classList.toggle("on", u.online);
            $(".p-state", p).textContent = u.online ? "Online" : "Offline";
            var b = $(".badge", p);
            b.textContent = u.unread;
            b.style.display = u.unread ? "" : "none";
          });
        }).catch(function () {});
    }, 20000);
  }

  /* ---------- chat page ---------- */
  var chat = $("#chat");
  if (chat) {
    var cBody = $("#chat-body"), cForm = $("#chat-form"), cInput = $("textarea", cForm), cBtn = $("button", cForm);
    var cStatus = $("#chat-status"), cDot = $("#chat-dot"), cEmpty = $("#chat-empty");
    var cLast = parseInt(chat.getAttribute("data-last"), 10) || 0;
    var cSeen = {};
    $$(".bubble[data-id]", cBody).forEach(function (b) { cSeen[b.getAttribute("data-id")] = 1; });
    var toBottom = function () { cBody.scrollTop = cBody.scrollHeight; };
    var setStatus = function (online, seen) {
      cStatus.setAttribute("data-online", online ? "1" : "0");
      cStatus.textContent = online ? "Online" : (seen ? "Last seen " + fmtTs(seen) : "Offline");
      if (cDot) cDot.classList.toggle("on", !!online);
    };
    setStatus(cStatus.getAttribute("data-online") === "1", cStatus.getAttribute("data-seen"));
    var buildBubble = function (m) {
      var b = document.createElement("div");
      b.className = "bubble " + (m.mine ? "mine" : "theirs");
      b.setAttribute("data-id", m.id);
      var t = document.createElement("span"); t.className = "btext"; t.textContent = m.body;
      var meta = document.createElement("span"); meta.className = "bmeta";
      var tm = document.createElement("time"); tm.className = "ts"; tm.setAttribute("datetime", m.ts); tm.textContent = fmtTs(m.ts);
      meta.appendChild(tm);
      if (m.mine) {
        var k = document.createElement("span");
        k.className = "tick " + (m.delivered ? "two" : "one");
        k.setAttribute("data-id", m.id);
        k.textContent = m.delivered ? "✓✓" : "✓";
        meta.appendChild(k);
      }
      b.appendChild(t); b.appendChild(meta);
      return b;
    };
    var addMessage = function (m) {
      if (cSeen[m.id]) return;
      cSeen[m.id] = 1;
      var nearBottom = cBody.scrollHeight - cBody.scrollTop - cBody.clientHeight < 120;
      if (cEmpty) cEmpty.style.display = "none";
      cBody.appendChild(buildBubble(m));
      if (m.id > cLast) cLast = m.id;
      if (nearBottom || m.mine) toBottom();
    };
    var markTwo = function (id) {
      var k = $('.tick[data-id="' + id + '"]', cBody);
      if (k && k.classList.contains("one")) { k.classList.remove("one"); k.classList.add("two"); k.textContent = "✓✓"; }
    };
    var chatPoll = function () {
      if (document.hidden) return;
      var single = $$(".tick.one", cBody).map(function (k) { return k.getAttribute("data-id"); }).slice(-60).join(",");
      fetch(chat.getAttribute("data-poll") + "?after=" + cLast + "&single=" + single, { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          d.messages.forEach(addMessage);
          d.delivered.forEach(markTwo);
          setStatus(d.online, d.last_seen);
        }).catch(function () {});
    };
    setInterval(chatPoll, 5000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) chatPoll(); });
    var autosize = function () { cInput.style.height = "auto"; cInput.style.height = Math.min(cInput.scrollHeight, 120) + "px"; };
    cInput.addEventListener("input", autosize);
    cInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && window.matchMedia("(hover: hover)").matches) {
        e.preventDefault();
        if (cForm.requestSubmit) cForm.requestSubmit(); else cForm.submit();
      }
    });
    cForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var text = cInput.value.trim();
      if (!text) return;
      cBtn.disabled = true;
      fetch(chat.getAttribute("data-send"), {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRF-Token": CSRF, "X-Requested-With": "fetch" },
        body: "body=" + encodeURIComponent(text)
      }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (x) {
          if (x.ok) { addMessage(x.d.message); cInput.value = ""; autosize(); }
          else { window.alert(x.d.error || "Could not send the message."); }
        })
        .catch(function () { window.alert("Could not send. Please check your internet."); })
        .then(function () { cBtn.disabled = false; cInput.focus(); });
    });
    toBottom();
  }

  /* ---------- profile picture: shrink the photo in the browser before upload ---------- */
  var avForm = $("#avatar-form");
  if (avForm) {
    var avFile = $('input[type="file"]', avForm), avBlob = null;
    var shrink = function (file, size) {
      return new Promise(function (resolve, reject) {
        var img = new Image(), url = URL.createObjectURL(file);
        img.onload = function () {
          var c = document.createElement("canvas"); c.width = c.height = size;
          var ctx = c.getContext("2d");
          ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, size, size);
          var side = Math.min(img.width, img.height);
          ctx.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, size, size);
          URL.revokeObjectURL(url);
          c.toBlob(function (b) { b ? resolve(b) : reject(); }, "image/jpeg", 0.88);
        };
        img.onerror = function () { reject(); };
        img.src = url;
      });
    };
    avFile.addEventListener("change", function () {
      avBlob = null;
      var f = avFile.files[0];
      if (!f) return;
      shrink(f, 320).then(function (blob) {
        avBlob = blob;
        var holder = $("#avatar-big .avatar");
        if (holder) {
          holder.textContent = "";
          var im = document.createElement("img"); im.src = URL.createObjectURL(blob); im.alt = "";
          holder.appendChild(im);
        }
      }).catch(function () { avBlob = null; });
    });
    avForm.addEventListener("submit", function (e) {
      var remove = e.submitter && e.submitter.value === "remove";
      if (remove || !avBlob) return;      // normal form post
      e.preventDefault();
      var fd = new FormData();
      fd.append("csrf", CSRF);
      fd.append("photo", avBlob, "avatar.jpg");
      fetch(avForm.action, { method: "POST", body: fd, credentials: "same-origin", redirect: "manual" })
        .then(function () { location.reload(); })
        .catch(function () { location.reload(); });
    });
  }

  /* ---------- confirm before risky buttons ---------- */
  document.addEventListener("submit", function (e) {
    var f = e.target;
    var msg = f.getAttribute && f.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); e.stopImmediatePropagation(); document.body.classList.remove("leaving"); }
  }, true);


  /* ---------- water drop click sound + sparks on empty clicks ---------- */
  var soundOn = true;
  try { soundOn = localStorage.getItem("unimate-sound") !== "off"; } catch (e) {}
  var audioCtx = null;
  function dropSound() {
    if (!soundOn) return;
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === "suspended") audioCtx.resume();
      var t = audioCtx.currentTime;
      var base = 520 + Math.random() * 120;          // a little different each time
      [[1, 0.16], [2, 0.05]].forEach(function (p) {  // main tone + soft bright overtone
        var osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(base * p[0], t);
        osc.frequency.exponentialRampToValueAtTime(base * p[0] * 2.1, t + 0.09);
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.exponentialRampToValueAtTime(p[1], t + 0.008);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
        osc.connect(gain); gain.connect(audioCtx.destination);
        osc.start(t); osc.stop(t + 0.22);
      });
    } catch (e) {}
  }
  function sparks(x, y) {
    if (reduce) return;
    var colors = ["#ffd93d", "#ff5f9e", "#22d3ee", "#ffffff", "#6d5dfc"];
    for (var i = 0; i < 10; i++) {
      var sp = document.createElement("span");
      sp.className = "spark";
      var ang = (Math.PI * 2 * i) / 10 + Math.random() * 0.5;
      var dist = 26 + Math.random() * 30;
      sp.style.left = x + "px"; sp.style.top = y + "px";
      sp.style.setProperty("--dx", Math.cos(ang) * dist + "px");
      sp.style.setProperty("--dy", Math.sin(ang) * dist + "px");
      sp.style.background = colors[i % colors.length];
      document.body.appendChild(sp);
      setTimeout((function (el) { return function () { el.remove(); }; })(sp), 700);
    }
  }
  document.addEventListener("pointerdown", function (e) {
    if (e.button && e.button !== 0) return;
    if (e.target.closest && e.target.closest("#sound-btn")) return;
    dropSound();
    var interactive = e.target.closest && e.target.closest("a, button, input, select, textarea, label, summary, [role=button]");
    if (!interactive) sparks(e.clientX, e.clientY);
  });
  var soundBtn = $("#sound-btn");
  if (soundBtn) {
    var paintSound = function () { soundBtn.textContent = soundOn ? "🔊" : "🔇"; soundBtn.title = soundOn ? "Click sound is ON" : "Click sound is OFF"; };
    paintSound();
    soundBtn.addEventListener("click", function () {
      soundOn = !soundOn;
      try { localStorage.setItem("unimate-sound", soundOn ? "on" : "off"); } catch (e) {}
      paintSound();
      dropSound();
    });
  }

  /* ---------- install as an app (PWA) ---------- */
  (function () {
    var standalone = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) || window.navigator.standalone === true;
    if (standalone) return;                       // already running as an installed app
    var holder = $(".nav-right");
    if (!holder) return;
    var deferred = null, btn = null;
    var ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
    function addButton(onClick) {
      if (btn) return;
      btn = document.createElement("button");
      btn.type = "button"; btn.id = "install-btn"; btn.className = "install-btn";
      btn.innerHTML = '📲<span class="lbl"> Install app</span>';
      btn.addEventListener("click", onClick);
      holder.insertBefore(btn, holder.firstChild);
    }
    window.addEventListener("beforeinstallprompt", function (e) {
      e.preventDefault();
      deferred = e;
      addButton(function () {
        if (!deferred) return;
        deferred.prompt();
        deferred.userChoice.then(function () { deferred = null; if (btn) { btn.remove(); btn = null; } });
      });
    });
    window.addEventListener("appinstalled", function () { if (btn) { btn.remove(); btn = null; } });
    // iPhone has no install prompt, and some pages cannot be installed. Show a short help instead.
    setTimeout(function () {
      if (btn) return;
      if (!window.isSecureContext) {
        addButton(function () { window.alert("To install UniMate as an app, open it with an https:// link or on localhost. This address is not secure, so the browser does not allow installing."); });
      } else if (ios) {
        addButton(function () { window.alert("To install UniMate on iPhone: open this page in Safari, tap the Share button, then tap 'Add to Home Screen'."); });
      }
    }, 2500);
  })();

  /* ---------- PWA: service worker + phone push alerts ---------- */
  function b64ToBytes(b64) {
    var pad = "=".repeat((4 - (b64.length % 4)) % 4);
    var raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }
  function postJson(url, body) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF },
      body: JSON.stringify(body || {})
    }).then(function (r) { return r.json(); });
  }
  var swReady = null;
  if ("serviceWorker" in navigator) {
    swReady = navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(function () { return navigator.serviceWorker.ready; }).catch(function () { return null; });
  }
  var pushBtn = $("#push-btn");
  var pushStatus = $("#push-status");
  var pushTestForm = $("#push-test-form");
  function setPush(on, text) {
    if (pushStatus) { pushStatus.textContent = text; pushStatus.className = "push-status " + (on ? "push-on" : "push-off"); }
    if (pushBtn) pushBtn.textContent = on ? "Turn off phone alerts" : "Turn on phone alerts";
    if (pushBtn) pushBtn.setAttribute("data-on", on ? "1" : "0");
    if (pushTestForm) pushTestForm.style.display = on ? "inline" : "none";
  }
  if (pushBtn) {
    var supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    if (!supported) {
      pushBtn.style.display = "none";
      setPush(false, "This browser cannot show phone alerts. Try Chrome.");
    } else {
      setPush(false, "Phone alerts are off.");
      swReady.then(function (reg) {
        if (!reg) return;
        reg.pushManager.getSubscription().then(function (sub) { if (sub) setPush(true, "Phone alerts are ON ✔"); });
      });
      pushBtn.addEventListener("click", function () {
        swReady.then(function (reg) {
          if (!reg) { setPush(false, "App service is not ready. Reload the page."); return; }
          reg.pushManager.getSubscription().then(function (existing) {
            if (existing) {
              var ep = existing.endpoint;
              return existing.unsubscribe().then(function () { return postJson("/push/unsubscribe", { endpoint: ep }); }).then(function () { setPush(false, "Phone alerts are off."); });
            }
            return Notification.requestPermission().then(function (perm) {
              if (perm !== "granted") { setPush(false, "Permission was blocked. Allow notifications in the browser settings."); return; }
              return fetch("/push/key", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (k) {
                return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(k.key) });
              }).then(function (sub) {
                return postJson("/push/subscribe", sub.toJSON());
              }).then(function () { setPush(true, "Phone alerts are ON ✔"); });
            });
          });
        }).catch(function () { setPush(false, "Could not change phone alerts. Use localhost or HTTPS."); });
      });
    }
  }
})();
