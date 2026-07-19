const state = {
  logs: [],
  status: null,
};

const $ = (id) => document.getElementById(id);

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  return response.json();
}

function csvValue(id) {
  return $(id).value.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
}

function runPayload() {
  const boards = [];
  if ($("boardLinkedin").checked) boards.push("LinkedIn");
  return {
    roles: csvValue("roles"),
    locations: csvValue("locations"),
    boards,
    max_applications: Number($("maxApplications").value || 5),
    duration_minutes: Number($("durationMinutes").value || 60),
    min_match_score: Number($("minScore").value || 80),
    selected_resume: $("resumeSelect").value,
    safe_mode: $("safeMode").checked,
    dry_run: $("dryRun").checked,
    tailor_resume: $("tailorResume").checked,
    job_description: $("jobDescription").value,
  };
}

function setMessage(text) {
  $("actionMessage").textContent = text;
}

function renderStatus(data) {
  state.status = data;
  const profile = data.profile;
  $("profileLine").textContent = `${profile.full_name} | ${profile.current_role}`;
  $("roles").value = profile.target_roles.join("\n");
  $("locations").value = profile.target_locations.join("\n");
  $("minScore").value = profile.min_match_score;

  const resumeSelect = $("resumeSelect");
  const previous = resumeSelect.value;
  resumeSelect.innerHTML = "";
  data.resumes.forEach((resume) => {
    const option = document.createElement("option");
    option.value = resume.path;
    option.textContent = `${resume.name} (${Math.round(resume.bytes / 1024)} KB)`;
    resumeSelect.appendChild(option);
  });
  if (previous) resumeSelect.value = previous;
  if (!resumeSelect.value && data.resumes.length) resumeSelect.value = data.resumes[0].path;

  const liveReady = $("liveReady");
  liveReady.textContent = data.live_ready ? "live ready" : "setup needed";
  liveReady.className = `pill ${data.live_ready ? "ok" : "bad"}`;
  renderPill("applyReady", "apply", data.apply_ready);
  renderPill("sheetsReady", "sheets", data.sheets_ready);
  renderPill("inboxReady", "inbox", data.inbox_ready);

  $("checks").innerHTML = "";
  data.checks.forEach((check) => {
    const row = document.createElement("div");
    row.className = "check-row";
    row.innerHTML = `<div><strong>${check.name}</strong><span>${check.detail}</span></div><div class="${check.ok ? "ok-text" : "bad-text"}">${check.ok ? "OK" : "Missing"}</div>`;
    $("checks").appendChild(row);
  });
  renderRun(data.run);
}

function renderPill(id, label, ok) {
  const element = $(id);
  element.textContent = `${label}: ${ok ? "ready" : "missing"}`;
  element.className = `pill ${ok ? "ok" : "bad"}`;
}

function renderRun(run) {
  $("runStatus").textContent = run.status;
  $("statusDot").className = `dot ${run.status}`;
  $("metricDiscovered").textContent = run.discovered;
  $("metricApplied").textContent = run.applied;
  $("metricSkipped").textContent = run.skipped;
  $("metricFailed").textContent = run.failed;
  $("startBtn").disabled = run.status === "running" || run.status === "stopping";
  $("stopBtn").disabled = !(run.status === "running" || run.status === "stopping");
  if (run.logs) {
    state.logs = run.logs;
    renderLogs();
  }
}

function renderLogs() {
  $("logs").textContent = state.logs.slice(-200).join("\n");
  $("logs").scrollTop = $("logs").scrollHeight;
}

async function loadStatus() {
  const data = await requestJson("/api/status");
  renderStatus(data);
}

async function loadApplications() {
  const data = await requestJson("/api/applications");
  const body = $("applicationsBody");
  body.innerHTML = "";
  data.records.forEach((record) => {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${record.applied_at || ""}</td>
      <td>${record.company}</td>
      <td>${record.role}</td>
      <td>${record.match_score}</td>
      <td>${record.status}</td>
      <td>${record.resume_name || ""}</td>
    `;
    body.appendChild(row);
  });
}

async function startRun() {
  setMessage("Starting...");
  const data = await requestJson("/api/run/start", {
    method: "POST",
    body: JSON.stringify(runPayload()),
  });
  renderRun(data);
  setMessage(`Run ${data.run_id} started.`);
}

async function stopRun() {
  setMessage("Stopping...");
  const data = await requestJson("/api/run/stop", { method: "POST", body: "{}" });
  renderRun(data);
  setMessage("Stop requested.");
}

async function tailorResume() {
  setMessage("Tailoring resume...");
  const payload = runPayload();
  const data = await requestJson("/api/resume/tailor", {
    method: "POST",
    body: JSON.stringify({
      selected_resume: payload.selected_resume,
      role: payload.roles[0] || "Target Role",
      company: "Target Company",
      job_description: payload.job_description,
    }),
  });
  setMessage(`Generated ${data.name}`);
  await loadStatus();
}

function connectEvents() {
  const source = new EventSource("/events");
  source.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data);
      if (payload.status) renderRun(payload);
    } catch {
      state.logs.push(event.data);
      renderLogs();
    }
  };
}

function wire() {
  $("refreshBtn").addEventListener("click", async () => { await loadStatus(); await loadApplications(); });
  $("reloadAppsBtn").addEventListener("click", loadApplications);
  $("clearLogsBtn").addEventListener("click", () => { state.logs = []; renderLogs(); });
  $("startBtn").addEventListener("click", () => startRun().catch((error) => setMessage(error.message)));
  $("stopBtn").addEventListener("click", () => stopRun().catch((error) => setMessage(error.message)));
  $("tailorBtn").addEventListener("click", () => tailorResume().catch((error) => setMessage(error.message)));
}

wire();
loadStatus().then(loadApplications).catch((error) => setMessage(error.message));
connectEvents();
