import { api } from "./api.js";
import { LOCATION_MESSAGES, formatDistance, getPosition, openLocationSettings } from "./geo.js";
import { realtime } from "./realtime.js";
import { $, confirmDialog, esc, haptic, setBadge, showSheet, toast, withBusy } from "./ui.js";

const ACTIVE = ["ACCEPTED", "ARRIVED", "IN_PROGRESS"];
const SEARCHING = ["SEARCHING", "OFFERED"];
const STATUS_TEXT = {
  ACCEPTED: "🚗 Haydovchi yo'lda",
  ARRIVED: "📍 Haydovchi yetib keldi! Mashinaga chiqing.",
  IN_PROGRESS: "🛣 Safar davom etmoqda",
};

export class PassengerController {
  constructor(ctx) {
    this.ctx = ctx;
    this.map = ctx.map;
    this.unsubscribers = [];
    this.timers = {};
    this.pos = null;
    this.destination = null;
    this.picking = false;
    this.ride = null;
    this.photo = { rideId: null, url: null };
  }

  async start() {
    setBadge("🙋 Yo'lovchi");
    this.unsubscribers.push(
      realtime.on("ride.updated", (ride) => this.onRide(ride)),
      realtime.on("ride.driver_position", (data) => this.onDriverPosition(data)),
      realtime.on("nearby.drivers", (data) => this.onNearby(data)),
      realtime.on("connected", () => this.mode === "home" && this.requestNearby()),
    );
    await this.loadActive();
  }

  stop() {
    this.unsubscribers.forEach((off) => off());
    Object.values(this.timers).forEach(clearInterval);
    this.timers = {};
    this.map.onClick(null);
    this.map.clearDrivers();
    this.map.clear("me", "pickup", "dest", "car");
  }

  // Mini App became visible again (or was reopened): the backend is the source of truth.
  async resume() {
    if (this.mode === "home") {
      this.requestNearby();
      return;
    }
    await this.loadActive({ quiet: true });
  }

  async loadActive({ quiet = false } = {}) {
    try {
      const { ride } = await api.get("/rides/active");
      if (ride) {
        this.onRide(ride);
      } else if (this.ride && (this.mode === "searching" || this.mode === "active")) {
        this.onRide(await api.get(`/rides/${this.ride.id}`));  // ended while we were not listening
      } else if (this.mode !== "home" && this.mode !== "finished") {
        this.showHome();
      }
    } catch (error) {
      if (!quiet) toast(error.message, { error: true });
      if (!this.mode) this.showHome();
    }
  }

  // ---------------------------------------------------------------- home

  async showHome() {
    this.mode = "home";
    this.ride = null;
    ["refresh", "elapsed", "freshness"].forEach((name) => this.clearTimer(name));
    this.map.clear("pickup", "car");
    showSheet(`<div class="status-line"><span class="spinner inline"></span> Joylashuvingiz aniqlanmoqda...</div>`);
    try {
      this.pos = await getPosition();
    } catch (error) {
      this.renderLocationError(error);
      return;
    }
    this.map.setMe(this.pos.lat, this.pos.lon);
    this.map.center(this.pos.lat, this.pos.lon, 15);
    this.map.setDestination(this.destination?.lat, this.destination?.lon);
    this.map.onClick((lat, lon) => {
      if (!this.picking) return;
      this.destination = { lat, lon };
      this.picking = false;
      this.map.setDestination(lat, lon);
      haptic("light");
      this.renderHome();
    });
    this.renderHome();
    this.requestNearby();
    this.setTimer("nearby", () => this.requestNearby(), this.ctx.config.nearby_refresh_seconds * 1000);
  }

  renderLocationError(error) {
    const el = showSheet(`
      <h2>📍 Joylashuv kerak</h2>
      <p>${esc(error.message || LOCATION_MESSAGES.unavailable)}</p>
      <p class="muted small">Yaqin haydovchilarni topish uchun joylashuvingiz kerak. U faqat buyurtma berishda ishlatiladi.</p>
      <button class="btn primary huge" id="retry">Qayta urinish</button>
      ${error.code === "denied" ? `<button class="btn" id="settings">⚙️ Sozlamalarni ochish</button>` : ""}`);
    $("#retry", el).onclick = () => this.showHome();
    if ($("#settings", el)) $("#settings", el).onclick = () => openLocationSettings();
  }

  renderHome() {
    if (this.mode !== "home") return;
    const dest = this.destination;
    const el = showSheet(`
      <div class="status-line"><span class="dot"></span><span id="nearby-count">Yaqin haydovchilar qidirilmoqda...</span></div>
      <p class="muted small">5 km atrofdagi bo'sh haydovchilar xaritada yashil belgida ko'rinadi.</p>
      ${this.picking ? `
        <div class="warn">👆 Xaritada boradigan joyingizni bosing.</div>
        <button class="btn ghost" id="cancel-pick">Bekor qilish</button>` : dest ? `
        <div class="card"><div class="kv"><span>🏁 Manzil</span><b>Xaritada belgilandi</b></div></div>
        <button class="btn ghost" id="clear-dest">Manzilni olib tashlash</button>` : `
        <button class="btn" id="pick-dest">🏁 Manzilni belgilash (ixtiyoriy)</button>`}
      <button class="btn primary huge" id="request">🚕 Taksi chaqirish</button>
      <button class="btn ghost" id="relocate">📍 Joylashuvni yangilash</button>`);
    if (this.lastNearby) this.onNearby(this.lastNearby);
    $("#request", el).onclick = (event) => withBusy(event.currentTarget, () => this.requestRide());
    $("#relocate", el).onclick = () => this.showHome();
    $("#pick-dest", el)?.addEventListener("click", () => { this.picking = true; this.renderHome(); });
    $("#cancel-pick", el)?.addEventListener("click", () => { this.picking = false; this.renderHome(); });
    $("#clear-dest", el)?.addEventListener("click", () => {
      this.destination = null;
      this.map.setDestination(null);
      this.renderHome();
    });
  }

  requestNearby() {
    if (this.mode !== "home" || !this.pos) return;
    const message = { type: "nearby", lat: this.pos.lat, lon: this.pos.lon };
    if (!realtime.send(message)) {
      api.get("/drivers/nearby", { lat: this.pos.lat, lon: this.pos.lon })
        .then((data) => this.onNearby(data))
        .catch(() => {});
    }
  }

  onNearby(data) {
    if (this.mode !== "home") return;
    this.lastNearby = data;
    this.map.setDrivers(data.drivers);
    const label = $("#nearby-count");
    if (label) {
      label.textContent = data.drivers.length
        ? `Yaqin atrofda ${data.drivers.length} ta bo'sh haydovchi`
        : "Hozircha 5 km ichida bo'sh haydovchi yo'q";
    }
  }

  async requestRide() {
    if (!this.pos) return;
    try {
      const ride = await api.post("/rides", {
        pickup: { lat: this.pos.lat, lon: this.pos.lon },
        destination: this.destination,
      });
      haptic("success");
      this.onRide(ride);
    } catch (error) {
      if (error.code === "active_ride_exists") await this.loadActive();
      else toast(error.message, { error: true });
    }
  }

  // ---------------------------------------------------------------- ride states

  onRide(ride) {
    if (ride.viewer_role !== "passenger") return;
    if (this.ride && this.ride.id !== ride.id && !SEARCHING.includes(ride.status) && !ACTIVE.includes(ride.status)) return;
    const previous = this.ride?.status;
    this.ride = ride;
    this.clearTimer("nearby");
    this.map.clearDrivers();
    this.map.onClick(null);
    if (SEARCHING.includes(ride.status)) this.renderSearching();
    else if (ACTIVE.includes(ride.status)) {
      if (ride.status !== previous) haptic(ride.status === "ARRIVED" ? "warning" : "success");
      this.renderActive(previous);
    } else this.renderFinished();
    if (SEARCHING.includes(ride.status) || ACTIVE.includes(ride.status)) {
      if (!this.timers.refresh) {
        this.setTimer("refresh", () => this.loadActive({ quiet: true }), 15000, { immediate: false });
      }
    } else {
      this.clearTimer("refresh");
    }
  }

  renderSearching() {
    const ride = this.ride;
    if (this.mode !== "searching") {
      this.mode = "searching";
      this.map.setPickup(ride.pickup.lat, ride.pickup.lon);
      this.map.setDestination(ride.destination?.lat, ride.destination?.lon);
      this.map.center(ride.pickup.lat, ride.pickup.lon, 15);
      const el = showSheet(`
        <div class="status-line"><span class="dot pulse"></span> Haydovchi qidirilmoqda...</div>
        <p class="muted">Buyurtmangiz eng yaqin haydovchiga yuborildi. Javobni kuting.</p>
        <p class="muted small" id="elapsed"></p>
        <p class="muted small">Ilovani yopsangiz ham buyurtma saqlanadi — natija Telegram xabarida keladi.</p>
        <button class="btn danger" id="cancel">Buyurtmani bekor qilish</button>`);
      $("#cancel", el).onclick = (event) => this.cancelRide(event.currentTarget);
      this.setTimer("elapsed", () => {
        const seconds = Math.max(0, Math.round((Date.now() - new Date(this.ride.created_at).getTime()) / 1000));
        const label = $("#elapsed");
        if (label) label.textContent = `Kutish vaqti: ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
      }, 1000);
    }
  }

  renderActive(previousStatus) {
    const ride = this.ride;
    const driver = ride.driver;
    const firstRender = this.mode !== "active";
    this.mode = "active";
    this.clearTimer("elapsed");
    this.map.setPickup(ride.pickup.lat, ride.pickup.lon);
    this.map.setDestination(ride.destination?.lat, ride.destination?.lon);
    this.map.setCar(driver.location?.lat, driver.location?.lon, !driver.location_fresh);
    if (firstRender) this.map.fit([[ride.pickup.lat, ride.pickup.lon], driver.location ? [driver.location.lat, driver.location.lon] : null]);
    if (!firstRender && previousStatus === ride.status) {
      this.updateDistance(ride.distance_to_pickup_m, driver.location_updated_at, driver.location_fresh);
      return;
    }
    const showDistance = ride.status === "ACCEPTED" || ride.status === "ARRIVED";
    const el = showSheet(`
      <div class="status-line">${esc(STATUS_TEXT[ride.status])}</div>
      ${showDistance ? `
        <div class="card">
          <p class="muted small">Haydovchigacha masofa</p>
          <div class="distance" id="distance">${esc(formatDistance(ride.distance_to_pickup_m))}</div>
          <p class="muted small">To'g'ri chiziq bo'yicha, yo'l masofasi emas. <span id="updated"></span></p>
          <div class="warn" id="stale" hidden>⚠️ Haydovchi joylashuvi hozir yangilanmayapti. Ko'rsatilgan joy eskirgan bo'lishi mumkin.</div>
        </div>` : ""}
      <div class="card">
        <div class="kv"><span>Haydovchi</span><b>${esc(driver.first_name)} ${esc(driver.last_name)}</b></div>
        <div class="kv"><span>Mashina</span><b>${esc(driver.vehicle_color)}</b></div>
        <div class="kv"><span>Raqam</span><b class="plate">${esc(driver.vehicle_registration_number)}</b></div>
        <img id="vehicle-photo" class="vehicle-photo" alt="Mashina rasmi" hidden>
      </div>
      ${driver.phone_number ? `<a class="btn primary" href="tel:${esc(driver.phone_number)}">📞 Haydovchiga qo'ng'iroq qilish</a>` : ""}
      <p class="muted small">Narxni haydovchi bilan kelishib oling.</p>
      ${["ACCEPTED", "ARRIVED"].includes(ride.status) ? `<button class="btn danger" id="cancel">Buyurtmani bekor qilish</button>` : ""}`);
    $("#cancel", el)?.addEventListener("click", (event) => this.cancelRide(event.currentTarget));
    this.updateDistance(ride.distance_to_pickup_m, driver.location_updated_at, driver.location_fresh);
    this.loadPhoto(ride);
    this.setTimer("freshness", () => this.checkFreshness(), 5000);
  }

  onDriverPosition(data) {
    if (!this.ride || data.ride_id !== this.ride.id || this.mode !== "active") return;
    this.ride.driver.location = data.driver_location;
    this.ride.driver.location_updated_at = data.updated_at;
    this.ride.driver.location_fresh = true;
    this.ride.distance_to_pickup_m = data.distance_to_pickup_m;
    this.map.setCar(data.driver_location.lat, data.driver_location.lon, false);
    this.updateDistance(data.distance_to_pickup_m, data.updated_at, true);
  }

  updateDistance(meters, updatedAt, fresh) {
    const distance = $("#distance");
    if (distance) distance.textContent = formatDistance(meters);
    const updated = $("#updated");
    if (updated && updatedAt) updated.textContent = `Yangilandi: ${this.ctx.formatTime(updatedAt)}`;
    const stale = $("#stale");
    if (stale) stale.hidden = fresh !== false;
  }

  checkFreshness() {
    const driver = this.ride?.driver;
    if (!driver?.location_updated_at) return;
    const age = (Date.now() - new Date(driver.location_updated_at).getTime()) / 1000;
    const fresh = age <= this.ctx.config.location_stale_after_seconds;
    driver.location_fresh = fresh;
    this.map.setCar(driver.location?.lat, driver.location?.lon, !fresh);
    const stale = $("#stale");
    if (stale) stale.hidden = fresh;
  }

  async loadPhoto(ride) {
    if (!ride.driver.photo_url) return;
    if (this.photo.rideId !== ride.id) {
      this.photo = { rideId: ride.id, url: await api.blobUrl(ride.driver.photo_url) };
    }
    const img = $("#vehicle-photo");
    if (img && this.photo.url) {
      img.src = this.photo.url;
      img.hidden = false;
    }
  }

  renderFinished() {
    const ride = this.ride;
    this.mode = "finished";
    ["elapsed", "freshness"].forEach((name) => this.clearTimer(name));
    this.map.clear("car");
    const messages = {
      COMPLETED: ["🏁 Safar yakunlandi", "Xizmatimizdan foydalanganingiz uchun rahmat!"],
      NO_DRIVERS: ["😔 Bo'sh haydovchi topilmadi", "Hozir yaqin atrofda bo'sh haydovchi yo'q. Birozdan so'ng qayta urinib ko'ring."],
      EXPIRED: ["⌛ Qidiruv vaqti tugadi", "Haydovchi topilmadi. Qayta buyurtma berishingiz mumkin."],
      CANCELLED: ["🚫 Buyurtma bekor qilindi", ride.cancel_reason ? `Sabab: ${ride.cancel_reason}` : ""],
    };
    const [title, body] = messages[ride.status] || ["Buyurtma yakunlandi", ""];
    const retry = ride.status === "NO_DRIVERS" || ride.status === "EXPIRED" || ride.status === "CANCELLED";
    const el = showSheet(`
      <h2>${esc(title)}</h2>
      <p>${esc(body)}</p>
      ${retry ? `<button class="btn primary huge" id="retry">🔁 Qayta taksi chaqirish</button>` : ""}
      <button class="btn ${retry ? "" : "primary huge"}" id="home">Bosh sahifaga</button>`);
    $("#home", el).onclick = () => this.showHome();
    $("#retry", el)?.addEventListener("click", (event) => withBusy(event.currentTarget, async () => {
      this.pos = { lat: ride.pickup.lat, lon: ride.pickup.lon };
      this.destination = ride.destination;
      await this.requestRide();
    }));
  }

  async cancelRide(button) {
    const ok = await confirmDialog({
      title: "Buyurtmani bekor qilasizmi?",
      body: this.ride && this.ride.driver
        ? "<p>Haydovchiga buyurtma bekor qilingani haqida xabar boradi.</p>"
        : "<p>Haydovchi qidirish to'xtatiladi.</p>",
      ok: "Ha, bekor qilish",
      cancel: "Yo'q",
      danger: true,
    });
    if (!ok) return;
    await withBusy(button, async () => {
      try {
        await api.post(`/rides/${this.ride.id}/cancel`, {});
        toast("Buyurtma bekor qilindi.");
        this.showHome();
      } catch (error) {
        toast(error.message, { error: true });
        await this.loadActive({ quiet: true });
      }
    });
  }

  // ---------------------------------------------------------------- timers

  setTimer(name, fn, ms, { immediate = true } = {}) {
    this.clearTimer(name);
    if (immediate) fn();
    this.timers[name] = setInterval(fn, ms);
  }

  clearTimer(name) {
    clearInterval(this.timers[name]);
    delete this.timers[name];
  }
}
