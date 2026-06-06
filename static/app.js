// MANIM Engine — frontend controller
// Calls the FastAPI backend, polls job status, renders the result.

const $ = (sel) => document.querySelector(sel);

const promptEl   = $("#prompt");
const qualityEl  = $("#quality");
const genBtn     = $("#generate-btn");
const jobCard    = $("#active-job");
const jobTitle   = $("#job-title");
const jobPrompt  = $("#job-prompt");
const statusPill = $("#status-pill");
const timelineEl = $("#timeline");
const resultEl   = $("#result");
const videoEl    = $("#video");
const codeEl     = $("#generated-code");
const errorEl    = $("#error");
const jobsListEl = $("#jobs-list");
const healthEl   = $("#health");

let currentJobId = null;
let pollTimer = null;

document.querySelectorAll(".chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    promptEl.value = btn.dataset.example;
    promptEl.focus();
  });
});

genBtn.addEventListener("click", startGeneration);
promptEl.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") startGeneration();
});

async function startGeneration() {
  const prompt = promptEl.value.trim();
  if (prompt.length < 4) {
    promptEl.focus();
    return;
  }
  genBtn.disabled = true;
  genBtn.textContent = "Submitting…";

  try {
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ prompt, quality: qualityEl.value }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      showFatal(`Failed to start job: ${err.detail || res.statusText}`);
      return;
    }
    const { job_id } = await res.json();
    currentJobId = job_id;
    openJobCard(job_id, prompt);
    startPolling(job_id);
  } catch (e) {
    showFatal(`Network error: ${e.message}`);
  } finally {
    genBtn.disabled = false;
    genBtn.textContent = "Generate animation";
  }
}

function openJobCard(jobId, prompt) {
  jobCard.hidden = false;
  jobTitle.textContent = `Job ${jobId}`;
  jobPrompt.textContent = prompt;
  timelineEl.innerHTML = "";
  resultEl.hidden = true;
  errorEl.hidden = true;
  setStatus("queued");
  jobCard.scrollIntoView({ behavior: "smooth", block: "start" });
}

function setStatus(status) {
  statusPill.textContent = status;
  statusPill.className = `status-pill ${status}`;
}

function startPolling(jobId) {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => pollJob(jobId), 1500);
  pollJob(jobId);
}

async function pollJob(jobId) {
  try {
    const res = await fetch(`/api/jobs/${jobId}`);
    if (!res.ok) return;
    const job = await res.json();
    renderJob(job);
    if (job.status === "done" || job.status === "failed") {
      clearInterval(pollTimer);
      pollTimer = null;
      loadHistory();
    }
  } catch (e) {
    // transient — keep polling
  }
}

function renderJob(job) {
  setStatus(job.status);

  timelineEl.innerHTML = "";
  for (const evt of job.events) {
    const li = document.createElement("li");
    li.className = `stage-${evt.stage}`;
    const t = new Date(evt.ts * 1000).toLocaleTimeString();
    const detail = Object.keys(evt.data || {}).length ? ` — ${JSON.stringify(evt.data)}` : "";
    li.textContent = `${t} · ${evt.stage}${detail}`;
    timelineEl.appendChild(li);
  }

  if (job.status === "done") {
    resultEl.hidden = false;
    errorEl.hidden = true;
    videoEl.src = `/api/video/${job.job_id}?t=${Date.now()}`;
    codeEl.textContent = job.code || "";
  } else if (job.status === "failed") {
    errorEl.hidden = false;
    errorEl.textContent = job.error || "Unknown failure";
    if (job.code) {
      resultEl.hidden = false;
      videoEl.removeAttribute("src");
      videoEl.style.display = "none";
      codeEl.textContent = job.code;
    }
  }
}

function showFatal(msg) {
  jobCard.hidden = false;
  errorEl.hidden = false;
  errorEl.textContent = msg;
  resultEl.hidden = true;
}

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const h = await res.json();
    if (h.anthropic_configured) {
      healthEl.textContent = `● ready · ${h.model}`;
      healthEl.className = "health ok";
    } else {
      healthEl.textContent = "✗ ANTHROPIC_API_KEY missing";
      healthEl.className = "health bad";
    }
  } catch {
    healthEl.textContent = "✗ backend unreachable";
    healthEl.className = "health bad";
  }
}

async function loadHistory() {
  try {
    const res = await fetch("/api/jobs");
    const { jobs } = await res.json();
    if (!jobs.length) {
      jobsListEl.innerHTML = '<li class="empty">No jobs yet.</li>';
      return;
    }
    jobsListEl.innerHTML = "";
    for (const j of jobs.slice(0, 12)) {
      const li = document.createElement("li");
      li.className = "job-item";
      li.innerHTML = `
        <span class="job-snippet">${escapeHtml(j.prompt)}</span>
        <span class="status-pill ${j.status}">${j.status}</span>
      `;
      li.addEventListener("click", () => {
        currentJobId = j.job_id;
        openJobCard(j.job_id, j.prompt);
        pollJob(j.job_id);
        if (j.status !== "done" && j.status !== "failed") startPolling(j.job_id);
      });
      jobsListEl.appendChild(li);
    }
  } catch {
    /* ignore */
  }
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

loadHealth();
loadHistory();
setInterval(loadHealth, 15000);
