import { api } from "./api.js";
import { DriverController } from "./driver.js";
import { MapView } from "./mapview.js";
import { PassengerController } from "./passenger.js";
import { realtime } from "./realtime.js";
import { showProfileForm, showProfileScreen, showRoleSelect, showVehicleForm } from "./register.js";
import { $, esc, showLoading, showScreen, toast } from "./ui.js";

const DRIVER_ONLY_FIELDS = ["vehicle_registration_number", "vehicle_color", "vehicle_photo", "verification"];

const ctx = {
  tg: window.Telegram?.WebApp || null,
  config: null,
  user: null,
  map: null,
  controller: null,
  controllerRole: null,

  formatTime(iso) {
    try {
      return new Intl.DateTimeFormat("uz-UZ", {
        timeZone: ctx.config?.display_timezone || "Asia/Tashkent",
        hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
      }).format(new Date(iso));
    } catch {
      return new Date(iso).toLocaleTimeString();
    }
  },

  route() {
    const user = ctx.user;
    if (!user.role) return showRoleSelect(ctx);
    const basicMissing = user.missing.filter((field) => !DRIVER_ONLY_FIELDS.includes(field));
    if (basicMissing.length) return showProfileForm(ctx, user.role);
    if (user.role === "DRIVER" && user.missing.includes("verification")) return showPendingApproval();
    if (user.role === "DRIVER" && user.missing.length) return showVehicleForm(ctx);
    return ctx.startController();
  },

  async startController() {
    if (ctx.controller && ctx.controllerRole === ctx.user.role) {
      $("#screen").hidden = true;
      $("#topbar").hidden = false;
      $("#sheet").hidden = false;
      ctx.map.invalidate();
      await ctx.controller.resume();
      return;
    }
    ctx.controller?.stop();
    ctx.controllerRole = ctx.user.role;
    ctx.controller = ctx.user.role === "DRIVER" ? new DriverController(ctx) : new PassengerController(ctx);
    ctx.map.invalidate();
    await ctx.controller.start();
  },

  switchMode() {
    ctx.controller?.stop();
    ctx.controller = null;
    ctx.route();
  },

  openProfile() {
    showProfileScreen(ctx);
  },
};

function showPendingApproval() {
  const el = showScreen(`
    <div class="center-block">
      <h1>⏳ Tekshiruvda</h1>
      <p>Haydovchi profilingiz administrator tomonidan tekshirilmoqda. Tasdiqlangandan so'ng ishni boshlashingiz mumkin.</p>
      <button class="btn primary" id="reload">Holatni tekshirish</button>
      <button class="btn ghost" id="profile">Profil</button>
    </div>`);
  $("#reload", el).onclick = async () => { ctx.user = await api.get("/users/me"); ctx.route(); };
  $("#profile", el).onclick = () => ctx.openProfile();
}

function showFatal(title, text) {
  showScreen(`<div class="center-block"><h1>${esc(title)}</h1><p>${esc(text)}</p>
    <button class="btn primary" onclick="location.reload()">Qayta yuklash</button></div>`);
}

function showOpenInTelegram() {
  showScreen(`<div class="center-block">
    <h1>🚕 Taksi</h1>
    <p>Bu ilova faqat Telegram ichida ishlaydi.</p>
    <p class="muted">Telegramda botimizni oching va «Ilovani ochish» tugmasini bosing.</p></div>`);
}

function showDevLogin() {
  const el = showScreen(`
    <h1>Dev kirish</h1>
    <p class="muted">Faqat lokal sinov uchun (DEV_AUTH_ENABLED). Telegram ichida bu ekran chiqmaydi.</p>
    <label for="dev-id">Telegram ID (istalgan son)</label>
    <input id="dev-id" type="number" value="${Math.floor(Math.random() * 900000) + 100000}">
    <label for="dev-name">Ism</label>
    <input id="dev-name" type="text" value="Sinov">
    <button class="btn primary huge" id="dev-login">Kirish</button>`);
  return new Promise((resolve) => {
    $("#dev-login", el).onclick = async () => {
      try {
        resolve(await api.post("/auth/dev", {
          telegram_id: Number($("#dev-id", el).value), first_name: $("#dev-name", el).value || "Sinov",
        }));
      } catch (error) {
        toast(error.message, { error: true });
      }
    };
  });
}

function setupTelegram() {
  const tg = ctx.tg;
  if (!tg) return;
  try {
    tg.ready();
    tg.expand();
    if (tg.isVersionAtLeast?.("7.7")) tg.disableVerticalSwipes();  // dragging the map must not close the Mini App
    if (tg.isVersionAtLeast?.("6.1")) tg.setHeaderColor("bg_color");
  } catch { /* older clients */ }
}

function watchLifecycle() {
  let hiddenAt = null;
  const onVisible = () => {
    realtime.wake();
    if (hiddenAt !== null && ctx.controller) ctx.controller.resume();
    hiddenAt = null;
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") hiddenAt = Date.now();
    else onVisible();
  });
  // Bot API 8.0+: fired when the Mini App is minimised / restored inside Telegram.
  ctx.tg?.onEvent?.("deactivated", () => { hiddenAt = Date.now(); });
  ctx.tg?.onEvent?.("activated", onVisible);
  window.addEventListener("online", () => realtime.wake());
}

async function boot() {
  setupTelegram();
  showLoading();
  try {
    ctx.config = await api.get("/config");
  } catch (error) {
    showFatal("Aloqa yo'q", error.message);
    return;
  }

  let auth;
  try {
    if (ctx.tg?.initData) auth = await api.post("/auth/telegram", { init_data: ctx.tg.initData });
    else if (ctx.config.dev_auth_enabled) auth = await showDevLogin();
    else return showOpenInTelegram();
  } catch (error) {
    showFatal("Kirib bo'lmadi", error.message);
    return;
  }

  api.token = auth.access_token;
  api.onUnauthorized = () => showFatal("Sessiya tugadi", "Ilovani yopib, Telegram orqali qayta oching.");
  ctx.user = auth.user;
  ctx.map = new MapView("map", ctx.config.map);
  realtime.connect(auth.access_token);
  watchLifecycle();
  $("#profile-btn").onclick = () => ctx.openProfile();
  ctx.route();
}

boot();
