"use strict";

const byId = (id) => document.getElementById(id);
const embeddedPreview = byId("embedded-preview");
const model = {
  state: null,
  token: "",
  selected: "",
  filter: "all",
  view: "summaries",
  busy: "",
};
const sourceForm = byId("source-form");
const statuses = { ready: "รอส่ง", queued: "อยู่ในคิว", sent: "ส่งแล้ว" };
const importLabels = { demo: "โหลดชุดเดโม", mailpit: "อ่าน Mailpit", upload: "อ่านไฟล์อีเมล" };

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
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (data.state) {
    const previous = model.state?.messages.find((item) => item.id === model.selected);
    model.state = data.state;
    if (previous && !model.state.messages.some((item) => item.id === model.selected)) {
      model.selected = model.state.messages.find((item) => item.position === previous.position)?.id || "";
    }
  }
  if (data.token) model.token = data.token;
  if (!response.ok) throw new Error(data.error || "ติดต่อเซิร์ฟเวอร์ไม่สำเร็จ");
  return data;
}

function visibleMessages() {
  const search = byId("search").value.trim().toLocaleLowerCase();
  return (model.state?.messages || []).filter((item) => {
    const matchesFilter = model.filter === "all" || (model.filter === "sent" ? item.status === "sent" : item.status !== "sent");
    return matchesFilter && item.text.toLocaleLowerCase().includes(search);
  });
}

function renderList() {
  const reviews = model.state?.reviews || [];
  const messages = visibleMessages();
  const reviewView = model.view === "reviews";
  byId("search-field").hidden = reviewView;
  byId("filters").hidden = reviewView;
  byId("list-heading").textContent = reviewView ? "รายการรอตรวจ" : "สรุปตามตำแหน่ง";
  byId("list-count").textContent = reviewView ? reviews.length : messages.length;
  const reviewsCount = byId("review-count");
  reviewsCount.textContent = reviews.length;
  reviewsCount.hidden = !reviews.length;
  const list = byId("summaries");
  list.replaceChildren();

  if (reviewView) {
    for (const review of reviews) {
      const row = node("div", "review-row", review.reason);
      row.append(node("small", "", review.email_id));
      list.append(row);
    }
    if (!reviews.length) list.append(node("p", "empty", "ไม่มีรายการรอตรวจ"));
    return;
  }

  if (!messages.some((item) => item.id === model.selected)) {
    model.selected = messages[0]?.id || "";
  }
  for (const [index, item] of messages.entries()) {
    const row = node("button", "summary");
    row.type = "button";
    row.setAttribute("aria-pressed", String(item.id === model.selected));
    const initials = item.position.split(/\s+/).slice(0, 2).map((word) => word.charAt(0)).join("");
    const role = node("span", "role-text");
    role.append(node("strong", "role-title", item.position), node("span", "role-count", item.appointments + " นัด"));
    const chevron = node("span", "chevron", "›");
    chevron.setAttribute("aria-hidden", "true");
    row.append(node("span", "role-icon tone-" + (index % 6), initials), role,
      node("span", "tag " + item.status, statuses[item.status]), chevron);
    row.addEventListener("click", () => {
      model.selected = item.id;
      render();
      const selected = list.querySelector('button[aria-pressed="true"]');
      if (selected) selected.focus({ preventScroll: true });
    });
    list.append(row);
  }
  if (!messages.length) {
    list.append(node("p", "empty", model.state?.messages.length
      ? "ไม่พบสรุปตามเงื่อนไขที่เลือก"
      : "โหลดชุดเดโมหรือเลือกแหล่งอีเมลเพื่อสร้างสรุป"));
  }
}

function renderPreview() {
  const messages = model.state?.messages || [];
  const item = messages.find((message) => message.id === model.selected);
  let recipient = "เลือกสรุปเพื่อดูข้อความ";
  if (item && model.state.demo_only) recipient = "ตัวอย่างจากอีเมลสมมติ";
  else if (item) recipient = item.recipient ? "ถึง " + item.recipient : "กำหนดผู้รับใน LINE ก่อนส่ง";
  byId("preview-recipient").textContent = recipient;
  byId("preview-text").textContent = item?.text || "สรุปข้อความจะปรากฏที่นี่หลังอ่านอีเมล";
  byId("preview-index").textContent = item ? (messages.indexOf(item) + 1) + " / " + messages.length : "";
}

function renderActions() {
  const state = model.state;
  const mailpit = sourceForm.querySelector('[value="mailpit"]');
  const upload = sourceForm.querySelector('[value="upload"]');
  mailpit.disabled = state?.mailpit_available === false || !!embeddedPreview;
  upload.disabled = !!state?.demo_only || !!embeddedPreview;
  if ((mailpit.checked && mailpit.disabled) || (upload.checked && upload.disabled)) {
    sourceForm.elements.source.value = "demo";
  }
  const source = sourceForm.elements.source.value;
  byId("upload-field").hidden = source !== "upload";
  const importButton = byId("import-button");
  importButton.textContent = model.busy === "import" ? "กำลังอ่านอีเมล…" : importLabels[source];
  importButton.disabled = !model.token || !!model.busy || (source === "upload" && !byId("emails").files.length);
  const sendButton = byId("send-button");
  sendButton.disabled = !!model.busy || !state?.can_send;
  sendButton.firstElementChild.textContent = model.busy === "send" ? "กำลังส่ง…" : "Final · ส่ง LINE";
  byId("send-heading").textContent = state?.waiting
    ? state.waiting + " ข้อความรอส่ง"
    : state?.sent ? "ส่งแล้ว " + state.sent + " ข้อความ" : "ยังไม่มีข้อความรอส่ง";
  let detail = "ตรวจตัวอย่างข้อความก่อนกดส่ง";
  if (embeddedPreview) detail = "เปิดหน้าเว็บจากเซิร์ฟเวอร์เพื่อส่ง LINE";
  else if (state?.demo_only) detail = "เปิดลิงก์ส่วนตัวเพื่อทดลองส่ง LINE จริง";
  else if (state?.setup_required?.length) {
    detail = "ตั้งค่า " + state.setup_required.join(", ");
    if (state.hosted) detail += " ใน Vercel Production แล้ว Redeploy";
  } else if (state?.invalid_line_routes) detail = "ตรวจรูปแบบ JSON ใน LINE_ROLE_ROUTES";
  else if (state && !state.line_configured) detail = "ตั้งค่า LINE token และผู้รับใน environment";
  else if (state?.waiting && !state.destinations_ready) detail = "ตรวจค่าปลายทาง LINE ของรายการรอส่ง";
  else if (state?.can_send) detail = "ปุ่ม Final ส่งทุกข้อความที่รอส่ง";
  else if (state?.sent) detail = "นำเข้าเมลใหม่เพื่อสร้างสรุปรอบถัดไป";
  byId("send-detail").textContent = detail;
}

function render() {
  const state = model.state;
  byId("email-count").textContent = state?.emails ?? "—";
  byId("appointment-count").textContent = state?.appointments ?? "—";
  byId("position-count").textContent = state?.positions ?? "—";
  byId("waiting-count").textContent = state?.waiting ?? "—";
  byId("connection").classList.toggle("ready", !!state?.line_configured);
  byId("line-status").textContent = embeddedPreview
    ? "พรีวิวจากไฟล์"
    : state?.demo_only ? "โหมดเดโม"
      : state?.line_configured ? "ตั้งค่าแล้ว" : state ? "รอตั้งค่า" : "กำลังโหลดการตั้งค่า";
  for (const button of document.querySelectorAll("[data-view]")) {
    const selected = button.dataset.view === model.view;
    button.classList.toggle("chosen", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  for (const button of document.querySelectorAll("[data-filter]")) {
    button.setAttribute("aria-pressed", String(button.dataset.filter === model.filter));
  }
  renderList();
  renderPreview();
  renderActions();
}

async function runAction(kind, path, body, extraHeaders, onSuccess) {
  if (model.busy || embeddedPreview) return;
  model.busy = kind;
  notice("");
  renderActions();
  try {
    const data = await getJson(path, {
      method: "POST",
      headers: { "X-Dashboard-Token": model.token, ...extraHeaders },
      body,
    });
    onSuccess(data);
  } catch (error) {
    notice(error.message, "error");
  } finally {
    model.busy = "";
    render();
  }
}

sourceForm.addEventListener("change", renderActions);
sourceForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(sourceForm);
  if (form.get("source") !== "upload") form.delete("emails");
  runAction("import", "/api/import", form, {}, ({ result }) => {
    model.filter = "all";
    model.view = "summaries";
    byId("search").value = "";
    const counts = ["อ่านใหม่ " + result.processed + " ฉบับ"];
    if (result.duplicates) counts.push("ซ้ำ " + result.duplicates + " ฉบับ");
    if (result.ignored) counts.push("ข้าม " + result.ignored + " ฉบับ");
    if (result.deferred) counts.push("รอลอง Gemini ใหม่ " + result.deferred + " ฉบับ");
    notice(counts.join(" · "), result.deferred ? "error" : "info");
  });
});

byId("send-button").addEventListener("click", () => {
  if (!model.state?.can_send) return;
  runAction("send", "/api/send", JSON.stringify({ preview_version: model.state.preview_version }), {
    "Content-Type": "application/json",
  }, ({ sent, failed, errors }) => {
    if (failed) {
      const summary = "LINE ตอบรับ " + sent + " ข้อความ · ค้าง " + failed + " ข้อความ";
      notice(errors?.length ? summary + " · " + errors[0] : summary, "error");
    } else {
      notice("LINE ตอบรับแล้ว " + sent + " ข้อความ");
    }
  });
});

byId("search").addEventListener("input", render);
for (const button of document.querySelectorAll("[data-filter]")) {
  button.addEventListener("click", () => {
    model.filter = button.dataset.filter;
    render();
  });
}
for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    model.view = button.dataset.view;
    render();
  });
}

async function loadDashboard() {
  const access = new URLSearchParams(window.location.hash.slice(1)).get("access");
  if (access !== null) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    try {
      await getJson("/api/access", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ access }),
      });
    } catch (error) {
      notice(error.message, "error");
    }
  }
  await getJson("/api/state");
}

if (embeddedPreview) {
  model.state = JSON.parse(embeddedPreview.textContent);
  notice("พรีวิวจากไฟล์ · คลิกตำแหน่งเพื่อดูตัวอย่างข้อความ");
  render();
} else {
  loadDashboard().catch((error) => notice(error.message, "error")).finally(render);
}
