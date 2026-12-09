// WebSocket client with auth-first-message protocol and automatic reconnect.

const BACKOFF_MS = [1000, 2000, 4000, 8000, 15000];

export class Realtime {
  constructor() {
    this.token = null;
    this.ws = null;
    this.ready = false;
    this.listeners = new Map();
    this.attempt = 0;
    this.stopped = true;
    this.reconnectTimer = null;
  }

  on(type, handler) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type).add(handler);
    return () => this.listeners.get(type)?.delete(handler);
  }

  emit(type, data) {
    this.listeners.get(type)?.forEach((handler) => {
      try { handler(data); } catch (error) { console.error(error); }
    });
  }

  connect(token) {
    this.token = token;
    this.stopped = false;
    this.open();
  }

  open() {
    if (this.stopped || (this.ws && this.ws.readyState <= WebSocket.OPEN)) return;
    const url = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/api/ws`;
    const ws = new WebSocket(url);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: this.token }));
    ws.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      if (message.type === "ready") {
        this.ready = true;
        this.attempt = 0;
        this.emit("connected");
      }
      this.emit(message.type, message.data);
    };
    ws.onclose = () => {
      const wasReady = this.ready;
      this.ready = false;
      if (this.ws === ws) this.ws = null;
      if (wasReady) this.emit("disconnected");
      this.scheduleReconnect();
    };
    ws.onerror = () => ws.close();
  }

  scheduleReconnect() {
    if (this.stopped) return;
    clearTimeout(this.reconnectTimer);
    const delay = BACKOFF_MS[Math.min(this.attempt, BACKOFF_MS.length - 1)];
    this.attempt += 1;
    this.reconnectTimer = setTimeout(() => this.open(), delay);
  }

  // Called when the Mini App becomes visible again: reconnect immediately instead of waiting for backoff.
  wake() {
    if (this.stopped) return;
    if (!this.ws) {
      clearTimeout(this.reconnectTimer);
      this.attempt = 0;
      this.open();
    }
  }

  send(message) {
    if (!this.ready || !this.ws) return false;
    this.ws.send(JSON.stringify(message));
    return true;
  }

  close() {
    this.stopped = true;
    clearTimeout(this.reconnectTimer);
    this.ws?.close();
  }
}

export const realtime = new Realtime();
