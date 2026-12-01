(() => {
  const svgNamespace = "http://www.w3.org/2000/svg";
  const initialBox = [0, 0, 1000, 430];
  let box = [...initialBox];
  let search = "";
  let report = document.querySelector("#live-report");
  let serverMarkup = report.innerHTML;
  const source = document.querySelector("#province-map").dataset.source;
  const boundaries = fetch(source).then(response => {
    if (!response.ok) throw new Error("Sınır verisi alınamadı");
    return response.json();
  });

  // Equirectangular projection with central latitude at 39° north.
  function project([longitude, latitude]) {
    return [28 + (longitude - 25.5) * 45.3, 24 + (42.3 - latitude) * 58.3];
  }

  function ringPath(ring) {
    return ring.map((point, index) => {
      const [x, y] = project(point);
      return `${index === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`;
    }).join("") + "Z";
  }

  function labelPosition(polygons) {
    let best = null;
    for (const polygon of polygons) {
      const latitudes = polygon[0].map(point => point[1]);
      const south = Math.min(...latitudes);
      const north = Math.max(...latitudes);
      for (const fraction of [0.35, 0.5, 0.65]) {
        const latitude = south + (north - south) * fraction;
        const crossings = [];
        for (const ring of polygon) {
          for (let index = 1; index < ring.length; index++) {
            const [x1, y1] = ring[index - 1];
            const [x2, y2] = ring[index];
            if ((y1 > latitude) !== (y2 > latitude)) {
              crossings.push(x1 + (x2 - x1) * (latitude - y1) / (y2 - y1));
            }
          }
        }
        crossings.sort((left, right) => left - right);
        for (let index = 0; index + 1 < crossings.length; index += 2) {
          const left = crossings[index];
          const width = crossings[index + 1] - left;
          const score = width * (north - south);
          if (!best || score > best.score) best = {score, point: [left + width / 2, latitude]};
        }
      }
    }
    return best ? project(best.point) : null;
  }

  function renderMap(geo, data, svg) {
    const nodes = document.createDocumentFragment();
    const labels = document.createDocumentFragment();
    for (const feature of geo.features) {
      const code = feature.properties.shapeISO.slice(-2);
      const row = data[code];
      const {type, coordinates} = feature.geometry;
      const path = document.createElementNS(svgNamespace, "path");
      const polygons = type === "Polygon" ? [coordinates] : coordinates;
      path.setAttribute("d", polygons.flatMap(polygon => polygon.map(ringPath)).join(""));
      path.setAttribute("fill-rule", "evenodd");
      path.setAttribute("class", row ? (row.value === null ? "unreported" : row.value ? "positive" : "zero") : "unavailable");
      const title = document.createElementNS(svgNamespace, "title");
      title.textContent = row ? `${row.name} · ${row.value ?? "Bildirilmedi"}` : feature.properties.shapeName;
      path.append(title);
      if (row) {
        const link = document.createElementNS(svgNamespace, "a");
        link.setAttribute("href", row.url);
        link.setAttribute("aria-label", title.textContent);
        link.append(path);
        nodes.append(link);
        const position = labelPosition(polygons);
        if (position) {
          const label = document.createElementNS(svgNamespace, "text");
          label.setAttribute("x", position[0]);
          label.setAttribute("y", position[1]);
          label.setAttribute("class", "province-value");
          label.setAttribute("aria-hidden", "true");
          label.textContent = row.value ?? "–";
          labels.append(label);
        }
      } else {
        nodes.append(path);
      }
    }
    svg.replaceChildren(nodes, labels);
  }

  function mount() {
    const svg = report.querySelector("#province-map");
    const data = JSON.parse(report.querySelector("#province-summary").textContent);
    const input = report.querySelector("#province-search");
    const items = [...report.querySelectorAll("#province-list li")];
    const applyBox = () => svg.setAttribute("viewBox", box.join(" "));
    const filter = () => {
      search = input.value;
      const term = search.trim().toLocaleLowerCase("tr-TR");
      for (const item of items) item.hidden = !item.textContent.toLocaleLowerCase("tr-TR").includes(term);
    };
    const zoom = factor => {
      const width = Math.min(1000, Math.max(220, box[2] * factor));
      const height = width * 0.43;
      box = [box[0] + (box[2] - width) / 2, box[1] + (box[3] - height) / 2, width, height];
      if (width === 1000) box = [...initialBox];
      applyBox();
    };
    let drag = null;
    let suppressClick = false;
    svg.addEventListener("pointerdown", event => {
      if (box[2] < 1000) drag = [event.clientX, event.clientY, ...box];
      suppressClick = false;
    });
    svg.addEventListener("pointermove", event => {
      if (!drag || !event.buttons) return;
      if (Math.abs(event.clientX - drag[0]) + Math.abs(event.clientY - drag[1]) > 5) suppressClick = true;
      if (!suppressClick) return;
      const scale = drag[4] / svg.clientWidth;
      box[0] = drag[2] - (event.clientX - drag[0]) * scale;
      box[1] = drag[3] - (event.clientY - drag[1]) * scale;
      applyBox();
    });
    svg.addEventListener("pointerup", () => { drag = null; });
    svg.addEventListener("click", event => {
      if (suppressClick && event.detail) event.preventDefault();
      suppressClick = false;
    }, true);
    report.querySelector("#zoom-in").addEventListener("click", () => zoom(0.75));
    report.querySelector("#zoom-out").addEventListener("click", () => zoom(1.33));
    report.querySelector("#zoom-reset").addEventListener("click", () => { box = [...initialBox]; applyBox(); });
    input.value = search;
    input.addEventListener("input", filter);
    filter();
    applyBox();
    boundaries.then(geo => renderMap(geo, data, svg)).catch(() => {
      report.querySelector("#map-status").textContent = "Harita yüklenemedi. İl listesinden devam edebilirsiniz.";
    });
  }

  async function refresh() {
    try {
      const response = await fetch(location.href, {cache: "no-store"});
      if (response.redirected) {
        location.assign(response.url);
        return;
      }
      if (!response.ok) return;
      const incoming = new DOMParser().parseFromString(await response.text(), "text/html").querySelector("#live-report");
      if (!incoming || incoming.innerHTML === serverMarkup) return;
      const focus = document.activeElement;
      const href = focus?.closest("a")?.getAttribute("href");
      const focusId = focus?.id;
      const hadFocus = report.contains(focus);
      serverMarkup = incoming.innerHTML;
      report.replaceChildren(...incoming.childNodes);
      mount();
      if (hadFocus) {
        const next = focusId ? document.getElementById(focusId) :
          [...report.querySelectorAll("a")].find(link => link.getAttribute("href") === href);
        next?.focus({preventScroll: true});
      }
    } catch {
      // A later poll recovers from transient network failures.
    } finally {
      setTimeout(refresh, 8000);
    }
  }

  const metric = document.querySelector("#id_metric");
  metric?.addEventListener("change", () => metric.form.requestSubmit());
  mount();
  setTimeout(refresh, 8000);
})();
