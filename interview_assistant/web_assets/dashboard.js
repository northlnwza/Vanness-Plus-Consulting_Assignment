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
  selected: new Set(),
  readings: new Map(),
  previews: new Map(),
  geminiCalls: 0,
};
const dateFormat = new Intl.DateTimeFormat("th-TH-u-ca-gregory", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Bangkok",
});
const importLabels = {
  demo: "ประมวลผลที่เลือก", mailpit: "อ่าน Mailpit", upload: "อ่านไฟล์อีเมล", text: "อ่านข้อความ",
};
const methods = { html_table: "Python · ตาราง", labeled_text: "Python · ฟิลด์", ai: "Gemini · ข้อความอิสระ" };
const statuses = { ready: "รอส่ง", queued: "อยู่ในคิว", sent: "ส่งแล้ว" };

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
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (data.inbox) model.inbox = data.inbox;
  if (data.token) model.token = data.token;
  if (data.state) model.state = data.state;
  if (data.access_required && model.state) {
    model.state = { ...model.state, demo_only: true, can_send: false };
  }
  if (data.readings) {
    model.readings = new Map(data.readings.map((reading) => [reading.id, reading]));
    model.geminiCalls = data.result.gemini_calls;
  }
  if (data.source_previews) {
    for (const [id, preview] of Object.entries(data.source_previews)) model.previews.set(id, preview);
  }
  if (!response.ok) throw new Error(data.error || "ติดต่อเซิร์ฟเวอร์ไม่สำเร็จ");
  return data;
}

function sourceMode() {
  return form.elements.source.value;
}

function activeSources() {
  if (sourceMode() === "demo") return model.inbox?.sources || [];
  return (model.state?.sources || []).filter((item) => model.readings.has(item.id));
}

function visibleSources() {
  const search = byId("search").value.trim().toLocaleLowerCase();
  const freeFormOnly = sourceMode() === "demo" && byId("source-filter").value === "free-form";
  return activeSources().filter((item) => (!freeFormOnly || item.free_form)
    && [item.subject, item.sender].some((value) => value.toLocaleLowerCase().includes(search)));
}

function sourceTitle(item) {
  return item.subject || "อีเมลไม่มีหัวข้อ";
}

function showSourceOptions(open) {
  byId("source-options").hidden = !open;
  byId("source-toggle").setAttribute("aria-expanded", String(open));
}

function renderSourceList() {
  const list = byId("source-list");
  const scrollTop = list.scrollTop;
  const sources = visibleSources();
  if (!sources.some((item) => item.id === model.sourceId)) model.sourceId = sources[0]?.id || "";
  list.replaceChildren();
  byId("selection-tools").hidden = sourceMode() !== "demo";
  byId("select-visible").disabled = !!model.busy || !sources.length;
  byId("select-visible").textContent = sources.length && sources.every((item) => model.selected.has(item.id))
    ? "ยกเลิกรายการที่แสดง" : "เลือกรายการที่แสดง";

  if (!sources.length) {
    list.append(node("p", "empty", model.inbox ? "ไม่มีอีเมลในรายการนี้" : "กำลังโหลดอีเมล…"));
    return;
  }
  for (const item of sources) {
    const row = node("div", "source-row");
    row.classList.toggle("active", item.id === model.sourceId);
    if (sourceMode() === "demo") {
      const checkbox = node("input", "source-check");
      checkbox.type = "checkbox";
      checkbox.value = item.id;
      checkbox.checked = model.selected.has(item.id);
      checkbox.disabled = !!model.busy;
      checkbox.setAttribute("aria-label", "เลือก " + sourceTitle(item));
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) model.selected.add(item.id);
        else model.selected.delete(item.id);
        model.sourceId = item.id;
        render();
        Array.from(list.querySelectorAll("input")).find((input) => input.value === item.id)?.focus({ preventScroll: true });
      });
      row.append(checkbox);
    }
    const open = node("button", "open-source");
    open.type = "button";
    open.setAttribute("aria-pressed", String(item.id === model.sourceId));
    open.append(node("strong", "", sourceTitle(item)));
    if (item.free_form) open.append(node("small", "sample-format", "ข้อความอิสระ"));
    open.addEventListener("click", () => {
      model.sourceId = item.id;
      render();
      list.querySelector('button[aria-pressed="true"]')?.focus({ preventScroll: true });
    });
    row.append(open);
    list.append(row);
  }
  list.scrollTop = scrollTop;
}

function renderSourcePreview() {
  const item = activeSources().find((source) => source.id === model.sourceId);
  const sender = byId("email-preview-sender");
  const body = byId("email-preview-body");
  const hint = byId("email-preview-hint");
  byId("email-preview-heading").textContent = item ? sourceTitle(item) : "เลือกอีเมลเพื่อเปิดอ่าน";
  sender.textContent = item?.sender ? "จาก " + item.sender : "";
  sender.hidden = !sender.textContent;
  hint.hidden = true;
  if (!item || !item.available) {
    body.textContent = item ? "อัปโหลดไฟล์ต้นฉบับเพื่อเปิดอ่าน" : "ข้อความต้นฉบับจะแสดงที่นี่";
    return;
  }
  const previews = model.previews;
  const preview = previews.get(item.id);
  if (preview && !preview.loading) {
    body.textContent = preview.error || preview.body || "อีเมลฉบับนี้ไม่มีข้อความ";
    hint.hidden = !preview.truncated;
    return;
  }
  body.textContent = "กำลังเปิดอีเมล…";
  if (preview) return;
  previews.set(item.id, { loading: true });
  const query = new URLSearchParams({ id: item.id });
  if (sourceMode() === "demo") query.set("originals", "1");
  getJson("/api/source?" + query)
    .then(({ source }) => previews.set(item.id, source))
    .catch((error) => previews.set(item.id, { error: error.message }))
    .finally(() => {
      if (model.sourceId === item.id && model.previews === previews) renderSourcePreview();
    });
}

function reasonText(reason) {
  return reason.replace(/^Row (\d+): /, "รายการที่ $1 · ")
    .replace("Missing interview date or time", "วันหรือเวลานัดไม่ครบ")
    .replace("AI fields could not be verified against the email body", "ตรวจยืนยันข้อมูลกับต้นฉบับไม่ได้");
}

function renderAnalysis() {
  const panel = byId("analysis-panel");
  panel.hidden = !model.state;
  if (!model.state) return;
  byId("run-stats").textContent = "อีเมลรอบนี้ " + model.readings.size + " ฉบับ · Gemini " + model.geminiCalls + " ครั้ง";
  const content = byId("analysis-content");
  content.replaceChildren();
  const reading = model.readings.get(model.sourceId);
  if (!reading) {
    content.append(node("p", "hint", "เลือกอีเมลที่ประมวลผลแล้วเพื่อดูผลของฉบับนั้น"));
    return;
  }
  const method = methods[reading.method] || (reading.gemini_calls ? methods.ai
    : reading.error ? "ข้อความอิสระ"
    : reading.already_saved ? "ใช้ผลที่บันทึกไว้" : "อีเมลทั่วไป");
  const route = node("div", "reading-route");
  route.append(node("strong", "", method), node("small", "", "Gemini " + reading.gemini_calls + " ครั้ง"));
  content.append(route);
  if (reading.already_saved && reading.method) {
    content.append(node("p", "hint", "คิว LINE ใช้รายการที่บันทึกจากรอบก่อน"));
  }
  if (reading.error) {
    let message = reading.error;
    if (message.includes("GEMINI_API_KEY")) {
      message = model.state.demo_only ? "เปิดลิงก์ส่วนตัวเพื่อประมวลผลด้วย Gemini" : "ตั้ง GEMINI_API_KEY สำหรับเซิร์ฟเวอร์นี้";
    }
    content.append(node("p", "review-note", message));
  }
  for (const reason of reading.reviews) content.append(node("p", "review-note", reasonText(reason)));
  if (reading.relevant === false) content.append(node("p", "hint", "ข้ามอีเมลฉบับนี้ตามหัวข้อ"));
  for (const appointment of reading.appointments) {
    const card = node("article", "appointment");
    card.append(node("h3", "", appointment.name), node("p", "", appointment.position),
      node("p", "appointment-time", dateFormat.format(new Date(appointment.starts_at))));
    if (appointment.source_quote) {
      card.append(node("small", "", "ข้อความอ้างอิง"), node("blockquote", "", appointment.source_quote));
    }
    content.append(card);
  }
}

function selectionChanged() {
  const scope = model.state?.email_ids;
  return !!scope && (scope.length !== model.selected.size || scope.some((id) => !model.selected.has(id)));
}

function renderLine() {
  byId("line-preview").hidden = !model.state;
  if (!model.state) return;
  const state = model.state;
  const list = byId("line-messages");
  list.replaceChildren();
  for (const message of state.messages) {
    const card = node("article", "line-message");
    card.classList.toggle("related", message.source_ids.includes(model.sourceId));
    const heading = node("header", "message-heading");
    heading.append(node("h3", "", message.position), node("span", "tag " + message.status, statuses[message.status]));
    card.append(heading);
    if (message.recipient) card.append(node("small", "", "ถึง " + message.recipient));
    card.append(node("pre", "", message.text));
    list.append(card);
  }
  if (!state.messages.length) list.append(node("p", "empty", "ยังไม่มีนัดที่พร้อมทำสรุป"));
  let text = "ชุดนี้ไม่มีข้อความรอส่ง";
  if (state.demo_only) text = "เปิดลิงก์ส่วนตัว (DASHBOARD_ACCESS_LINK) แล้วประมวลผลอีเมลเพื่อส่ง LINE";
  else if (state.setup_required?.length) text = "ตั้งค่า " + state.setup_required.join(", ");
  else if (state.invalid_line_routes || (state.waiting && !state.destinations_ready)) text = "ตรวจค่าผู้รับ LINE ของแต่ละตำแหน่ง";
  else if (selectionChanged()) text = "ประมวลผลรายการที่เลือกก่อนส่ง";
  else if (state.waiting) text = "ส่งตามข้อความและผู้รับที่แสดง";
  else if (state.sent) text = "ส่งแล้ว " + state.sent + " ข้อความ · เลือกอีเมลฉบับอื่นเพื่อส่งรอบใหม่";
  byId("send-detail").textContent = text;
  const button = byId("send-button");
  button.disabled = !!model.busy || !state.can_send || selectionChanged();
  button.textContent = model.busy === "send" ? "กำลังส่ง…"
    : state.waiting ? "ส่ง LINE · " + state.waiting + " ข้อความ" : "ส่ง LINE";
}

function renderActions() {
  const inbox = model.inbox;
  const mailpit = form.querySelector('[value="mailpit"]');
  if (mailpit.checked && !inbox?.mailpit_available) form.elements.source.value = "demo";
  for (const input of form.querySelectorAll('input[name="source"]')) {
    input.disabled = !!model.busy || (input === mailpit && !inbox?.mailpit_available);
  }
  const source = sourceMode();
  byId("upload-field").hidden = source !== "upload";
  byId("text-field").hidden = source !== "text";
  const hint = byId("gemini-hint");
  const needsGemini = source === "demo" && inbox?.sources.some((item) => item.free_form && model.selected.has(item.id));
  hint.hidden = !needsGemini || !!inbox.gemini_available;
  hint.textContent = inbox?.demo_only ? "ใช้ลิงก์ส่วนตัวเพื่อทดสอบ Gemini API" : "เพิ่ม GEMINI_API_KEY เพื่ออ่านตัวอย่างข้อความอิสระ";
  const button = byId("import-button");
  button.textContent = model.busy === "import" ? "กำลังประมวลผล…"
    : importLabels[source] + (source === "demo" && model.selected.size ? " · " + model.selected.size + " ฉบับ" : "");
  button.disabled = !model.token || !!model.busy
    || (source === "demo" && !model.selected.size)
    || (source === "upload" && !byId("emails").files.length)
    || (source === "text" && !byId("email-text").value.trim());
  byId("restart-button").hidden = !model.state;
  byId("restart-button").disabled = !!model.busy;
}

function render() {
  byId("dashboard").classList.toggle("inbox-only", !model.state);
  renderSourceList();
  renderSourcePreview();
  renderAnalysis();
  renderLine();
  renderActions();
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
  model.geminiCalls = 0;
}

byId("source-toggle").addEventListener("click", () => showSourceOptions(byId("source-options").hidden));
byId("restart-button").addEventListener("click", () => {
  if (model.busy) return;
  clearResult();
  model.selected.clear();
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
  if (event.target.name === "source") clearResult();
  render();
});
byId("search").addEventListener("input", render);
byId("source-filter").addEventListener("change", render);
byId("select-visible").addEventListener("click", () => {
  const sources = visibleSources();
  const clear = sources.every((item) => model.selected.has(item.id));
  for (const item of sources) {
    if (clear) model.selected.delete(item.id);
    else model.selected.add(item.id);
  }
  render();
});
byId("email-text").addEventListener("input", renderActions);
byId("sample-text").addEventListener("click", () => {
  const text = byId("email-text");
  byId("email-subject").value = "";
  text.value = "ชื่อผู้สมัคร: ผู้สมัครเดโม\nตำแหน่ง: AI Engineer\nวันที่สัมภาษณ์: 7 ส.ค. 2569\nเวลาสัมภาษณ์: 10:30 น.";
  text.focus();
  renderActions();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (byId("import-button").disabled) return;
  const source = sourceMode();
  const body = new FormData(form);
  if (source !== "upload") body.delete("emails");
  if (source !== "text") {
    body.delete("subject");
    body.delete("text");
  }
  if (source === "demo") {
    body.set("source", "selected");
    for (const id of model.selected) body.append("email_id", id);
  }
  runAction("import", "/api/import", body, {}, () => {
    if (!model.readings.has(model.sourceId)) model.sourceId = model.readings.keys().next().value || "";
    if (source !== "demo") byId("search").value = "";
  });
});

byId("send-button").addEventListener("click", () => {
  if (!model.state?.can_send || selectionChanged()) return;
  const payload = { preview_version: model.state.preview_version, email_ids: model.state.email_ids };
  runAction("send", "/api/send", JSON.stringify(payload), { "Content-Type": "application/json" }, ({ sent, failed, errors }) => {
    if (failed) {
      notice("LINE ตอบรับ " + sent + " ข้อความ · ค้าง " + failed + " ข้อความ" + (errors?.length ? " · " + errors[0] : ""), "error");
    } else {
      notice("LINE ตอบรับแล้ว " + sent + " ข้อความ");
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
