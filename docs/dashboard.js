/* The Quantum Qanary v2 — Dashboard Renderer (zero-build vanilla JS) */
(function () {
  "use strict";

  var DATA_BASE = "data/";

  function $(id) { return document.getElementById(id); }

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function safeUrl(url) {
    if (!url) return null;
    var s = String(url).trim();
    return /^https?:\/\//i.test(s) ? s : null;
  }

  function linkOrText(label, url) {
    var safe = safeUrl(url);
    return safe
      ? '<a href="' + escapeHtml(safe) + '" target="_blank" rel="noopener">' + escapeHtml(label) + "</a>"
      : escapeHtml(label);
  }

  function fetchJSON(path) {
    return fetch(DATA_BASE + path).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status + " for " + path);
      return r.json();
    });
  }

  function safeFetch(path) {
    return fetchJSON(path).catch(function (err) {
      console.warn("Optional feed unavailable:", path, err);
      return null;
    });
  }

  function ymToYear(ym) {
    if (!ym) return null;
    var parts = String(ym).split("-");
    var y = parseInt(parts[0], 10);
    var m = parts[1] ? parseInt(parts[1], 10) : 1;
    if (isNaN(y)) return null;
    return y + (m - 1) / 12;
  }

  function levelBadge(level) {
    var l = (level || "GREEN").toUpperCase();
    return '<span class="level-badge badge-' + escapeHtml(l) + '">' + escapeHtml(l) + "</span>";
  }

  function statusBadge(status) {
    var map = {
      deployed: { cls: "GREEN", label: "Deployed" },
      mainnet: { cls: "GREEN", label: "Mainnet" },
      testnet: { cls: "CYAN", label: "Testnet" },
      testing: { cls: "CYAN", label: "Testing / Opt-in" },
      in_development: { cls: "YELLOW", label: "In Development" },
      planned: { cls: "YELLOW", label: "Planned" },
      discussed: { cls: "ORANGE", label: "Discussed" },
      not_acknowledged: { cls: "RED", label: "Not Acknowledged" },
      not_started: { cls: "RED", label: "Not Started" }
    };
    var info = map[status] || { cls: "NEUTRAL", label: status || "Unknown" };
    return '<span class="status-badge badge-' + info.cls + '">' + escapeHtml(info.label) + "</span>";
  }

  function tierMeta(tier) {
    var map = {
      official_advisory: { rank: 1, group: "tier1", label: "Tier 1 · Official Advisory", cls: "ORANGE" },
      review_group: { rank: 1, group: "tier1", label: "Tier 1 · Review Group (CIRG)", cls: "ORANGE" },
      confirmed_break: { rank: 1, group: "tier1", label: "Tier 1 · Confirmed Result", cls: "YELLOW" },
      industry_action: { rank: 2, group: "tier2", label: "Tier 2 · Industry Mobilization", cls: "CYAN" },
      preprint: { rank: 3, group: "tier3", label: "Tier 3 · Unreviewed Preprint", cls: "NEUTRAL" },
      ecdlp_feed: { rank: 3, group: "tier3", label: "Tier 3 · ecdlp.live Feed", cls: "NEUTRAL" },
      commentary: { rank: 4, group: "tier4", label: "Tier 4 · Expert Commentary", cls: "NEUTRAL" },
      context: { rank: 5, group: "context", label: "Baseline Context", cls: "NEUTRAL" }
    };
    return map[tier] || { rank: 5, group: "context", label: tier || "Context", cls: "NEUTRAL" };
  }

  // Load EVERY canonical data file (zero unused JSONs)
  var loads = {
    alerts: fetchJSON("alerts/status.json"),
    qday: fetchJSON("composite/qday_distance.json"),
    factoring: fetchJSON("factoring/records.json"),
    hardware: fetchJSON("hardware/qubit_records.json"),
    divincenzo: safeFetch("hardware/divincenzo.json"),
    roadmaps: safeFetch("roadmaps/commitments.json"),
    adoption: fetchJSON("adoption/pqc_deployments.json"),
    blockchain: fetchJSON("blockchain/pqc_status.json"),
    policy: safeFetch("policy/mandates.json"),
    insurance: safeFetch("insurance/signals.json"),
    funding: fetchJSON("funding/investments.json"),
    milestones: safeFetch("milestones/timeline.json"),
    arxiv: safeFetch("arxiv/paper_counts.json"),
    githubPqc: safeFetch("github_pqc/activity.json"),
    tlsPqc: safeFetch("live_signals/tls_pqc.json"),
    btcPq: safeFetch("live_signals/btc_pq.json"),
    cirg: safeFetch("live_signals/cirg.json"),
    ecdlpPairings: safeFetch("live_signals/ecdlp_pairings.json")
  };

  var keys = Object.keys(loads);
  Promise.all(keys.map(function (k) { return loads[k]; }))
    .then(function (vals) {
      var data = {};
      keys.forEach(function (k, i) { data[k] = vals[i]; });
      renderAll(data);
    })
    .catch(function (err) {
      console.error("Dashboard load error:", err);
      var el = $("alertLevelLabel");
      if (el) el.textContent = "Error loading dashboard data";
    });

  function renderAll(data) {
    renderHeader(data);
    renderAlertHero(data.alerts);
    renderLiveTelemetry(data.cirg, data.tlsPqc, data.btcPq);
    renderThreatHorizon(data.qday);
    renderLadders(data.factoring, data.qday);
    renderAiRegister(data.factoring, data.ecdlpPairings);
    renderMigrationRace(data.blockchain, data.qday);
    renderPqcTable(data.adoption);
    renderBlockchain(data.blockchain);
    renderPolicyAndInsurance(data.policy, data.insurance);
    renderHardwareChart(data.hardware);
    renderRoadmaps(data.roadmaps);
    renderDiVincenzo(data.divincenzo);
    renderMilestoneTimeline(data.milestones);
    renderFundingChart(data.funding);
    renderArxivChart(data.arxiv);
    renderGithubPqcChart(data.githubPqc);
    initMosca(data.qday);
  }

  // 1. Header: latest date across ALL loaded feeds
  function renderHeader(data) {
    var dates = [];
    Object.keys(data).forEach(function (k) {
      var d = data[k] && data[k].metadata && data[k].metadata.last_updated;
      if (d && /^\d{4}-\d{2}-\d{2}/.test(d)) dates.push(d.slice(0, 10));
    });
    dates.sort();
    var latest = dates.length ? dates[dates.length - 1] : "unknown";
    $("lastUpdated").textContent = "Last updated: " + latest;
  }

  // 2. Multi-Track Alert Hero
  function renderAlertHero(alerts) {
    var level = (alerts.current_level || "GREEN").toUpperCase();
    var info = (alerts.levels && alerts.levels[level]) || { label: level, description: "" };

    document.querySelectorAll(".light").forEach(function (el) {
      el.classList.toggle("active", el.getAttribute("data-level") === level);
    });

    var labelEl = $("alertLevelLabel");
    labelEl.className = "alert-level-label level-text-" + level;
    labelEl.textContent = level + " \u2014 " + info.label;
    $("alertLevelDesc").textContent = info.description || "";

    // 3 computed track cards
    var tracks = alerts.tracks || {};
    var order = ["quantum", "ai_classical", "policy"];
    var tHtml = "";
    order.forEach(function (key) {
      var tr = tracks[key];
      if (!tr) return;
      var tl = (tr.level || "GREEN").toUpperCase();
      tHtml += '<div class="track-card track-' + escapeHtml(tl) + '">'
        + '<div class="track-header"><span class="track-name">' + escapeHtml(tr.label) + "</span>" + levelBadge(tl) + "</div>"
        + '<div class="track-summary">' + escapeHtml(tr.summary || "") + "</div>"
        + "</div>";
    });
    $("trackGrid").innerHTML = tHtml;

    // Triggered milestones (collapsible after top 5)
    var triggered = alerts.triggered || [];
    $("triggeredCount").textContent = triggered.length + " active";
    var tlEl = $("triggeredTimeline");
    var toggleBtn = $("triggeredToggle");

    function renderTriggered(showAll) {
      var slice = showAll ? triggered : triggered.slice(0, 5);
      var out = "";
      slice.forEach(function (item) {
        var ev = linkOrText(item.event, item.source_url || item.source);
        var trackLabel = item.track ? '<span class="triggered-meta">Track: ' + escapeHtml(item.track.replace("_", " / ")) + "</span>" : "";
        out += '<div class="triggered-item">'
          + '<span class="triggered-date">' + escapeHtml(item.date || "—") + "</span>"
          + levelBadge(item.level)
          + '<div class="triggered-event">' + ev + trackLabel + "</div>"
          + "</div>";
      });
      tlEl.innerHTML = out;
    }

    var expanded = false;
    renderTriggered(false);
    if (triggered.length > 5) {
      toggleBtn.hidden = false;
      toggleBtn.textContent = "Show all " + triggered.length + " triggered milestones";
      toggleBtn.onclick = function () {
        expanded = !expanded;
        renderTriggered(expanded);
        toggleBtn.setAttribute("aria-expanded", String(expanded));
        toggleBtn.textContent = expanded ? "Show fewer" : "Show all " + triggered.length + " triggered milestones";
      };
    }

    // Watch items
    var watch = alerts.watch_items || [];
    $("watchCount").textContent = watch.length + " monitored";
    var wHtml = "";
    watch.forEach(function (w) {
      var trackTag = w.track ? '<span class="watch-track-tag">' + escapeHtml(w.track.replace("_", " / ")) + "</span>" : "";
      wHtml += '<div class="watch-item">' + levelBadge(w.level)
        + '<div>' + escapeHtml(w.event) + trackTag + "</div></div>";
    });
    $("watchItems").innerHTML = wHtml;
  }

  // 3. Live Public Telemetry Strip
  function renderLiveTelemetry(cirg, tlsPqc, btcPq) {
    var html = "";

    // Card 1: CIRG
    var cirgLatest = cirg && cirg.latest;
    html += '<div class="telemetry-card">'
      + '<div class="telemetry-top"><span class="telemetry-title">CIRG Disclosures (cirg.org)</span>'
      + (cirg && cirg.statement_count > 0 ? '<span class="status-badge badge-ORANGE">' + cirg.statement_count + ' Published</span>' : '<span class="status-badge badge-GREEN">0 Published</span>')
      + "</div><div class=\"telemetry-rows\">";
    if (cirgLatest) {
      html += '<div class="telemetry-row"><span class="telemetry-key">Latest</span><span class="telemetry-val">' + linkOrText("Statement #" + cirgLatest.number, cirgLatest.url) + "</span></div>"
        + '<div class="telemetry-row"><span class="telemetry-key">Date</span><span class="telemetry-val">' + escapeHtml(cirgLatest.date || "—") + "</span></div>"
        + '<div class="telemetry-row"><span class="telemetry-key">Subject</span><span class="telemetry-val" style="font-family:var(--sans);font-size:0.76rem;max-width:220px;">' + escapeHtml(cirgLatest.title) + "</span></div>";
    } else {
      html += '<div class="telemetry-row"><span class="telemetry-key">Status</span><span class="telemetry-val">No statements published</span></div>';
    }
    html += '</div><div class="telemetry-foot">Checked: ' + escapeHtml((cirg && cirg.metadata && cirg.metadata.checked_at) || "—") + "</div></div>";

    // Card 2: Live PQ TLS
    var targets = (tlsPqc && tlsPqc.targets) || [];
    var allHybrid = targets.length > 0 && targets.every(function (t) { return t.is_pq_hybrid; });
    var anyFallbackDropped = targets.some(function (t) { return t.x25519_fallback_accepted === false; });
    html += '<div class="telemetry-card">'
      + '<div class="telemetry-top"><span class="telemetry-title">Live Edge PQ TLS Probes</span>'
      + (anyFallbackDropped ? '<span class="status-badge badge-ORANGE">X25519 Dropped</span>' : (allHybrid ? '<span class="status-badge badge-GREEN">Hybrid Active</span>' : '<span class="status-badge badge-NEUTRAL">Unavailable</span>'))
      + "</div><div class=\"telemetry-rows\">";
    targets.forEach(function (t) {
      var fb = t.x25519_fallback_accepted === true
        ? "X25519 open"
        : (t.x25519_fallback_accepted === false ? "X25519 dropped" : "fallback unverified");
      html += '<div class="telemetry-row"><span class="telemetry-key">' + escapeHtml(t.host) + '</span>'
        + '<span class="telemetry-val">' + escapeHtml(t.negotiated_pq_group || "error") + " &middot; " + escapeHtml(fb) + "</span></div>";
    });
    html += '</div><div class="telemetry-foot">Checked: ' + escapeHtml((tlsPqc && tlsPqc.metadata && tlsPqc.metadata.checked_at) || "—") + "</div></div>";

    // Card 3: Bitcoin PQ Governance
    var bips = (btcPq && btcPq.bips) || [];
    var anyMoved = bips.some(function (b) { return b.status && b.status.toLowerCase() !== "draft"; });
    html += '<div class="telemetry-card">'
      + '<div class="telemetry-top"><span class="telemetry-title">Bitcoin PQ BIP &amp; Core Status</span>'
      + (anyMoved ? '<span class="status-badge badge-ORANGE">Status Changed</span>' : '<span class="status-badge badge-YELLOW">All Draft</span>')
      + "</div><div class=\"telemetry-rows\">";
    bips.forEach(function (b) {
      var ver = b.version ? " v" + b.version : "";
      html += '<div class="telemetry-row"><span class="telemetry-key">' + linkOrText("BIP-" + b.number, b.url) + "</span>"
        + '<span class="telemetry-val">' + escapeHtml(b.status) + escapeHtml(ver) + "</span></div>";
    });
    var prCount = btcPq && btcPq.bitcoin_core_prs ? btcPq.bitcoin_core_prs.count : null;
    html += '<div class="telemetry-row"><span class="telemetry-key">bitcoin/bitcoin open P2MR PRs</span>'
      + '<span class="telemetry-val">' + (prCount !== null ? escapeHtml(prCount) : "—") + "</span></div>";
    html += '</div><div class="telemetry-foot">Checked: ' + escapeHtml((btcPq && btcPq.metadata && btcPq.metadata.checked_at) || "—") + "</div></div>";

    $("telemetryGrid").innerHTML = html;
  }

  // 4. Dual-Track Threat Horizon & 3x2 Components
  function renderThreatHorizon(qday) {
    var est = qday.estimate || {};
    var comps = qday.components || {};
    var base = qday.metadata && qday.metadata.last_updated ? ymToYear(qday.metadata.last_updated.slice(0, 7)) : (new Date().getFullYear() + new Date().getMonth() / 12);
    var winLow = Math.round(base + (est.low_years || 0));
    var winHigh = Math.round(base + (est.high_years || 0));

    $("qdayNumber").textContent = est.low_years + "\u2013" + est.high_years + " years";
    $("qdayMeta").textContent = "Midpoint " + est.midpoint_years + " yr (~" + winLow + "\u2013" + winHigh + ") \u2014 hardware-grounded model v2";

    var sens = est.sensitivity || {};
    $("qdayBadges").innerHTML =
      '<span class="metric-chip">Capability Index: ' + escapeHtml(est.capability_index_pct) + "%</span>"
      + '<span class="metric-chip">FT Floor: ' + escapeHtml(est.fault_tolerance_floor_years) + " yr (Tier " + escapeHtml(comps.error_correction && comps.error_correction.tier) + "/6)</span>"
      + '<span class="metric-chip">Sensitivity: ' + escapeHtml(sens.optimistic_roadmap_mid) + "y / " + escapeHtml(sens.neutral_roadmap_mid) + "y / " + escapeHtml(sens.conservative_roadmap_mid) + "y</span>";

    var assumptions = est.assumptions || [];
    $("qdayAssumptions").innerHTML = "<strong>Printed model assumptions:</strong><ul>"
      + assumptions.map(function (a) { return "<li>" + escapeHtml(a) + "</li>"; }).join("") + "</ul>";

    // Right card: AI/Classical horizon
    var postAi = qday.post_ai_horizon || {};
    $("aiHorizonNumber").textContent = postAi.label || "Months to Quarters";
    $("aiHorizonBody").innerHTML =
      "<p>" + escapeHtml(postAi.note || "") + "</p>"
      + '<div class="ai-benchmark-box"><strong>Active benchmark (' + escapeHtml(postAi.target_year || 2030) + "):</strong> " + escapeHtml(postAi.benchmark || "") + "</div>"
      + '<p style="font-size:0.78rem;color:var(--text-dim);">Why separate? An AI-discovered classical speedup against 256-bit curves or structured lattices bypasses every qubit and error-correction rung.</p>';

    // 6-segment bar + symmetric 3x2 component cards
    var f = comps.factoring || {};
    var lq = comps.logical_qubits || {};
    var ec = comps.error_correction || {};
    var dv = comps.divincenzo || {};
    var rm = comps.roadmap_consensus || {};
    var inv = comps.investment || {};

    var items = [
      {
        name: "Algorithmic Progress",
        weight: Math.round((f.weight || 0.25) * 100),
        color: "#38bdf8",
        metric: (f.progress_pct || 0) + "% (" + (f.leading_ladder || "ECDLP") + ")",
        sub: "RSA: " + f.current_bits + "-bit (val " + (f.current_value || 21) + ", " + f.rsa_progress_pct + "%) · ECDLP: " + f.ecdlp_current_bits + "-bit (" + f.ecdlp_progress_pct + "%)"
      },
      {
        name: "Logical Qubits",
        weight: Math.round((lq.weight || 0.25) * 100),
        color: "#818cf8",
        metric: (lq.current || 0) + " / " + (lq.target || 4000),
        sub: (lq.progress_pct || 0) + "% of RSA-2048 target · " + (lq.ecdlp_progress_pct || 0) + "% of ECDLP-256 (~1,500)"
      },
      {
        name: "Fault-Tolerance Ladder",
        weight: Math.round((ec.weight || 0.25) * 100),
        color: "#22c55e",
        metric: "Tier " + ec.tier + "/" + ec.max_tier + " (" + ec.score + "%)",
        sub: (ec.tier_label || "") + " · Physical floor: " + ec.floor_years + " yr"
      },
      {
        name: "DiVincenzo Viability",
        weight: Math.round((dv.weight || 0.10) * 100),
        color: "#06b6d4",
        metric: (dv.core_score || 0) + "/" + (dv.max_score || 15) + " (" + (dv.progress_pct || 0) + "%)",
        sub: "Leading platform: " + (dv.leading_vendor || "Unknown")
      },
      {
        name: "Roadmap Adjustment",
        weight: Math.round((rm.weight || 0.10) * 100),
        color: "#f97316",
        metric: (rm.adjustment || 1.0) + "x (bounded ±15%)",
        sub: "Status-weighted avg target: " + (rm.avg_target_year || "—") + " (secondary modifier, never countdown)"
      },
      {
        name: "Investment Momentum",
        weight: Math.round((inv.weight || 0.05) * 100),
        color: "#eab308",
        metric: (inv.yoy_growth_pct || 0) + "% YoY",
        sub: "Normalized funding momentum score: " + (inv.progress_pct || 0) + "%"
      }
    ];

    $("componentsBar").innerHTML = items.map(function (it) {
      return '<div class="comp-segment" style="width:' + it.weight + '%;background:' + it.color + ';" title="' + escapeHtml(it.name) + " (" + it.weight + '%)"></div>';
    }).join("");

    $("componentsDetail").innerHTML = items.map(function (it) {
      return '<div class="comp-card" style="border-top-color:' + it.color + ';">'
        + '<div class="comp-head"><span class="comp-name">' + escapeHtml(it.name) + '</span><span class="comp-weight">' + it.weight + "%</span></div>"
        + '<div class="comp-metric">' + escapeHtml(it.metric) + "</div>"
        + '<div class="comp-sub">' + escapeHtml(it.sub) + "</div>"
        + "</div>";
    }).join("");

    $("caveatText").textContent = qday.caveat || "";
  }

  // 5. Canary Ladders
  function renderLadders(factoring, qday) {
    renderSingleLadder($("rsaLadder"), (factoring.rsa_ladder || []).slice().reverse());
    renderSingleLadder($("ecdlpLadder"), (factoring.ecdlp_ladder || []).slice().reverse());
    renderFaultToleranceLadder(qday && qday.components && qday.components.error_correction);

    var ctx = factoring.classical_context || [];
    if (ctx.length) {
      $("classicalContext").innerHTML = '<div class="context-label">Classical Factoring Baseline</div>'
        + ctx.map(function (c) {
          return "<div><strong>" + escapeHtml(c.label) + "</strong> (" + escapeHtml(c.date) + ") &mdash; " + escapeHtml(c.method) + "</div>";
        }).join("");
    }
  }

  function renderSingleLadder(el, rungs) {
    el.innerHTML = rungs.map(function (r) {
      var cls = "rung";
      var icon = "\u25CB";
      if (r.status === "achieved") { cls += " rung-achieved"; icon = "\u2713"; }
      else if (r.status === "claimed") { cls += " rung-claimed"; icon = "\u2715"; }
      else if (r.qday) { cls += " rung-qday"; icon = "\u2620"; }
      else if (r.canary) { cls += " rung-canary"; icon = "\uD83D\uDC26"; }

      var bitsLabel = r.bits + "-bit";
      var note = r.note || r.signal || "";
      return '<div class="' + cls + '">'
        + '<span class="rung-icon">' + icon + "</span>"
        + '<div class="rung-body">'
        + '<div class="rung-top"><span class="rung-label">' + escapeHtml(r.label) + '</span><span class="rung-bits">' + escapeHtml(bitsLabel) + "</span></div>"
        + (note ? '<div class="rung-note">' + escapeHtml(note) + "</div>" : "")
        + (r.date ? '<div class="rung-date">' + escapeHtml(r.date) + "</div>" : "")
        + "</div></div>";
    }).join("");
  }

  function renderFaultToleranceLadder(ec) {
    var rungs = (ec && ec.rungs) ? ec.rungs.slice().reverse() : [];
    $("faultToleranceLadder").innerHTML = rungs.map(function (r) {
      var cls = "rung";
      var icon = "\u25CB";
      if (r.status === "achieved") { cls += " rung-achieved"; icon = "\u2713"; }
      else if (r.status === "partial") { cls += " rung-partial"; icon = "\u25D0"; }
      var safeSrc = safeUrl(r.source);
      var src = safeSrc ? ' &middot; <a href="' + escapeHtml(safeSrc) + '" target="_blank" rel="noopener">source</a>' : "";
      return '<div class="' + cls + '">'
        + '<span class="rung-icon">' + icon + "</span>"
        + '<div class="rung-body">'
        + '<div class="rung-top"><span class="rung-label">' + escapeHtml(r.label) + "</span></div>"
        + '<div class="rung-note">' + escapeHtml(r.evidence || r.criterion || "") + "</div>"
        + '<div class="rung-date">' + escapeHtml(r.date || "Not yet achieved") + src + "</div>"
        + "</div></div>";
    }).join("");
  }

  // 6. Evidentiary-Tiered AI & Classical Cryptanalysis Register
  function _curatedProofIds(curated) {
    var seen = {};
    (curated || []).forEach(function (e) {
      var urls = [e.source || ""];
      (e.evidence_links || []).forEach(function (l) { if (l && l.url) urls.push(l.url); });
      urls.forEach(function (u) {
        var m = String(u).match(/\/(?:api\/)?proof\/(\d+)(?:\/bundle)?\b/i);
        if (m) seen[m[1]] = true;
      });
      var lm = String(e.label || "").match(/proof\s+#(\d+)\b/i);
      if (lm) seen[lm[1]] = true;
    });
    return seen;
  }

  function _ecdlpEventToEntry(ev) {
    var scopeNote = ev.production_canary
      ? "Production pairing canary above ecdlp.live's Production Use Line."
      : "Scaled-down pairing-friendly ladder rung below ecdlp.live's Production Use Line (not a deployed primitive).";
    var specs = [];
    if (ev.embedding_degree) specs.push("k=" + ev.embedding_degree);
    if (ev.r_bits) specs.push(ev.r_bits + "-bit r");
    if (ev.target_field_bits && ev.target_field) specs.push(ev.target_field_bits + "-bit " + ev.target_field);
    if (ev.security_bits) specs.push("~2^" + ev.security_bits + " ladder security");
    var flags = (ev.event_types || []).join(", ");
    var timing = [];
    if (ev.elapsed) timing.push("elapsed " + ev.elapsed);
    if (ev.self_reported_compute) timing.push("self-reported compute " + ev.self_reported_compute);
    var desc = scopeNote + " "
      + ev.curve_name + (specs.length ? " (" + specs.join(", ") + ")" : "")
      + " verified proof #" + (ev.proof_id || "—")
      + (ev.handle ? " by " + ev.handle : "")
      + (timing.length ? " (" + timing.join("; ") + ")" : "")
      + (ev.drand_round ? " against drand round #" + ev.drand_round : "")
      + ". Automated ecdlp.live pairing-ladder feed (" + (flags || "record") + "); key recovery is site-verified, any claimed method is unreviewed. Does not trigger an automated alert-level change.";
    var links = [];
    if (ev.bundle_url) links.push({ label: "Proof #" + (ev.proof_id || "") + " bundle", url: ev.bundle_url });
    if (ev.curve_url) links.push({ label: ev.curve_name + " curve page", url: ev.curve_url });
    if (ev.feed_url) links.push({ label: "ecdlp.live Atom feed", url: ev.feed_url });
    return {
      id: "ecdlp-auto-" + (ev.proof_id || ev.entry_id || ev.curve_id),
      date: ev.date || "",
      label: "ecdlp.live " + ev.curve_name + " pairing-ladder " + (ev.production_canary ? "production canary" : "record") + " solved (proof #" + (ev.proof_id || "—") + ")",
      evidence_tier: "ecdlp_feed",
      source: ev.proof_url || ev.curve_url,
      evidence_links: links,
      note: desc,
      primitives: [
        ev.curve_name + (ev.production_canary ? " (production canary)" : " (ladder rung)"),
        "Pairing-Friendly Curves",
        "Auto-collected"
      ]
    };
  }

  function renderAiRegister(factoring, ecdlpPairings) {
    var curated = (factoring.ai_cryptanalysis || []).slice();
    var coveredProofs = _curatedProofIds(curated);
    var autoEntries = ((ecdlpPairings && ecdlpPairings.events) || [])
      .filter(function (ev) {
        return !(ev && ev.proof_id !== null && ev.proof_id !== undefined && coveredProofs[String(ev.proof_id)]);
      })
      .map(_ecdlpEventToEntry);

    var entries = curated.concat(autoEntries).sort(function (a, b) {
      return String(b.date || "").localeCompare(String(a.date || ""));
    });

    var filters = [
      { id: "all", label: "All (" + entries.length + ")" },
      { id: "tier1", label: "Tier 1 · Official / Confirmed" },
      { id: "tier2", label: "Tier 2 · Industry" },
      { id: "tier3", label: "Tier 3 · Preprint / Feed" },
      { id: "tier4", label: "Tier 4 · Commentary" }
    ];

    var active = "all";
    var filterEl = $("aiTierFilters");
    var gridEl = $("aiRegisterGrid");

    function draw() {
      filterEl.innerHTML = filters.map(function (f) {
        return '<button type="button" class="filter-pill' + (active === f.id ? " active" : "") + '" data-filter="' + f.id + '">' + escapeHtml(f.label) + "</button>";
      }).join("");
      filterEl.querySelectorAll("button").forEach(function (btn) {
        btn.onclick = function () { active = btn.getAttribute("data-filter"); draw(); };
      });

      var shown = entries.filter(function (e) {
        if (active === "all") return true;
        return tierMeta(e.evidence_tier).group === active;
      });

      gridEl.innerHTML = shown.map(function (e) {
        var tm = tierMeta(e.evidence_tier);
        var titleHtml = linkOrText(e.label, e.source);
        var prims = (e.primitives || []).map(function (p) {
          return '<span class="prim-tag">' + escapeHtml(p) + "</span>";
        }).join("");
        var evLinks = (e.evidence_links || []).map(function (l) {
          var safe = l && safeUrl(l.url);
          if (!safe) return "";
          return '<a class="ai-evidence-link" href="' + escapeHtml(safe) + '" target="_blank" rel="noopener">' + escapeHtml(l.label || safe) + "</a>";
        }).filter(Boolean).join("");
        return '<div class="ai-entry-card">'
          + '<div class="ai-entry-top"><span class="tier-badge badge-' + tm.cls + '">' + escapeHtml(tm.label) + '</span><span class="ai-entry-date">' + escapeHtml(e.date || "") + "</span></div>"
          + '<div class="ai-entry-title">' + titleHtml + "</div>"
          + '<div class="ai-entry-desc">' + escapeHtml(e.note || e.method || "") + "</div>"
          + (evLinks ? '<div class="ai-entry-links">' + evLinks + "</div>" : "")
          + (prims ? '<div class="ai-entry-tags">' + prims + "</div>" : "")
          + "</div>";
      }).join("");
    }
    draw();
  }

  // 7. 3-Chain Migration Race (Solana vs Ethereum vs Bitcoin)
  function renderMigrationRace(blockchain, qday) {
    var el = $("migrationRace");
    var chains = (blockchain.chains || []).filter(function (c) { return c.race; });
    if (!chains.length) { el.innerHTML = ""; return; }

    var nowD = new Date();
    var now = nowD.getFullYear() + nowD.getMonth() / 12;
    var est = (qday && qday.estimate) || {};
    var base = qday && qday.metadata && qday.metadata.last_updated ? ymToYear(qday.metadata.last_updated.slice(0, 7)) : now;
    var qLow = base + (est.low_years || 4);
    var qHigh = base + (est.high_years || 8);
    var aiTarget = (qday && qday.post_ai_horizon && qday.post_ai_horizon.target_decimal_year) || 2031.0;
    var aiLabel = (qday && qday.post_ai_horizon && qday.post_ai_horizon.target_date) || "2030-12-31";

    var out = '<div class="race-window-banner">'
      + '<span><strong>Quantum Hardware Window:</strong> ' + qLow.toFixed(1) + "\u2013" + qHigh.toFixed(1) + "</span>"
      + '<span><strong>Post-AI / EO 14412 Benchmark:</strong> End of 2030 (' + escapeHtml(aiLabel) + ")</span>"
      + "</div><div class=\"race-grid\">";

    chains.forEach(function (chain) {
      var r = chain.race;
      var t = r.migration_target || {};
      var gapHtml = "";

      if (!t.date && r.projection) {
        var pr = r.projection;
        var projected = now + (pr.best_case_activation_years || 0) + (pr.protection_lag_years || 0);
        var missAi = projected - aiTarget;
        var intoQ = projected - qLow;
        var isPastDue = projected > aiTarget;
        gapHtml = '<div class="race-gap ' + (isPastDue ? "race-gap-late" : "race-gap-tight") + '">'
          + '<span class="race-gap-value">' + (isPastDue ? "Past due" : "At risk") + "</span>"
          + '<span class="race-gap-label">No target. Best-case protection lands ' + projected.toFixed(1)
          + " (" + missAi.toFixed(1) + " yr past end-2030 benchmark; "
          + (intoQ >= 0 ? intoQ.toFixed(1) + " yr into Q-Day window" : (-intoQ).toFixed(1) + " yr before Q-Day window")
          + ")</span></div>"
          + '<div class="race-basis">' + escapeHtml(pr.basis) + "</div>";
      } else if (t.date) {
        var ty = ymToYear(t.date);
        var marginQ = qLow - ty;
        var marginAi = aiTarget - ty;
        var cls = (marginAi >= 0 && marginQ >= 0) ? "race-gap-ok" : (qHigh >= ty ? "race-gap-tight" : "race-gap-late");
        var lbl = (marginAi >= 0 ? marginAi.toFixed(1) + " yr before end-2030 benchmark" : (-marginAi).toFixed(1) + " yr past end-2030")
          + " · " + (marginQ >= 0 ? marginQ.toFixed(1) + " yr before Q-Day opens" : (-marginQ).toFixed(1) + " yr into Q-Day window");
        gapHtml = '<div class="race-gap ' + cls + '"><span class="race-gap-value">Target ' + escapeHtml(t.date) + '</span><span class="race-gap-label">' + lbl + "</span></div>";
      }

      out += '<div class="race-card"><div class="chain-header"><div><span class="chain-name">' + escapeHtml(chain.name)
        + '</span><span class="chain-ticker">' + escapeHtml(chain.ticker) + "</span></div>" + statusBadge(chain.status) + "</div>"
        + gapHtml
        + '<div class="race-basis">' + escapeHtml(t.basis || "") + "</div>"
        + '<h4 class="race-h">Checkpoints</h4><ul class="race-list">';

      (r.checkpoints || []).forEach(function (cp) {
        var st = cp.status === "done" ? "done" : (ymToYear(cp.due) && ymToYear(cp.due) < now ? "overdue" : "pending");
        var lbl = linkOrText(cp.label, cp.source);
        out += '<li class="race-cp"><span class="race-pill race-pill-' + st + '">' + st + "</span>"
          + '<div><div class="race-cp-label">' + lbl + ' <span class="race-due">due ' + escapeHtml(cp.due) + "</span></div>"
          + '<div class="race-cp-ev">' + escapeHtml(cp.evidence) + "</div></div></li>";
      });

      out += '</ul><h4 class="race-h">Governance &amp; Exposure Flags</h4><ul class="race-list">';
      (r.governance_flags || []).forEach(function (f) {
        out += '<li class="race-cp"><span class="race-pill race-flag-' + escapeHtml(f.state) + '">' + escapeHtml(f.state) + "</span>"
          + '<div><div class="race-cp-label">' + escapeHtml(f.label) + '</div><div class="race-cp-ev">' + escapeHtml(f.detail) + "</div></div></li>";
      });
      out += "</ul></div>";
    });
    out += "</div>";
    el.innerHTML = out;
  }

  // 8. PQC Adoption & Crypto-Agility Matrix (with category filters)
  function renderPqcTable(adoption) {
    var rows = adoption.deployments || [];
    var cats = ["all"].concat(adoption.categories || ["browser", "messaging", "cloud", "os"]);
    var active = "all";
    var filterEl = $("pqcCategoryFilters");
    var bodyEl = $("pqcTableBody");

    function draw() {
      filterEl.innerHTML = cats.map(function (c) {
        var lbl = c === "all" ? "All (" + rows.length + ")" : c.toUpperCase();
        return '<button type="button" class="filter-pill' + (active === c ? " active" : "") + '" data-cat="' + c + '">' + escapeHtml(lbl) + "</button>";
      }).join("");
      filterEl.querySelectorAll("button").forEach(function (btn) {
        btn.onclick = function () { active = btn.getAttribute("data-cat"); draw(); };
      });

      var shown = rows.filter(function (r) { return active === "all" || r.category === active; });
      bodyEl.innerHTML = shown.map(function (r) {
        var entityHtml = linkOrText(r.entity, r.source);
        return "<tr>"
          + '<td><span class="pqc-entity">' + entityHtml + '</span><span class="pqc-note">' + escapeHtml(r.note || "") + "</span></td>"
          + '<td style="text-transform:capitalize;color:var(--text-muted);">' + escapeHtml(r.category) + "</td>"
          + "<td>" + statusBadge(r.status) + "</td>"
          + "<td>" + escapeHtml(r.deployment_mode || r.standard || "—") + "</td>"
          + '<td style="color:var(--text-muted);">' + escapeHtml(r.crypto_agility || "—") + "</td>"
          + '<td style="font-family:var(--mono);color:var(--text-muted);">' + escapeHtml(r.date || "—") + "</td>"
          + "</tr>";
      }).join("");
    }
    draw();
  }

  // 9. Blockchain 8-Chain Readiness Grid
  function renderBlockchain(blockchain) {
    var chains = blockchain.chains || [];
    $("blockchainGrid").innerHTML = chains.map(function (c) {
      return '<div class="chain-card">'
        + '<div class="chain-header"><div><span class="chain-name">' + escapeHtml(c.name) + '</span><span class="chain-ticker">' + escapeHtml(c.ticker) + "</span></div>" + statusBadge(c.status) + "</div>"
        + '<div class="chain-detail">' + escapeHtml(c.detail || "") + "</div>"
        + '<div class="chain-exposure"><strong>Exposure:</strong> ' + escapeHtml(c.exposure || "") + "</div>"
        + "</div>";
    }).join("");
  }

  // 10. Policy Mandates & Insurance Signals
  function renderPolicyAndInsurance(policy, insurance) {
    var pHtml = '<h4 class="subsection-title">Government Mandates &amp; Advisories</h4>';
    var mandates = (policy && policy.mandates) || [];
    mandates.forEach(function (m) {
      var badge = m.enforceable ? '<span class="status-badge badge-ORANGE">Enforceable Mandate</span>' : '<span class="status-badge badge-CYAN">Federal Advisory</span>';
      var title = linkOrText(m.instrument, m.source);
      pHtml += '<div class="mandate-item"><div class="mandate-head"><span class="mandate-title">' + title + "</span>" + badge + "</div>"
        + '<div style="font-size:0.78rem;color:var(--text-muted);">' + escapeHtml(m.jurisdiction) + " &middot; " + escapeHtml(m.date) + "</div>"
        + (m.summary ? '<p style="font-size:0.8rem;color:var(--text-muted);margin-top:6px;">' + escapeHtml(m.summary) + "</p>" : "");
      if (m.enforcement_deadlines && m.enforcement_deadlines.length) {
        pHtml += '<ul class="deadline-list">' + m.enforcement_deadlines.map(function (d) {
          return '<li><span class="deadline-date">' + escapeHtml(d.deadline) + "</span>" + escapeHtml(d.scope) + "</li>";
        }).join("") + "</ul>";
      }
      pHtml += "</div>";
    });
    $("policyCard").innerHTML = pHtml;

    var ins = insurance || {};
    var iBadge = ins.status === "no_requirements" ? '<span class="status-badge badge-GREEN">No Requirements Yet</span>' : '<span class="status-badge badge-ORANGE">Active Signal</span>';
    var iHtml = '<div class="mandate-head"><h4 class="subsection-title" style="margin-bottom:0;">Cyber Insurance Watch</h4>' + iBadge + "</div>"
      + '<p style="font-size:0.82rem;color:var(--text-muted);margin-top:8px;">' + escapeHtml(ins.status_label || "No carrier requirements detected") + ". Cyber carrier PQC underwriting requirements are an ORANGE Policy trigger.</p>"
      + '<ul class="watch-bullets">' + (ins.watch_items || []).map(function (w) { return "<li>" + escapeHtml(w) + "</li>"; }).join("") + "</ul>"
      + '<div class="telemetry-foot">Last reviewed: ' + escapeHtml((ins.metadata && ins.metadata.last_updated) || "—") + "</div>";
    $("insuranceCard").innerHTML = iHtml;
  }

  // 11. Hardware Chart
  function renderHardwareChart(hardware) {
    var ms = (hardware && hardware.milestones) || [];
    var physical = ms.filter(function (m) { return m.physical_qubits; }).map(function (m) {
      return { x: ymToYear(m.date), y: m.physical_qubits, label: m.vendor + " — " + m.event };
    });
    var logical = ms.filter(function (m) { return m.logical_qubits; }).map(function (m) {
      return { x: ymToYear(m.date), y: m.logical_qubits, label: m.vendor + " — " + m.event };
    });

    new Chart($("hardwareChart").getContext("2d"), {
      type: "scatter",
      data: {
        datasets: [
          { label: "Physical Qubits", data: physical, backgroundColor: "#38bdf8", pointRadius: 5 },
          { label: "Logical Qubits (Error-Corrected)", data: logical, backgroundColor: "#22c55e", pointRadius: 7, pointStyle: "rectRot" }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { type: "linear", ticks: { color: "#94a3b8", callback: function (v) { return Math.round(v); } }, grid: { color: "rgba(36,52,79,0.4)" } },
          y: { type: "logarithmic", ticks: { color: "#94a3b8" }, grid: { color: "rgba(36,52,79,0.4)" }, title: { display: true, text: "Qubit count (log scale)", color: "#94a3b8" } }
        },
        plugins: {
          legend: { labels: { color: "#cbd5e1" } },
          tooltip: { callbacks: { label: function (ctx) { return ctx.raw.label + " (" + ctx.raw.y + ")"; } } }
        }
      }
    });
  }

  // 12. Vendor & Gov Roadmaps (from data/roadmaps/commitments.json)
  function renderRoadmaps(roadmaps) {
    var list = (roadmaps && roadmaps.commitments) || [];
    $("roadmapTargets").innerHTML = list.map(function (c) {
      var yr = c.target_year ? String(c.target_year) : "Undated";
      return '<div class="roadmap-chip">'
        + '<div class="roadmap-chip-top"><span class="roadmap-entity">' + escapeHtml(c.entity) + '</span><span class="roadmap-year">' + escapeHtml(yr) + "</span></div>"
        + '<div style="color:#cbd5e1;font-size:0.8rem;">' + escapeHtml(c.commitment) + "</div>"
        + '<div style="color:var(--text-dim);font-size:0.73rem;margin-top:4px;">' + escapeHtml(c.program || "") + " &middot; " + escapeHtml(c.status || "") + "</div>"
        + "</div>";
    }).join("");
  }

  // 13. DiVincenzo Scorecard
  function renderDiVincenzo(dv) {
    if (!dv || !dv.vendors) return;
    var core = (dv.criteria && dv.criteria.core) || [];
    var net = (dv.criteria && dv.criteria.networking) || [];
    var allCrit = core.concat(net);
    var levels = dv.status_levels || {};

    var html = '<table class="dv-table"><thead><tr><th>Vendor / Platform</th>';
    allCrit.forEach(function (c) { html += '<th title="' + escapeHtml(c.name) + '">' + escapeHtml(c.id) + "</th>"; });
    html += "<th>Core Score</th></tr></thead><tbody>";

    var scoreMap = { not_demonstrated: 0, partial: 1, demonstrated: 2, scalable: 3 };
    dv.vendors.forEach(function (v) {
      var coreScore = core.reduce(function (acc, c) {
        var st = v.assessments && v.assessments[c.id] ? v.assessments[c.id].status : "not_demonstrated";
        return acc + (scoreMap[st] || 0);
      }, 0);
      html += '<tr><td><strong>' + escapeHtml(v.name) + '</strong><br><span style="font-size:0.74rem;color:var(--text-muted);">' + escapeHtml(v.platform || "") + "</span></td>";
      allCrit.forEach(function (c) {
        var a = v.assessments && v.assessments[c.id];
        var st = (a && a.status) || "not_demonstrated";
        var col = (levels[st] && levels[st].color) || "#64748b";
        var tip = (a && a.metric ? a.metric + " — " : "") + ((a && a.evidence) || st);
        html += '<td title="' + escapeHtml(tip) + '"><span class="dv-dot" style="background:' + escapeHtml(col) + ';"></span></td>';
      });
      html += '<td style="font-family:var(--mono);font-weight:700;">' + coreScore + "/" + (core.length * 3) + "</td></tr>";
    });
    html += "</tbody></table>";
    $("dvScorecard").innerHTML = html;

    $("dvLegend").innerHTML = Object.keys(levels).map(function (k) {
      return '<span class="dv-legend-item"><span class="dv-dot" style="background:' + escapeHtml(levels[k].color) + ';"></span>' + escapeHtml(levels[k].label) + "</span>";
    }).join("");
  }

  // 14. Milestone Timeline
  function renderMilestoneTimeline(timeline) {
    var ms = ((timeline && timeline.milestones) || []).slice().reverse();
    var el = $("milestoneTimeline");
    var btn = $("milestoneToggle");

    function draw(all) {
      var slice = all ? ms : ms.slice(0, 8);
      el.innerHTML = slice.map(function (m) {
        return '<div class="triggered-item milestone-item">'
          + '<span class="triggered-date">' + escapeHtml(m.date) + "</span>"
          + '<span class="level-badge badge-NEUTRAL">' + escapeHtml(m.category) + "</span>"
          + '<div class="triggered-event"><strong>' + escapeHtml(m.event) + '</strong><span class="triggered-meta">' + escapeHtml(m.significance || "") + "</span></div>"
          + "</div>";
      }).join("");
    }
    var expanded = false;
    draw(false);
    if (ms.length > 8) {
      btn.hidden = false;
      btn.textContent = "Show all " + ms.length + " milestones";
      btn.onclick = function () {
        expanded = !expanded;
        draw(expanded);
        btn.setAttribute("aria-expanded", String(expanded));
        btn.textContent = expanded ? "Show fewer" : "Show all " + ms.length + " milestones";
      };
    }
  }

  // 15. Context Signals: Funding, arXiv, GitHub PQC
  function renderFundingChart(funding) {
    var annual = (funding && funding.annual) || [];
    var years = annual.map(function (a) { return a.year; });
    var regions = [
      { key: "china", label: "China", color: "#ef4444" },
      { key: "us", label: "US", color: "#38bdf8" },
      { key: "eu", label: "EU", color: "#22c55e" },
      { key: "uk", label: "UK", color: "#a78bfa" },
      { key: "japan", label: "Japan", color: "#f97316" },
      { key: "other", label: "Other", color: "#64748b" }
    ];
    new Chart($("fundingChart").getContext("2d"), {
      type: "bar",
      data: {
        labels: years,
        datasets: regions.map(function (r) {
          return { label: r.label, data: annual.map(function (a) { return a[r.key] || 0; }), backgroundColor: r.color };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { stacked: true, ticks: { color: "#94a3b8" }, grid: { display: false } },
          y: { stacked: true, ticks: { color: "#94a3b8" }, grid: { color: "rgba(36,52,79,0.4)" } }
        },
        plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } }
      }
    });
    var cum = annual.reduce(function (s, a) { return s + (a.total || 0); }, 0);
    $("fundingNote").textContent = "Cumulative tracked series: $" + cum.toFixed(1) + "B across " + years.length + " years.";
  }

  function renderArxivChart(arxiv) {
    if (!arxiv || !arxiv.categories) return;
    var cats = arxiv.categories;
    var first = cats[Object.keys(cats)[0]];
    var labels = first ? first.monthly.map(function (m) { return m.date; }) : [];
    var colors = { shor_implementation: "#f97316", pqc_deployment: "#38bdf8", error_correction: "#22c55e" };

    new Chart($("arxivChart").getContext("2d"), {
      type: "line",
      data: {
        labels: labels,
        datasets: Object.keys(cats).map(function (k) {
          return {
            label: cats[k].label,
            data: cats[k].monthly.map(function (m) { return m.count; }),
            borderColor: colors[k] || "#94a3b8",
            tension: 0.25,
            pointRadius: 0,
            borderWidth: 2
          };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { ticks: { color: "#94a3b8", maxTicksLimit: 6 }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(36,52,79,0.4)" } }
        },
        plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } }
      }
    });
  }

  function renderGithubPqcChart(gh) {
    if (!gh) return;
    var monthly = gh.monthly_activity || [];
    new Chart($("githubPqcChart").getContext("2d"), {
      type: "bar",
      data: {
        labels: monthly.map(function (m) { return m.date; }),
        datasets: [{
          label: "New PQC repos / mo",
          data: monthly.map(function (m) { return m.new_repos || 0; }),
          backgroundColor: "rgba(129, 140, 248, 0.75)"
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { ticks: { color: "#94a3b8", maxTicksLimit: 6 }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(36,52,79,0.4)" } }
        },
        plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } }
      }
    });

    var repos = gh.repos || [];
    var totalRepos = gh.topic_stats ? gh.topic_stats.total_repos : 0;
    var strip = '<div class="repo-mini-row"><span>topic:post-quantum-cryptography</span><span>' + escapeHtml(totalRepos) + " repos</span></div>";
    repos.forEach(function (r) {
      strip += '<div class="repo-mini-row"><span>' + escapeHtml(r.name) + "</span><span>\u2605 " + escapeHtml(r.stars) + "</span></div>";
    });
    $("githubRepoStrip").innerHTML = strip;
  }

  // 16. Fixed Mosca's Theorem Calculator (PR #1 math fix + dual presets)
  function initMosca(qday) {
    var hwMid = Math.max(1, Math.round((qday && qday.estimate && qday.estimate.midpoint_years) || 6));
    var postAiYr = Math.max(1, ((qday && qday.post_ai_horizon && qday.post_ai_horizon.target_year) || 2030) - new Date().getFullYear());
    var threatSlider = $("threatSlider");
    var shelfSlider = $("shelfLifeSlider");
    var migrationSlider = $("migrationSlider");
    var btnHw = $("presetHardware");
    var btnAi = $("presetPostAi");

    btnHw.textContent = "Hardware Q-Day (" + hwMid + " yr)";
    btnAi.textContent = "Post-AI / EO 14412 (" + postAiYr + " yr)";
    threatSlider.value = hwMid;
    btnHw.classList.add("active");

    function updateMosca() {
      var shelf = parseInt(shelfSlider.value, 10);
      var migration = parseInt(migrationSlider.value, 10);
      var threat = parseInt(threatSlider.value, 10);

      $("shelfLifeValue").textContent = shelf;
      $("migrationValue").textContent = migration;
      $("threatValue").textContent = threat;

      var need = shelf + migration;
      var resultEl = $("moscaResult");
      var textEl = $("moscaResultText");
      resultEl.className = "mosca-result";

      // PR #1 fix: deadline to begin is Z - X - Y, so shortfall is always (X + Y) - Z
      if (need > threat) {
        var over = need - threat;
        resultEl.classList.add("mosca-result-danger");
        textEl.textContent = "\u26A0\uFE0F You should have started " + over + " year" + (over !== 1 ? "s" : "") + " ago (X + Y = " + need + " yr vs Z = " + threat + " yr)";
      } else if (need === threat) {
        resultEl.classList.add("mosca-result-warning");
        textEl.textContent = "\u26A0 You need to start immediately (zero margin: X + Y = Z = " + threat + " yr)";
      } else {
        var margin = threat - need;
        resultEl.classList.add("mosca-result-safe");
        textEl.textContent = "\u2705 You have " + margin + " year" + (margin !== 1 ? "s" : "") + " of margin before migration must begin";
      }

      var maxYears = Math.max(need, threat, 1);
      var pxPerYear = 100 / maxYears;
      $("moscaBarShelf").style.width = (shelf * pxPerYear) + "%";
      $("moscaBarMigration").style.left = (shelf * pxPerYear) + "%";
      $("moscaBarMigration").style.width = (migration * pxPerYear) + "%";
      $("moscaBarThreat").style.left = Math.min(threat * pxPerYear, 99) + "%";
    }

    btnHw.onclick = function () {
      threatSlider.value = hwMid;
      btnHw.classList.add("active");
      btnAi.classList.remove("active");
      updateMosca();
    };
    btnAi.onclick = function () {
      threatSlider.value = postAiYr;
      btnAi.classList.add("active");
      btnHw.classList.remove("active");
      updateMosca();
    };

    shelfSlider.addEventListener("input", updateMosca);
    migrationSlider.addEventListener("input", updateMosca);
    threatSlider.addEventListener("input", function () {
      btnHw.classList.remove("active");
      btnAi.classList.remove("active");
      updateMosca();
    });
    updateMosca();
  }
})();
