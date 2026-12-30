"use strict";

const byId = (id) => document.getElementById(id);
const embeddedPreview = byId("embedded-preview");
const model = {
  state: null,
  token: "",
  selected: "",
  sourceId: "",
  sourceScope: null,
  sourcePreviews: new Map(),
  filter: "all",
  view: "sources",
  live: new URLSearchParams(window.location.search).get("mode") === "live",
  busy: "",
};
const sourceForm = byId("source-form");
const statuses = { ready: "รอส่ง", queued: "อยู่ในคิว", sent: "ส่งแล้ว" };
const sourceStatuses = { processed: "อ่านแล้ว", needs_review: "รอตรวจ", ignored: "ข้าม", deferred: "รอประมวลผล" };
const importLabels = { demo: "อ่านอีเมลทั้งหมด", mailpit: "อ่าน Mailpit", upload: "อ่านไฟล์อีเมล", text: "อ่านข้อความ" };

function hasResults() {
  return Array.isArray(model.state?.messages);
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
  if (!model.live) url.searchParams.set("preview", "1");
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (data.state) {
    const previous = model.state?.messages?.find((item) => item.id === model.selected);
    model.state = data.state;
    model.sourcePreviews = new Map(Object.entries(data.source_previews || {}));
    if (previous && !model.state.messages.some((item) => item.id === model.selected)) {
      model.selected = model.state.messages.find((item) => item.position === previous.position)?.id || "";
    }
  }
  if (data.inbox) model.state = data.inbox;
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

function visibleSources() {
  const search = byId("search").value.trim().toLocaleLowerCase();
  return (model.state?.sources || []).filter((item) => {
    return (!model.sourceScope || model.sourceScope.has(item.id))
      && [item.subject, item.sender, item.id].some((value) => value.toLocaleLowerCase().includes(search));
  });
}

function sourceTitle(item) {
  return item.subject || (item.available ? "ข้อความไม่มีหัวข้อ" : "อีเมลที่นำเข้าไว้");
}

function showView(view, ids = null) {
  model.view = view;
  model.sourceScope = ids ? new Set(ids) : null;
  byId("search").value = "";
  render();
}

function renderSourceList(list, sources) {
  if (!sources.some((item) => item.id === model.sourceId)) model.sourceId = sources[0]?.id || "";
  for (const item of sources) {
    const row = node("button", "summary");
    row.type = "button";
    row.setAttribute("aria-pressed", String(item.id === model.sourceId));
    const content = node("span", "role-text");
    content.append(node("strong", "role-title", sourceTitle(item)), node("span", "role-count mail-sender", item.sender || item.id));
    row.append(content);
    if (item.status) row.append(node("span", "tag " + item.status, sourceStatuses[item.status]));
    row.addEventListener("click", () => {
      model.sourceId = item.id;
      render();
      list.querySelector('button[aria-pressed="true"]')?.focus({ preventScroll: true });
    });
    list.append(row);
  }
  if (!sources.length) list.append(node("p", "empty", model.state ? "ไม่พบอีเมลต้นทาง" : "กำลังโหลดอีเมล…"));
}

function renderList() {
  const reviews = model.state?.reviews || [];
  const reviewView = model.view === "reviews";
  const sourceView = model.view === "sources";
  const messages = sourceView || reviewView ? [] : visibleMessages();
  const sources = sourceView ? visibleSources() : [];
  byId("search-field").hidden = reviewView;
  byId("filters").hidden = reviewView || sourceView;
  byId("source-scope").hidden = !sourceView || !model.sourceScope;
  const searchLabel = sourceView ? "ค้นหาหัวข้อหรือผู้ส่ง" : "ค้นหาตำแหน่งหรือผู้สมัคร";
  byId("search").placeholder = searchLabel;
  byId("search").setAttribute("aria-label", searchLabel);
  byId("list-heading").textContent = reviewView ? "รายการรอตรวจ" : sourceView ? "อีเมล" : "สรุปตามตำแหน่ง";
  byId("list-count").hidden = !hasResults();
  byId("list-count").textContent = reviewView ? reviews.length : sourceView ? sources.length : messages.length;
  const reviewsCount = byId("review-count");
  reviewsCount.textContent = reviews.length;
  reviewsCount.hidden = !reviews.length;
  const list = byId("summaries");
  list.replaceChildren();

  if (sourceView) {
    renderSourceList(list, sources);
    return;
  }
  if (reviewView) {
    for (const review of reviews) {
      const row = node("div", "review-row", review.reason);
      row.append(node("small", "", review.email_id));
      if (model.state.sources?.some((item) => item.id === review.email_id)) {
        const sourceButton = node("button", "text-button", "ดูอีเมลต้นทาง");
        sourceButton.type = "button";
        sourceButton.addEventListener("click", () => showView("sources", [review.email_id]));
        row.append(sourceButton);
      }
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
    list.append(node("p", "empty", model.state?.messages?.length
      ? "ไม่พบสรุปตามเงื่อนไขที่เลือก"
      : "เลือกแหล่งอีเมลเพื่อสร้างสรุป"));
  }
}

function renderPreview() {
  const messages = model.state?.messages || [];
  const item = messages.find((message) => message.id === model.selected);
  let recipient = "เลือกสรุปเพื่อดูข้อความ";
  if (item && model.state.demo_only) recipient = "ตัวอย่างข้อความ";
  else if (item) recipient = item.recipient ? "ถึง " + item.recipient : "กำหนดผู้รับใน LINE ก่อนส่ง";
  byId("preview-recipient").textContent = recipient;
  byId("preview-text").textContent = item?.text || "สรุปข้อความจะปรากฏที่นี่หลังอ่านอีเมล";
  byId("preview-index").textContent = item ? (messages.indexOf(item) + 1) + " / " + messages.length : "";
  const count = item?.source_ids?.length || 0;
  const sourceButton = byId("related-sources");
  sourceButton.hidden = !count;
  sourceButton.textContent = "ดูอีเมลต้นทาง " + count + " ฉบับ";
}

function renderSourcePreview() {
  const item = model.state?.sources?.find((source) => source.id === model.sourceId);
  const sender = byId("email-preview-sender");
  byId("email-preview-heading").textContent = item ? sourceTitle(item) : "เลือกอีเมลเพื่อเปิดอ่าน";
  sender.textContent = item?.sender ? "จาก " + item.sender : "";
  sender.hidden = !sender.textContent;
  const body = byId("email-preview-body");
  const hint = byId("email-preview-hint");
  hint.hidden = true;
  if (!item || !item.available) {
    body.textContent = item ? "นำเข้าอีเมลฉบับเดิมอีกครั้งเพื่อเปิดอ่าน" : "ข้อความต้นทางจะแสดงที่นี่";
    return;
  }
  const previews = model.sourcePreviews;
  const preview = previews.get(item.id);
  if (preview && !preview.loading) {
    body.textContent = preview.error || preview.body || "อีเมลฉบับนี้ไม่มีข้อความ";
    hint.hidden = !preview.truncated;
    return;
  }
  body.textContent = "กำลังเปิดอีเมล…";
  if (!preview) {
    previews.set(item.id, { loading: true });
    const query = new URLSearchParams({ id: item.id });
    if (!hasResults()) query.set("originals", "1");
    getJson("/api/source?" + query)
      .then(({ source }) => previews.set(item.id, source))
      .catch((error) => previews.set(item.id, { error: error.message }))
      .finally(() => {
        if (model.view === "sources" && model.sourceId === item.id && model.sourcePreviews === previews) {
          renderSourcePreview();
        }
      });
  }
}

function renderActions() {
  const state = model.state;
  const mailpit = sourceForm.querySelector('[value="mailpit"]');
  mailpit.disabled = state?.mailpit_available === false || !!embeddedPreview;
  sourceForm.querySelector('[value="upload"]').disabled = !!embeddedPreview;
  sourceForm.querySelector('[value="text"]').disabled = !!embeddedPreview;
  if (sourceForm.querySelector('input[name="source"]:checked')?.disabled) {
    sourceForm.elements.source.value = "demo";
  }
  const source = sourceForm.elements.source.value;
  byId("upload-field").hidden = source !== "upload";
  byId("text-field").hidden = source !== "text";
  byId("demo-input-hint").hidden = !state?.demo_only || !["upload", "text"].includes(source);
  const importButton = byId("import-button");
  importButton.textContent = model.busy === "import" ? "กำลังอ่านอีเมล…" : importLabels[source];
  importButton.disabled = !model.token || !!model.busy
    || (source === "upload" && !byId("emails").files.length)
    || (source === "text" && !byId("email-text").value.trim());
  byId("restart-button").hidden = !hasResults() || !!embeddedPreview;
  byId("restart-button").disabled = !!model.busy;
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
  const inboxOnly = !hasResults();
  byId("dashboard").classList.toggle("inbox-only", inboxOnly);
  byId("result-navigation").hidden = inboxOnly;
  byId("result-stats").hidden = inboxOnly;
  byId("result-timezone").hidden = inboxOnly;
  byId("page-title").textContent = inboxOnly ? "อีเมลต้นฉบับ" : "สรุปนัดสัมภาษณ์";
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
  const sourceView = model.view === "sources";
  byId("line-preview").hidden = inboxOnly || sourceView;
  byId("email-preview").hidden = !sourceView;
  renderPreview();
  if (sourceView) renderSourcePreview();
  renderActions();
}

async function runAction(kind, path, body, extraHeaders, onSuccess) {
  if (model.busy || !model.token || embeddedPreview) return;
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

function showSourceOptions(open) {
  byId("source-options").hidden = !open;
  byId("source-toggle").setAttribute("aria-expanded", String(open));
}

byId("source-toggle").addEventListener("click", () => showSourceOptions(byId("source-options").hidden));
byId("restart-button").addEventListener("click", () => {
  if (model.busy) return;
  notice("");
  loadInbox().catch((error) => notice(error.message, "error")).finally(render);
});
sourceForm.addEventListener("change", renderActions);
byId("email-text").addEventListener("input", renderActions);
byId("sample-text").addEventListener("click", () => {
  const text = byId("email-text");
  byId("email-subject").value = "";
  text.value = "ชื่อผู้สมัคร: ผู้สมัครเดโม\nตำแหน่ง: AI Engineer\nวันที่สัมภาษณ์: 7 ส.ค. 2569\nเวลาสัมภาษณ์: 10:30 น.";
  text.focus();
  renderActions();
});
sourceForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(sourceForm);
  if (form.get("source") !== "upload") form.delete("emails");
  if (form.get("source") !== "text") {
    form.delete("subject");
    form.delete("text");
  }
  runAction("import", "/api/import", form, {}, ({ result }) => {
    model.filter = "all";
    model.sourceScope = null;
    model.view = model.state.messages.length ? "summaries" : "sources";
    byId("search").value = "";
    const counts = ["อ่านใหม่ " + result.processed + " ฉบับ"];
    if (result.duplicates) counts.push("ซ้ำ " + result.duplicates + " ฉบับ");
    if (result.ignored) counts.push("ข้าม " + result.ignored + " ฉบับ");
    if (result.deferred && model.state.demo_only) {
      counts.push("รออ่าน " + result.deferred + " ฉบับ · ลองระบุชื่อ ตำแหน่ง วันที่ และเวลาในแต่ละบรรทัด");
    } else if (result.deferred) counts.push("รอลอง Gemini ใหม่ " + result.deferred + " ฉบับ");
    notice(counts.join(" · "), result.deferred ? "error" : "info");
  });
});

byId("related-sources").addEventListener("click", () => {
  const item = model.state?.messages?.find((message) => message.id === model.selected);
  if (item?.source_ids?.length) showView("sources", item.source_ids);
});
byId("all-sources").addEventListener("click", () => showView("sources"));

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
  button.addEventListener("click", () => showView(button.dataset.view));
}

async function loadInbox() {
  model.state = null;
  model.token = "";
  model.selected = "";
  model.sourceId = "";
  model.sourceScope = null;
  model.sourcePreviews = new Map();
  model.filter = "all";
  model.view = "sources";
  byId("search").value = "";
  sourceForm.reset();
  showSourceOptions(false);
  render();
  await getJson("/api/state?originals=1");
}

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
      model.live = true;
      url.searchParams.set("mode", "live");
      window.history.replaceState(null, "", url);
    } catch (error) {
      notice(error.message, "error");
    }
  }
  await loadInbox();
}

if (embeddedPreview) {
  model.state = JSON.parse(embeddedPreview.textContent);
  model.view = "summaries";
  notice("พรีวิวจากไฟล์ · คลิกตำแหน่งเพื่อดูตัวอย่างข้อความ");
  render();
} else {
  window.addEventListener("hashchange", () => {
    if (new URLSearchParams(window.location.hash.slice(1)).has("access")) window.location.reload();
  });
  loadDashboard().catch((error) => notice(error.message, "error")).finally(render);
}
