import { api } from "./api.js";
import { formatDistance, getPosition, openLocationSettings, startPolling } from "./geo.js";
import { realtime } from "./realtime.js";
import { $, confirmDialog, esc, haptic, setBadge, showSheet, toast, withBusy } from "./ui.js";

const KEEP_OPEN_TEXT =
  "Yangi buyurtmalar kelishi va joylashuvingiz yangilanib turishi uchun ushbu Telegram oynasini ochiq va faol holda saqlang.";
const ACTIVE = ["ACCEPTED", "ARRIVED", "IN_PROGRESS"];
const RIDE_TITLE = {
  ACCEPTED: "🚗 Mijoz oldiga boring",
  ARRIVED: "📍 Siz yetib keldingiz — mijozni kuting",
  IN_PROGRESS: "🛣 Safar davom etmoqda",
};
const NEXT_ACTION = {
  ACCEPTED: { path: "arrived", label: "📍 Yetib keldim" },
  ARRIVED: { path: "start", label: "▶️ Safarni boshlash" },
  IN_PROGRESS: { path: "complete", label: "🏁 Safarni yakunlash" },
};

export class DriverController {
  constructor(ctx) {
    this.ctx = ctx;
    this.map = ctx.map;
    this.unsubscribers = [];
    this.timers = {};
    this.stopGps = null;
    this.tracking = false;
    this.availability = "OFFLINE";
    this.lastFix = null;
    this.lastSync = null;
    this.clockSkew = 0;
    this.offer = null;
    this.ride = null;
  }

  async start() {
    const on = (type, fn) => this.unsubscribers.push(realtime.on(type, fn));
    on("offer.new", (offer) => this.onOffer(offer));
    on("offer.closed", (data) => this.onOfferClosed(data));
    on("ride.updated", (ride) => this.onRide(ride));
    on("ride.driver_position", (data) => this.onRidePosition(data));
    on("driver.status", (data) => this.onAvailability(data.availability));
    on("heartbeat.ack", (data) => this.onAck(data));
    on("location.ack", (data) => this.onAck(data));
    on("error", (data) => this.onRealtimeError(data));
    on("connected", () => this.tracking && this.sendHeartbeat());
    await this.refresh();
  }

  stop() {
    this.stopTracking();
    this.unsubscribers.forEach((off) => off());
    Object.values(this.timers).forEach(clearInterval);
    this.timers = {};
    this.map.clear("me", "pickup", "dest");
  }

  // Mini App became visible again. The OS may have frozen us for a while: send fresh GPS and heartbeat
  // right away, then re-read the authoritative state (we may have been switched OFFLINE meanwhile).
  async resume() {
    if (this.tracking) {
      this.sendHeartbeat();
      getPosition({ timeoutMs: 10000 }).then((pos) => this.sendLocation(pos)).catch(() => {});
    }
    await this.refresh({ quiet: true });
  }

  async refresh({ quiet = false } = {}) {
    let status;
    try {
      status = await api.get("/drivers/me");
    } catch (error) {
      if (!quiet) toast(error.message, { error: true });
      return;
    }
    this.status = status;
    this.availability = status.availability;
    if (status.active_ride_id) {
      const { ride } = await api.get("/rides/active");
      if (ride) {
        this.ensureTracking();
        this.onRide(ride);
        return;
      }
    }
    if (status.pending_offer) {
      this.ensureTracking();
      this.onOffer(status.pending_offer);
      return;
    }
    if (status.availability === "OFFLINE") {
      const forced = this.tracking;
      this.stopTracking();
      this.renderOffline({ forced });
    } else {
      this.ensureTracking();
      this.renderOnline();
    }
  }

  // ---------------------------------------------------------------- tracking (GPS + heartbeat)

  ensureTracking() {
    if (this.tracking) return;
    this.tracking = true;
    const config = this.ctx.config;
    this.stopGps = startPolling(
      config.driver_gps_interval_seconds * 1000,
      (pos) => this.sendLocation(pos),
      (error) => this.onGpsError(error),
    );
    this.setTimer("heartbeat", () => this.sendHeartbeat(), config.heartbeat_interval_seconds * 1000);
    try { if (this.ctx.tg?.isVersionAtLeast?.("6.2")) this.ctx.tg.enableClosingConfirmation(); } catch { /* older client */ }
  }

  stopTracking() {
    this.tracking = false;
    this.stopGps?.();
    this.stopGps = null;
    this.clearTimer("heartbeat");
    try { if (this.ctx.tg?.isVersionAtLeast?.("6.2")) this.ctx.tg.disableClosingConfirmation(); } catch { /* older client */ }
  }

  sendLocation(pos) {
    if (!this.tracking) return;
    this.lastFix = { ...pos, at: Date.now() };
    this.gpsError = null;
    this.map.setMe(pos.lat, pos.lon);
    this.updateOnlineInfo();
    const message = { type: "location", lat: pos.lat, lon: pos.lon, accuracy: pos.accuracy };
    if (!realtime.send(message)) {
      api.post("/drivers/location", message).then((r) => this.onAck(r)).catch((e) => this.onTrackingError(e));
    }
  }

  sendHeartbeat() {
    if (!this.tracking) return;
    if (!realtime.send({ type: "heartbeat" })) {
      api.post("/drivers/heartbeat", {}).then((r) => this.onAck(r)).catch((e) => this.onTrackingError(e));
    }
  }

  onAck(data) {
    this.lastSync = Date.now();
    if (data.server_time) this.clockSkew = data.server_time * 1000 - Date.now();
    if (data.availability && data.availability !== this.availability) this.onAvailability(data.availability);
    this.updateOnlineInfo();
  }

  onRealtimeError(data) {
    if (data?.ref === "heartbeat" || data?.ref === "location") this.onTrackingError(data);
  }

  onTrackingError(error) {
    if (error.code === "driver_offline") {
      this.stopTracking();
      this.availability = "OFFLINE";
      if (!this.ride) this.renderOffline({ forced: true });
    }
  }

  onGpsError(error) {
    this.gpsError = error;
    this.updateOnlineInfo();
  }

  onAvailability(availability) {
    const changed = availability !== this.availability;
    this.availability = availability;
    this.updateBadge();
    if (!changed) return;
    if (availability === "OFFLINE" && !this.ride) {
      const forced = this.tracking;
      this.stopTracking();
      this.renderOffline({ forced });
    } else if (this.mode === "online") {
      this.renderOnline();
    }
  }

  updateBadge() {
    const labels = {
      ONLINE: ["🟢 Liniyada", "online"],
      LOCATION_STALE: ["🟡 GPS kutilmoqda", "busy"],
      BUSY: ["🚗 Band", "busy"],
      OFFLINE: ["⚪ Ishda emas", ""],
    };
    const [text, kind] = labels[this.availability] || labels.OFFLINE;
    setBadge(text, kind);
  }

  // ---------------------------------------------------------------- offline / online screens

  renderOffline({ forced = false } = {}) {
    this.mode = "offline";
    this.offer = null;
    this.ride = null;
    this.updateBadge();
    this.map.clear("pickup", "dest");
    const missing = this.status?.missing || [];
    const el = showSheet(`
      <div class="status-line"><span class="dot" style="background:#9ca3af"></span> Siz hozir ishda emassiz</div>
      ${forced ? `<div class="warn">⚠️ Ilova bilan aloqa uzilgani sababli liniyadan chiqarildingiz. Davom etish uchun qayta «Ishni boshlash»ni bosing.</div>` : ""}
      ${missing.length ? `
        <div class="warn">Ishni boshlash uchun profilni to'ldiring.</div>
        <button class="btn primary huge" id="complete-profile">Profilni to'ldirish</button>` : `
        <p class="muted">Buyurtmalar olish uchun ishni boshlang. Joylashuvingiz faqat ishlayotgan paytingizda olinadi.</p>
        <button class="btn primary huge" id="go-online">▶️ Ishni boshlash</button>`}`);
    $("#go-online", el)?.addEventListener("click", (event) => this.goOnline(event.currentTarget));
    $("#complete-profile", el)?.addEventListener("click", () => this.ctx.openProfile());
  }

  async goOnline(button) {
    const ok = await confirmDialog({
      title: "Ishni boshlash",
      body: `<div class="warn">📱 ${esc(KEEP_OPEN_TEXT)}</div>
        <p class="small muted">Telegram yopilsa, orqa fonga o'tsa yoki telefon ekrani o'chsa, joylashuv yuborilmay qolishi mumkin.
        ${Math.round(this.ctx.config.driver_offline_timeout_seconds)} soniya aloqa bo'lmasa, tizim sizni avtomatik ravishda liniyadan chiqaradi.</p>`,
      ok: "Tushunarli, boshlash",
      cancel: "Bekor qilish",
    });
    if (!ok) return;
    await withBusy(button, async () => {
      let pos;
      try {
        pos = await getPosition();
      } catch (error) {
        const settings = await confirmDialog({
          title: "Joylashuv kerak",
          body: `<p>${esc(error.message)}</p>`,
          ok: error.code === "denied" ? "Sozlamalarni ochish" : "Tushunarli",
          cancel: "Yopish",
        });
        if (settings && error.code === "denied") openLocationSettings();
        return;
      }
      try {
        this.status = await api.post("/drivers/online", { lat: pos.lat, lon: pos.lon, accuracy: pos.accuracy });
      } catch (error) {
        toast(error.message, { error: true });
        return;
      }
      haptic("success");
      this.availability = this.status.availability;
      this.lastFix = { ...pos, at: Date.now() };
      this.lastSync = Date.now();
      this.map.setMe(pos.lat, pos.lon);
      this.map.center(pos.lat, pos.lon, 15);
      this.ensureTracking();
      this.renderOnline();
    });
  }

  renderOnline() {
    this.mode = "online";
    this.offer = null;
    this.clearTimer("countdown");
    this.updateBadge();
    this.map.clear("pickup", "dest");
    const el = showSheet(`
      <div class="status-line"><span class="dot pulse"></span> Siz liniyadasiz — buyurtma kutilmoqda</div>
      <div class="warn">📱 ${esc(KEEP_OPEN_TEXT)}</div>
      <div class="warn" id="gps-warning" hidden></div>
      <div class="card">
        <div class="kv"><span>Oxirgi GPS</span><b id="last-fix">—</b></div>
        <div class="kv"><span>Server bilan aloqa</span><b id="last-sync">—</b></div>
      </div>
      <button class="btn danger" id="go-offline">⏹ Ishni tugatish</button>`);
    $("#go-offline", el).onclick = (event) => this.goOffline(event.currentTarget);
    this.updateOnlineInfo();
    this.setTimer("online-info", () => this.updateOnlineInfo(), 2000);
  }

  updateOnlineInfo() {
    const fix = $("#last-fix");
    if (!fix) return;
    const fmt = (ms) => this.ctx.formatTime(new Date(ms).toISOString());
    fix.textContent = this.lastFix
      ? `${fmt(this.lastFix.at)}${this.lastFix.accuracy ? ` (±${Math.round(this.lastFix.accuracy)} m)` : ""}`
      : "—";
    $("#last-sync").textContent = this.lastSync ? fmt(this.lastSync) : "—";
    const warning = $("#gps-warning");
    const staleMs = this.ctx.config.location_stale_after_seconds * 1000;
    let text = "";
    if (this.gpsError) text = `⚠️ ${this.gpsError.message}`;
    else if (this.availability === "LOCATION_STALE" || (this.lastFix && Date.now() - this.lastFix.at > staleMs)) {
      text = "⚠️ GPS signal yangilanmayapti — shu paytda buyurtmalar kelmaydi.";
    }
    warning.textContent = text;
    warning.hidden = !text;
  }

  async goOffline(button) {
    const ok = await confirmDialog({
      title: "Ishni tugatasizmi?",
      body: "<p>Yangi buyurtmalar kelmaydi va joylashuvingiz yuborilmaydi.</p>",
      ok: "Ha, tugatish",
      cancel: "Yo'q",
      danger: true,
    });
    if (!ok) return;
    await withBusy(button, async () => {
      try {
        this.status = await api.post("/drivers/offline", {});
      } catch (error) {
        toast(error.message, { error: true });
        return;
      }
      this.stopTracking();
      this.availability = "OFFLINE";
      this.clearTimer("online-info");
      this.renderOffline();
    });
  }

  // ---------------------------------------------------------------- offers

  onOffer(offer) {
    if (this.ride) return;
    const isNew = this.offer?.id !== offer.id;
    this.offer = offer;
    this.mode = "offer";
    this.clearTimer("online-info");
    if (isNew) {
      haptic("warning");
      try { navigator.vibrate?.([400, 150, 400]); } catch { /* unsupported */ }
    }
    this.map.setPickup(offer.pickup.lat, offer.pickup.lon);
    this.map.setDestination(offer.destination?.lat, offer.destination?.lon);
    this.map.fit([[offer.pickup.lat, offer.pickup.lon], this.lastFix ? [this.lastFix.lat, this.lastFix.lon] : null]);
    const el = showSheet(`
      <div class="offer-head">🚕 Yangi buyurtma!</div>
      <div class="card">
        <p class="muted small">Mijozgacha masofa</p>
        <div class="distance">~${esc(formatDistance(offer.distance_m))}</div>
        <p class="muted small">To'g'ri chiziq bo'yicha, yo'l masofasi emas.</p>
        <div class="kv"><span>🏁 Manzil</span><b>${offer.destination ? "Xaritada belgilangan" : "Ko'rsatilmagan"}</b></div>
        ${offer.passenger_first_name ? `<div class="kv"><span>👤 Mijoz</span><b>${esc(offer.passenger_first_name)}</b></div>` : ""}
      </div>
      <p class="countdown" id="countdown"></p>
      <button class="btn primary huge" id="accept">✅ Qabul qilish</button>
      <button class="btn danger" id="reject">❌ Rad etish</button>`);
    $("#accept", el).onclick = (event) => withBusy(event.currentTarget, () => this.respond("accept"));
    $("#reject", el).onclick = (event) => withBusy(event.currentTarget, () => this.respond("reject"));
    this.setTimer("countdown", () => this.tickCountdown(), 1000);
  }

  tickCountdown() {
    if (!this.offer) return;
    const remaining = Math.round((new Date(this.offer.expires_at).getTime() - (Date.now() + this.clockSkew)) / 1000);
    const label = $("#countdown");
    if (label) label.textContent = remaining > 0 ? `⏳ Javob berish uchun ${remaining} soniya qoldi` : "⌛ Vaqt tugadi";
    if (remaining <= -3) {
      this.clearTimer("countdown");
      this.refresh({ quiet: true });
    }
  }

  async respond(action) {
    const offer = this.offer;
    if (!offer) return;
    try {
      const result = await api.post(`/rides/${offer.ride_id}/${action}`, {});
      this.clearTimer("countdown");
      if (action === "accept") {
        haptic("success");
        this.onRide(result);
      } else {
        this.offer = null;
        this.renderOnline();
      }
    } catch (error) {
      toast(error.message, { error: true });
      this.clearTimer("countdown");
      await this.refresh({ quiet: true });
    }
  }

  onOfferClosed(data) {
    if (!this.offer || this.offer.id !== data.offer_id || data.status === "ACCEPTED") return;
    this.clearTimer("countdown");
    this.offer = null;
    toast(data.status === "CANCELLED" ? "Mijoz buyurtmani bekor qildi." : "Javob vaqti tugadi. Buyurtma boshqa haydovchiga o'tdi.");
    if (this.availability === "OFFLINE") this.renderOffline();
    else this.renderOnline();
  }

  // ---------------------------------------------------------------- active ride

  onRide(ride) {
    if (ride.viewer_role !== "driver") return;
    if (ACTIVE.includes(ride.status)) {
      const previous = this.ride?.status;
      this.ride = ride;
      this.offer = null;
      this.availability = "BUSY";
      this.updateBadge();
      this.clearTimer("countdown");
      this.clearTimer("online-info");
      if (previous !== ride.status || this.mode !== "ride") this.renderRide();
      return;
    }
    if (this.ride && this.ride.id === ride.id) {
      this.ride = null;
      toast(ride.status === "COMPLETED" ? "🏁 Safar yakunlandi. Rahmat!" : "🚫 Buyurtma bekor qilindi.");
      this.refresh({ quiet: true });
    }
  }

  renderRide() {
    const ride = this.ride;
    this.mode = "ride";
    const passenger = ride.passenger || {};
    const next = NEXT_ACTION[ride.status];
    const showDistance = ride.status === "ACCEPTED" || ride.status === "ARRIVED";
    this.map.setPickup(ride.pickup.lat, ride.pickup.lon);
    this.map.setDestination(ride.destination?.lat, ride.destination?.lon);
    const me = this.lastFix ? [this.lastFix.lat, this.lastFix.lon] : null;
    this.map.fit(ride.status === "IN_PROGRESS" && ride.destination
      ? [me, [ride.destination.lat, ride.destination.lon]]
      : [me, [ride.pickup.lat, ride.pickup.lon]]);
    const el = showSheet(`
      <div class="status-line">${esc(RIDE_TITLE[ride.status])}</div>
      ${showDistance ? `
        <div class="card">
          <p class="muted small">Mijozgacha (A nuqta) masofa</p>
          <div class="distance" id="distance">${esc(formatDistance(ride.distance_to_pickup_m))}</div>
          <p class="muted small">To'g'ri chiziq bo'yicha, yo'l masofasi emas.</p>
        </div>` : ""}
      <div class="card">
        <div class="kv"><span>👤 Mijoz</span><b>${esc(passenger.first_name)} ${esc(passenger.last_name)}</b></div>
        <div class="kv"><span>🏁 Manzil</span><b>${ride.destination ? "Xaritada (🏁 belgisi)" : "Ko'rsatilmagan"}</b></div>
      </div>
      ${passenger.phone_number ? `<a class="btn" href="tel:${esc(passenger.phone_number)}">📞 Mijozga qo'ng'iroq qilish</a>` : ""}
      ${next ? `<button class="btn primary huge" id="next">${esc(next.label)}</button>` : ""}
      ${ride.status !== "IN_PROGRESS" ? `<button class="btn danger" id="cancel">Buyurtmani bekor qilish</button>` : ""}
      <p class="muted small">Narx mijoz bilan bevosita kelishiladi.</p>`);
    $("#next", el)?.addEventListener("click", (event) => this.advance(event.currentTarget, next.path));
    $("#cancel", el)?.addEventListener("click", (event) => this.cancelRide(event.currentTarget));
  }

  onRidePosition(data) {
    if (!this.ride || data.ride_id !== this.ride.id) return;
    this.ride.distance_to_pickup_m = data.distance_to_pickup_m;
    const distance = $("#distance");
    if (distance) distance.textContent = formatDistance(data.distance_to_pickup_m);
  }

  async advance(button, path) {
    if (path === "complete") {
      const ok = await confirmDialog({ title: "Safarni yakunlaysizmi?", body: "<p>Mijoz manzilga yetib keldimi?</p>",
        ok: "Ha, yakunlash", cancel: "Yo'q" });
      if (!ok) return;
    }
    await withBusy(button, async () => {
      try {
        this.onRide(await api.post(`/rides/${this.ride.id}/${path}`, {}));
      } catch (error) {
        toast(error.message, { error: true });
        await this.refresh({ quiet: true });
        return;
      }
      if (path === "complete") {
        this.ride = null;
        toast("🏁 Safar yakunlandi. Rahmat!");
        await this.refresh({ quiet: true });
      }
    });
  }

  async cancelRide(button) {
    const ok = await confirmDialog({
      title: "Buyurtmani bekor qilasizmi?",
      body: "<p>Masalan, mijoz chiqmasa yoki bog'lanib bo'lmasa. Mijozga xabar yuboriladi.</p>",
      ok: "Ha, bekor qilish",
      cancel: "Yo'q",
      danger: true,
    });
    if (!ok) return;
    await withBusy(button, async () => {
      try {
        await api.post(`/rides/${this.ride.id}/cancel`, {});
      } catch (error) {
        toast(error.message, { error: true });
      }
      this.ride = null;
      await this.refresh({ quiet: true });
    });
  }

  // ---------------------------------------------------------------- timers

  setTimer(name, fn, ms) {
    this.clearTimer(name);
    fn();
    this.timers[name] = setInterval(fn, ms);
  }

  clearTimer(name) {
    clearInterval(this.timers[name]);
    delete this.timers[name];
  }
}
