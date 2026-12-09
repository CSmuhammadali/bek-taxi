// Location access: Telegram LocationManager (Bot API 8.0+) when available, browser Geolocation otherwise.
// Neither keeps running when Telegram is minimised or the phone is locked — the backend timeout covers that.

export class LocationError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code; // denied | unavailable | timeout
  }
}

export const LOCATION_MESSAGES = {
  denied: "Joylashuvga ruxsat berilmagan. Telegram sozlamalarida joylashuvga ruxsat bering.",
  unavailable: "Joylashuvni aniqlab bo'lmadi. GPS yoqilganini tekshiring.",
  timeout: "Joylashuv aniqlanmadi. Ochiq joyga chiqib, qayta urinib ko'ring.",
};

const tg = () => window.Telegram?.WebApp;
let telegramManagerReady = null;

function initTelegramManager() {
  const manager = tg()?.LocationManager;
  // Outside a real Telegram client (no initData) init() never calls back.
  if (!tg()?.initData || !tg().isVersionAtLeast?.("8.0") || !manager || typeof manager.init !== "function") {
    return Promise.resolve(null);
  }
  if (!telegramManagerReady) {
    telegramManagerReady = new Promise((resolve) => {
      const timer = setTimeout(() => resolve(null), 3000);
      try {
        manager.init(() => { clearTimeout(timer); resolve(manager); });
      } catch {
        clearTimeout(timer);
        resolve(null);
      }
    });
  }
  return telegramManagerReady;
}

async function fromTelegram(manager) {
  return new Promise((resolve, reject) => {
    manager.getLocation((data) => {
      if (!data) {
        reject(new LocationError("denied", LOCATION_MESSAGES.denied));
        return;
      }
      resolve({ lat: data.latitude, lon: data.longitude, accuracy: data.horizontal_accuracy ?? null });
    });
  });
}

function fromBrowser(timeoutMs) {
  return new Promise((resolve, reject) => {
    if (!("geolocation" in navigator)) {
      reject(new LocationError("unavailable", LOCATION_MESSAGES.unavailable));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy: pos.coords.accuracy }),
      (err) => {
        const code = err.code === 1 ? "denied" : err.code === 3 ? "timeout" : "unavailable";
        reject(new LocationError(code, LOCATION_MESSAGES[code]));
      },
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 3000 },
    );
  });
}

export async function getPosition({ timeoutMs = 15000 } = {}) {
  const manager = await initTelegramManager();
  if (manager?.isLocationAvailable) {
    try {
      return await fromTelegram(manager);
    } catch (error) {
      if (!("geolocation" in navigator)) throw error;
    }
  }
  return fromBrowser(timeoutMs);
}

export async function openLocationSettings() {
  const manager = await initTelegramManager();
  if (manager?.isAccessRequested && !manager.isAccessGranted) manager.openSettings();
}

// Polls the position every intervalMs. Polling (instead of watchPosition alone) keeps updates flowing
// while the driver stands still, so the backend can tell "parked" from "app suspended".
export function startPolling(intervalMs, onPosition, onError) {
  let stopped = false;
  let timer = null;
  const tick = async () => {
    if (stopped) return;
    try {
      onPosition(await getPosition({ timeoutMs: Math.max(5000, intervalMs * 2) }));
    } catch (error) {
      onError?.(error);
    }
    if (!stopped) timer = setTimeout(tick, intervalMs);
  };
  tick();
  return () => { stopped = true; clearTimeout(timer); };
}

export function formatDistance(meters) {
  if (meters === null || meters === undefined) return "—";
  if (meters < 1000) return `${Math.max(10, Math.round(meters / 10) * 10)} m`;
  return `${(meters / 1000).toFixed(1)} km`;
}
