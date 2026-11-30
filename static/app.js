let meetingId = null;
let outreachTaskId = null;
let samples = null;
let outreachDrafts = [];
let outreachChannelFilter = "all";
let chatPeople = [];
let chatSelected = null; // { name, email }

const $ = (id) => document.getElementById(id);

const TITLES = {
  meetings: ["Upload", "Recording → teams → people → Slack"],
  actions: ["Admin", "Meeting → teams → people → tasks"],
  timeline: ["Timeline", "GreenLoop Labs · corpus M01–M05 · live mixed EN/AR"],
  activity: ["Audit", "Slack delivery · localhost pipeline"],
};

const PERSON_COLORS = {
  priya: "owner-priya",
  amit: "owner-amit",
  sara: "owner-sara",
};

function ts() {
  return new Date().toISOString().slice(11, 19);
}

function term(msg, cls = "out") {
  const el = $("termLog");
  if (el) {
    const line = document.createElement("div");
    line.className = `line ${cls}`;
    line.innerHTML = `<span class="ts">${ts()}</span>${escapeHtml(typeof msg === "string" ? msg : JSON.stringify(msg))}`;
    el.appendChild(line);
    el.scrollTop = el.scrollHeight;
  }
  setLive(String(typeof msg === "string" ? msg : "update").slice(0, 90));
}

function log(msg) {
  const el = $("log");
  if (el) {
    const line = typeof msg === "string" ? msg : JSON.stringify(msg, null, 2);
    el.textContent = `${ts()}  ${line}\n` + el.textContent;
  }
  term(typeof msg === "string" ? msg : JSON.stringify(msg), "out");
}

function setLive(detail) {
  if ($("liveDetail")) $("liveDetail").textContent = detail;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || res.statusText));
  return data;
}

/** Visible press + spinner + brief OK/ERR flash for admin actions */
async function withButtonFeedback(btn, fn, { busyText, doneText } = {}) {
  if (!btn || btn.disabled || btn.classList.contains("is-busy")) return;
  const original = btn.dataset.label || btn.textContent;
  btn.dataset.label = original;
  btn.classList.remove("is-ok", "is-err");
  btn.classList.add("is-busy");
  btn.setAttribute("aria-busy", "true");
  if (busyText) btn.textContent = busyText;
  try {
    const result = await fn();
    btn.classList.remove("is-busy");
    btn.classList.add("is-ok");
    if (doneText) btn.textContent = doneText;
    setTimeout(() => {
      btn.classList.remove("is-ok");
      btn.textContent = btn.dataset.label || original;
      btn.removeAttribute("aria-busy");
    }, 900);
    return result;
  } catch (e) {
    btn.classList.remove("is-busy");
    btn.classList.add("is-err");
    btn.textContent = "Failed";
    setTimeout(() => {
      btn.classList.remove("is-err");
      btn.textContent = btn.dataset.label || original;
      btn.removeAttribute("aria-busy");
    }, 1200);
    throw e;
  }
}

let editingTaskId = null;
let rosterNames = [];

function closeTaskEditModal() {
  editingTaskId = null;
  const modal = $("taskEditModal");
  if (modal) modal.hidden = true;
  if ($("editTaskStatus")) $("editTaskStatus").textContent = "";
}

function openTaskEditModal(task) {
  if (!task || !task.id) return;
  editingTaskId = task.id;
  const modal = $("taskEditModal");
  if (!modal) return;
  if ($("taskEditMeta")) $("taskEditMeta").textContent = `#${task.id} · ${task.status || "pending"}`;
  if ($("editTaskTitle")) $("editTaskTitle").value = task.title || "";
  const ownerSel = $("editTaskOwner");
  if (ownerSel) {
    const names = rosterNames.length
      ? rosterNames
      : Array.from(new Set([...(rosterNames || []), task.owner_name].filter(Boolean)));
    const all = Array.from(new Set([...names, task.owner_name, "Unassigned"].filter(Boolean)));
    ownerSel.innerHTML = all.map((n) => `<option value="${escapeAttr(n)}">${escapeHtml(n)}</option>`).join("");
    ownerSel.value = task.owner_name || "Unassigned";
  }
  if ($("editTaskHelper")) $("editTaskHelper").value = task.helper_type || "";
  if ($("editTaskStatus")) $("editTaskStatus").textContent = "Admin can change title or owner before Slack.";
  modal.hidden = false;
  $("editTaskTitle")?.focus();
}

async function saveTaskEdit() {
  if (!editingTaskId) return;
  const title = ($("editTaskTitle")?.value || "").trim();
  const owner_name = ($("editTaskOwner")?.value || "").trim();
  const helper_type = $("editTaskHelper")?.value || "";
  if (!title) throw new Error("Title required");
  if ($("editTaskStatus")) $("editTaskStatus").textContent = "Saving…";
  await api(`/api/tasks/${editingTaskId}`, {
    method: "PATCH",
    body: JSON.stringify({ title, owner_name, helper_type }),
  });
  if ($("editTaskStatus")) $("editTaskStatus").textContent = "Saved";
  closeTaskEditModal();
  await refreshMeeting();
  term(`Updated task #${editingTaskId}`, "ok");
}

function showView(name) {
  const allowed = new Set(["meetings", "actions", "timeline", "activity"]);
  if (!allowed.has(name)) name = "meetings";
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  document.querySelectorAll(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  const [t, s] = TITLES[name] || ["FollowThrough", ""];
  if ($("pageTitle")) $("pageTitle").textContent = t;
  if ($("pageSub")) $("pageSub").textContent = s;
  if (name === "activity") refreshAuditTable();
  if (name === "actions" && meetingId) refreshMeeting();
  if (name === "timeline") loadTimeline();
}

function shortDetail(raw) {
  if (!raw) return "—";
  let s = String(raw);
  try {
    const j = JSON.parse(s);
    if (j && typeof j === "object") {
      if (j.message) return String(j.message);
      if (j.count != null) return `count=${j.count}`;
      if (j.recipients) return `to ${Array.isArray(j.recipients) ? j.recipients.length : j.recipients}`;
      if (j.mode) return `mode=${j.mode}`;
      if (j.task_id) return `task #${j.task_id}`;
      s = JSON.stringify(j);
    }
  } catch {
    /* plain string */
  }
  return s.length > 80 ? s.slice(0, 80) + "…" : s;
}

function formatAuditTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 19) || iso;
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function formatAuditDetail(detail) {
  const raw = String(detail || "").trim();
  if (!raw) return "—";
  try {
    const o = JSON.parse(raw);
    if (o && typeof o === "object" && !Array.isArray(o)) {
      const skip = new Set(["channels", "progress", "drafts", "ownership", "helpers", "chat", "people", "steps"]);
      const parts = [];
      for (const [k, v] of Object.entries(o)) {
        if (skip.has(k) || v === null || v === undefined) continue;
        if (typeof v === "object") continue;
        parts.push(`${k}=${v}`);
        if (parts.length >= 4) break;
      }
      const s = parts.join(" · ") || "—";
      return s.length > 72 ? s.slice(0, 72) + "…" : s;
    }
  } catch (_) {
    /* plain */
  }
  return raw.length > 72 ? raw.slice(0, 72) + "…" : raw;
}

function renderAuditRows(events, emptyMsg) {
  if (!events || !events.length) {
    return `<div class="audit-empty">${escapeHtml(emptyMsg || "No events yet.")}</div>`;
  }
  return events
    .map((e) => {
      const detailFull = String(e.detail || "");
      const detailShort = formatAuditDetail(e.detail);
      const ok = !!e.success;
      return `<div class="audit-row" role="row" title="${escapeAttr(detailFull)}">
        <div class="a-time" role="cell">${escapeHtml(formatAuditTime(e.created_at))}</div>
        <div class="a-event" role="cell">${escapeHtml(e.event_type || "—")}</div>
        <div class="a-mtg" role="cell">${e.meeting_id != null ? "#" + e.meeting_id : "—"}</div>
        <div class="a-status" role="cell"><span class="audit-status ${ok ? "" : "fail"}">${ok ? "OK" : "FAIL"}</span></div>
        <div class="a-detail" role="cell">${escapeHtml(detailShort)}</div>
        <div class="a-corr" role="cell">${escapeHtml((e.correlation_id || "").slice(0, 8) || "—")}</div>
      </div>`;
    })
    .join("");
}

async function refreshAuditTable() {
  const slackBody = $("auditBodySlack");
  const localBody = $("auditBodyLocal");
  if (!slackBody && !localBody) return;
  try {
    const q = meetingId ? `?meeting_id=${meetingId}&limit=300` : "?limit=300";
    const split = await api(`/api/audit/split${q}`);
    const slack = split.slack || [];
    const local = split.local || [];
    if (slackBody) {
      slackBody.innerHTML = renderAuditRows(slack, "No Slack / outreach / deliverable events yet.");
    }
    if (localBody) {
      localBody.innerHTML = renderAuditRows(local, "No localhost pipeline events yet.");
    }
    if ($("auditCountSlack")) $("auditCountSlack").textContent = `${slack.length} event${slack.length === 1 ? "" : "s"}`;
    if ($("auditCountLocal")) $("auditCountLocal").textContent = `${local.length} event${local.length === 1 ? "" : "s"}`;
    if ($("auditCount")) $("auditCount").textContent = String(slack.length + local.length);
    term(`Audit · Slack ${slack.length} · local ${local.length}`, "ok");
    setLive(`Audit · Slack ${slack.length} · localhost ${local.length}`);
  } catch (e) {
    term(String(e.message || e), "err");
  }
}

function formatChatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

let chatCache = { title: "", messages: [], people: [] };

function messagesForPerson(messages, personName) {
  if (!personName) {
    // Team feed: notes + system + all assigns
    return messages;
  }
  const name = personName.toLowerCase();
  return messages.filter((m) => {
    if (m.kind === "notes" || m.kind === "system") return false;
    if ((m.to_name || "").toLowerCase() === name) return true;
    if ((m.from_name || "").toLowerCase() === name) return true;
    if ((m.body || "").toLowerCase().includes(`task assigned to ${name}`)) return true;
    return false;
  });
}

function renderChat(data) {
  const thread = $("chatThread");
  const peopleBox = $("chatPeople");
  if (!thread) return;
  chatCache = {
    title: data.title || chatCache.title || "",
    messages: data.messages || [],
    people: data.people || [],
  };
  chatPeople = chatCache.people;
  const focus = chatSelected?.name || "";
  if ($("chatSubtitle")) {
    $("chatSubtitle").textContent = focus
      ? `Chat with ${focus} — like a Slack DM from FollowThrough`
      : `Meeting: ${chatCache.title || "—"} — pick someone for their private chat`;
  }
  const visible = messagesForPerson(chatCache.messages, focus);
  if (!chatCache.messages.length) {
    thread.innerHTML = `<div class="empty">Run the demo to see assignment messages.</div>`;
  } else if (focus && !visible.length) {
    thread.innerHTML = `<div class="empty">No messages with ${escapeHtml(focus)} yet — send one below.</div>`;
  } else {
    const header = focus
      ? `<div class="chat-bubble system"><div class="cmeta">DM</div>FollowThrough → ${escapeHtml(focus)}</div>`
      : `<div class="chat-bubble system"><div class="cmeta">Team</div>All assignments · tap a person for their chat</div>`;
    thread.innerHTML =
      header +
      visible
        .map((m) => {
          let cls = "system";
          if (m.kind === "notes") cls = "notes";
          else if (m.kind === "assign") cls = "assign";
          else if (m.kind === "outreach") cls = "outreach";
          else if (m.kind === "dm") cls = m.from_name === "You" || m.from_name === "Noah" ? "dm-out" : "dm-in";
          const who =
            m.kind === "system"
              ? formatChatTime(m.created_at)
              : m.kind === "notes"
                ? `Meeting notes · ${formatChatTime(m.created_at)}`
                : m.kind === "dm"
                  ? `${escapeHtml(m.from_name)} → ${escapeHtml(m.to_name || "…")} · ${formatChatTime(m.created_at)}`
                  : `${escapeHtml(m.from_name)} · ${formatChatTime(m.created_at)}`;
          return `<div class="chat-bubble ${cls}"><div class="cmeta">${who}</div>${escapeHtml(m.body)}</div>`;
        })
        .join("");
    thread.scrollTop = thread.scrollHeight;
  }
  if (peopleBox) {
    if (!chatPeople.length) {
      peopleBox.innerHTML = `<div class="empty">No people yet.</div>`;
    } else {
      const teamActive = !focus ? "active" : "";
      peopleBox.innerHTML =
        `<button type="button" class="person-chip ${teamActive}" data-name="" data-email="">
          <strong>Team feed</strong>
          <span>Everyone</span>
        </button>` +
        chatPeople
          .map((p) => {
            const tasks = (p.tasks || []).map((t) => t.title).join(" · ");
            const active = chatSelected && chatSelected.name === p.name ? "active" : "";
            return `<button type="button" class="person-chip ${active}" data-name="${escapeAttr(p.name)}" data-email="${escapeAttr(p.email || "")}">
            <strong>${escapeHtml(p.name)}</strong>
            <span>${escapeHtml(tasks || "No tasks")}</span>
          </button>`;
          })
          .join("");
      peopleBox.querySelectorAll(".person-chip").forEach((btn) => {
        btn.onclick = () => selectChatPerson(btn.dataset.name || "", btn.dataset.email || "");
      });
    }
  }
}

function selectChatPerson(name, email) {
  chatSelected = name ? { name, email: email || "" } : null;
  if ($("chatToLabel")) {
    $("chatToLabel").textContent = name ? `DM · FollowThrough → ${name}` : "Team feed · pick someone to DM";
  }
  if ($("chatInput")) {
    $("chatInput").disabled = !name;
    $("chatInput").placeholder = name ? `Message ${name}…` : "Pick a person first…";
    if (name) $("chatInput").focus();
  }
  if ($("chatSendBtn")) $("chatSendBtn").disabled = !name;
  renderChat(chatCache);
  term(name ? `Opened chat with ${name}` : "Team feed", "ok");
}

async function refreshChat() {
  if (!meetingId) return;
  try {
    const data = await api(`/api/meetings/${meetingId}/chat`);
    renderChat(data);
  } catch (e) {
    term(String(e.message || e), "err");
  }
}

document.querySelectorAll(".nav button").forEach((b) => {
  b.addEventListener("click", () => showView(b.dataset.view));
});

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}
function escapeAttr(s) {
  return escapeHtml(s).replace(/"/g, "&quot;");
}
function toLocalInput(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

async function refreshSlackStatus() {
  try {
    const s = await api("/api/slack/status");
    const connected = s.mode !== "outbox_only";
    $("slackDot").classList.toggle("on", connected);
    $("slackMode").textContent = connected ? `slack:${s.mode}` : "slack:outbox";
    $("slackStatusPill").textContent = s.mode;
    $("slackBannerMeta").textContent = connected
      ? `Slack · ${s.mode} · ${s.default_channel}`
      : "Slack not connected — messages go to outbox";
  } catch {
    $("slackMode").textContent = "slack:?";
  }
}

async function loadSlackForm() {
  const c = await api("/api/slack/config");
  $("slackWebhook").value = c.webhook_url || "";
  $("slackChannel").value = c.default_channel || "#team-followthrough";
  $("slackEmailMap").value = c.email_map || "{}";
  $("slackBotToken").placeholder = c.bot_token_set ? c.bot_token : "xoxb-…";
  $("slackLog").textContent = JSON.stringify(c.status, null, 2);
  try {
    const roster = await api("/api/members");
    if ($("membersRoster") && roster.members) {
      $("membersRoster").innerHTML = roster.members
        .map(
          (m) =>
            `${escapeHtml(m.name)} → <code>${escapeHtml(m.slack_user_id || "—")}</code>${
              m.ready ? " ✓" : " <em>(paste real Slack member ID)</em>"
            }`
        )
        .join("<br>");
    }
  } catch (_) {
    /* optional */
  }
}

async function loadConsent() {
  const c = await api("/api/consent");
  $("consentBox").innerHTML = `<strong>${escapeHtml(c.title)}</strong><br>${escapeHtml(c.body)}`;
}

async function loadSamples() {
  samples = await api("/api/samples");
  // Prefill advanced form only — language demos are wired below via runDemoLang
  if (samples?.hi_en && $("transcript") && !$("transcript").value.trim()) {
    $("transcript").value = samples.hi_en;
  }
}

async function runDemoLang(lang, label) {
  term(`/demo ${lang}`, "cmd");
  term(`Meeting ended (${label}) — extracting & assigning…`, "sys");
  setLive(`running ${label} demo…`);
  try {
    const r = await api("/api/demo/run", {
      method: "POST",
      body: JSON.stringify({ lang }),
    });
    meetingId = r.meeting_id;
    outreachTaskId = r.outreach_task_id || outreachTaskId;
    if ($("log")) $("log").textContent = `Demo finished (${r.lang || lang}).`;
    if ($("meetingMeta")) {
      $("meetingMeta").textContent = `meeting #${meetingId} · ${label} · open Chat / Outreach`;
    }
    // Keep advanced form in sync so judges can inspect the transcript
    if (samples) {
      if (lang === "ar" && samples.ar) {
        $("transcript").value = samples.ar;
        $("lang").value = "Arabic MSA sample (tested)";
      } else if (lang === "en" && samples.en) {
        $("transcript").value = samples.en;
        $("lang").value = "English (tested)";
      } else if (samples.hi_en) {
        $("transcript").value = samples.hi_en;
        $("lang").value = "Hindi+English code-switch (tested)";
      }
    }
    await refreshMeeting();
    showView("actions");
    for (const o of r.ownership || []) {
      term(`${o.owner_name} → ${o.title.slice(0, 48)}`, "ok");
    }
    term("Check Admin + Slack (#ft-priya / #ft-amit / …)", "ok");
    setLive(`demo #${meetingId}`);
  } catch (err) {
    term(String(err.message || err), "err");
  }
}

async function loadHelpers() {
  const hs = await api("/api/helpers");
  $("helpers").innerHTML = hs
    .map(
      (h) => `<div class="helper-row"><div><strong>${escapeHtml(h.name)}</strong><div class="meta">${escapeHtml(h.summary)}</div></div>
      <span class="pill ${h.implemented ? "ok" : "warn"}">${h.implemented ? "live" : "stub"}</span></div>`
    )
    .join("");
}

async function refreshMeetingList() {
  const meetings = await api("/api/meetings");
  const box = $("meetingList");
  if (!meetings.length) {
    box.innerHTML = `<div class="empty">No meetings yet.</div>`;
    return;
  }
  box.innerHTML = meetings
    .map(
      (m) => `<button type="button" class="meeting-chip ${m.id === meetingId ? "active" : ""}" data-id="${m.id}">
        <strong>${escapeHtml(m.title)}</strong>
        <span>#${m.id} · ${escapeHtml(m.status)} · ${escapeHtml(m.language_note || "—")}</span>
      </button>`
    )
    .join("");
  box.querySelectorAll(".meeting-chip").forEach((chip) => {
    chip.onclick = async () => {
      meetingId = Number(chip.dataset.id);
      await refreshMeeting();
      showView("actions");
    };
  });
}

function personClass(name) {
  const key = String(name || "").trim().toLowerCase().split(/\s+/)[0];
  return PERSON_COLORS[key] || (name ? "owner-amit" : "owner-unclear");
}

function initials(name) {
  const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return parts.slice(0, 2).map((p) => p[0].toUpperCase()).join("");
}

function statusClass(status) {
  const s = String(status || "").toLowerCase();
  if (s === "done") return "ok";
  if (s === "accepted" || s === "approved" || s === "distributed") return "live";
  if (s === "declined" || s === "blocked" || s === "slipped" || s === "escalated") return "warn";
  return "live";
}

function updateAdminStats(tasks) {
  const total = tasks.length;
  const accepted = tasks.filter((t) => ["accepted", "done"].includes(t.status)).length;
  const done = tasks.filter((t) => t.status === "done").length;
  const pending = tasks.filter((t) => !["done", "declined"].includes(t.status)).length;
  if ($("statTotal")) $("statTotal").textContent = String(total);
  if ($("statAccepted")) $("statAccepted").textContent = String(accepted);
  if ($("statDone")) $("statDone").textContent = String(done);
  if ($("statPending")) $("statPending").textContent = String(pending);
}

function teamCssClass(team) {
  const t = String(team || "").toLowerCase();
  if (t.includes("market")) return "team-marketing";
  if (t.includes("tech")) return "team-tech";
  if (t.includes("ops")) return "team-ops";
  return "team-unassigned";
}

function normalizeFlowTask(t, fallbackOwner) {
  if (t && typeof t === "object") {
    return {
      id: t.id,
      title: t.title || "",
      status: t.status || "",
      owner_name: t.owner_name || fallbackOwner || "",
      owner_email: t.owner_email || "",
      helper_type: t.helper_type || "",
    };
  }
  return { id: null, title: String(t || ""), status: "", owner_name: fallbackOwner || "", owner_email: "", helper_type: "" };
}

function renderOrgFlow(chart, meeting) {
  const box = $("orgFlow");
  if (!box) return;
  if (!chart || !chart.teams) {
    box.innerHTML = `<div class="empty">Upload a recording to see the flowchart.</div>`;
    return;
  }
  if (Array.isArray(chart.roster) && chart.roster.length) rosterNames = chart.roster;
  const title = chart.title || meeting?.title || "Meeting";
  const totals = chart.totals || {};
  const teams = chart.teams || [];
  const orphans = chart.orphans || [];

  const peopleHtml = (people) =>
    (people || [])
      .map((p) => {
        const n = p.task_count || (p.tasks || []).length;
        const tasks = (p.tasks || []).map((t) => normalizeFlowTask(t, p.name)).filter((t) => t.title);
        return `<div class="org-person ${n ? "has-tasks" : ""}">
          <div class="org-person-row">
            <span class="avatar" aria-hidden="true">${escapeHtml(initials(p.name))}</span>
            <div class="org-person-meta">
              <div class="pname">${escapeHtml(p.name)}</div>
              <div class="prole">${escapeHtml(p.role || p.team || "")}</div>
            </div>
            <span class="badge">${n} task${n === 1 ? "" : "s"}</span>
          </div>
          ${
            tasks.length
              ? `<ul class="org-tasks">${tasks
                  .slice(0, 8)
                  .map((t) => {
                    const edit =
                      t.id != null
                        ? `<button type="button" class="edit-task-btn" data-id="${t.id}" title="Edit task">Edit</button>`
                        : "";
                    return `<li>
                      <span class="task-label">${escapeHtml(t.title)}</span>
                      ${edit}
                    </li>`;
                  })
                  .join("")}${tasks.length > 8 ? `<li><span class="task-label">…+${tasks.length - 8} more</span></li>` : ""}</ul>`
              : ""
          }
        </div>`;
      })
      .join("");

  const teamBlocks = teams
    .map(
      (tm) => `<div class="org-team ${teamCssClass(tm.team)}">
        <div class="org-team-hd">
          <span class="tname">${escapeHtml(tm.team)}</span>
          <span class="tcount">${(tm.people || []).length} people · ${tm.task_count || 0} tasks</span>
        </div>
        <div class="org-people">${peopleHtml(tm.people)}</div>
      </div>`
    )
    .join("");

  const orphanBlock =
    orphans.length > 0
      ? `<div class="org-team team-unassigned">
          <div class="org-team-hd">
            <span class="tname">Other</span>
            <span class="tcount">${orphans.length} people</span>
          </div>
          <div class="org-people">${peopleHtml(orphans)}</div>
        </div>`
      : "";

  box.innerHTML = `
    <div class="org-flow-root">${escapeHtml(title)}
      <span class="meta">${totals.teams || 0} teams · ${totals.people || 0} people · ${totals.tasks || 0} tasks</span>
    </div>
    <div class="org-flow-spine" aria-hidden="true"></div>
    <div class="org-teams">${teamBlocks}${orphanBlock}</div>`;

  box.querySelectorAll(".edit-task-btn").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const id = Number(btn.dataset.id);
      const fromMeeting = (meeting?.tasks || []).find((x) => Number(x.id) === id);
      if (fromMeeting) {
        openTaskEditModal(fromMeeting);
        return;
      }
      // fallback from flowchart payload
      for (const tm of teams.concat(orphans.length ? [{ people: orphans }] : [])) {
        for (const person of tm.people || orphans || []) {
          for (const raw of person.tasks || []) {
            const t = normalizeFlowTask(raw, person.name);
            if (Number(t.id) === id) {
              openTaskEditModal(t);
              return;
            }
          }
        }
      }
    };
  });
}

async function loadFlowchart(meeting) {
  if (!meetingId) return;
  try {
    const chart = await api(`/api/meetings/${meetingId}/flowchart`);
    renderOrgFlow(chart, meeting);
  } catch (_) {
    renderOrgFlow(
      {
        title: meeting?.title,
        teams: [],
        orphans: [],
        totals: { teams: 0, people: 0, tasks: (meeting?.tasks || []).length },
      },
      meeting
    );
  }
}

function renderPeopleBoard(meeting) {
  const box = $("peopleBoard");
  updateAdminStats(meeting.tasks || []);
  if (!box || box.hidden) return;
  if (!meeting.tasks.length) {
    box.innerHTML = `<div class="empty">Upload a recording to assign tasks.</div>`;
    return;
  }
  const groups = {};
  for (const t of meeting.tasks) {
    const rawOwner = (t.owner_name || "").trim();
    const vagueOwner = !rawOwner || /^(someone|somebody|anyone|anybody|unassigned|tbd|unknown)$/i.test(rawOwner);
    const key = vagueOwner ? "Unassigned" : rawOwner;
    if (!groups[key]) groups[key] = { email: t.owner_email || "", tasks: [] };
    groups[key].tasks.push(t);
    if (t.owner_email) groups[key].email = t.owner_email;
  }
  box.innerHTML = Object.entries(groups)
    .map(([name, g]) => {
      const cls = personClass(name === "Unassigned" ? "" : name);
      const done = g.tasks.filter((t) => t.status === "done").length;
      const accepted = g.tasks.filter((t) => t.status === "accepted").length;
      return `<div class="person-card ${cls}">
        <div class="person-head">
          <span class="avatar" aria-hidden="true">${escapeHtml(initials(name))}</span>
          <div class="person-meta">
            <div class="pname">${escapeHtml(name)}</div>
            <div class="pemail">${done} done · ${accepted} accepted · ${g.tasks.length} total</div>
          </div>
        </div>
        <ul>${g.tasks
          .map(
            (t) =>
              `<li><strong>${escapeHtml(t.title)}</strong> <span class="pill ${statusClass(t.status)}">${escapeHtml(t.status)}</span></li>`
          )
          .join("")}</ul>
      </div>`;
    })
    .join("");
}

function renderChannelStats(progress) {
  const p = progress || {};
  const by = p.by_channel || {};
  const total = (ch) => (by[ch] && by[ch].total) || 0;
  if ($("statGmail")) $("statGmail").textContent = String(total("gmail"));
  if ($("statLinkedin")) $("statLinkedin").textContent = String(total("linkedin"));
  if ($("statInstagram")) $("statInstagram").textContent = String(total("instagram"));
}

function renderDraftList() {
  const box = $("draftList");
  if (!box) return;
  const rows = outreachDrafts.filter((d) => outreachChannelFilter === "all" || d.channel === outreachChannelFilter);
  if (!rows.length) {
    box.innerHTML = `<div class="empty">No drafts for this filter.</div>`;
    return;
  }
  box.innerHTML = rows
    .map(
      (d) => `<article class="draft-card">
        <div class="dtop">
          <span class="dname">${escapeHtml(d.contact_name)}</span>
          <div>
            <span class="pill ch-${escapeAttr(d.channel || "gmail")}">${escapeHtml(d.channel_label || d.channel || "gmail")}</span>
            <span class="pill ${d.status === "replied" ? "ok" : "live"}">${escapeHtml(d.status)}</span>
          </div>
        </div>
        <div class="meta">${escapeHtml(d.contact_handle || d.contact_email)} · ${escapeHtml(d.subject)}</div>
        <div class="dbody">${escapeHtml(d.body)}</div>
        ${d.reply_snippet ? `<div class="meta" style="margin-top:0.35rem;color:var(--ok)">↩ ${escapeHtml(d.reply_snippet)}</div>` : ""}
      </article>`
    )
    .join("");
}

async function refreshOutreachPanel() {
  if (!outreachTaskId) return;
  try {
    const r = await api(`/api/tasks/${outreachTaskId}/outreach/drafts`);
    outreachDrafts = r.drafts || [];
    renderChannelStats(r.progress);
    renderDraftList();
    if ($("outreachOwnerMeta")) {
      $("outreachOwnerMeta").textContent = `${r.owner_name || "Owner"} · ${r.task_title || "outreach"} — draft once, blast Gmail + LinkedIn + Instagram.`;
    }
    $("outreachLog").textContent = JSON.stringify(r.progress, null, 2);
  } catch (e) {
    /* ignore until drafts exist */
  }
}

function renderTasks(meeting) {
  renderPeopleBoard(meeting);
  loadFlowchart(meeting);
  const box = $("tasks");
  if (!box) return;
  if (!meeting.tasks.length) {
    box.innerHTML = `<div class="empty">No tasks yet — upload a recording.</div>`;
    return;
  }
  box.innerHTML = meeting.tasks
    .map((t) => {
      const owner = t.owner_name || "Unassigned";
      return `<article class="task ${t.status === "done" ? "done" : "live"}" data-id="${t.id}">
        <div class="task-top">
          <h4>${escapeHtml(t.title)}</h4>
          <div>
            <span class="pill live">${escapeHtml(owner)}</span>
            <span class="pill ${statusClass(t.status)}">${escapeHtml(t.status)}</span>
          </div>
        </div>
        <div class="row">
          <button type="button" class="secondary editListBtn">Edit</button>
          <button type="button" class="secondary actBtn" data-act="accept">Accept</button>
          <button type="button" class="secondary actBtn" data-act="done">Done</button>
          <button type="button" class="secondary actBtn" data-act="blocked">Blocked</button>
          <button type="button" class="ghost remindBtn">Remind on Slack</button>
        </div>
      </article>`;
    })
    .join("");

  box.querySelectorAll(".editListBtn").forEach((btn) => {
    btn.onclick = () => {
      const id = Number(btn.closest(".task").dataset.id);
      const task = meeting.tasks.find((x) => Number(x.id) === id);
      if (task) openTaskEditModal(task);
    };
  });

  box.querySelectorAll(".actBtn").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await withButtonFeedback(btn, async () => {
          const id = btn.closest(".task").dataset.id;
          const latest = await api(`/api/meetings/${meetingId}`);
          const task = latest.tasks.find((x) => String(x.id) === String(id));
          const act = btn.dataset.act;
          const url = act === "blocked" ? task.links.blocked : task.links[act];
          const res = await fetch(url, { headers: { Accept: "application/json" } });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(JSON.stringify(data));
          term(`${act} → #${id}`, "ok");
          await refreshMeeting();
        }, { busyText: "…", doneText: "Done" });
      } catch (e) {
        term(String(e.message || e), "err");
      }
    };
  });

  box.querySelectorAll(".remindBtn").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await withButtonFeedback(btn, async () => {
          const id = btn.closest(".task").dataset.id;
          await api(`/api/slack/remind/${id}`, { method: "POST", body: "{}" });
          term(`reminded #${id} on Slack`, "ok");
        }, { busyText: "Sending…", doneText: "Sent" });
      } catch (e) {
        term(String(e.message || e), "err");
      }
    };
  });

  outreachTaskId = meeting.tasks.find((t) => t.helper_type === "outreach")?.id || meeting.tasks[0]?.id || null;
}

async function refreshMeeting() {
  if (!meetingId) return;
  const m = await api(`/api/meetings/${meetingId}`);
  if ($("meetingMeta")) $("meetingMeta").textContent = `#${m.id} · ${m.status} · ${m.tasks.length} tasks`;
  renderTasks(m);
  const ready = ["extracted", "approved", "distributed"].includes(m.status);
  const canSend = ["extracted", "approved", "distributed"].includes(m.status);
  if ($("approveBtn")) $("approveBtn").disabled = !["extracted", "approved"].includes(m.status);
  if ($("distributeBtn")) $("distributeBtn").disabled = !canSend;
  if ($("sendSlackBtn")) $("sendSlackBtn").disabled = !canSend;
  if ($("nudgeBtn")) $("nudgeBtn").disabled = !ready;
  if ($("recapBtn")) $("recapBtn").disabled = !ready;
  if ($("deleteBtn")) $("deleteBtn").disabled = false;
  if ($("extractBtn")) $("extractBtn").disabled = false;
  await refreshMeetingList();
  setLive(`#${m.id} · ${m.status} · ${m.tasks.length} tasks`);
}

async function sendToSlack() {
  if (!meetingId) throw new Error("Save a meeting first");
  const m = await api(`/api/meetings/${meetingId}`);
  if (["extracted", "draft"].includes(m.status)) {
    try {
      await api(`/api/meetings/${meetingId}/approve`, { method: "POST", body: "{}" });
    } catch (_) {
      /* approve clear tasks only */
    }
  }
  await api(`/api/meetings/${meetingId}/distribute`, { method: "POST", body: "{}" });
  await refreshMeeting();
  await refreshSlackStatus();
  term("Sent to Slack", "ok");
  showView("actions");
}

/* —— actions —— */
async function extractAndShowFlow() {
  if (!meetingId) throw new Error("Save or upload first");
  term("Splitting to teams & people…", "cmd");
  await api(`/api/meetings/${meetingId}/extract`, { method: "POST", body: "{}" });
  try {
    await api(`/api/meetings/${meetingId}/approve`, { method: "POST", body: "{}" });
  } catch (_) {
    /* unclear owners still show on flowchart */
  }
  await refreshMeeting();
  showView("actions");
  if ($("pageTitle")) $("pageTitle").textContent = "Admin";
  if ($("pageSub")) $("pageSub").textContent = "Meeting → teams → people → tasks";
  term("Assignment flowchart ready", "ok");
}

$("uploadBtn").onclick = async () => {
  try {
    if (!$("consent").checked) throw new Error("Confirm consent first");
    const file = $("uploadFile").files[0];
    if (!file) throw new Error("Choose a file first");
    term(`upload ${file.name}`, "cmd");
    const fd = new FormData();
    fd.append("consent_accepted", "true");
    fd.append("title", $("title").value || file.name);
    fd.append("language_note", $("lang").value);
    fd.append("organiser_email", $("orgEmail").value);
    fd.append("organiser_name", "Organiser");
    fd.append("file", file);
    const res = await fetch("/api/meetings/upload", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail ? JSON.stringify(data.detail) : res.statusText);
    meetingId = data.id;
    $("transcript").value = data.transcript || "";
    term(`ingested meeting #${data.id}`, "ok");
    await extractAndShowFlow();
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

$("createBtn").onclick = async () => {
  try {
    if (!$("consent").checked) throw new Error("Confirm consent first");
    term("ingest transcript", "cmd");
    const m = await api("/api/meetings", {
      method: "POST",
      body: JSON.stringify({
        title: $("title").value,
        transcript: $("transcript").value,
        language_note: $("lang").value,
        organiser_name: "Organiser",
        organiser_email: $("orgEmail").value,
        consent_accepted: true,
      }),
    });
    meetingId = m.id;
    term(`meeting #${m.id} saved`, "ok");
    await extractAndShowFlow();
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

$("extractBtn").onclick = async () => {
  try {
    await extractAndShowFlow();
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

if ($("approveBtn")) {
  $("approveBtn").onclick = async () => {
    try {
      await withButtonFeedback(
        $("approveBtn"),
        async () => {
          await api(`/api/meetings/${meetingId}/approve`, { method: "POST", body: "{}" });
          await refreshMeeting();
          term("Approved", "ok");
        },
        { busyText: "Approving…", doneText: "Approved ✓" }
      );
    } catch (e) {
      term(String(e.message || e), "err");
    }
  };
}

async function onSendSlackClick(ev) {
  const btn = ev?.currentTarget || $("sendSlackBtn") || $("distributeBtn");
  try {
    await withButtonFeedback(
      btn,
      async () => {
        term("Sending to Slack…", "cmd");
        await sendToSlack();
      },
      { busyText: "Sending…", doneText: "Sent ✓" }
    );
  } catch (e) {
    term(String(e.message || e), "err");
  }
}
if ($("distributeBtn")) $("distributeBtn").onclick = onSendSlackClick;
if ($("sendSlackBtn")) $("sendSlackBtn").onclick = onSendSlackClick;

$("nudgeBtn").onclick = async () => {
  try {
    await withButtonFeedback(
      $("nudgeBtn"),
      async () => {
        term("nudge owners", "cmd");
        const r = await api(`/api/meetings/${meetingId}/nudge?force=true`, { method: "POST", body: "{}" });
        term(JSON.stringify(r.results || r), "ok");
      },
      { busyText: "Reminding…", doneText: "Reminded ✓" }
    );
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

$("recapBtn").onclick = async () => {
  try {
    await withButtonFeedback(
      $("recapBtn"),
      async () => {
        term("generate recap", "cmd");
        const r = await api(`/api/meetings/${meetingId}/recap`, { method: "POST", body: "{}" });
        term(r.text.split("\n")[0], "ok");
        log(r.text);
      },
      { busyText: "Building…", doneText: "Ready ✓" }
    );
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

$("deleteBtn").onclick = async () => {
  try {
    await withButtonFeedback(
      $("deleteBtn"),
      async () => {
        term(`delete meeting #${meetingId}`, "cmd");
        await api(`/api/meetings/${meetingId}`, { method: "DELETE" });
        meetingId = null;
        $("tasks").innerHTML = `<div class="empty">Meeting data deleted.</div>`;
        if ($("orgFlow")) $("orgFlow").innerHTML = `<div class="empty">Upload a recording to see the flowchart.</div>`;
        $("meetingMeta").textContent = "No meeting selected.";
        await refreshMeetingList();
        term("deleted", "ok");
      },
      { busyText: "Deleting…", doneText: "Deleted" }
    );
  } catch (e) {
    term(String(e.message || e), "err");
  }
};

if ($("editTaskCancelBtn")) $("editTaskCancelBtn").onclick = () => closeTaskEditModal();
if ($("editTaskSaveBtn")) {
  $("editTaskSaveBtn").onclick = async () => {
    try {
      await withButtonFeedback($("editTaskSaveBtn"), () => saveTaskEdit(), {
        busyText: "Saving…",
        doneText: "Saved ✓",
      });
    } catch (e) {
      if ($("editTaskStatus")) $("editTaskStatus").textContent = String(e.message || e);
      term(String(e.message || e), "err");
    }
  };
}
if ($("taskEditModal")) {
  $("taskEditModal").addEventListener("click", (e) => {
    if (e.target === $("taskEditModal")) closeTaskEditModal();
  });
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeTaskEditModal();
});


/* Hidden legacy loaders — kept for optional manual use, not shown in UI */
if ($("demoBtn")) $("demoBtn").onclick = () => runDemoLang("hi_en", "English + Hindi");
if ($("loadHiEn")) $("loadHiEn").onclick = () => runDemoLang("en", "English");
if ($("loadAr")) $("loadAr").onclick = () => runDemoLang("ar", "Arabic");
if ($("demoArLongBtn")) $("demoArLongBtn").onclick = () => runDemoLang("ar_long", "Arabic long");
if ($("helpersRunBtn")) {
  $("helpersRunBtn").onclick = async () => {
    if (!meetingId) {
      term("Save a meeting first", "err");
      return;
    }
    try {
      await withButtonFeedback(
        $("helpersRunBtn"),
        async () => {
          const r = await api(`/api/meetings/${meetingId}/helpers/run`, { method: "POST", body: "{}" });
          if ($("helpersLog")) {
            $("helpersLog").style.display = "block";
            $("helpersLog").textContent = JSON.stringify(r, null, 2);
          }
          term(`helpers: ${(r.artifacts || []).length} artifacts`, "ok");
          await refreshMeeting();
        },
        { busyText: "Running…", doneText: "Helpers ✓" }
      );
    } catch (e) {
      term(String(e.message || e), "err");
    }
  };
}

if ($("chatCompose")) {
  $("chatCompose").onsubmit = async (e) => {
    e.preventDefault();
    if (!meetingId || !chatSelected) {
      term("Pick someone on the right first", "err");
      return;
    }
    const text = ($("chatInput").value || "").trim();
    if (!text) return;
    try {
      const r = await api(`/api/meetings/${meetingId}/chat/dm`, {
        method: "POST",
        body: JSON.stringify({
          to_name: chatSelected.name,
          to_email: chatSelected.email,
          text,
          from_name: "You",
        }),
      });
      $("chatInput").value = "";
      renderChat(r);
      term(`Sent to ${chatSelected.name}`, "ok");
    } catch (err) {
      term(String(err.message || err), "err");
    }
  };
}

$("refreshMeetingsBtn").onclick = () => refreshMeetingList();
$("auditBtn").onclick = () => refreshAuditTable();

$("slackSaveBtn").onclick = async () => {
  const body = {
    webhook_url: $("slackWebhook").value.trim(),
    default_channel: $("slackChannel").value.trim(),
    email_map: $("slackEmailMap").value.trim() || "{}",
  };
  const token = $("slackBotToken").value.trim();
  if (token) body.bot_token = token;
  const r = await api("/api/slack/config", { method: "POST", body: JSON.stringify(body) });
  $("slackBotToken").value = "";
  $("slackLog").textContent = JSON.stringify(r, null, 2);
  await refreshSlackStatus();
  term("slack config saved", "ok");
};

$("slackTestBtn").onclick = async () => {
  term("slack test message", "cmd");
  const r = await api("/api/slack/test", { method: "POST", body: "{}" });
  $("slackLog").style.display = "block";
  $("slackLog").textContent = JSON.stringify(r, null, 2);
  term(JSON.stringify(r.config || r), r.error ? "err" : "ok");
  await refreshSlackStatus();
};

if ($("slackDemoProfilesBtn")) {
  $("slackDemoProfilesBtn").onclick = async () => {
    const btn = $("slackDemoProfilesBtn");
    btn.disabled = true;
    term("creating solo demo profiles (separate chats)", "cmd");
    try {
      const r = await api("/api/slack/setup-demo-profiles", { method: "POST", body: "{}" });
      $("slackLog").style.display = "block";
      $("slackLog").textContent = JSON.stringify(r, null, 2);
      if (r.ok) {
        term(r.how_to_view || "demo profiles ready", "ok");
      } else {
        const scopes = (r.scope_fix && r.scope_fix.add_scopes) || [];
        term(r.hint || r.how_to_view || "need bot scopes", "err");
        if (scopes.length) term("Add scopes: " + scopes.join(", "), "sys");
        if (r.scope_fix && r.scope_fix.oauth_url) term(r.scope_fix.oauth_url, "sys");
      }
      await refreshSlackStatus();
      await loadSlackForm();
    } catch (e) {
      if ($("slackLog")) {
        $("slackLog").style.display = "block";
        $("slackLog").textContent = String(e.message || e);
      }
      term(String(e.message || e), "err");
    } finally {
      btn.disabled = false;
    }
  };
}

if ($("slackDemoBtn")) {
  $("slackDemoBtn").onclick = async () => {
    try {
      const r = await api("/api/demo/slack", { method: "POST", body: "{}" });
      meetingId = r.meeting_id;
      outreachTaskId = r.outreach_task_id || outreachTaskId;
      if ($("slackLog")) $("slackLog").textContent = JSON.stringify(r, null, 2);
      await refreshMeeting();
      showView("actions");
      term(`Demo #${meetingId} sent to Slack`, "ok");
    } catch (e) {
      term(String(e.message || e), "err");
    }
  };
}

/* —— Company timeline dashboard —— */
function pct(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${Math.round(n * 100)}%`;
}

let tlChartMeetings = [];

function metricBar(label, value, color) {
  const v = Math.min(1, Math.max(0, Number(value) || 0));
  return `<div class="tl-metric">
    <span>${escapeHtml(label)}</span><strong>${pct(v)}</strong>
    <div class="bar"><i style="width:${(v * 100).toFixed(1)}%;background:${color}"></i></div>
  </div>`;
}

function fillAnalysisPane(m) {
  if (!m) return;
  const band = m.analysis?.band || "stable";
  if ($("tlAnalysisTitle")) $("tlAnalysisTitle").textContent = `${m.key || "#" + m.meeting_id} · ${m.title || "Meeting"}`;
  if ($("tlAnalysisSub")) {
    $("tlAnalysisSub").textContent = `${m.corpus ? "Corpus eval" : "Live upload"} · ${(m.held_at || "").slice(0, 10)} · lang ${m.language || "—"} · ${m.status}`;
  }
  const body = $("tlAnalysisBody");
  if (!body) return;
  const st = m.tasks || {};
  body.innerHTML = `
    <span class="tl-band ${escapeAttr(band)}">${escapeHtml(band)} health ${pct(m.health)}</span>
    ${metricBar("Extract F1", m.extract_f1, "#f97316")}
    ${metricBar("Precision", m.extract_precision, "#fb7185")}
    ${metricBar("Recall", m.extract_recall, "#c084fc")}
    ${metricBar("Owner accuracy", m.owner_accuracy, "#60a5fa")}
    ${metricBar("Intent macro-F1", m.intent_macro_f1, "#a3e635")}
    ${metricBar("Completion", m.completion_rate, "#2dd4bf")}
    ${metricBar("Slip rate", m.slip_rate, "#f87171")}
    ${metricBar("Nudge / task", m.nudge_intensity, "#94a3b8")}
    <div class="tl-metric"><span>Tasks</span><strong>${st.done || 0}/${st.total || 0} done · ${m.nudges || 0} nudges · ${m.escalations || 0} esc</strong></div>
    <ul class="tl-drivers">${(m.analysis?.drivers || []).map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ul>
    ${m.eval_notes ? `<p class="meta" style="margin-top:0.55rem">${escapeHtml(m.eval_notes)}</p>` : ""}
  `;
}

function renderTlChart(series, meetings) {
  const svg = $("tlChart");
  if (!svg) return;
  tlChartMeetings = meetings || [];
  const W = 720;
  const H = 320;
  const pad = { l: 48, r: 22, t: 28, b: 42 };
  const labels = series.labels || [];
  const n = Math.max(labels.length, 1);
  const innerW = W - pad.l - pad.r;
  const innerH = H - pad.t - pad.b;
  const xAt = (i) => pad.l + (n === 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const yAt = (v) => pad.t + innerH * (1 - Math.min(1, Math.max(0, Number(v) || 0)));

  const lines = [
    { key: "extract_f1", color: "#f97316", width: 2.6 },
    { key: "extract_precision", color: "#fb7185", width: 1.5, dash: "4 3" },
    { key: "extract_recall", color: "#c084fc", width: 1.5, dash: "2 3" },
    { key: "completion_rate", color: "#2dd4bf", width: 2.2 },
    { key: "owner_accuracy", color: "#60a5fa", width: 1.7 },
    { key: "intent_macro_f1", color: "#a3e635", width: 1.7, dash: "5 4" },
    { key: "health", color: "#fbbf24", width: 2.4 },
    { key: "slip_rate", color: "#f87171", width: 1.4, dash: "3 2" },
    { key: "nudge_intensity", color: "#94a3b8", width: 1.3, dash: "1 3" },
  ];

  const grid = [0, 0.2, 0.4, 0.6, 0.8, 1]
    .map((g) => {
      const y = yAt(g);
      return `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-width="1"/>
        <text x="${pad.l - 8}" y="${y + 3}" text-anchor="end" fill="#64748b" font-size="10" font-family="IBM Plex Mono, monospace">${Math.round(g * 100)}</text>`;
    })
    .join("");

  // corpus vs live band behind points
  const bands = meetings
    .map((m, i) => {
      const x = xAt(i);
      const w = n === 1 ? innerW : innerW / Math.max(n - 1, 1);
      const fill = m.corpus ? "rgba(59,130,246,0.08)" : "rgba(249,115,22,0.07)";
      return `<rect x="${(x - w / 2).toFixed(1)}" y="${pad.t}" width="${w.toFixed(1)}" height="${innerH}" fill="${fill}" />`;
    })
    .join("");

  const pathFor = (arr, color, width, dash) => {
    if (!arr || !arr.length) return "";
    const d = arr.map((v, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
    const dashAttr = dash ? ` stroke-dasharray="${dash}"` : "";
    return `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linejoin="round" stroke-linecap="round"${dashAttr} opacity="0.95"/>`;
  };

  const seriesPaths = lines.map((ln) => pathFor(series[ln.key] || [], ln.color, ln.width, ln.dash)).join("");

  // vertical hover targets + dots on health line
  const health = series.health || series.extract_f1 || [];
  const markers = labels
    .map((lb, i) => {
      const m = meetings[i] || {};
      const cx = xAt(i);
      const cy = yAt(health[i] || 0);
      const fill = m.corpus ? "#60a5fa" : "#fb923c";
      return `
        <line class="vguide" data-i="${i}" x1="${cx}" y1="${pad.t}" x2="${cx}" y2="${pad.t + innerH}" stroke="transparent" stroke-width="18"/>
        <circle class="node" data-i="${i}" cx="${cx}" cy="${cy}" r="5.5" fill="${fill}" stroke="#0f172a" stroke-width="2"/>
        <rect class="hit-zone" data-i="${i}" x="${cx - 14}" y="${pad.t}" width="28" height="${innerH}" fill="transparent" />
        <text x="${cx}" y="${H - 14}" text-anchor="middle" font-size="11" font-family="IBM Plex Mono, monospace" fill="${m.corpus ? "#93c5fd" : "#fdba74"}">${escapeHtml(lb)}</text>`;
    })
    .join("");

  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = `${bands}${grid}${seriesPaths}${markers}
    <text x="${pad.l}" y="16" fill="#64748b" font-size="10" font-family="IBM Plex Mono, monospace">score % · corpus band blue · live band amber</text>`;

  const tip = $("tlHoverTip");
  const activate = (i, clientX, clientY) => {
    const m = tlChartMeetings[i];
    if (!m) return;
    fillAnalysisPane(m);
    svg.querySelectorAll(".node").forEach((c) => {
      const on = Number(c.getAttribute("data-i")) === i;
      c.setAttribute("r", on ? "7.5" : "5.5");
      c.setAttribute("stroke", on ? "#f8fafc" : "#0f172a");
    });
    svg.querySelectorAll(".vguide").forEach((g) => {
      g.setAttribute("stroke", Number(g.getAttribute("data-i")) === i ? "rgba(248,250,252,0.25)" : "transparent");
    });
    if (tip) {
      tip.hidden = false;
      tip.innerHTML = `<div class="tip-k">${escapeHtml(m.key || "#" + m.meeting_id)} · health ${pct(m.health)}</div>
        F1 ${pct(m.extract_f1)} · own ${pct(m.owner_accuracy)} · done ${pct(m.completion_rate)}<br/>
        slip ${pct(m.slip_rate)} · nudges ${m.nudges || 0}`;
      const wrap = tip.parentElement;
      if (wrap && clientX != null) {
        const rect = wrap.getBoundingClientRect();
        tip.style.left = `${Math.min(rect.width - 190, Math.max(8, clientX - rect.left + 8))}px`;
        tip.style.top = `${Math.min(rect.height - 70, Math.max(8, clientY - rect.top + 8))}px`;
      }
    }
  };

  svg.querySelectorAll(".hit-zone").forEach((z) => {
    z.addEventListener("mousemove", (e) => activate(Number(z.getAttribute("data-i")), e.clientX, e.clientY));
    z.addEventListener("mouseenter", (e) => activate(Number(z.getAttribute("data-i")), e.clientX, e.clientY));
  });
  svg.addEventListener("mouseleave", () => {
    if (tip) tip.hidden = true;
  });

  // default pane = best health or last corpus
  const prefer = [...tlChartMeetings].reverse().find((m) => m.corpus) || tlChartMeetings[tlChartMeetings.length - 1];
  if (prefer) fillAnalysisPane(prefer);
}

function renderTlRadar(insights, series) {
  const svg = $("tlRadar");
  if (!svg) return;
  const axes = [
    { key: "extract", label: "Extract", value: Number(insights.mean_extract_f1 || 0) },
    { key: "health", label: "Health", value: Number(insights.mean_health || 0) },
    { key: "owner", label: "Owner", value: avgArr(series.owner_accuracy) },
    { key: "intent", label: "Intent", value: avgArr(series.intent_macro_f1) },
    { key: "complete", label: "Done", value: avgArr(series.completion_rate) },
    { key: "follow", label: "Follow", value: Math.max(0, 1 - avgArr(series.slip_rate)) },
  ];
  const cx = 140;
  const cy = 120;
  const R = 78;
  const n = axes.length;
  const pt = (i, v) => {
    const ang = -Math.PI / 2 + (i / n) * Math.PI * 2;
    const r = R * Math.min(1, Math.max(0, v));
    return [cx + r * Math.cos(ang), cy + r * Math.sin(ang)];
  };
  const rings = [0.25, 0.5, 0.75, 1]
    .map((s) => {
      const d = axes
        .map((_, i) => {
          const [x, y] = pt(i, s);
          return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join("") + "Z";
      return `<path d="${d}" fill="none" stroke="#e5e7eb" stroke-width="1"/>`;
    })
    .join("");
  const spokes = axes
    .map((a, i) => {
      const [x, y] = pt(i, 1);
      const [lx, ly] = pt(i, 1.18);
      return `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="#e5e7eb"/>
        <text x="${lx}" y="${ly}" text-anchor="middle" dominant-baseline="middle" font-size="10" fill="#6b7280" font-family="IBM Plex Mono, monospace">${a.label}</text>`;
    })
    .join("");
  const poly = axes
    .map((a, i) => {
      const [x, y] = pt(i, a.value || 0);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join("") + "Z";
  const dots = axes
    .map((a, i) => {
      const [x, y] = pt(i, a.value || 0);
      return `<circle cx="${x}" cy="${y}" r="3.5" fill="#E8202A"/>`;
    })
    .join("");
  svg.innerHTML = `${rings}${spokes}
    <path d="${poly}" fill="rgba(232,32,42,0.15)" stroke="#E8202A" stroke-width="2"/>
    ${dots}`;
}

function avgArr(arr) {
  const vals = (arr || []).map(Number).filter((n) => Number.isFinite(n));
  if (!vals.length) return 0;
  return vals.reduce((a, b) => a + b, 0) / vals.length;
}

function sparkline(traj, color) {
  const vals = (traj?.completion || []).map((v) => (v == null ? null : Number(v)));
  const W = 220;
  const H = 54;
  const pad = 6;
  const xs = vals.length || 1;
  const xAt = (i) => pad + (i / Math.max(xs - 1, 1)) * (W - pad * 2);
  const yAt = (v) => pad + (1 - Math.min(1, Math.max(0, v))) * (H - pad * 2);
  let d = "";
  vals.forEach((v, i) => {
    if (v == null) return;
    d += `${d && !d.endsWith(" ") ? "" : ""}${d.includes("M") && !d.endsWith("M") ? "L" : d ? "L" : "M"}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)} `;
  });
  // rebuild path properly
  const parts = [];
  vals.forEach((v, i) => {
    if (v == null) return;
    parts.push(`${parts.length ? "L" : "M"}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`);
  });
  const path = parts.join(" ");
  const dots = vals
    .map((v, i) =>
      v == null
        ? ""
        : `<circle cx="${xAt(i)}" cy="${yAt(v)}" r="2.4" fill="${color}" />`
    )
    .join("");
  return `<svg class="emp-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <path d="${path}" fill="none" stroke="${color}" stroke-width="2"/>
    ${dots}
  </svg>`;
}

function renderEmployees(empPayload) {
  const box = $("tlEmpGrid");
  if (!box) return;
  const people = empPayload?.employees || [];
  if (!people.length) {
    box.innerHTML = `<div class="empty">No employee stats yet — seed corpus first.</div>`;
    return;
  }
  const teamColor = { Marketing: "#fb923c", Tech: "#60a5fa", Ops: "#2dd4bf" };
  box.innerHTML = people
    .map((e) => {
      const color = teamColor[e.team] || "#f97316";
      const cycle =
        e.median_cycle_hours != null ? `${e.median_cycle_hours}h` : "—";
      return `<article class="emp-card team-${escapeAttr(e.team || "")}">
        <div class="emp-top">
          <div>
            <div class="emp-name">${escapeHtml(e.name)}</div>
            <div class="emp-role">${escapeHtml(e.team || "")} · ${escapeHtml(e.role || "")}</div>
            <div class="emp-best">Best at <span>${escapeHtml(e.best_at || "General")}</span></div>
          </div>
        </div>
        <div class="emp-stats">
          <div class="emp-stat"><span>Done</span><strong>${pct(e.completion_rate)}</strong></div>
          <div class="emp-stat"><span>Cycle</span><strong>${escapeHtml(cycle)}</strong></div>
          <div class="emp-stat"><span>Score</span><strong>${pct(e.reliability)}</strong></div>
        </div>
        ${sparkline(e.trajectory, color)}
        <div class="emp-spark-cap"><span>completion trajectory</span><span>${e.tasks_done}/${e.tasks_total} tasks · ${e.nudges} nudges</span></div>
        <div class="xai-card">
          <div class="xai-k">local owner brief</div>
          <p>${escapeHtml(e.name)} leads on <strong>${escapeHtml(e.best_at || "execution")}</strong>.
          Median finish ${escapeHtml(cycle)}; reliability ${pct(e.reliability)}.
          Nudge load ${e.nudge_per_task}/task across ${(e.trajectory?.labels || []).length} meetings.</p>
        </div>
      </article>`;
    })
    .join("");
}

function renderTlRail(data) {
  const box = $("tlRail");
  if (!box) return;
  const meetings = data.meetings || [];
  const next = data.next_slot || {};
  const nodes = meetings
    .map((m, idx) => {
      const key = m.key || `M${String(m.sequence || idx + 1).padStart(2, "0")}`;
      const when = (m.held_at || "").slice(0, 10);
      const st = m.tasks || {};
      const donePct = st.total ? Math.round(((st.done || 0) / st.total) * 100) : 0;
      return `<li class="tl-node ${m.corpus ? "corpus" : "live"}" data-id="${m.meeting_id}">
        <div class="dot" aria-hidden="true"></div>
        <div class="tl-node-body">
          <div class="tl-node-top">
            <div>
              <div class="tkey">${escapeHtml(key)} · ${m.corpus ? "corpus eval" : "live"} · ${donePct}% complete</div>
              <div class="ttitle">${escapeHtml(m.title)}</div>
            </div>
            <button type="button" class="secondary tl-open" data-id="${m.meeting_id}">Open</button>
          </div>
          <div class="tmeta">${escapeHtml(when)} · status ${escapeHtml(m.status || "")} · lang ${escapeHtml(m.language || "—")}</div>
          <div class="tl-bars">
            <span class="ok">${st.done || 0}/${st.total || 0} done</span>
            <span>${st.accepted || 0} accepted</span>
            <span>F1 ${pct(m.extract_f1)}</span>
            <span>P ${pct(m.extract_precision)}</span>
            <span>R ${pct(m.extract_recall)}</span>
            <span>own ${pct(m.owner_accuracy)}</span>
            <span>intent ${pct(m.intent_macro_f1)}</span>
            <span>health ${pct(m.health)}</span>
            <span class="${m.nudges ? "warn" : ""}">${m.nudges || 0} nudges</span>
            <span>${m.escalations || 0} escalations</span>
          </div>
          ${
            m.eval_notes
              ? `<div class="xai-card"><div class="xai-k">Meeting XAI note</div><p>${escapeHtml(m.eval_notes)}</p></div>`
              : ""
          }
        </div>
      </li>`;
    })
    .join("");

  const nextHtml = `<li class="tl-node next">
      <div class="dot" aria-hidden="true"></div>
      <div class="tl-node-body">
        <div class="tkey">${escapeHtml(next.label || "Next live upload")}</div>
        <div class="ttitle">Upload EN / AR recording to append</div>
        <div class="tmeta">${escapeHtml(next.hint || "")}</div>
      </div>
    </li>`;

  box.innerHTML = (nodes || `<li class="empty">No meetings yet — corpus will seed on refresh.</li>`) + nextHtml;
  box.querySelectorAll(".tl-open").forEach((btn) => {
    btn.onclick = async () => {
      meetingId = Number(btn.dataset.id);
      await refreshMeeting();
      showView("actions");
    };
  });
}

async function loadTimeline() {
  try {
    const data = await api("/api/timeline");
    const co = data.company || {};
    if ($("railCompany")) $("railCompany").textContent = co.display_name || "GreenLoop Labs";
    if ($("tlKicker")) $("tlKicker").textContent = `${co.sector || "Pilot"} · ${co.hq || ""}`;
    if ($("tlCompany")) $("tlCompany").textContent = co.display_name || "GreenLoop Labs";
    if ($("tlTagline")) $("tlTagline").textContent = co.tagline || "";
    const corpus = data.corpus || {};
    if ($("tlCorpusMeta")) {
      $("tlCorpusMeta").textContent = `${corpus.id || "corpus"} · ${corpus.current_sequence || 5}th meeting slot · ${
        corpus.seeded ? "M01–M04 seeded" : "seed pending"
      }`;
    }
    const tot = data.totals || {};
    if ($("tlHeroStats")) {
      $("tlHeroStats").innerHTML = [
        ["Meetings", tot.meetings || 0],
        ["Corpus", tot.corpus_meetings || 0],
        ["Tasks done", `${tot.tasks_done || 0}/${tot.tasks || 0}`],
        ["Nudges", tot.nudges || 0],
      ]
        .map(([k, v]) => `<div class="tl-stat"><span>${k}</span><strong>${escapeHtml(String(v))}</strong></div>`)
        .join("");
    }
    const insights = data.insights || {};
    if ($("tlInsightChips")) {
      const delta = Number(insights.f1_delta_live_vs_corpus || 0);
      $("tlInsightChips").innerHTML = [
        ["mean health", pct(insights.mean_health), "good"],
        ["corpus F1", pct(insights.corpus_mean_f1), "good"],
        ["live F1", pct(insights.live_mean_f1), delta < 0 ? "warn" : "good"],
        ["Δ live−corpus", `${delta >= 0 ? "+" : ""}${Math.round(delta * 100)}pt`, delta < 0 ? "warn" : "good"],
        ["peak", insights.peak_health_meeting || "—", ""],
        ["weakest", insights.weakest_meeting || "—", "warn"],
      ]
        .map(
          ([k, v, cls]) =>
            `<span class="tl-chip ${cls}"><strong>${escapeHtml(String(v))}</strong> ${escapeHtml(k)}</span>`
        )
        .join("");
    }
    renderTlChart(data.series || {}, data.meetings || []);
    renderTlRadar(insights, data.series || {});
    renderEmployees(data.employees || {});
    renderTlRail(data);

    const ml = data.ml || {};
    const ex = ml.extract_corpus || {};
    const intent = ml.intent || {};
    const liveTag = ex.trained || ml.pipeline?.trained_at ? "live-trained" : "report";
    if ($("tlMlBlock")) {
      $("tlMlBlock").innerHTML = `<dl>
        <dt>Extract mean F1 (${liveTag})</dt><dd>${pct(ex.mean_extract_f1)}</dd>
        <dt>Owner accuracy</dt><dd>${pct(ex.mean_owner_accuracy)}</dd>
        <dt>Intent macro-F1</dt><dd>${pct(intent.test_macro_f1)}</dd>
        <dt>Intent test accuracy</dt><dd>${pct(intent.test_accuracy)}</dd>
        <dt>Mean health (timeline)</dt><dd>${pct(insights.mean_health)}</dd>
        <dt>Follow-ups (nudge+esc)</dt><dd>${insights.total_followups ?? "—"}</dd>
        <dt>Train / test rows</dt><dd>${intent.n_train || "—"} / ${intent.n_test || "—"}</dd>
        <dt>Languages</dt><dd>${escapeHtml((ex.languages || []).join(", ") || "en, hi+en, ar")}</dd>
        <dt>Drift</dt><dd>${escapeHtml((ml.drift && ml.drift.status) || "—")}</dd>
        <dt>Pipeline</dt><dd>${escapeHtml((ml.pipeline && ml.pipeline.extract) || "local TF-IDF + NER")}</dd>
      </dl>
      <div class="xai-card">
        <div class="xai-k">Training claim</div>
        <p>${escapeHtml(ml.honesty || "Train & score corpus to refresh live extract + intent metrics on M01–M04 gold.")}</p>
      </div>`;
    }

    const acts = data.activity || [];
    if ($("tlActivity")) {
      if (!acts.length) {
        $("tlActivity").innerHTML = `<div class="empty">No follow-up events yet.</div>`;
      } else {
        $("tlActivity").innerHTML = acts
          .slice(0, 12)
          .map((a) => {
            const when = (a.created_at || "").replace("T", " ").slice(0, 16);
            return `<div class="act"><div class="when">${escapeHtml(when)}</div>
              <div><span class="etype">${escapeHtml(a.event_type)}</span>
              <span class="meta">mtg #${a.meeting_id ?? "—"}</span></div></div>`;
          })
          .join("");
      }
    }
    setLive(`${co.display_name || "GreenLoop"} · ${tot.meetings || 0} meetings on timeline`);
  } catch (e) {
    term(String(e.message || e), "err");
  }
}

if ($("tlRefreshBtn")) $("tlRefreshBtn").onclick = () => loadTimeline();
if ($("tlReseedBtn")) {
  $("tlReseedBtn").onclick = async () => {
    try {
      term("Re-seeding corpus M01–M05…", "cmd");
      const r = await api("/api/timeline/seed?force=true", { method: "POST", body: "{}" });
      term(`corpus ${r.seeded ? "seeded" : r.reason} · ${(r.meetings || []).length} meetings`, "ok");
      await loadTimeline();
      await refreshMeetingList();
    } catch (e) {
      term(String(e.message || e), "err");
    }
  };
}
if ($("tlTrainBtn")) {
  $("tlTrainBtn").onclick = async () => {
    try {
      await withButtonFeedback(
        $("tlTrainBtn"),
        async () => {
          if ($("tlTrainMeta")) $("tlTrainMeta").textContent = "Training intent + scoring extract on M01–M04…";
          term("corpus train + eval…", "cmd");
          const r = await api("/api/timeline/train", { method: "POST", body: "{}" });
          const f1 = r?.extract?.aggregate?.mean_extract_f1;
          const acc = r?.intent?.test_accuracy;
          if ($("tlTrainMeta")) {
            $("tlTrainMeta").textContent = `Live scores written · extract F1 ${pct(f1)} · intent acc ${pct(acc)}`;
          }
          term(`trained · F1 ${pct(f1)} · intent ${pct(acc)}`, "ok");
          await loadTimeline();
        },
        { busyText: "Training…", doneText: "Scored ✓" }
      );
    } catch (e) {
      if ($("tlTrainMeta")) $("tlTrainMeta").textContent = String(e.message || e);
      term(String(e.message || e), "err");
    }
  };
}

(async function init() {
  try { await loadConsent(); } catch (_) { /* optional */ }
  try { await loadSamples(); } catch (_) { /* optional */ }
  await refreshSlackStatus();
  try { await loadSlackForm(); } catch (_) { /* optional */ }
  await refreshMeetingList();
  try {
    const co = await api("/api/company");
    if ($("railCompany") && co.company) $("railCompany").textContent = co.company.display_name || "GreenLoop Labs";
  } catch (_) { /* optional */ }
  try {
    const mem = await api("/api/members");
    rosterNames = (mem.members || []).map((m) => m.name).filter(Boolean);
  } catch (_) { /* optional */ }
  setLive("upload a recording");
})();
