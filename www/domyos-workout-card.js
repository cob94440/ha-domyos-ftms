/* Domyos Workout & Virtual Route Card (E-Connected + Kinomap replacement) */

const ZONE_COLORS = {
  1: "#38bdf8",
  2: "#22c55e",
  3: "#eab308",
  4: "#f97316",
  5: "#ef4444",
};

const MACHINES = [
  { id: "treadmill", label: "Tapis T900D", icon: "🏃" },
  { id: "indoor_bike", label: "Vélo EB900B", icon: "🚴" },
  { id: "rower", label: "Rameur 500B", icon: "🚣" },
];

function fmtTime(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function extractYoutubeId(input) {
  const raw = (input || "").trim();
  if (!raw) return "";
  const m = raw.match(/(?:v=|youtu\.be\/|embed\/|shorts\/)([A-Za-z0-9_-]{11})/);
  if (m) return m[1];
  return /^[A-Za-z0-9_-]{11}$/.test(raw) ? raw : "";
}

function fmtTargets(t, mtype) {
  if (!t) return "";
  const parts = [];
  if (t.speed != null) parts.push(`${t.speed} km/h`);
  if (t.incline != null) parts.push(`${t.incline}% pente`);
  if (t.power != null) parts.push(`${Math.round(t.power)} W`);
  if (t.resistance != null) parts.push(`Niv. ${Math.round(t.resistance)}`);
  return parts.join(" · ");
}

function workoutTotalLabel(w) {
  const segs = w.segments || [];
  if (w.mode === "distance") {
    const km = segs.reduce((a, s) => a + (Number(s.distance_km) || 0), 0);
    return `${km.toFixed(1)} km`;
  }
  const sec = segs.reduce((a, s) => a + (Number(s.duration_s) || 0), 0);
  return `${Math.round(sec / 60)} min`;
}

function buildProfileSvg(w, activeIdx = -1, height = 42) {
  const segs = w.segments || [];
  if (!segs.length) return "";
  const isDist = w.mode === "distance";
  const weights = segs.map((s) =>
    Math.max(0.1, isDist ? Number(s.distance_km) || 0.5 : Number(s.duration_s) || 30)
  );
  const totalW = weights.reduce((a, b) => a + b, 0);
  let x = 0;
  const rects = segs
    .map((s, idx) => {
      const wPct = (weights[idx] / totalW) * 100;
      const z = Math.max(1, Math.min(5, Number(s.zone) || 2));
      const hPct = 22 + z * 15;
      const yPct = 100 - hPct;
      const color = ZONE_COLORS[z] || "#38bdf8";
      const opacity = activeIdx < 0 ? 0.85 : idx === activeIdx ? 1.0 : idx < activeIdx ? 0.35 : 0.6;
      const stroke = idx === activeIdx ? `stroke="#ffffff" stroke-width="1.2"` : "";
      const rect = `<rect x="${x.toFixed(2)}%" y="${yPct}%" width="${Math.max(0.6, wPct - 0.5).toFixed(2)}%" height="${hPct}%" rx="2" fill="${color}" fill-opacity="${opacity}" ${stroke}/>`;
      x += wPct;
      return rect;
    })
    .join("");
  return `<svg viewBox="0 0 100 ${height}" preserveAspectRatio="none" style="width:100%;height:${height}px;display:block;">${rects}</svg>`;
}

class DomyosWorkoutCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = { entity: "sensor.domyos_workout_session", title: "Domyos — Séances & Parcours" };
    this._machine = "treadmill";
    this._tab = "all"; // all | time | distance | history | create
    this._soundOn = true;
    this._showVideo = true;
    this._lastBeepKey = "";
    this._lastRenderKey = "";
    this._activeVideoId = "";
    this._catalogWorkouts = [];
    this._catalogHistory = [];
    this._loadedCatalogVer = -1;
    this._fetchingCatalog = false;
    this._creator = {
      name: "",
      machine_type: "treadmill",
      mode: "time",
      youtube_input: "",
      segments: [
        { name: "Échauffement", duration_s: 180, distance_km: 0.5, speed: 5.5, incline: 0.5, power: 95, resistance: 4, zone: 1 },
        { name: "Effort 1", duration_s: 300, distance_km: 1.0, speed: 9.0, incline: 2.0, power: 165, resistance: 8, zone: 4 },
        { name: "Retour au calme", duration_s: 180, distance_km: 0.5, speed: 5.0, incline: 0.0, power: 85, resistance: 3, zone: 1 },
      ],
    };
  }

  setConfig(config) {
    this._config = {
      entity: "sensor.domyos_workout_session",
      title: "Domyos — Séances & Parcours",
      ...config,
    };
  }

  getCardSize() {
    return 8;
  }

  _beep(freq = 880, dur = 0.12) {
    if (!this._soundOn) return;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.value = 0.08;
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + dur);
    } catch (_) {}
  }

  _call(service, data = {}) {
    if (!this._hass) return;
    this._hass.callService("domyos_ftms", service, data);
  }

  set hass(hass) {
    this._hass = hass;
    const stateObj = hass.states[this._config.entity];
    if (!stateObj) {
      if (this._lastRenderKey !== "missing") {
        this._lastRenderKey = "missing";
        this._renderMissing();
      }
      return;
    }

    const st = stateObj.state;
    const a = stateObj.attributes || {};

    // Fetch full 60+ workout catalog via WebSocket whenever catalog_version changes
    const catVer = a.catalog_version ?? 0;
    if (catVer !== this._loadedCatalogVer && !this._fetchingCatalog) {
      this._fetchingCatalog = true;
      hass
        .callWS({ type: "domyos_ftms/get_catalog" })
        .then((res) => {
          this._catalogWorkouts = res?.workouts || [];
          this._catalogHistory = res?.history || [];
          this._loadedCatalogVer = res?.catalog_version ?? catVer;
          this._fetchingCatalog = false;
          this._lastRenderKey = "";
          const cur = this._hass?.states?.[this._config.entity];
          if (cur) this._render(cur.state, cur.attributes || {});
        })
        .catch(() => {
          this._fetchingCatalog = false;
        });
    }

    // Beep on 3-2-1 countdown in running mode
    if (st === "running" && a.countdown_warning && a.active_workout?.mode === "time") {
      const rem = Math.round(Number(a.segment_remaining) || 0);
      if (rem >= 1 && rem <= 3) {
        const bk = `${a.segment_index}:${rem}`;
        if (bk !== this._lastBeepKey) {
          this._lastBeepKey = bk;
          this._beep(rem === 1 ? 1100 : 780, rem === 1 ? 0.2 : 0.1);
        }
      }
    }

    // Do not clobber form inputs while user is in creator tab and session is idle
    if (st === "idle" && this._tab === "create" && this._lastRenderKey === "create") {
      return;
    }

    // In live mode with video, update telemetry in-place so YouTube iframe never reloads!
    if ((st === "running" || st === "paused") && this._lastRenderKey.startsWith("live:")) {
      const liveId = `live:${a.active_workout?.id}:${this._showVideo ? a.active_workout?.youtube_id || "" : "novid"}`;
      if (liveId === this._lastRenderKey) {
        this._patchLiveView(st, a);
        return;
      }
    }

    this._render(st, a);
  }

  _renderMissing() {
    this.shadowRoot.innerHTML = `
      <ha-card style="padding:18px;font-family:var(--paper-font-body1_-_font-family, sans-serif);">
        <div style="font-weight:700;font-size:16px;margin-bottom:6px;">${this._config.title}</div>
        <div style="opacity:.75;font-size:13px;">Entité <code>${this._config.entity}</code> introuvable. Redémarrez Home Assistant ou rechargez <code>domyos_ftms</code>.</div>
      </ha-card>`;
  }

  _styles() {
    return `
      <style>
        :host { display: block; }
        ha-card {
          padding: 16px;
          border-radius: 16px;
          background: var(--ha-card-background, var(--card-background-color, #1c1f26));
          color: var(--primary-text-color, #eef2f6);
          overflow: hidden;
        }
        .header {
          display: flex; align-items: center; justify-content: space-between; gap: 10px;
          margin-bottom: 12px; flex-wrap: wrap;
        }
        .title { font-size: 18px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
        .badge {
          font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 999px;
          background: rgba(56, 189, 248, 0.16); color: #38bdf8;
        }
        .badge.demo { background: rgba(249, 115, 22, 0.18); color: #fb923c; }
        .badge.live { background: rgba(34, 197, 94, 0.18); color: #4ade80; }
        .tabs {
          display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px;
        }
        .tab {
          border: 1px solid rgba(255,255,255,0.1);
          background: rgba(255,255,255,0.04);
          color: inherit; border-radius: 10px; padding: 7px 11px;
          font-size: 12.5px; font-weight: 600; cursor: pointer;
          display: inline-flex; align-items: center; gap: 6px; transition: .15s;
        }
        .tab:hover { background: rgba(255,255,255,0.09); }
        .tab.active {
          background: rgba(56, 189, 248, 0.2);
          border-color: rgba(56, 189, 248, 0.65);
          color: #7dd3fc;
        }
        .dot { width: 7px; height: 7px; border-radius: 50%; background: #64748b; }
        .dot.on { background: #22c55e; box-shadow: 0 0 6px #22c55e; }
        .grid {
          display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 10px;
        }
        .wcard {
          background: rgba(255,255,255,0.04);
          border: 1px solid rgba(255,255,255,0.08);
          border-radius: 12px; padding: 12px;
          display: flex; flex-direction: column; gap: 8px;
        }
        .wcard-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 6px; }
        .wcard-name { font-weight: 700; font-size: 14px; line-height: 1.25; }
        .wcard-meta { font-size: 11.5px; opacity: .75; display: flex; gap: 6px; flex-wrap: wrap; }
        .wcard-desc { font-size: 12px; opacity: .8; line-height: 1.35; flex: 1; }
        .wcard-actions { display: flex; gap: 6px; margin-top: 4px; }
        .btn {
          border: none; border-radius: 9px; padding: 8px 12px; font-size: 12.5px;
          font-weight: 700; cursor: pointer; transition: .15s;
          display: inline-flex; align-items: center; justify-content: center; gap: 5px;
        }
        .btn.primary { background: #0284c7; color: #fff; flex: 1; }
        .btn.primary:hover { background: #0369a1; }
        .btn.success { background: #16a34a; color: #fff; }
        .btn.danger { background: rgba(239,68,68,.2); color: #f87171; border: 1px solid rgba(239,68,68,.35); }
        .btn.ghost { background: rgba(255,255,255,0.07); color: inherit; }
        .btn.ghost:hover { background: rgba(255,255,255,0.13); }
        .live-box { display: flex; flex-direction: column; gap: 12px; }
        .video-wrap {
          position: relative; width: 100%; padding-top: 48%;
          border-radius: 12px; overflow: hidden; background: #000;
        }
        .video-wrap iframe {
          position: absolute; inset: 0; width: 100%; height: 100%; border: 0;
        }
        .hero {
          display: grid; grid-template-columns: 1fr auto; gap: 12px; align-items: center;
          background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08);
          border-radius: 12px; padding: 14px;
        }
        .seg-label { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; opacity: .7; }
        .seg-name { font-size: 20px; font-weight: 800; margin-top: 2px; }
        .seg-targets { font-size: 14px; font-weight: 700; color: #38bdf8; margin-top: 4px; }
        .big-timer { font-size: 34px; font-weight: 800; font-variant-numeric: tabular-nums; text-align: right; }
        .next-banner {
          padding: 9px 12px; border-radius: 10px; font-size: 13px; font-weight: 600;
          background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08);
          display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
        }
        .next-banner.warn {
          background: rgba(249, 115, 22, 0.22); border-color: rgba(249, 115, 22, 0.7); color: #fed7aa;
        }
        .stats-row {
          display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px;
        }
        @media (max-width: 520px) { .stats-row { grid-template-columns: repeat(2, 1fr); } }
        .stat {
          background: rgba(255,255,255,0.04); border-radius: 10px; padding: 9px 10px;
          text-align: center;
        }
        .stat-val { font-size: 16px; font-weight: 800; font-variant-numeric: tabular-nums; }
        .stat-lbl { font-size: 11px; opacity: .68; margin-top: 2px; }
        .controls { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; justify-content: space-between; }
        .ctrl-group { display: flex; gap: 6px; flex-wrap: wrap; }
        .prog-bar {
          width: 100%; height: 6px; border-radius: 999px; background: rgba(255,255,255,0.1); overflow: hidden;
        }
        .prog-fill { height: 100%; background: linear-gradient(90deg, #38bdf8, #22c55e); transition: width .4s; }
        .hist-row {
          display: flex; justify-content: space-between; align-items: center; gap: 8px;
          padding: 9px 11px; border-radius: 10px; background: rgba(255,255,255,0.04);
          margin-bottom: 6px; font-size: 12.5px;
        }
        .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
        @media (max-width: 520px) { .form-grid { grid-template-columns: 1fr; } }
        input, select {
          width: 100%; box-sizing: border-box; padding: 7px 9px; border-radius: 8px;
          border: 1px solid rgba(255,255,255,0.14); background: rgba(0,0,0,0.28);
          color: inherit; font-size: 12.5px;
        }
        .seg-edit-row {
          display: grid; grid-template-columns: 1.5fr .8fr .8fr .8fr .6fr auto; gap: 6px;
          align-items: center; margin-bottom: 6px;
        }
        .summary-box {
          background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.45);
          border-radius: 12px; padding: 14px; margin-bottom: 12px;
        }
      </style>
    `;
  }

  _patchLiveView(st, a) {
    const r = this.shadowRoot;
    const w = a.active_workout || {};
    const isDist = w.mode === "distance";
    const el = (id) => r.getElementById(id);

    if (el("live-status")) el("live-status").textContent = st === "paused" ? "⏸ En pause" : a.simulate ? "🟠 Démo" : "🟢 En direct";
    if (el("seg-name")) el("seg-name").textContent = a.segment_name || "—";
    if (el("seg-targets")) el("seg-targets").textContent = fmtTargets(a.segment_targets, a.machine_type) || "Libre";
    if (el("seg-step")) el("seg-step").textContent = `Bloc ${(a.segment_index || 0) + 1} / ${(w.segments || []).length}`;
    if (el("big-timer")) el("big-timer").textContent = isDist ? `${Number(a.segment_remaining || 0).toFixed(2)} km` : fmtTime(a.segment_remaining);
    if (el("prog-fill")) el("prog-fill").style.width = `${a.total_progress_pct || 0}%`;
    if (el("profile-wrap")) el("profile-wrap").innerHTML = buildProfileSvg(w, a.segment_index || 0, 56);
    if (el("stat-elapsed")) el("stat-elapsed").textContent = fmtTime(a.total_elapsed_s);
    if (el("stat-dist")) el("stat-dist").textContent = `${Number(a.distance_km || 0).toFixed(2)} km`;
    if (el("stat-cal")) el("stat-cal").textContent = `${a.calories || 0} kcal`;
    if (el("stat-live")) {
      const tel = a.telemetry || {};
      if (a.machine_type === "treadmill") el("stat-live").textContent = `${tel.speed ?? 0} km/h · ${tel.inclination ?? 0}%`;
      else if (a.machine_type === "indoor_bike") el("stat-live").textContent = `${tel.power ?? 0} W · ${tel.cadence ?? 0} rpm`;
      else el("stat-live").textContent = `Niv. ${tel.resistance ?? 0} · ${tel.cadence ?? 0} spm`;
    }
    if (el("intensity-val")) el("intensity-val").textContent = `${a.intensity_pct || 100}%`;
    const nb = el("next-banner");
    if (nb) {
      nb.className = `next-banner ${a.countdown_warning ? "warn" : ""}`;
      nb.innerHTML = a.next_segment_name
        ? `<span>⏭️ Prochain : <b>${a.next_segment_name}</b></span><span>${fmtTargets(a.next_segment_targets, a.machine_type)}</span>`
        : `<span>🏁 Dernier bloc avant l'arrivée !</span><span>${a.total_progress_pct || 0}%</span>`;
    }
    const pp = el("btn-playpause");
    if (pp) {
      pp.textContent = st === "paused" ? "▶ Reprendre" : "⏸ Pause";
      pp.dataset.action = st === "paused" ? "resume" : "pause";
    }
  }

  _render(st, a) {
    const machines = a.machines || [];
    const connectedMap = {};
    machines.forEach((m) => (connectedMap[m.machine_type] = !!m.connected));

    // LIVE PLAYER VIEW
    if (st === "running" || st === "paused") {
      const w = a.active_workout || {};
      const vid = w.youtube_id || "";
      this._lastRenderKey = `live:${w.id}:${this._showVideo ? vid : "novid"}`;
      const isDist = w.mode === "distance";
      const tel = a.telemetry || {};
      const liveMetric =
        a.machine_type === "treadmill"
          ? `${tel.speed ?? 0} km/h · ${tel.inclination ?? 0}%`
          : a.machine_type === "indoor_bike"
          ? `${tel.power ?? 0} W · ${tel.cadence ?? 0} rpm`
          : `Niv. ${tel.resistance ?? 0} · ${tel.cadence ?? 0} spm`;

      this.shadowRoot.innerHTML = `
        ${this._styles()}
        <ha-card>
          <div class="header">
            <div class="title">
              <span>${w.name || "Séance en cours"}</span>
              <span id="live-status" class="badge ${a.simulate ? "demo" : "live"}">${st === "paused" ? "⏸ En pause" : a.simulate ? "🟠 Démo" : "🟢 En direct"}</span>
            </div>
            <div class="ctrl-group">
              ${vid ? `<button class="btn ghost" id="btn-toggle-vid">${this._showVideo ? "🎥 Masquer vidéo" : "🎥 Afficher vidéo"}</button>` : ""}
              <button class="btn ghost" id="btn-sound">${this._soundOn ? "🔊 Bip" : "🔇 Muet"}</button>
            </div>
          </div>

          <div class="live-box">
            ${
              vid && this._showVideo
                ? `<div class="video-wrap"><iframe src="https://www.youtube.com/embed/${vid}?autoplay=1&mute=1&rel=0&playsinline=1" referrerpolicy="strict-origin-when-cross-origin" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe></div>`
                : ""
            }

            <div class="hero">
              <div>
                <div class="seg-label" id="seg-step">Bloc ${(a.segment_index || 0) + 1} / ${(w.segments || []).length}</div>
                <div class="seg-name" id="seg-name">${a.segment_name || "—"}</div>
                <div class="seg-targets" id="seg-targets">${fmtTargets(a.segment_targets, a.machine_type) || "Libre"}</div>
              </div>
              <div>
                <div class="seg-label" style="text-align:right;">${isDist ? "Reste tronçon" : "Reste bloc"}</div>
                <div class="big-timer" id="big-timer">${isDist ? `${Number(a.segment_remaining || 0).toFixed(2)} km` : fmtTime(a.segment_remaining)}</div>
              </div>
            </div>

            <div id="next-banner" class="next-banner ${a.countdown_warning ? "warn" : ""}">
              ${
                a.next_segment_name
                  ? `<span>⏭️ Prochain : <b>${a.next_segment_name}</b></span><span>${fmtTargets(a.next_segment_targets, a.machine_type)}</span>`
                  : `<span>🏁 Dernier bloc avant l'arrivée !</span><span>${a.total_progress_pct || 0}%</span>`
              }
            </div>

            <div id="profile-wrap">${buildProfileSvg(w, a.segment_index || 0, 56)}</div>
            <div class="prog-bar"><div class="prog-fill" id="prog-fill" style="width:${a.total_progress_pct || 0}%"></div></div>

            <div class="stats-row">
              <div class="stat"><div class="stat-val" id="stat-elapsed">${fmtTime(a.total_elapsed_s)}</div><div class="stat-lbl">Durée</div></div>
              <div class="stat"><div class="stat-val" id="stat-dist">${Number(a.distance_km || 0).toFixed(2)} km</div><div class="stat-lbl">Distance</div></div>
              <div class="stat"><div class="stat-val" id="stat-cal">${a.calories || 0} kcal</div><div class="stat-lbl">Calories</div></div>
              <div class="stat"><div class="stat-val" id="stat-live">${liveMetric}</div><div class="stat-lbl">Live</div></div>
            </div>

            <div class="controls">
              <div class="ctrl-group">
                <button class="btn ghost" id="btn-prev">⏮</button>
                <button class="btn primary" id="btn-playpause" data-action="${st === "paused" ? "resume" : "pause"}">${st === "paused" ? "▶ Reprendre" : "⏸ Pause"}</button>
                <button class="btn ghost" id="btn-skip">⏭</button>
                <button class="btn danger" id="btn-stop">⏹ Stop</button>
              </div>
              <div class="ctrl-group" style="align-items:center;">
                <span style="font-size:12px;opacity:.75;">Intensité</span>
                <button class="btn ghost" id="btn-int-down">−5%</button>
                <b id="intensity-val" style="min-width:40px;text-align:center;">${a.intensity_pct || 100}%</b>
                <button class="btn ghost" id="btn-int-up">+5%</button>
              </div>
            </div>
          </div>
        </ha-card>`;

      const r = this.shadowRoot;
      r.getElementById("btn-prev")?.addEventListener("click", () => this._call("prev_segment"));
      r.getElementById("btn-skip")?.addEventListener("click", () => this._call("skip_segment"));
      r.getElementById("btn-stop")?.addEventListener("click", () => this._call("stop_workout"));
      r.getElementById("btn-playpause")?.addEventListener("click", (e) => {
        this._call(e.currentTarget.dataset.action === "resume" ? "resume_workout" : "pause_workout");
      });
      r.getElementById("btn-int-down")?.addEventListener("click", () => {
        this._call("set_intensity", { intensity_pct: Math.max(50, (a.intensity_pct || 100) - 5) });
      });
      r.getElementById("btn-int-up")?.addEventListener("click", () => {
        this._call("set_intensity", { intensity_pct: Math.min(150, (a.intensity_pct || 100) + 5) });
      });
      r.getElementById("btn-sound")?.addEventListener("click", () => {
        this._soundOn = !this._soundOn;
        this._lastRenderKey = "";
        this._render(st, a);
      });
      r.getElementById("btn-toggle-vid")?.addEventListener("click", () => {
        this._showVideo = !this._showVideo;
        this._lastRenderKey = "";
        this._render(st, a);
      });
      return;
    }

    // CATALOG / HISTORY / CREATOR VIEW
    const allWorkouts = this._catalogWorkouts.length ? this._catalogWorkouts : a.workouts || [];
    const allHistory = this._catalogHistory.length ? this._catalogHistory : a.history || [];
    this._lastRenderKey = this._tab === "create" ? "create" : `idle:${this._machine}:${this._tab}:${st}:${allWorkouts.length}:${allHistory.length}:${this._loadedCatalogVer}`;
    const machineWorkouts = allWorkouts.filter((w) => w.machine_type === this._machine);
    const timeCount = machineWorkouts.filter((w) => w.mode === "time").length;
    const distCount = machineWorkouts.filter((w) => w.mode === "distance").length;
    const workouts = machineWorkouts.filter((w) => {
      if (this._tab === "time") return w.mode === "time";
      if (this._tab === "distance") return w.mode === "distance";
      return true;
    });
    const isConnected = !!connectedMap[this._machine];

    let bodyHtml = "";

    if (st === "completed" && a.last_summary) {
      const s = a.last_summary;
      bodyHtml += `
        <div class="summary-box">
          <div style="font-weight:800;font-size:15px;margin-bottom:6px;">🎉 Séance terminée : ${s.name}</div>
          <div style="font-size:13px;opacity:.9;margin-bottom:8px;">
            ⏱️ ${fmtTime(s.duration_s)} · 📏 ${s.distance_km} km · 🔥 ${s.calories} kcal · Intensité ${s.intensity_pct}% ${s.simulate ? "· (Démo)" : ""}
          </div>
          <button class="btn ghost" id="btn-dismiss-summary">OK, retour au catalogue</button>
        </div>`;
    }

    if (this._tab === "history") {
      const hist = allHistory;
      bodyHtml += hist.length
        ? hist
            .map((h) => {
              const dt = new Date(h.date).toLocaleDateString("fr-FR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
              return `<div class="hist-row">
                <div><b>${h.name}</b><div style="opacity:.65;font-size:11px;">${dt} · ${h.mode === "distance" ? "Parcours" : "Intervalles"} ${h.simulate ? "· Démo" : ""}</div></div>
                <div style="text-align:right;"><b>${fmtTime(h.duration_s)}</b> · ${h.distance_km} km<div style="opacity:.65;font-size:11px;">${h.calories} kcal</div></div>
              </div>`;
            })
            .join("")
        : `<div style="opacity:.7;font-size:13px;padding:12px;">Aucune séance enregistrée pour le moment.</div>`;
    } else if (this._tab === "create") {
      const c = this._creator;
      const isDist = c.mode === "distance";
      const rows = c.segments
        .map(
          (s, idx) => `
          <div class="seg-edit-row" data-idx="${idx}">
            <input type="text" data-field="name" value="${s.name}" placeholder="Nom du bloc"/>
            <input type="number" step="${isDist ? "0.1" : "10"}" data-field="${isDist ? "distance_km" : "duration_s"}" value="${isDist ? s.distance_km : s.duration_s}" title="${isDist ? "km" : "sec"}"/>
            ${
              c.machine_type === "treadmill"
                ? `<input type="number" step="0.5" data-field="speed" value="${s.speed}" placeholder="km/h"/>
                   <input type="number" step="0.5" data-field="incline" value="${s.incline}" placeholder="%"/>`
                : c.machine_type === "indoor_bike"
                ? `<input type="number" step="5" data-field="power" value="${s.power}" placeholder="Watts"/>
                   <input type="number" step="1" data-field="resistance" value="${s.resistance}" placeholder="Niv"/>`
                : `<input type="number" step="1" data-field="resistance" value="${s.resistance}" placeholder="Niv"/>
                   <input type="text" disabled value="Rameur" style="opacity:.4;"/>`
            }
            <select data-field="zone">${[1, 2, 3, 4, 5].map((z) => `<option value="${z}" ${Number(s.zone) === z ? "selected" : ""}>Z${z}</option>`).join("")}</select>
            <button class="btn danger" data-del-seg="${idx}" style="padding:6px 8px;">✕</button>
          </div>`
        )
        .join("");

      bodyHtml += `
        <div class="wcard">
          <div style="font-weight:700;font-size:14px;">➕ Nouvelle séance personnalisée</div>
          <div class="form-grid">
            <input id="cr-name" type="text" value="${c.name}" placeholder="Nom (ex: Mon Fractionné 20 min)"/>
            <select id="cr-machine">
              ${MACHINES.map((m) => `<option value="${m.id}" ${c.machine_type === m.id ? "selected" : ""}>${m.icon} ${m.label}</option>`).join("")}
            </select>
            <select id="cr-mode">
              <option value="time" ${c.mode === "time" ? "selected" : ""}>⏱️ Intervalles (Temps en sec)</option>
              <option value="distance" ${c.mode === "distance" ? "selected" : ""}>🗺️ Parcours (Distance en km)</option>
            </select>
            <input id="cr-yt" type="text" value="${c.youtube_input}" placeholder="URL ou ID YouTube POV (optionnel)"/>
          </div>
          <div style="font-size:11.5px;opacity:.7;margin-bottom:4px;">
            Blocs (Nom · ${isDist ? "Distance km" : "Durée sec"} · ${c.machine_type === "treadmill" ? "Vitesse km/h · Pente %" : c.machine_type === "indoor_bike" ? "Watts · Résistance" : "Résistance"} · Zone)
          </div>
          <div id="cr-segs">${rows}</div>
          <div class="ctrl-group" style="margin-top:8px;">
            <button class="btn ghost" id="btn-add-seg">+ Ajouter un bloc</button>
            <button class="btn success" id="btn-save-workout">💾 Enregistrer</button>
          </div>
        </div>`;
    } else {
      bodyHtml += `
        <div class="grid">
          ${workouts
            .map(
              (w) => `
            <div class="wcard">
              <div class="wcard-head">
                <div class="wcard-name">${w.name}</div>
                <span class="badge">${workoutTotalLabel(w)}</span>
              </div>
              <div class="wcard-meta">
                <span>${w.mode === "distance" ? "🗺️ Parcours" : "⏱️ Intervalles"}</span>
                <span>· ${w.category}</span>
                <span>· ${w.difficulty}</span>
                ${w.youtube_id ? `<span>· 🎥 POV</span>` : ""}
              </div>
              ${buildProfileSvg(w, -1, 38)}
              <div class="wcard-desc">${w.description || ""}</div>
              <div class="wcard-actions">
                <button class="btn primary" data-start="${w.id}">
                  ${isConnected ? "▶ Démarrer" : "▶ Tester (Démo)"}
                </button>
                ${!w.builtin ? `<button class="btn danger" data-del="${w.id}" title="Supprimer">🗑</button>` : ""}
              </div>
            </div>`
            )
            .join("")}
        </div>`;
    }

    this.shadowRoot.innerHTML = `
      ${this._styles()}
      <ha-card>
        <div class="header">
          <div class="title"><span>🏋️ ${this._config.title}</span></div>
          <span class="badge ${isConnected ? "live" : "demo"}">
            ${isConnected ? "BLE connecté" : "BLE hors ligne (mode Démo dispo)"}
          </span>
        </div>

        <div class="tabs">
          ${MACHINES.map(
            (m) => `
            <button class="tab ${this._machine === m.id ? "active" : ""}" data-machine="${m.id}">
              <span class="dot ${connectedMap[m.id] ? "on" : ""}"></span>
              ${m.icon} ${m.label}
            </button>`
          ).join("")}
        </div>

        <div class="tabs">
          <button class="tab ${this._tab === "all" ? "active" : ""}" data-tab="all">Tous (${machineWorkouts.length})</button>
          <button class="tab ${this._tab === "time" ? "active" : ""}" data-tab="time">⏱️ Intervalles (${timeCount})</button>
          <button class="tab ${this._tab === "distance" ? "active" : ""}" data-tab="distance">🗺️ Parcours POV (${distCount})</button>
          <button class="tab ${this._tab === "history" ? "active" : ""}" data-tab="history">📜 Historique (${allHistory.length})</button>
          <button class="tab ${this._tab === "create" ? "active" : ""}" data-tab="create">➕ Créer</button>
        </div>

        ${bodyHtml}
      </ha-card>`;

    const r = this.shadowRoot;
    r.querySelectorAll("[data-machine]").forEach((b) =>
      b.addEventListener("click", () => {
        this._machine = b.dataset.machine;
        this._lastRenderKey = "";
        this._render(st, a);
      })
    );
    r.querySelectorAll("[data-tab]").forEach((b) =>
      b.addEventListener("click", () => {
        this._tab = b.dataset.tab;
        if (this._tab === "create") this._creator.machine_type = this._machine;
        this._lastRenderKey = "";
        this._render(st, a);
      })
    );
    r.querySelectorAll("[data-start]").forEach((b) =>
      b.addEventListener("click", () => {
        this._call("start_workout", { workout_id: b.dataset.start, intensity_pct: 100 });
      })
    );
    r.querySelectorAll("[data-del]").forEach((b) =>
      b.addEventListener("click", () => {
        this._call("delete_workout", { workout_id: b.dataset.del });
      })
    );
    r.getElementById("btn-dismiss-summary")?.addEventListener("click", () => {
      this._call("stop_workout");
    });

    if (this._tab === "create") {
      const syncCreator = () => {
        this._creator.name = r.getElementById("cr-name")?.value || "";
        this._creator.machine_type = r.getElementById("cr-machine")?.value || "treadmill";
        this._creator.mode = r.getElementById("cr-mode")?.value || "time";
        this._creator.youtube_input = r.getElementById("cr-yt")?.value || "";
        r.querySelectorAll(".seg-edit-row").forEach((row) => {
          const i = Number(row.dataset.idx);
          row.querySelectorAll("[data-field]").forEach((inp) => {
            const f = inp.dataset.field;
            this._creator.segments[i][f] = f === "name" ? inp.value : Number(inp.value);
          });
        });
      };
      r.getElementById("cr-machine")?.addEventListener("change", () => {
        syncCreator();
        this._lastRenderKey = "";
        this._render(st, a);
      });
      r.getElementById("cr-mode")?.addEventListener("change", () => {
        syncCreator();
        this._lastRenderKey = "";
        this._render(st, a);
      });
      r.getElementById("btn-add-seg")?.addEventListener("click", () => {
        syncCreator();
        this._creator.segments.push({
          name: `Bloc ${this._creator.segments.length + 1}`,
          duration_s: 180,
          distance_km: 0.8,
          speed: 8.0,
          incline: 1.5,
          power: 150,
          resistance: 7,
          zone: 3,
        });
        this._lastRenderKey = "";
        this._render(st, a);
      });
      r.querySelectorAll("[data-del-seg]").forEach((b) =>
        b.addEventListener("click", () => {
          syncCreator();
          if (this._creator.segments.length > 1) {
            this._creator.segments.splice(Number(b.dataset.delSeg), 1);
            this._lastRenderKey = "";
            this._render(st, a);
          }
        })
      );
      r.getElementById("btn-save-workout")?.addEventListener("click", () => {
        syncCreator();
        const c = this._creator;
        const mtype = c.machine_type;
        const cleanSegs = c.segments.map((s) => {
          const seg = { name: s.name || "Bloc", zone: Number(s.zone) || 2 };
          if (c.mode === "distance") seg.distance_km = Math.max(0.1, Number(s.distance_km) || 0.5);
          else seg.duration_s = Math.max(10, Number(s.duration_s) || 60);
          if (mtype === "treadmill") {
            seg.speed = Number(s.speed) || 6.0;
            seg.incline = Number(s.incline) || 0.0;
          } else if (mtype === "indoor_bike") {
            if (Number(s.power) > 0) seg.power = Number(s.power);
            else seg.resistance = Number(s.resistance) || 5;
          } else {
            seg.resistance = Number(s.resistance) || 5;
          }
          return seg;
        });
        this._call("save_workout", {
          workout: {
            name: c.name.trim() || "Ma séance perso",
            machine_type: mtype,
            mode: c.mode,
            category: c.mode === "distance" ? "Parcours Perso" : "Perso",
            difficulty: "Perso",
            description: `${cleanSegs.length} blocs personnalisés.`,
            youtube_id: extractYoutubeId(c.youtube_input),
            segments: cleanSegs,
          },
        });
        this._machine = mtype;
        this._tab = "all";
        this._creator.name = "";
        this._lastRenderKey = "";
      });
    }
  }
}

customElements.define("domyos-workout-card", DomyosWorkoutCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "domyos-workout-card",
  name: "Domyos Workout & Virtual Route Card",
  description: "Séances guidées (E-Connected) et parcours virtuels (Kinomap) pour Domyos FTMS.",
});
