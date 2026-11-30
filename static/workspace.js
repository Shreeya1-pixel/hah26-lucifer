/* FollowThrough intelligent workspace — dashboard views.
   Every button calls a real backend endpoint; no metric here is hard-coded. */
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => escapeHtml(s == null ? "" : String(s));
  let roster = [];
  let convId = null;
  let builderKind = "presentation";
  let emailSel = null;

  Object.assign(TITLES, {
    "ws-overview": ["Overview", "Live metrics across meetings, Slack and the builders."],
    "ws-slack": ["Slack conversations", "Brainstorm, assign, review and approve — simulated or real Slack."],
    "ws-tasks": ["Tasks", "One task table for meetings, Slack and the builders."],
    "ws-exec": ["AI execution centre", "Who or what executes each task, and why."],
    "ws-builders": ["Builders", "Same execution tools as Slack — a form instead of a message."],
    "ws-artifacts": ["Artifacts", "Every generated deliverable, versioned, with preview and approval."],
    "ws-email": ["Email drafts", "Preview, edit, approve — sending always needs explicit confirmation."],
    "ws-ml": ["ML analytics", "Held-out evaluation of the local intent classifier."],
    "ws-llm": ["API usage", "Actual LLM calls, tokens and estimated cost."],
  });

  const loaders = {
    "ws-overview": loadOverview,
    "ws-slack": loadSlack,
    "ws-tasks": loadTasks,
    "ws-exec": loadExec,
    "ws-builders": loadBuilders,
    "ws-artifacts": loadArtifacts,
    "ws-email": loadEmails,
    "ws-ml": loadMl,
    "ws-llm": loadLlm,
  };
  document.querySelectorAll(".nav button").forEach((b) =>
    b.addEventListener("click", () => loaders[b.dataset.view] && loaders[b.dataset.view]().catch((e) => term(e.message, "err")))
  );

  function personOptions(sel, def) {
    sel.innerHTML = roster.map((m) => `<option ${m.name === def ? "selected" : ""}>${esc(m.name)}</option>`).join("");
  }
  async function ensureRoster() {
    if (roster.length) return;
    roster = (await api("/api/members")).members;
    personOptions($("wsPersona"), "Noah");
    personOptions($("wsActor"), "Noah");
    personOptions($("eActor"), "Noah");
    personOptions($("bOwner"), "Neelima");
  }
  const fmtDate = (iso) => (iso ? new Date(iso.endsWith("Z") ? iso : iso + "Z").toLocaleString([], { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
  const bars = (obj) => {
    const entries = Object.entries(obj || {});
    const max = Math.max(1, ...entries.map(([, v]) => v));
    return entries.length
      ? entries.map(([k, v]) => `<div class="ws-bar"><span>${esc(k)}</span><i style="width:${(v / max) * 100}%"></i><b>${v}</b></div>`).join("")
      : '<div class="empty">None yet.</div>';
  };

  // ---------------- Overview + demo ----------------
  async function loadOverview() {
    const o = await api("/api/intel/overview");
    const t = (label, val) => `<div class="ws-tile"><strong>${esc(val)}</strong><span>${esc(label)}</span></div>`;
    $("wsTiles").innerHTML = [
      t("Tasks detected", o.tasks_detected),
      t("From Slack", o.tasks_from_slack),
      t("Executed locally", o.tasks_executed_locally),
      t("Needed AI enrichment", o.tasks_with_ai_enrichment),
      t("Awaiting review", o.awaiting_review),
      t("Awaiting clarification", o.awaiting_clarification),
      t("Completed", o.completed),
      t("Overdue", o.overdue),
      t("Artifacts", o.artifacts),
      t("Avg classifier confidence", o.avg_classifier_confidence == null ? "—" : (o.avg_classifier_confidence * 100).toFixed(0) + "%"),
      t("LLM API calls", o.llm.api_calls),
      t("LLM tokens", o.llm.total_tokens),
      t("Est. LLM cost (USD)", o.llm.estimated_cost_usd.toFixed(4)),
      t("LLM mode", o.llm.mode),
    ].join("");
    $("wsByStatus").innerHTML = bars(o.by_status);
    $("wsByMode").innerHTML = bars(o.by_mode) + "<hr/>" + bars(o.templates_used);
  }
  async function runDemo(full) {
    $("wsDemoOut").textContent = "Running… (real generation, takes a few seconds)";
    const r = await api("/api/demo/ecoloop", { method: "POST", body: JSON.stringify({ full }) });
    convId = r.conversation_id;
    $("wsDemoOut").innerHTML =
      `Done · ${r.tasks.length} tasks · ${r.artifacts.length} artifact versions · <strong>LLM API calls during demo: ${r.llm.api_calls_during_demo}</strong> · tokens ${r.llm.tokens}. ` +
      `<a href="#" id="wsGoThread">Open the conversation →</a>`;
    $("wsGoThread").onclick = (e) => { e.preventDefault(); showView("ws-slack"); loadSlack(); };
    term(`EcoLoop demo: ${r.steps.length} steps, LLM calls ${r.llm.api_calls_during_demo}`, "ok");
    loadOverview();
  }
  $("wsDemoFull").onclick = () => runDemo(true).catch((e) => ($("wsDemoOut").textContent = e.message));
  $("wsDemoBasic").onclick = () => runDemo(false).catch((e) => ($("wsDemoOut").textContent = e.message));
  $("wsDemoReset").onclick = async () => {
    if (!confirm("Delete demo-flagged data only? Real meetings/tasks are kept.")) return;
    const r = await api("/api/demo/reset", { method: "POST" });
    $("wsDemoOut").textContent = "Reset: " + JSON.stringify(r.deleted);
    convId = null;
    loadOverview();
  };

  // ---------------- Slack (simulated) ----------------
  async function loadSlack() {
    await ensureRoster();
    const convs = await api("/api/conversations");
    if (!convId && convs.length) convId = convs[0].id;
    $("wsConvSelect").innerHTML = convs.length
      ? convs.map((c) => `<option value="${c.id}" ${c.id === convId ? "selected" : ""}>${esc(c.channel_name)}${c.simulated ? " (sim)" : ""}${c.is_demo ? " · demo" : ""}</option>`).join("")
      : '<option value="">#sim-team (new)</option>';
    if (convId) renderConversation(await api(`/api/conversations/${convId}`));
    else { $("wsThread").innerHTML = '<div class="empty">No conversation yet — send a message or run the demo.</div>'; $("wsContext").innerHTML = ""; }
  }
  $("wsConvSelect").onchange = () => { convId = Number($("wsConvSelect").value) || null; loadSlack(); };
  $("wsRefreshConv").onclick = () => loadSlack();

  function renderBlocks(blocks) {
    return (blocks || []).map((b) => {
      if (b.type === "section" || b.type === "header") return `<div class="ws-block-section">${mrkdwn(b.text.text)}</div>`;
      if (b.type === "context") return `<div class="ws-block-context">${b.elements.map((e) => mrkdwn(e.text)).join(" ")}</div>`;
      if (b.type === "actions")
        return `<div class="ws-block-actions">${b.elements.map((e) =>
          `<button type="button" class="${e.style === "primary" ? "accent" : "secondary"}" data-action="${esc(e.action_id)}" data-value="${esc(e.value)}" data-url="${esc(e.url || "")}">${esc(e.text.text)}</button>`).join("")}</div>`;
      return "";
    }).join("");
  }
  function mrkdwn(t) {
    return esc(t).replace(/\*([^*\n]+)\*/g, "<strong>$1</strong>").replace(/(^|\s)_([^_\n]+)_/g, "$1<em>$2</em>").replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
  }
  function renderConversation(c) {
    convId = c.id;
    $("wsThread").innerHTML = c.messages.map((m) => {
      const ann = !m.is_bot && m.intent ? `<small>${esc(m.intent)} ${(m.intent_confidence * 100).toFixed(0)}%${m.nlp && m.nlp.commitment !== "confirmed" ? " · " + esc(m.nlp.commitment) : ""}</small>` : `<small>${esc(m.delivery)}</small>`;
      const body = m.is_bot && m.blocks.length ? renderBlocks(m.blocks) : `<div class="ws-text">${esc(m.text)}</div>`;
      return `<div class="ws-msg ${m.is_bot ? "bot" : ""}"><div class="ws-av">${esc((m.user_name || "?").slice(0, 2))}</div><div><div class="ws-who">${esc(m.user_name)}${ann}</div>${body}</div></div>`;
    }).join("") || '<div class="empty">No messages yet.</div>';
    $("wsThread").scrollTop = $("wsThread").scrollHeight;
    const f = c.project.fields || {};
    const show = ["name", "tagline", "audience", "problem", "solution", "features", "benefits", "brand_colors", "timeline", "metrics", "contact_email"];
    const rows = show.filter((k) => f[k] && (!Array.isArray(f[k]) || f[k].length)).map((k) => {
      const v = Array.isArray(f[k]) ? f[k].map((x) => (typeof x === "object" ? `${x.milestone} — ${x.when}` : x)).join(", ") : f[k];
      const src = (c.project.provenance || {})[k];
      return `<dt>${esc(k)}</dt><dd>${esc(v)}${src && src.user ? ` <span class="meta">— ${esc(src.user)}</span>` : ""}</dd>`;
    }).join("");
    const props = (f.proposals || []).map((p) => `<li>${esc(p.value)} <span class="meta">(${esc(p.by)}, ${esc(p.status)})</span></li>`).join("");
    $("wsContext").innerHTML = `<p class="meta">Project #${c.project.id} · context v${c.project.version}</p><dl class="ws-ctx">${rows || "<dd>No confirmed facts yet.</dd>"}</dl>` +
      (props ? `<h4>Proposals (not decided)</h4><ul>${props}</ul>` : "") +
      `<h4>Tasks</h4>${c.tasks.map((t) => `<div class="ws-card">#${t.id} ${esc(t.title)}<br/><span class="mode-${esc(t.execution_mode)}">${esc(t.execution_mode)}</span> · ${esc(t.owner_name)} · ${esc(t.status_label)}</div>`).join("") || '<div class="empty">None</div>'}`;
  }
  $("wsThread").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    if (btn.dataset.url) { window.open(btn.dataset.url, "_blank", "noopener"); return; }
    let text = "";
    if (btn.dataset.action === "ft_request_changes") text = prompt("What should change? (e.g. make it 6 slides, change colour to blue)") || "";
    if (btn.dataset.action === "ft_assign_manual") text = prompt("Reassign to (leave blank to keep the current owner):", "") || "";
    btn.disabled = true;
    try {
      const r = await api("/api/workspace/actions", { method: "POST", body: JSON.stringify({ action_id: btn.dataset.action, value: btn.dataset.value, actor_name: $("wsPersona").value, text, conversation_id: convId }) });
      if (r.result && r.result.ok === false && r.result.message) term(r.result.message, "err");
      if (r.conversation) renderConversation(r.conversation);
    } catch (err) { term(err.message, "err"); } finally { btn.disabled = false; }
  });
  $("wsCompose").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("wsMsg").value.trim();
    if (!text) return;
    const sel = $("wsConvSelect");
    const opt = sel.options[sel.selectedIndex];
    let channel = ($("wsNewChannel").value.trim() || (convId && opt ? opt.textContent.split(" ")[0] : "#sim-team"));
    if (!channel.startsWith("#")) channel = "#" + channel;
    $("wsMsg").value = "";
    const r = await api("/api/workspace/messages", { method: "POST", body: JSON.stringify({ text, user_name: $("wsPersona").value, channel }) });
    $("wsNewChannel").value = "";
    convId = r.conversation.id;
    renderConversation(r.conversation);
    const convs = await api("/api/conversations");
    $("wsConvSelect").innerHTML = convs.map((c) => `<option value="${c.id}" ${c.id === convId ? "selected" : ""}>${esc(c.channel_name)}${c.simulated ? " (sim)" : ""}</option>`).join("");
  });

  // ---------------- Tasks + execution centre ----------------
  async function loadTasks() {
    await ensureRoster();
    const rows = await api(`/api/intel/tasks${$("wsTaskMode").value ? "?mode=" + encodeURIComponent($("wsTaskMode").value) : ""}`);
    $("wsTaskTable").innerHTML = `<tr><th>#</th><th>Task</th><th>Owner</th><th>Due</th><th>Status</th><th>Type (ML)</th><th>Mode</th><th>Template</th><th>Actions</th></tr>` +
      rows.map((t) => `<tr>
        <td>${t.id}</td><td>${esc(t.title)}${t.unclear_fields.length ? `<br/><span class="meta">missing: ${esc(t.unclear_fields.join(", "))}</span>` : ""}</td>
        <td>${esc(t.owner_name || "—")}</td><td>${fmtDate(t.deadline)}</td><td>${esc(t.status_label)}</td>
        <td>${esc(t.category || "—")}${t.category ? ` ${(t.category_confidence * 100).toFixed(0)}%` : ""}</td>
        <td class="mode-${esc(t.execution_mode)}">${esc(t.execution_mode || "legacy")}</td><td>${esc(t.template_id || "—")}</td>
        <td>${t.status !== "done" ? `<button data-t="exec" data-id="${t.id}">Execute</button><button data-t="remind" data-id="${t.id}" class="secondary">Remind</button><button data-t="manual" data-id="${t.id}" class="secondary">Assign manually</button>` : "✓"}
        ${t.latest_artifact ? `<a href="${esc(t.latest_artifact.urls.preview_page)}" target="_blank" rel="noopener">preview v${t.latest_artifact.version}</a>` : ""}</td></tr>`).join("");
  }
  $("wsTasksRefresh").onclick = () => loadTasks();
  $("wsTaskMode").onchange = () => loadTasks();
  $("wsRemindAll").onclick = async () => { const r = await api("/api/reminders/run", { method: "POST" }); term(`Reminder pass: ${r.results.length} task(s) due within 48h checked`, "ok"); loadTasks(); };
  async function taskAction(kind, id) {
    if (kind === "exec") {
      const r = await api(`/api/tasks/${id}/execute`, { method: "POST", body: JSON.stringify({ actor: $("wsActor").value || "Noah" }) });
      term(r.artifact ? `Generated ${r.artifact.kind} v${r.artifact.version} (${r.artifact.template_id})` : r.message || r.status, r.artifact ? "ok" : "err");
    } else if (kind === "remind") {
      const r = await api(`/api/tasks/${id}/remind`, { method: "POST" });
      term(`Reminder: ${r.sent ? "sent" : "skipped — " + r.reason}${r.escalated ? " · escalated" : ""}`, "ok");
    } else if (kind === "manual") {
      const owner = prompt("Assign to (blank keeps owner):", "") || "";
      await api(`/api/tasks/${id}/assign-manual`, { method: "POST", body: JSON.stringify({ owner, actor: "dashboard" }) });
    } else if (kind === "route") {
      $("wsRoute").textContent = JSON.stringify(await api(`/api/tasks/${id}/route`, { method: "POST", body: "{}" }), null, 2);
      return;
    }
    loadTasks().catch(() => {});
    if (document.getElementById("view-ws-exec").classList.contains("active")) loadExec();
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-t]");
    if (b) taskAction(b.dataset.t, b.dataset.id).catch((err) => term(err.message, "err"));
  });
  async function loadExec() {
    const rows = await api("/api/intel/tasks");
    const groups = { AI_EXECUTE: [], AI_ASSIST: [], HUMAN_EXECUTE: [] };
    rows.forEach((t) => (groups[t.execution_mode] || []).push(t));
    const desc = { AI_EXECUTE: "FollowThrough generates the deliverable; a human approves.", AI_ASSIST: "FollowThrough prepares support material; a human finishes.", HUMAN_EXECUTE: "Physical / interpersonal work — tracked with reminders & escalation." };
    $("wsExecCols").innerHTML = Object.entries(groups).map(([mode, ts]) => `<div class="panel"><h3 class="mode-${mode}">${mode} (${ts.length})</h3><p class="meta">${desc[mode]}</p>${
      ts.map((t) => `<div class="ws-card"><strong>#${t.id}</strong> ${esc(t.title)}<br/><span class="meta">${esc(t.owner_name)} · ${esc(t.status_label)} · ${esc(t.category)} ${(t.category_confidence * 100).toFixed(0)}%</span><br/>
        <button data-t="route" data-id="${t.id}" class="secondary">Route</button>${mode !== "HUMAN_EXECUTE" && t.status !== "done" ? `<button data-t="exec" data-id="${t.id}">Execute</button>` : ""}</div>`).join("") || '<div class="empty">None</div>'}</div>`).join("");
  }

  // ---------------- Builders ----------------
  async function loadBuilders() {
    await ensureRoster();
    const projects = await api("/api/projects");
    const cur = $("bProject").value;
    $("bProject").innerHTML = '<option value="">— new project —</option>' + projects.map((p) => `<option value="${p.id}" ${String(p.id) === cur ? "selected" : ""}>#${p.id} ${esc(p.name || "(unnamed)")} · v${p.version}</option>`).join("");
    await builderKindChanged();
  }
  async function builderKindChanged() {
    const tmpls = await api(`/api/templates?kind=${builderKind}`);
    $("bTemplate").innerHTML = '<option value="">auto-select (ML + similarity)</option>' + tmpls.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
    const extra = {
      presentation: `<label>Slide count (optional)</label><input id="bx_slide_count" type="number" min="2" max="14" />`,
      website: `<label>Theme</label><select id="bx_theme"><option value="">light</option><option value="dark">dark</option></select>`,
      document: ``,
      email: `<label>Recipient (name / org)</label><input id="bx_recipient" type="text" placeholder="University Administration" /><label>Recipient email (optional)</label><input id="bx_recipient_email" type="text" /><label>Ask (for request emails)</label><input id="bx_ask" type="text" />`,
    }[builderKind];
    $("bKindFields").innerHTML = extra;
  }
  $("bProject").onchange = async () => {
    const id = $("bProject").value;
    const f = id ? (await api(`/api/projects/${id}`)).fields : {};
    ["name", "tagline", "audience", "problem", "solution", "features", "benefits", "brand_colors", "contact_email"].forEach((k) => {
      const v = f[k];
      $("bf_" + k).value = Array.isArray(v) ? v.join(", ") : v || "";
    });
  };
  document.querySelectorAll("#wsBuilderTabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#wsBuilderTabs button").forEach((x) => x.classList.toggle("active", x === b));
    builderKind = b.dataset.kind;
    builderKindChanged();
  }));
  $("bGenerate").onclick = async () => {
    const list = (v) => v.split(",").map((x) => x.trim()).filter(Boolean);
    const fields = {};
    ["name", "tagline", "audience", "problem", "solution", "contact_email"].forEach((k) => { if ($("bf_" + k).value.trim()) fields[k] = $("bf_" + k).value.trim(); });
    ["features", "benefits", "brand_colors"].forEach((k) => { const v = list($("bf_" + k).value); if (v.length) fields[k] = v; });
    const body = { owner_name: $("bOwner").value, fields, project_id: $("bProject").value || null, template_id: $("bTemplate").value || null, deadline: $("bDeadline").value || null, request_text: `${builderKind} for ${fields.name || "project"}` };
    if ($("bx_slide_count") && $("bx_slide_count").value) body.slide_count = Number($("bx_slide_count").value);
    if ($("bx_theme") && $("bx_theme").value) body.theme = $("bx_theme").value;
    if (builderKind === "email") {
      body.recipient = $("bx_recipient").value.trim();
      body.recipient_email = $("bx_recipient_email").value.trim();
      body.ask = $("bx_ask").value.trim();
      body.request_text = `email to ${body.recipient || "recipient"}` + (body.ask ? ` asking ${body.ask}` : "");
    }
    $("bResult").textContent = "Generating…";
    try {
      const r = await api(`/api/builders/${builderKind}`, { method: "POST", body: JSON.stringify(body) });
      if (r.artifact) {
        $("bResult").innerHTML = `✅ ${esc(r.artifact.kind)} v${r.artifact.version} · template <code>${esc(r.artifact.template_id)}</code> · validation ${r.artifact.validation.ok ? "passed" : "failed"} · LLM calls ${r.artifact.llm_calls} · <a href="${esc(r.artifact.urls.preview_page)}" target="_blank" rel="noopener">Preview</a> · <a href="${esc(r.artifact.urls.download)}">Download</a>`;
        $("bProject").dataset.keep = r.project_id;
      } else {
        $("bResult").innerHTML = `⚠️ ${esc(r.message || r.status)} ${r.llm && r.llm.reason ? "· LLM: " + esc(r.llm.reason) : ""}`;
      }
      loadBuilders().then(() => { $("bProject").value = String(r.project_id); });
    } catch (e) { $("bResult").textContent = e.message; }
  };

  // ---------------- Artifacts ----------------
  async function loadArtifacts() {
    await ensureRoster();
    const rows = await api(`/api/artifacts${$("wsArtKind").value ? "?kind=" + $("wsArtKind").value : ""}`);
    $("wsArtifacts").innerHTML = rows.map((a) => `<div class="panel ws-art" id="artifact-${a.id}">
      <h3>${esc(a.kind)} v${a.version} <span class="meta">#${a.id}</span></h3>
      <p class="meta">${esc(a.task_title)}<br/>owner ${esc(a.owner_name || "—")} · ${esc(a.template_name)} · ${esc(a.execution_mode)}</p>
      <div class="badges"><span>${esc(a.approval_status)}</span><span class="${a.validation.ok ? "ok" : ""}">validation ${a.validation.ok ? "✓" : "✗"}</span><span>${esc(a.generated_by)} · LLM ${a.llm_calls}</span><span>ctx v${a.context_version}</span>${a.context_stale ? '<span class="stale">context changed — regenerate</span>' : ""}${a.is_demo ? "<span>demo</span>" : ""}</div>
      ${a.kind === "website" ? `<iframe sandbox="allow-scripts" title="preview" loading="lazy" src="/preview/${a.id}/index.html"></iframe>` : ""}
      ${a.revision_note ? `<p class="meta">Last change: ${esc(a.revision_note)}</p>` : ""}
      <div class="row">
        <a class="btn-link" href="${esc(a.urls.preview_page)}" target="_blank" rel="noopener">Preview</a> · <a class="btn-link" href="${esc(a.urls.download)}">Download</a>
      </div>
      <div class="row">
        <button data-a="approve" data-id="${a.id}" ${a.approval_status !== "pending_review" ? "disabled" : ""}>Approve &amp; complete</button>
        <button data-a="revise" data-id="${a.id}" class="secondary">Request changes</button>
        <button data-a="regen" data-id="${a.id}" class="secondary">Regenerate</button>
        <button data-a="manual" data-id="${a.task_id}" class="secondary">Assign manually</button>
      </div></div>`).join("") || '<div class="empty">No artifacts yet — run the demo or use a builder.</div>';
  }
  $("wsArtRefresh").onclick = () => loadArtifacts();
  $("wsArtKind").onchange = () => loadArtifacts();
  $("wsArtifacts").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-a]");
    if (!b) return;
    const id = b.dataset.id;
    const actor = $("wsActor").value;
    try {
      if (b.dataset.a === "approve") {
        await api(`/api/artifacts/${id}/approve`, { method: "POST", body: JSON.stringify({ approver: actor }) });
        term(`Approved by ${actor}`, "ok");
      } else if (b.dataset.a === "revise") {
        const text = prompt("Describe the change (e.g. “change the colour to blue”, “make it 6 slides”, “add a features section”)");
        if (!text) return;
        const r = await api(`/api/artifacts/${id}/revise`, { method: "POST", body: JSON.stringify({ text, actor }) });
        const q = r.question || (r.replies && r.replies.length && r.replies[r.replies.length - 1]) || "";
        term(r.artifact ? `Revised → v${r.artifact.version}` : (typeof q === "string" ? q : "Revision needs more information — see the conversation"), r.artifact ? "ok" : "err");
      } else if (b.dataset.a === "regen") {
        await api(`/api/artifacts/${id}/regenerate`, { method: "POST", body: JSON.stringify({ actor }) });
        term("Regenerated with the current project context", "ok");
      } else if (b.dataset.a === "manual") {
        await api(`/api/tasks/${id}/assign-manual`, { method: "POST", body: JSON.stringify({ actor }) });
        term("Handed to a human — reminders apply", "ok");
      }
    } catch (err) { term(err.message, "err"); }
    loadArtifacts();
  });

  // ---------------- Email drafts ----------------
  async function loadEmails() {
    await ensureRoster();
    const rows = await api("/api/artifacts?kind=email");
    $("wsEmailList").innerHTML = rows.map((a) => `<div class="ws-card"><strong>#${a.id} v${a.version}</strong> ${esc(a.content.render ? a.content.render.subject : "")}<br/><span class="meta">${esc(a.owner_name)} → ${esc(a.content.render ? a.content.render.to_name : "")} · ${esc(a.approval_status)}${a.content.render && a.content.render.sent ? " · sent" : ""}</span><br/><button data-e="${a.id}" class="secondary">Open</button></div>`).join("") || '<div class="empty">No email drafts.</div>';
    if (emailSel) openEmail(emailSel);
  }
  $("wsEmailList").addEventListener("click", (e) => { const b = e.target.closest("button[data-e]"); if (b) openEmail(Number(b.dataset.e)); });
  async function openEmail(id) {
    const a = await api(`/api/artifacts/${id}`);
    const d = a.content.render || {};
    emailSel = id;
    $("eToName").value = d.to_name || "";
    $("eToEmail").value = d.to_email || "";
    $("eSubject").value = d.subject || "";
    $("eBody").value = d.body || "";
    $("wsEmailState").textContent = `#${a.id} v${a.version} · ${a.approval_status}`;
    personOptions($("eActor"), a.owner_name || "Noah");
  }
  $("eSave").onclick = async () => {
    if (!emailSel) return;
    const r = await api(`/api/artifacts/${emailSel}/email`, { method: "PATCH", body: JSON.stringify({ to_name: $("eToName").value, to_email: $("eToEmail").value, subject: $("eSubject").value, body: $("eBody").value, actor: $("eActor").value }) });
    emailSel = r.artifact.id;
    $("eOut").textContent = `Saved as v${r.artifact.version}.`;
    loadEmails();
  };
  $("eEnhance").onclick = async () => {
    if (!emailSel) return;
    const r = await api(`/api/artifacts/${emailSel}/email/enhance`, { method: "POST", body: JSON.stringify({ actor: $("eActor").value }) });
    $("eOut").textContent = r.ok ? `Enhanced with 1 LLM call → v${r.artifact.version}` : `Not enhanced: ${r.reason} (outcome ${r.outcome}). The local draft is unchanged.`;
    if (r.ok) { emailSel = r.artifact.id; loadEmails(); }
  };
  $("eSend").onclick = async () => {
    if (!emailSel) return;
    const to = $("eToEmail").value.trim();
    if (!confirm(`Send “${$("eSubject").value}” to ${to || "(no address)"} as ${$("eActor").value}? This approves the draft and sends it (SMTP if configured, otherwise the local outbox).`)) return;
    try {
      const r = await api(`/api/artifacts/${emailSel}/email/send`, { method: "POST", body: JSON.stringify({ confirm: true, approver: $("eActor").value, to_email: to }) });
      $("eOut").textContent = `Sent via ${r.delivery} (${r.ref}).`;
      loadEmails();
    } catch (e) { $("eOut").textContent = e.message; }
  };

  // ---------------- ML analytics ----------------
  async function loadMl() {
    const info = await api("/api/ml/intent");
    const ev = info.evaluation;
    const m = info.meta;
    $("wsMlInfo").innerHTML = `<p>${esc(m.algorithm)}</p><p class="meta">Model file <code>${esc(info.model_path)}</code> · ${m.n_train} training examples · C=${m.C} · uncertainty threshold ${m.threshold} (calibrated on train split) · scikit-learn ${esc(m.sklearn_version)}</p>` +
      (ev ? `<div class="ws-tiles"><div class="ws-tile"><strong>${(ev.test_accuracy * 100).toFixed(1)}%</strong><span>held-out accuracy (n=${ev.n_test})</span></div>
      <div class="ws-tile"><strong>${ev.test_macro_f1.toFixed(3)}</strong><span>macro F1</span></div>
      <div class="ws-tile"><strong>${(ev.accuracy_above_threshold * 100).toFixed(0)}%</strong><span>accuracy when confident (${(ev.coverage_above_threshold * 100).toFixed(0)}% of items)</span></div>
      <div class="ws-tile"><strong>${ev.cv_macro_f1_train[String(ev.selected_C)].mean.toFixed(3)}</strong><span>5-fold CV macro F1 (train)</span></div></div>
      <p class="meta">Leakage check: ${ev.leakage_check.exact_overlap.length} exact, ${ev.leakage_check.near_duplicates.length} near-duplicates (max similarity ${ev.leakage_check.max_cross_similarity}). By language: ${Object.entries(ev.by_language).map(([k, v]) => `${k} ${(v.accuracy * 100).toFixed(0)}% (n=${v.n})`).join(" · ")}. Generated ${esc(ev.generated_at)}.</p>` : '<p class="meta">No evaluation report — run scripts/train_intent.py.</p>');
    if (!ev) return;
    const labs = ev.confusion_matrix.labels;
    const max = Math.max(...ev.confusion_matrix.matrix.flat());
    $("wsConfusion").innerHTML = `<table class="ws-table ws-cm"><tr><th>true \\ pred</th>${labs.map((l) => `<th title="${l}">${esc(l.split("_").map((w) => w[0]).join(""))}</th>`).join("")}</tr>` +
      ev.confusion_matrix.matrix.map((row, i) => `<tr><th>${esc(labs[i])}</th>${row.map((v, j) => `<td style="background:${v ? (i === j ? `rgba(22,163,74,${0.15 + (0.7 * v) / max})` : `rgba(220,38,38,${0.2 + (0.6 * v) / max})`) : "transparent"}">${v}</td>`).join("")}</tr>`).join("") + "</table>";
    $("wsPerClass").innerHTML = `<table class="ws-table"><tr><th>Label</th><th>P</th><th>R</th><th>F1</th><th>n</th></tr>` +
      Object.entries(ev.per_class).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v.precision.toFixed(2)}</td><td>${v.recall.toFixed(2)}</td><td>${v["f1-score"].toFixed(2)}</td><td>${v.support}</td></tr>`).join("") + "</table>";
    $("wsErrors").innerHTML = ev.errors.map((e) => `<div class="ws-card">“${esc(e.text)}”<br/><span class="meta">true ${esc(e.true)} · predicted ${esc(e.pred)} · p=${e.confidence}</span></div>`).join("") || "None";
  }
  $("wsMlPredict").onclick = async () => { $("wsMlOut").textContent = JSON.stringify(await api("/api/ml/intent/predict", { method: "POST", body: JSON.stringify({ text: $("wsMlText").value }) }), null, 2); };
  $("wsMlAnalyze").onclick = async () => { $("wsMlOut").textContent = JSON.stringify(await api("/api/nlp/analyze", { method: "POST", body: JSON.stringify({ text: $("wsMlText").value, speaker: "Noah" }) }), null, 2); };

  // ---------------- LLM usage ----------------
  async function loadLlm() {
    const u = await api("/api/llm/usage");
    $("wsLlmMode").value = u.mode;
    const t = (label, val) => `<div class="ws-tile"><strong>${esc(val)}</strong><span>${esc(label)}</span></div>`;
    $("wsLlmTiles").innerHTML = [t("API calls made", u.api_calls), t("Cache hits", u.cache_hits), t("Prompt tokens", u.prompt_tokens), t("Completion tokens", u.completion_tokens), t("Est. cost (USD)", u.estimated_cost_usd.toFixed(5)),
      ...Object.entries(u.not_called).map(([k, v]) => t("Not called: " + k.replace(/_/g, " "), v))].join("");
    $("wsLlmNote").textContent = `Credentials ${u.credentials_available ? "configured" : "NOT configured — every request falls back locally"}. Budgets: ${u.budgets.max_calls_per_task} call(s)/task, ${u.budgets.daily_token_budget} tokens/day, ${u.budgets.max_output_tokens} max output tokens. ${u.rates.note}`;
    $("wsLlmPurpose").innerHTML = Object.entries(u.by_purpose).map(([p, o]) => `<div class="ws-card"><strong>${esc(p)}</strong> ${Object.entries(o).map(([k, v]) => `${esc(k)}: ${v}`).join(" · ")}</div>`).join("") || '<div class="empty">No LLM requests yet.</div>';
    $("wsLlmRecent").innerHTML = `<table class="ws-table"><tr><th>When</th><th>Purpose</th><th>Outcome</th><th>Mode</th><th>Task</th><th>Tokens</th><th>Detail</th></tr>` +
      u.recent.map((r) => `<tr><td>${fmtDate(r.at)}</td><td>${esc(r.purpose)}</td><td>${esc(r.outcome)}</td><td>${esc(r.mode)}</td><td>${r.task_id || "—"}</td><td>${r.tokens}</td><td>${esc(r.detail)}</td></tr>`).join("") + "</table>";
  }
  $("wsLlmRefresh").onclick = () => loadLlm();
  $("wsLlmSave").onclick = async () => { await api("/api/llm/mode", { method: "POST", body: JSON.stringify({ mode: $("wsLlmMode").value }) }); term(`LLM mode → ${$("wsLlmMode").value}`, "ok"); loadLlm(); };

  // deep link: /#artifact-12 or /#artifacts
  if (location.hash.startsWith("#artifact")) { showView("ws-artifacts"); loadArtifacts(); }
})();
