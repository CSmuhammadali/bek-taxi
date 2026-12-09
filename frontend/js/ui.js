// DOM helpers. Every dynamic value goes through esc() before reaching innerHTML.

export const $ = (selector, root = document) => root.querySelector(selector);

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

const screenEl = () => $("#screen");
const sheetEl = () => $("#sheet");

export function showScreen(html) {
  sheetEl().hidden = true;
  $("#topbar").hidden = true;
  const el = screenEl();
  el.innerHTML = html;
  el.hidden = false;
  el.scrollTop = 0;
  return el;
}

export function showSheet(html) {
  screenEl().hidden = true;
  $("#topbar").hidden = false;
  const el = sheetEl();
  el.innerHTML = html;
  el.hidden = false;
  return el;
}

export function showLoading(text = "Yuklanmoqda...") {
  showScreen(`<div class="center-block"><div class="spinner"></div><p class="muted">${esc(text)}</p></div>`);
}

let toastTimer = null;
export function toast(message, { error = false, ms = 3500 } = {}) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", error);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

export function confirmDialog({ title, body, ok = "Ha", cancel = "Yo'q", danger = false }) {
  return new Promise((resolve) => {
    const modal = $("#modal");
    modal.innerHTML = `
      <div class="modal-box">
        <h2>${esc(title)}</h2>
        <div>${body}</div>
        <button class="btn ${danger ? "danger" : "primary"}" data-ok>${esc(ok)}</button>
        <button class="btn ghost" data-cancel>${esc(cancel)}</button>
      </div>`;
    modal.hidden = false;
    const close = (value) => { modal.hidden = true; modal.innerHTML = ""; resolve(value); };
    $("[data-ok]", modal).onclick = () => close(true);
    $("[data-cancel]", modal).onclick = () => close(false);
    modal.onclick = (event) => { if (event.target === modal) close(false); };
  });
}

export function setBadge(text, kind = "") {
  const badge = $("#mode-badge");
  badge.textContent = text;
  badge.className = `badge ${kind}`;
}

export async function withBusy(button, fn) {
  if (button.disabled) return undefined;
  const label = button.innerHTML;
  button.disabled = true;
  button.innerHTML = `<span class="spinner inline"></span>`;
  try {
    return await fn();
  } finally {
    if (button.isConnected) {
      button.disabled = false;
      button.innerHTML = label;
    }
  }
}

export function haptic(kind = "light") {
  const h = window.Telegram?.WebApp?.HapticFeedback;
  try {
    if (kind === "success" || kind === "warning" || kind === "error") h?.notificationOccurred(kind);
    else h?.impactOccurred(kind);
  } catch { /* older clients */ }
}
