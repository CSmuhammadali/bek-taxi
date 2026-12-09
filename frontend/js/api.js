export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details || {};
  }
}

const NETWORK_MESSAGE = "Internet aloqasi yo'q yoki server javob bermayapti. Qayta urinib ko'ring.";

export const api = {
  token: null,
  onUnauthorized: null,

  async request(method, path, { json, form, query } = {}) {
    const url = new URL(`/api${path}`, window.location.origin);
    if (query) Object.entries(query).forEach(([k, v]) => url.searchParams.set(k, v));
    const headers = {};
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    let body;
    if (json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    } else if (form) {
      body = form;
    }
    let response;
    try {
      response = await fetch(url, { method, headers, body });
    } catch {
      throw new ApiError(0, "network", NETWORK_MESSAGE);
    }
    if (response.status === 204) return null;
    let data = null;
    try { data = await response.json(); } catch { /* non-JSON */ }
    if (!response.ok) {
      const err = data?.error || {};
      const error = new ApiError(response.status, err.code || "http_error",
        err.message || "Xatolik yuz berdi. Qayta urinib ko'ring.", err.details);
      if (response.status === 401 && this.onUnauthorized) this.onUnauthorized(error);
      throw error;
    }
    return data;
  },

  get(path, query) { return this.request("GET", path, { query }); },
  post(path, json) { return this.request("POST", path, { json }); },
  upload(path, form) { return this.request("POST", path, { form }); },

  async blobUrl(path) {
    const response = await fetch(path, { headers: { Authorization: `Bearer ${this.token}` } });
    if (!response.ok) return null;
    return URL.createObjectURL(await response.blob());
  },
};
