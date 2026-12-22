// Render the server-authorized coordinates and hotspot cells in Leaflet, with optional street-map tiles.
const mapElement = document.querySelector("#report-map");
const mapData = document.querySelector("#report-map-data");
if (mapElement && mapData && window.L) {
  const data = JSON.parse(mapData.textContent);
  const reportMap = L.map(mapElement, {scrollWheelZoom: false});
  const points = data.pins.map(pin => [pin.lat, pin.lon]);
  reportMap.fitBounds(points, {padding: [28, 28], maxZoom: 15});

  const cellColor = "#147a62";
  const maxCellCount = Math.max(1, ...data.hotspots.map(cell => cell.reports));
  for (const cell of data.hotspots) {
    L.rectangle([
      [cell.south, cell.west],
      [cell.south + data.cell_size, cell.west + data.cell_size],
    ], {color: cellColor, weight: 1, fillOpacity: 0.12 + 0.46 * cell.reports / maxCellCount})
      .bindTooltip(String(cell.reports))
      .addTo(reportMap);
  }
  // Build report links from scoped pin IDs using safe DOM text nodes.
  for (const pin of data.pins) {
    const href = document.createElement("a");
    href.href = data.report_path + pin.id;
    href.textContent = "BLG-" + String(pin.id).padStart(6, "0");
    L.marker([pin.lat, pin.lon], {title: href.textContent, alt: href.textContent})
      .bindPopup(href)
      .addTo(reportMap);
  }

  // Load street tiles only when requested, preserving existing markers if the provider fails.
  const tileButton = document.querySelector("#map-show-tiles");
  if (tileButton) {
    const status = document.querySelector("#map-tile-status");
    tileButton.hidden = false;
    tileButton.addEventListener("click", () => {
      tileButton.disabled = true;
      status.textContent = status.dataset.loading;
      const attribution = document.createElement("span");
      if (data.tiles.origin === "https://tile.openstreetmap.org") {
        const license = document.createElement("a");
        license.href = "https://www.openstreetmap.org/copyright";
        license.textContent = "© OpenStreetMap contributors";
        attribution.append(license);
      } else {
        attribution.textContent = data.tiles.attribution;
      }
      const tiles = L.tileLayer(data.tiles.url, {
        maxZoom: 19,
        attribution: attribution.innerHTML,
        referrerPolicy: "strict-origin-when-cross-origin",
      });
      let loaded = false;
      tiles.once("tileload", () => { loaded = true; });
      tiles.once("load", () => {
        if (loaded) {
          tileButton.hidden = true;
          status.textContent = "";
          return;
        }
        reportMap.removeLayer(tiles);
        tileButton.disabled = false;
        status.textContent = status.dataset.unavailable;
      });
      tiles.addTo(reportMap);
    });
  }
}
