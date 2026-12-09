import { api } from "./api.js";
import { $, confirmDialog, esc, showScreen, toast, withBusy } from "./ui.js";

const COLORS = ["Oq", "Qora", "Kumushrang", "Kulrang", "Ko'k", "Qizil", "Yashil", "Sariq"];

export function showRoleSelect(ctx) {
  const el = showScreen(`
    <h1>Xush kelibsiz! 🚕</h1>
    <p class="muted">Ilovadan qanday foydalanmoqchisiz?</p>
    <button class="role-card" data-role="PASSENGER">
      <b>🙋 Yo'lovchiman</b>Yaqin atrofdagi taksini chaqirmoqchiman
    </button>
    <button class="role-card" data-role="DRIVER">
      <b>🚗 Haydovchiman</b>Buyurtmalarni qabul qilmoqchiman
    </button>`);
  el.querySelectorAll("[data-role]").forEach((button) => {
    button.onclick = () => showProfileForm(ctx, button.dataset.role);
  });
}

export function showProfileForm(ctx, role, { editing = false } = {}) {
  const user = ctx.user;
  const canShareContact = Boolean(ctx.tg?.initData) && ctx.tg.isVersionAtLeast?.("6.9");
  const el = showScreen(`
    <h1>${role === "DRIVER" ? "Haydovchi ma'lumotlari" : "Yo'lovchi ma'lumotlari"}</h1>
    <p class="muted">${role === "DRIVER" ? "1-qadam (2 tadan): shaxsiy ma'lumotlar" : "Taksi chaqirish uchun ma'lumotlaringizni kiriting"}</p>
    <form id="profile-form" novalidate>
      <label for="first_name">Ismingiz</label>
      <input id="first_name" type="text" autocomplete="given-name" maxlength="64" required value="${esc(user.first_name)}">
      <label for="last_name">Familiyangiz</label>
      <input id="last_name" type="text" autocomplete="family-name" maxlength="64" required value="${esc(user.last_name)}">
      <label for="phone">Telefon raqamingiz</label>
      ${canShareContact ? `<button type="button" class="btn" id="share-phone">📱 Telegramdagi raqamni ulashish</button>
        <p class="field-hint">yoki qo'lda kiriting:</p>` : ""}
      <input id="phone" type="tel" inputmode="tel" autocomplete="tel" placeholder="+998 90 123 45 67" value="${esc(user.phone_number)}">
      <p class="field-hint" id="phone-status">${user.phone_verified ? "✅ Telegram orqali tasdiqlangan" : ""}</p>
      <button type="submit" class="btn primary huge">${role === "DRIVER" ? "Davom etish" : "Saqlash"}</button>
      ${editing || ctx.user.role ? `<button type="button" class="btn ghost" id="back">Orqaga</button>` : `<button type="button" class="btn ghost" id="back">Rolni o'zgartirish</button>`}
    </form>`);

  $("#back", el).onclick = () => (editing || ctx.user.role ? ctx.route() : showRoleSelect(ctx));

  if (canShareContact) {
    $("#share-phone", el).onclick = () => {
      ctx.tg.requestContact(async (shared) => {
        if (!shared) {
          toast("Raqam ulashilmadi. Uni qo'lda kiritishingiz mumkin.");
          return;
        }
        $("#phone-status", el).textContent = "Raqam qabul qilinmoqda...";
        const phone = await waitForSharedPhone(ctx);
        if (phone) {
          $("#phone", el).value = phone;
          $("#phone-status", el).textContent = "✅ Telegram orqali tasdiqlangan";
        } else {
          $("#phone-status", el).textContent = "Raqam hali kelmadi. Bir necha soniyadan so'ng qayta urinib ko'ring yoki qo'lda kiriting.";
        }
      });
    };
  }

  $("#profile-form", el).onsubmit = (event) => {
    event.preventDefault();
    const submit = event.submitter || $("button[type=submit]", el);
    withBusy(submit, async () => {
      const body = {
        role,
        first_name: $("#first_name", el).value.trim(),
        last_name: $("#last_name", el).value.trim(),
        phone_number: $("#phone", el).value.trim() || null,
      };
      if (!body.first_name || !body.last_name) {
        toast("Ism va familiyani kiriting.", { error: true });
        return;
      }
      try {
        ctx.user = await api.post("/users/profile", body);
      } catch (error) {
        toast(error.message, { error: true });
        return;
      }
      requestWriteAccess(ctx);
      if (role === "DRIVER" && ctx.user.missing.length) showVehicleForm(ctx);
      else ctx.route();
    });
  };
}

async function waitForSharedPhone(ctx) {
  // The contact arrives to our bot as a Telegram message; the backend stores it and the profile updates.
  for (let i = 0; i < 10; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    try {
      const me = await api.get("/users/me");
      if (me.phone_verified && me.phone_number) {
        ctx.user = me;
        return me.phone_number;
      }
    } catch { /* keep waiting */ }
  }
  return null;
}

function requestWriteAccess(ctx) {
  if (ctx.user.can_receive_messages || !ctx.tg?.initData || !ctx.tg.isVersionAtLeast?.("6.9")) return;
  try { ctx.tg.requestWriteAccess(() => {}); } catch { /* not supported */ }
}

export function showVehicleForm(ctx, { editing = false } = {}) {
  const profile = ctx.user.driver_profile;
  const currentColor = profile?.vehicle_color || "";
  const isPreset = COLORS.includes(currentColor);
  const el = showScreen(`
    <h1>Mashina ma'lumotlari</h1>
    <p class="muted">${editing ? "Ma'lumotlarni yangilash" : "2-qadam (2 tadan): yo'lovchi sizni tanishi uchun"}</p>
    <form id="vehicle-form" novalidate>
      <label for="plate">Davlat raqami</label>
      <input id="plate" type="text" autocapitalize="characters" placeholder="01 A 123 BC" maxlength="20" value="${esc(profile?.vehicle_registration_number)}">
      <label>Mashina rangi</label>
      <div class="choices" id="colors">
        ${COLORS.map((c) => `<button type="button" class="choice ${c === currentColor ? "selected" : ""}" data-color="${esc(c)}">${esc(c)}</button>`).join("")}
        <button type="button" class="choice ${currentColor && !isPreset ? "selected" : ""}" data-color="">Boshqa</button>
      </div>
      <input id="color-other" type="text" maxlength="32" placeholder="Rangni yozing" ${currentColor && !isPreset ? `value="${esc(currentColor)}"` : "hidden"}>
      <label for="photo">Mashina rasmi</label>
      <input id="photo" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden>
      <button type="button" class="btn" id="pick-photo">📷 ${profile?.has_photo ? "Rasmni almashtirish" : "Rasm yuklash"}</button>
      <p class="field-hint" id="photo-status">${profile?.has_photo ? "✅ Rasm yuklangan" : "Mashinaning old tomoni va raqami ko'rinsin."}</p>
      <img id="photo-preview" class="photo-preview" hidden alt="">
      <button type="submit" class="btn primary huge">Saqlash</button>
      <button type="button" class="btn ghost" id="back">Orqaga</button>
    </form>`);

  let color = currentColor;
  let photoBlob = null;
  el.querySelectorAll("[data-color]").forEach((button) => {
    button.onclick = () => {
      el.querySelectorAll("[data-color]").forEach((b) => b.classList.remove("selected"));
      button.classList.add("selected");
      color = button.dataset.color;
      $("#color-other", el).hidden = color !== "";
      if (color === "") $("#color-other", el).focus();
    };
  });
  $("#pick-photo", el).onclick = () => $("#photo", el).click();
  $("#photo", el).onchange = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    photoBlob = await compressImage(file);
    const preview = $("#photo-preview", el);
    preview.src = URL.createObjectURL(photoBlob);
    preview.hidden = false;
    $("#photo-status", el).textContent = "Rasm tanlandi. «Saqlash» tugmasini bosing.";
  };
  $("#back", el).onclick = () => (editing ? showProfileScreen(ctx) : showProfileForm(ctx, "DRIVER"));

  $("#vehicle-form", el).onsubmit = (event) => {
    event.preventDefault();
    withBusy(event.submitter || $("button[type=submit]", el), async () => {
      const finalColor = color || $("#color-other", el).value.trim();
      const plate = $("#plate", el).value.trim();
      if (!plate || !finalColor) {
        toast("Davlat raqami va rangni kiriting.", { error: true });
        return;
      }
      if (!photoBlob && !profile?.has_photo) {
        toast("Mashina rasmini yuklang.", { error: true });
        return;
      }
      try {
        ctx.user = await api.post("/drivers/profile", { vehicle_registration_number: plate, vehicle_color: finalColor });
        if (photoBlob) {
          const form = new FormData();
          form.append("photo", photoBlob, "vehicle.jpg");
          ctx.user = await api.upload("/drivers/profile/photo", form);
        }
      } catch (error) {
        toast(error.message, { error: true });
        return;
      }
      toast("Ma'lumotlar saqlandi ✅");
      ctx.route();
    });
  };
}

async function compressImage(file, maxSide = 1600, quality = 0.82) {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
    return blob || file;
  } catch {
    return file;
  }
}

export function showProfileScreen(ctx) {
  const u = ctx.user;
  const driver = u.role === "DRIVER";
  const el = showScreen(`
    <h1>Profil</h1>
    <div class="card">
      <div class="kv"><span>Ism</span><b>${esc(u.first_name)} ${esc(u.last_name)}</b></div>
      <div class="kv"><span>Telefon</span><b>${esc(u.phone_number || "—")}</b></div>
      <div class="kv"><span>Rejim</span><b>${driver ? "Haydovchi" : "Yo'lovchi"}</b></div>
      ${driver && u.driver_profile ? `
        <div class="kv"><span>Mashina</span><b>${esc(u.driver_profile.vehicle_color)} <span class="plate">${esc(u.driver_profile.vehicle_registration_number)}</span></b></div>` : ""}
    </div>
    <button class="btn" id="edit-profile">✏️ Shaxsiy ma'lumotlarni o'zgartirish</button>
    ${driver ? `<button class="btn" id="edit-vehicle">🚗 Mashina ma'lumotlarini o'zgartirish</button>` : ""}
    <button class="btn" id="switch-role">🔁 ${driver ? "Yo'lovchi rejimiga o'tish" : "Haydovchi bo'lish"}</button>
    <button class="btn primary" id="close">Yopish</button>
    <p class="muted small" style="margin-top:18px">Narx haydovchi bilan bevosita kelishiladi. Ilova to'lov qabul qilmaydi.</p>`);

  $("#close", el).onclick = () => ctx.route();
  $("#edit-profile", el).onclick = () => showProfileForm(ctx, u.role, { editing: true });
  if (driver) $("#edit-vehicle", el).onclick = () => showVehicleForm(ctx, { editing: true });
  $("#switch-role", el).onclick = async () => {
    const target = driver ? "PASSENGER" : "DRIVER";
    const ok = await confirmDialog({
      title: driver ? "Yo'lovchi rejimi" : "Haydovchi rejimi",
      body: `<p>${driver ? "Haydovchi rejimidan chiqasiz. Buyurtmalar kelmaydi." : "Haydovchi bo'lish uchun mashina ma'lumotlari va rasmi kerak bo'ladi."}</p>`,
      ok: "Davom etish",
      cancel: "Bekor qilish",
    });
    if (!ok) return;
    try {
      ctx.user = await api.post("/users/profile", {
        role: target, first_name: u.first_name, last_name: u.last_name, phone_number: u.phone_number,
      });
    } catch (error) {
      toast(error.message, { error: true });
      return;
    }
    ctx.switchMode();
  };
}
