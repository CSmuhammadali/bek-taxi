// Thin wrapper over Leaflet so controllers only deal with "me", "drivers", "pickup", "destination", "car".

const icon = (cls, html = "") => L.divIcon({ className: "", html: `<div class="mk ${cls}">${html}</div>`, iconSize: null });
const ICONS = {
  me: () => icon("mk-me"),
  driver: () => icon("mk-driver", "🚕"),
  pickup: () => icon("mk-pickup", "A"),
  dest: () => icon("mk-dest", "🏁"),
  car: (stale) => icon(`mk-car${stale ? " stale" : ""}`, "🚗"),
};

export class MapView {
  constructor(elementId, config) {
    const center = [config.default_center.lat, config.default_center.lon];
    this.map = L.map(elementId, { zoomControl: false, attributionControl: true }).setView(center, 13);
    L.tileLayer(config.tile_url, { maxZoom: config.max_zoom, attribution: config.attribution }).addTo(this.map);
    this.markers = {};
    this.driverLayer = L.layerGroup().addTo(this.map);
    this.clickHandler = null;
    this.map.on("click", (event) => this.clickHandler?.(event.latlng.lat, event.latlng.lng));
  }

  invalidate() { setTimeout(() => this.map.invalidateSize(), 50); }

  setPoint(name, lat, lon, iconFactory, zIndexOffset = 0) {
    if (lat === null || lat === undefined) {
      this.clear(name);
      return;
    }
    const marker = this.markers[name];
    if (marker) {
      marker.setLatLng([lat, lon]);
      marker.setIcon(iconFactory());
    } else {
      this.markers[name] = L.marker([lat, lon], { icon: iconFactory(), zIndexOffset, keyboard: false }).addTo(this.map);
    }
  }

  clear(...names) {
    for (const name of names) {
      this.markers[name]?.remove();
      delete this.markers[name];
    }
  }

  setMe(lat, lon) { this.setPoint("me", lat, lon, ICONS.me, 500); }
  setPickup(lat, lon) { this.setPoint("pickup", lat, lon, ICONS.pickup, 400); }
  setDestination(lat, lon) { this.setPoint("dest", lat, lon, ICONS.dest, 300); }
  setCar(lat, lon, stale = false) { this.setPoint("car", lat, lon, () => ICONS.car(stale), 600); }

  setDrivers(drivers) {
    this.driverLayer.clearLayers();
    for (const driver of drivers) {
      L.marker([driver.lat, driver.lon], { icon: ICONS.driver(), keyboard: false }).addTo(this.driverLayer);
    }
  }

  clearDrivers() { this.driverLayer.clearLayers(); }

  center(lat, lon, zoom = 15) { this.map.setView([lat, lon], zoom); }

  // Fits points into the part of the map that is NOT covered by the bottom
  // sheet, so the pickup / driver markers are never hidden behind it.
  fit(points) {
    const valid = points.filter((p) => p && p[0] !== null && p[0] !== undefined);
    if (!valid.length) return;
    requestAnimationFrame(() => {
      const sheet = document.getElementById("sheet");
      const mapH = this.map.getSize().y;
      let bottom = 40;
      if (sheet && !sheet.hidden) bottom = Math.min(sheet.offsetHeight + 24, Math.max(40, mapH - 160));
      this.map.fitBounds(L.latLngBounds(valid), {
        paddingTopLeft: [40, 80],
        paddingBottomRight: [40, bottom],
        maxZoom: valid.length === 1 ? 16 : 17,
      });
    });
  }

  onClick(handler) { this.clickHandler = handler; }
}
