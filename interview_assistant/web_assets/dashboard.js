"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("source-form");
const model = {
  inbox: null,
  state: null,
  token: "",
  preview: new URLSearchParams(window.location.search).get("preview") === "1",
  busy: "",
  sourceId: "",
  demoRound: "",
  queuedEmails: new Set(),
  sampleReadings: new Map(),
  readings: new Map(),
  previews: new Map(),
};
const dateFormat = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Bangkok",
});
const importLabels = {
  mailpit: "Read Mailpit", upload: "Process files", text: "Process text",
};
const methods = { html_table: "Python (table)", labeled_text: "Python (fields)" };
const statuses = { ready: "Ready", queued: "Queued", sent: "Sent" };

function countLabel(count, unit) {
  return count + " " + unit + (count === 1 ? "" : "s");
}

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

function notice(message, tone = "info") {
  const element = byId("notice");
  element.hidden = !message;
  element.dataset.tone = tone;
  element.textContent = message;
}

async function getJson(path, options) {
  const url = new URL(path, window.location.href);
  if (model.preview) url.searchParams.set("preview", "1");
  const response = await fetch(url, options).catch(() => {
    throw new Error("Connection failed. Try again.");
  });
  const data = await response.json().catch(() => ({}));
  if (data.inbox) model.inbox = data.inbox;
  if (data.token) model.token = data.token;
  if (data.state) model.state = data.state;
  if (data.access_required && model.state) {
    model.state = { ...model.state, demo_only: true, can_send: false };
  }
  if (data.source_previews) {
    for (const [id, preview] of Object.entries(data.source_previews)) model.previews.set(id, preview);
  }
  if (!response.ok) throw new Error(data.error || "Request failed. Try again.");
  return data;
}

function sourceMode() {
  return form.elements.source.value;
}

function pendingEmails() {
  return [...model.queuedEmails].filter((id) => !model.sampleReadings.has(id));
}

function failedEmails() {
  return [...model.queuedEmails].filter((id) => model.sampleReadings.get(id)?.error);
}

function emailsToProcess() {
  const pending = pendingEmails();
  return pending.length || !model.state ? pending : failedEmails();
}

function activeSources() {
  if (sourceMode() === "demo") return model.inbox?.sources || [];
  return (model.state?.sources || []).filter((item) => model.readings.has(item.id));
}

function visibleSources(sources) {
  const search = byId("search").value.trim().toLocaleLowerCase();
  const freeFormOnly = byId("source-filter").value === "free-form";
  return sources.filter((item) => !model.queuedEmails.has(item.id) && (!freeFormOnly || item.free_form)
    && [item.subject, item.sender].some((value) => value.toLocaleLowerCase().includes(search)));
}

function sourceTitle(item) {
  return item.subject || "No subject";
}

function showSourceOptions(open) {
  byId("source-options").hidden = !open;
  byId("source-toggle").setAttribute("aria-expanded", String(open));
}

function openEmailButton(item, list) {
  const open = node("button", "open-source");
  open.type = "button";
  open.setAttribute("aria-current", String(item.id === model.sourceId));
  open.append(node("strong", "", sourceTitle(item)));
  open.addEventListener("click", () => {
    model.sourceId = item.id;
    render();
    list.querySelector('[aria-current="true"]')?.focus({ preventScroll: true });
  });
  return open;
}

function queueEmails(items) {
  if (model.busy || !items.length) return;
  for (const item of items) model.queuedEmails.add(item.id);
  model.state = null;
  model.sourceId = items.at(-1).id;
  notice("");
  render();
  const stack = byId("analysis-content");
  stack.scrollTop = 0;
  stack.querySelector('[aria-current="true"]')?.focus();
}

function returnEmail(item) {
  model.queuedEmails.delete(item.id);
  model.state = null;
  model.sourceId = item.id;
  notice("");
  render();
  const next = byId("source-list").querySelector('[aria-current="true"]')
    || byId("analysis-content").querySelector('[aria-current="true"]') || byId("search");
  next.focus();
}

function renderSourceList(sources, demo) {
  byId("source-card").hidden = !demo;
  if (!demo) return;
  const list = byId("source-list");
  const scrollTop = list.scrollTop;
  list.replaceChildren();
  byId("queue-visible").disabled = !!model.busy || !sources.length;
  if (!sources.length) {
    list.append(node("li", "empty", model.inbox ? "No emails to show." : "Loading emails…"));
    return;
  }
  for (const item of sources) {
    const row = node("li", "source-row");
    row.classList.toggle("active", item.id === model.sourceId);
    const move = node("button", "queue-button", "Add");
    move.type = "button";
    move.disabled = !!model.busy;
    move.setAttribute("aria-label", "Queue " + sourceTitle(item));
    move.addEventListener("click", () => queueEmails([item]));
    row.append(openEmailButton(item, list), move);
    list.append(row);
  }
  list.scrollTop = scrollTop;
}

function renderSourcePreview(item) {
  const sender = byId("email-preview-sender");
  const body = byId("email-preview-body");
  const hint = byId("email-preview-hint");
  byId("email-preview-heading").textContent = item ? sourceTitle(item) : "Email preview";
  sender.textContent = item?.sender ? "From " + item.sender : "";
  sender.hidden = !sender.textContent;
  hint.hidden = true;
  if (!item || !item.available) {
    body.textContent = item ? "Source unavailable." : "";
    return;
  }
  const previews = model.previews;
  const preview = previews.get(item.id);
  if (preview && !preview.loading) {
    body.textContent = preview.error || preview.body || "Empty email.";
    hint.hidden = !preview.truncated;
    return;
  }
  body.textContent = "Loading email…";
  if (preview) return;
  previews.set(item.id, { loading: true });
  const query = new URLSearchParams({ id: item.id });
  if (sourceMode() === "demo") query.set("originals", "1");
  getJson("/api/source?" + query)
    .then(({ source }) => previews.set(item.id, source))
    .catch((error) => previews.set(item.id, { error: error.message }))
    .finally(() => {
      if (model.sourceId === item.id && model.previews === previews) renderSourcePreview(item);
    });
}

function renderReadingDetails(reading, content) {
  if (reading.error) {
    let message = reading.error;
    if (message.includes("GEMINI_API_KEY")) {
      message = model.inbox?.demo_only ? "Open your private link to use Gemini." : "Set up Gemini to process this email.";
    }
    content.append(node("p", "review-note", message));
  }
  for (const reason of reading.reviews) content.append(node("p", "review-note", reason));
  for (const appointment of reading.appointments) {
    const card = node("article", "appointment");
    card.append(node("h3", "", appointment.name), node("p", "", appointment.position),
      node("p", "appointment-time", dateFormat.format(new Date(appointment.starts_at))));
    if (appointment.source_quote) card.append(node("blockquote", "", appointment.source_quote));
    content.append(card);
  }
}

function readingStatus(reading, running) {
  if (running) return ["running", "Processing"];
  if (!reading) return ["waiting", "Queued"];
  if (reading.error) return ["review", "Failed"];
  if (reading.reviews.length) return ["review", "Needs review"];
  if (reading.relevant === false) return ["skipped", "Skipped"];
  return ["done", "Processed"];
}

function renderAnalysis(queue, demo, show) {
  byId("analysis-panel").hidden = !show;
  if (!show) return;
  const results = demo ? model.sampleReadings : model.readings;
  const readings = queue.map((item) => results.get(item.id));
  const pending = readings.filter((reading) => !reading).length;
  const failed = readings.filter((reading) => reading?.error).length;
  const completed = readings.length - pending - failed;
  const running = demo && model.busy === "import" ? emailsToProcess() : [];
  const calls = readings.reduce((total, reading) => total + (reading?.gemini_calls || 0), 0);
  const stats = [];
  if (completed) stats.push(completed + " processed");
  if (running.length) stats.push(running.length + " processing");
  else if (pending) stats.push(pending + " queued");
  if (failed) stats.push(failed + " failed");
  if (readings.some(Boolean)) stats.push(countLabel(calls, "Gemini call"));
  byId("run-stats").textContent = stats.join(" · ");
  const list = byId("analysis-content");
  const scrollTop = list.scrollTop;
  list.replaceChildren();
  if (!queue.length) list.append(node("li", "empty", "No emails in this round."));
  for (const item of queue) {
    const reading = results.get(item.id);
    const active = item.id === model.sourceId;
    const card = node("li", "reading-card");
    card.classList.toggle("active", active);
    const header = node("div", "reading-header");
    header.append(openEmailButton(item, list));
    if (demo) {
      const moveBack = node("button", "text-button move-back", "Remove");
      moveBack.type = "button";
      moveBack.disabled = !!model.busy;
      moveBack.setAttribute("aria-label", "Remove " + sourceTitle(item) + " from queue");
      moveBack.addEventListener("click", () => returnEmail(item));
      header.append(moveBack);
    }
    const [status, label] = readingStatus(reading, running.includes(item.id));
    const meta = node("div", "reading-meta");
    meta.append(node("span", "tag " + status, label));
    card.append(header, meta);
    if (reading) {
      const summary = [];
      if (reading.gemini_calls) summary.push(countLabel(reading.gemini_calls, "Gemini call"));
      else if (methods[reading.method]) summary.push(methods[reading.method]);
      else if (reading.already_saved) summary.push("Saved result");
      if (reading.appointments.length) summary.push(countLabel(reading.appointments.length, "interview"));
      if (summary.length) meta.append(node("span", "hint", summary.join(" · ")));
      if (active) {
        const details = node("div", "reading-details");
        renderReadingDetails(reading, details);
        if (details.childElementCount) card.append(details);
      }
    }
    list.append(card);
  }
  list.scrollTop = scrollTop;
}

function renderLine(show) {
  byId("line-preview").hidden = !show;
  if (!show) return;
  const state = model.state;
  const list = byId("line-messages");
  list.replaceChildren();
  const messages = state?.messages || [];
  for (const message of messages) {
    const card = node("article", "line-message");
    card.classList.toggle("related", message.source_ids.includes(model.sourceId));
    const heading = node("header", "message-heading");
    heading.append(node("h3", "", message.position), node("span", "tag " + message.status, statuses[message.status]));
    card.append(heading);
    if (message.recipient) card.append(node("small", "", "To " + message.recipient));
    card.append(node("pre", "", message.text));
    list.append(card);
  }
  if (!messages.length) {
    let emptyText = "Process emails to preview messages.";
    if (state?.other_pending_appointments) emptyText = "No new messages.";
    else if (state?.sent_appointments) emptyText = "Interviews already sent.";
    else if (state) emptyText = "No interviews to send.";
    list.append(node("p", "empty", emptyText));
  }
  let text = "";
  if (state?.waiting) {
    if (state.demo_only) text = "Open your private link to send.";
    else if (state.setup_required?.length) text = "Set up LINE to send.";
    else if (state.invalid_line_routes || !state.destinations_ready) text = "Check LINE recipients.";
  } else if (state?.other_pending_appointments) {
    text = "Select the full batch to retry.";
  } else if (state?.sent_appointments && state.demo_round) {
    text = "Start a new round to send again.";
  }
  const detail = byId("send-detail");
  detail.textContent = text;
  detail.hidden = !text;
  const button = byId("send-button");
  button.disabled = !!model.busy || !state?.can_send;
  button.textContent = model.busy === "send" ? "Sending…" : "Send to LINE";
}

function renderActions() {
  const inbox = model.inbox;
  const mailpit = form.querySelector('[value="mailpit"]');
  if (mailpit.checked && !inbox?.mailpit_available) form.elements.source.value = "demo";
  for (const input of form.querySelectorAll('input[name="source"]')) {
    input.disabled = !!model.busy || (input === mailpit && !inbox?.mailpit_available);
  }
  const source = sourceMode();
  const demo = source === "demo";
  const busy = !!model.busy;
  const loadingLabel = "Processing…";
  byId("upload-field").hidden = source !== "upload";
  byId("text-field").hidden = source !== "text";
  const process = byId("process-button");
  const pending = demo ? pendingEmails().length : 0;
  const retries = demo && model.state ? failedEmails().length : 0;
  process.hidden = !demo || (!pending && !retries && !!model.state);
  process.disabled = process.hidden || !model.token || busy || !model.queuedEmails.size;
  if (model.busy === "import") process.textContent = loadingLabel;
  else if (model.busy === "preview") process.textContent = "Updating…";
  else if (pending) process.textContent = "Process " + countLabel(pending, "email");
  else if (retries) process.textContent = "Retry " + countLabel(retries, "email");
  else process.textContent = "Refresh preview";
  const button = byId("import-button");
  button.hidden = demo;
  if (!demo) button.textContent = model.busy === "import" ? loadingLabel : importLabels[source];
  button.disabled = demo || !model.token || busy
    || (source === "upload" && !byId("emails").files.length)
    || (source === "text" && !byId("email-text").value.trim());
  byId("restart-button").hidden = !model.state && !(demo && model.queuedEmails.size);
  byId("restart-button").disabled = busy;
}

function render() {
  renderActions();
  const demo = sourceMode() === "demo";
  const sources = activeSources();
  const originals = demo ? visibleSources(sources) : [];
  const catalog = new Map(sources.map((item) => [item.id, item]));
  const queue = demo ? [...model.queuedEmails].reverse().map((id) => catalog.get(id)) : sources;
  const active = [...originals, ...queue].find((item) => item.id === model.sourceId) || originals[0] || queue[0];
  model.sourceId = active?.id || "";
  const showQueue = !!(queue.length || model.state);
  byId("dashboard").classList.toggle("inbox-only", !showQueue);
  renderSourceList(originals, demo);
  renderSourcePreview(active);
  renderAnalysis(queue, demo, showQueue);
  renderLine(showQueue);
}

async function runAction(kind, path, body, headers, onSuccess) {
  if (model.busy || !model.token) return;
  model.busy = kind;
  notice("");
  render();
  try {
    const response = await getJson(path, {
      method: "POST",
      headers: { "X-Dashboard-Token": model.token, ...headers },
      body,
    });
    onSuccess(response);
  } catch (error) {
    notice(error.message, "error");
  } finally {
    model.busy = "";
    render();
  }
}

function clearResult() {
  model.state = null;
  model.readings.clear();
}

byId("source-toggle").addEventListener("click", () => showSourceOptions(byId("source-options").hidden));
byId("restart-button").addEventListener("click", () => {
  if (model.busy) return;
  clearResult();
  model.queuedEmails.clear();
  model.sampleReadings.clear();
  model.demoRound = "";
  model.sourceId = "";
  model.previews = new Map();
  form.reset();
  byId("source-filter").value = "all";
  byId("search").value = "";
  showSourceOptions(false);
  notice("");
  render();
});
form.addEventListener("change", (event) => {
  if (event.target.name === "source") {
    clearResult();
    model.sourceId = "";
    model.previews = new Map();
    notice("");
  }
  render();
});
byId("search").addEventListener("input", render);
byId("source-filter").addEventListener("change", render);
byId("queue-visible").addEventListener("click", () => queueEmails(visibleSources(activeSources())));
byId("email-text").addEventListener("input", renderActions);
byId("sample-text").addEventListener("click", () => {
  const text = byId("email-text");
  byId("email-subject").value = "";
  text.value = "Candidate: Sample Candidate\nPosition: AI Engineer\nDate: 7 Aug 2026\nTime: 10:30";
  text.focus();
  renderActions();
});

function processQueue() {
  const emailIds = [...model.queuedEmails];
  const pending = emailsToProcess();
  const body = new FormData();
  body.set("source", "selected");
  for (const id of emailIds) body.append("email_id", id);
  body.set("pending_ids", JSON.stringify(pending));
  if (model.inbox.demo_only) {
    const saved = emailIds.filter((id) => !pending.includes(id));
    const demoResults = Object.fromEntries(saved.map((id) => [id, model.sampleReadings.get(id).demoResult]));
    body.set("demo_results", JSON.stringify(demoResults));
  } else {
    body.set("demo_round", model.demoRound);
  }
  runAction(pending.length ? "import" : "preview", "/api/import", body, {}, ({ state, readings, demo_results }) => {
    model.demoRound = state.demo_round || "";
    for (const reading of readings) {
      model.sampleReadings.set(reading.id, { ...reading, demoResult: demo_results?.[reading.id] });
    }
    if (!model.queuedEmails.has(model.sourceId)) model.sourceId = (pending.length ? pending : emailIds)[0];
  });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const source = sourceMode();
  if (source === "demo") {
    if (!byId("process-button").disabled) processQueue();
    return;
  }
  if (byId("import-button").disabled) return;
  const body = new FormData(form);
  if (source !== "upload") body.delete("emails");
  if (source !== "text") {
    body.delete("subject");
    body.delete("text");
  }
  runAction("import", "/api/import", body, {}, ({ readings }) => {
    model.readings = new Map(readings.map((reading) => [reading.id, reading]));
    if (!model.readings.has(model.sourceId)) model.sourceId = model.readings.keys().next().value || "";
    byId("search").value = "";
  });
});

byId("send-button").addEventListener("click", () => {
  if (!model.state?.can_send) return;
  const payload = {
    preview_version: model.state.preview_version, email_ids: model.state.email_ids, demo_round: model.state.demo_round,
  };
  runAction("send", "/api/send", JSON.stringify(payload), { "Content-Type": "application/json" }, ({ sent, failed, errors }) => {
    const sentText = "LINE accepted " + countLabel(sent, "message") + ".";
    if (failed) {
      notice(sentText + " " + failed + " failed." + (errors?.length ? " " + errors[0] : ""), "error");
    } else {
      notice(sentText);
    }
  });
});

async function loadDashboard() {
  const access = new URLSearchParams(window.location.hash.slice(1)).get("access");
  if (access !== null) {
    const url = new URL(window.location.href);
    url.hash = "";
    window.history.replaceState(null, "", url);
    try {
      await getJson("/api/access", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ access }),
      });
      model.preview = false;
      url.searchParams.delete("preview");
      window.history.replaceState(null, "", url);
    } catch (error) {
      notice(error.message, "error");
    }
  }
  await getJson("/api/state?originals=1");
}

window.addEventListener("hashchange", () => {
  if (new URLSearchParams(window.location.hash.slice(1)).has("access")) window.location.reload();
});
loadDashboard().catch((error) => notice(error.message, "error")).finally(render);
