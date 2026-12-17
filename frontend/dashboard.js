/*
 * dashboard.js
 * Doluluk panosu. HTML iskeletini doldurur; React yok.
 *
 * Yerel test: http://127.0.0.1:8000/  (API sayfayi da sunar).
 * Sayfa API tarafindan sunuluyorsa (yerel :8000 veya Fly) ayni origin kullanilir.
 * Baska yerel port veya dosyadan acilirsa istekler http://127.0.0.1:8000 adresine gider.
 *
 * GET  {API}/occupancy/current
 * GET  {API}/occupancy/history?hours=24
 * GET  {API}/nodes
 * WS   {API}/ws/live
 *
 * current: headcount, active_devices, filtered_out, zero_offset, slope,
 *          intercept, consensus_required, node_count, nodes_online, updated_at,
 *          heatmap: { rows, cols, cells[100] 0..1, nodes: [{ id, x, y }] }
 * history: { points: [ { t, headcount, active_devices } ] }
 * nodes:   { nodes: [ { node_id, online, last_seen, wifi_sightings, ble_sightings } ] }
 * MAC alani yok. Tarayici baska origin'den cagirirsa FastAPI CORS acmali.
 */
/*
 * localApiBase
 * API sayfayi sunuyorsa o origin (yerel :8000 veya fly.dev).
 * Dosya veya baska bir yerel portta sabit 127.0.0.1:8000.
 */
function localApiBase() {
  const host = window.location.hostname;
  const onLocalHost = host === '127.0.0.1' || host === 'localhost';
  const httpOrHttps = window.location.protocol === 'http:' || window.location.protocol === 'https:';
  // Yerel FastAPI: panel ve API ayni 8000 portunda.
  if (httpOrHttps && onLocalHost && window.location.port === '8000') {
    return window.location.origin;
  }
  // Fly ve benzeri: sayfa API'nin kendi hostunda. 127.0.0.1 burada makine degil.
  if (httpOrHttps && !onLocalHost) {
    return window.location.origin;
  }
  return 'http://127.0.0.1:8000';
}

const API_BASE = localApiBase();

// WIFI_FULL / BLE_FULL: cubuk %100 sayilan gozlem adedi (son batch).
const WIFI_FULL = 24;
const BLE_FULL = 16;

// CALIBRATION: demo odanin dogrusu. Canli API kendi katsayilarini gonderir.
const CALIBRATION = {
  slope: 0.68,
  intercept: 0.2,
  zeroOffset: 1.6,
};

const SVG_NS = 'http://www.w3.org/2000/svg';
const CHART_W = 800;
const CHART_H = 280;
const CHART_PAD = { l: 40, r: 12, t: 16, b: 32 };

// mode: "live" backend dener, "demo" simule odayi zorlar.
let mode = 'live';
// presetHours: hazir pencere (saat). 168 = 1 hafta, 720 = 30 gun.
let presetHours = 6;
// rangeMode: "preset" veya "custom" (iki tarih arasi).
let rangeMode = 'preset';
// rangeStart / rangeEnd: custom pencere, yerel gun sinirlari (milisaniye).
let rangeStart = null;
let rangeEnd = null;
// HISTORY_KEEP_MS: demo bellekte tutulan en uzun gecmis (31 gun).
const HISTORY_KEEP_MS = 31 * 24 * 60 * 60 * 1000;
// HISTORY_FETCH_HOURS: canli API en fazla 48 saat verir. Daha uzunu 422 doner.
const HISTORY_FETCH_HOURS = 48;
// HISTORY_GAP_MS: bundan uzun bosluk cizgiyle doldurulmaz (2 saat).
const HISTORY_GAP_MS = 2 * 60 * 60 * 1000;
let status = API_BASE ? 'connecting' : 'unconfigured';
let room = null;
let hoverIndex = null;
let demoTimer = 0;
let pollTimer = 0;
let ws = null;

/*
 * deriveWsUrl
 * HTTP kokeninden /ws/live adresi uretir. https -> wss.
 */
function deriveWsUrl(apiBase) {
  const url = new URL(apiBase);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.pathname = '/ws/live';
  url.search = '';
  url.hash = '';
  return url.toString();
}

const WS_URL = API_BASE ? deriveWsUrl(API_BASE) : '';

/*
 * fmt
 * Katsayi ve dara icin en fazla 2 basamak.
 */
function fmt(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) {
    return '—';
  }
  return String(Math.round(n * 100) / 100);
}

/*
 * formatClock
 * Yerel saat HH:MM. Grafik ekseni ve tooltip.
 */
function formatClock(ms) {
  const t = typeof ms === 'number' ? ms : Date.parse(ms);
  if (!Number.isFinite(t)) {
    return '—';
  }
  return new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/*
 * formatAgo
 * Son batch ne kadar eski. "just now" / "12s ago".
 */
function formatAgo(isoOrMs) {
  if (isoOrMs === null || isoOrMs === undefined || isoOrMs === '') {
    return 'no batch yet';
  }
  const t = typeof isoOrMs === 'number' ? isoOrMs : Date.parse(isoOrMs);
  if (!Number.isFinite(t)) {
    return 'no batch yet';
  }
  const sec = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (sec < 10) {
    return 'just now';
  }
  if (sec < 60) {
    return sec + 's ago';
  }
  const min = Math.round(sec / 60);
  if (min < 60) {
    return min + ' min ago';
  }
  return formatClock(t);
}

/*
 * formatAxis
 * 12 saatten uzun pencerede gun + saat. spanMs: pencere genisligi.
 */
function formatAxis(ms, spanMs) {
  const date = new Date(ms);
  const day = date.toLocaleDateString([], { month: 'short', day: 'numeric' });
  if (spanMs > 2 * 24 * 60 * 60 * 1000) {
    return day;
  }
  const clock = formatClock(ms);
  if (spanMs > 12 * 60 * 60 * 1000) {
    return day + ' ' + clock;
  }
  return clock;
}

/*
 * num
 * Bozuk JSON alanini sayiya cevirir.
 */
function num(value, fallback) {
  const n = Number(value);
  if (Number.isFinite(n)) {
    return n;
  }
  return fallback;
}

/*
 * estimateHeadcount
 * headcount = round(slope * (active_devices - dara) + intercept), alt sinir 0.
 * activeDevices: Bluetooth sayisi, Wi-Fi yalniz daha yuksekse onu yukari ceker. Son ~10 dk tepelerin %75'i.
 */
function estimateHeadcount(activeDevices, cal) {
  const raw = cal.slope * (activeDevices - cal.zeroOffset) + cal.intercept;
  const rounded = Math.round(raw);
  if (rounded < 0) {
    return 0;
  }
  return rounded;
}

/*
 * expectedDevices
 * SADECE demo. Sabah bos, ogleden sonra kalabalik bir oda taklit eder.
 */
function expectedDevices(date) {
  const hour = date.getHours() + date.getMinutes() / 60;
  let level = 0.4;
  if (hour >= 8 && hour < 11) {
    level = 2 + (hour - 8) * 2.2;
  } else if (hour >= 11 && hour < 17) {
    level = 9 + Math.sin(((hour - 11) / 6) * Math.PI) * 5;
  } else if (hour >= 17 && hour < 21) {
    level = 8 - (hour - 17) * 1.8;
  }
  const wobble = Math.sin(date.getTime() / 900000) * 1.1;
  if (level + wobble < 0) {
    return 0;
  }
  return level + wobble;
}

/*
 * buildCurrent
 * Demo anlik gorunum. filteredOut: 2 node'dan az oy alan gozlemler.
 */
function buildCurrent(activeDevices, nowMs) {
  let filteredOut = Math.round(activeDevices * 0.35);
  if (activeDevices > 0) {
    filteredOut += 2;
  }
  return {
    headcount: estimateHeadcount(activeDevices, CALIBRATION),
    activeDevices: activeDevices,
    filteredOut: filteredOut,
    zeroOffset: CALIBRATION.zeroOffset,
    slope: CALIBRATION.slope,
    intercept: CALIBRATION.intercept,
    consensusRequired: 2,
    nodeCount: 3,
    nodesOnline: 3,
    updatedAt: new Date(nowMs).toISOString(),
    backgroundPinned: false,
  };
}

/*
 * buildNodes
 * NODE_ID 1..3. Demo'da hepsi cevrimici. Sayilar son batch gozlem adedidir.
 */
function buildNodes(activeDevices, nowMs) {
  const nodes = [];
  for (let id = 1; id <= 3; id++) {
    nodes.push({
      nodeId: id,
      online: true,
      lastSeen: new Date(nowMs).toISOString(),
      wifiSightings: activeDevices + id * 2,
      bleSightings: Math.max(0, Math.round(activeDevices * 0.45) + id),
    });
  }
  return nodes;
}

/*
 * createDemoRoom
 * Son 31 gun, 30 dakikalik ornekler. Hafta ve ay pencereleri bos kalmasin.
 */
function createDemoRoom() {
  const now = Date.now();
  const stepMs = 30 * 60 * 1000;
  const count = Math.round(HISTORY_KEEP_MS / stepMs);
  const points = [];
  for (let i = count - 1; i >= 0; i--) {
    const t = now - i * stepMs;
    const active = Math.round(expectedDevices(new Date(t)));
    points.push({
      t: t,
      headcount: estimateHeadcount(active, CALIBRATION),
      activeDevices: active,
    });
  }
  const last = points[points.length - 1];
  return {
    current: buildCurrent(last.activeDevices, now),
    points: points,
    nodes: buildNodes(last.activeDevices, now),
  };
}

/*
 * stepDemo
 * Cihaz sayisini gun egrisina dogru 1 adim kaydirir. 31 gunden eskileri atar.
 */
function stepDemo(prev) {
  const now = Date.now();
  const before = prev && prev.current ? prev.current.activeDevices : 0;
  const target = Math.round(expectedDevices(new Date(now)));
  let active = before;
  if (target > before) {
    active = before + 1;
  } else if (target < before) {
    active = before - 1;
  }
  if (active < 0) {
    active = 0;
  }
  const current = buildCurrent(active, now);
  const cutoff = now - HISTORY_KEEP_MS;
  const points = [];
  const previousPoints = prev && prev.points ? prev.points : [];
  for (let i = 0; i < previousPoints.length; i++) {
    if (previousPoints[i].t >= cutoff) {
      points.push(previousPoints[i]);
    }
  }
  points.push({
    t: now,
    headcount: current.headcount,
    activeDevices: active,
  });
  return {
    current: current,
    points: points,
    nodes: buildNodes(active, now),
  };
}

/*
 * normalizeCurrent
 * Yilan_case JSON -> pano alanlari. zeroOffset: bos oda darasi (cihaz).
 */
function normalizeCurrent(raw) {
  const body = raw || {};
  return {
    headcount: num(body.headcount, 0),
    activeDevices: num(body.active_devices, 0),
    filteredOut: num(body.filtered_out, 0),
    zeroOffset: num(body.zero_offset, 0),
    slope: num(body.slope, 0),
    intercept: num(body.intercept, 0),
    consensusRequired: num(body.consensus_required, 2),
    nodeCount: num(body.node_count, 3),
    nodesOnline: num(body.nodes_online, 0),
    updatedAt: body.updated_at || new Date().toISOString(),
    teachingSamples: num(body.teaching_samples, 0),
    // backgroundPinned: elle girilen dara. True ise sessiz taban sayiyi ezmez.
    backgroundPinned: body.background_pinned === true,
    // heatmap: 10x10 pay ve node noktalari. API gondermezse null.
    heatmap: body.heatmap || null,
  };
}

/*
 * normalizePoint
 * Gecmis ornek. t milisaniyeye cevrilir.
 */
function normalizePoint(raw) {
  const body = raw || {};
  const parsed = typeof body.t === 'number' ? body.t : Date.parse(body.t);
  return {
    t: Number.isFinite(parsed) ? parsed : Date.now(),
    headcount: num(body.headcount, 0),
    activeDevices: num(body.active_devices, 0),
  };
}

/*
 * normalizeNode
 * Tek ESP32 son batch ozeti. MAC listesi istenmez.
 */
function normalizeNode(raw) {
  const body = raw || {};
  return {
    nodeId: num(body.node_id, 0),
    online: Boolean(body.online),
    lastSeen: body.last_seen || null,
    wifiSightings: num(body.wifi_sightings, 0),
    bleSightings: num(body.ble_sightings, 0),
  };
}

/*
 * getJson
 * 4 saniye zaman asimi. Ulasilmayan LAN adresi sayfayi kilitlemesin.
 */
async function getJson(url) {
  const ctrl = new AbortController();
  const timer = setTimeout(function () {
    ctrl.abort();
  }, 4000);
  try {
    const res = await fetch(url, { signal: ctrl.signal });
    if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    }
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

/*
 * fetchSnapshot
 * Anlik sayim + en fazla 48 saat gecmis + 3 node.
 */
async function fetchSnapshot(apiBase, historyHours) {
  const currentJson = await getJson(apiBase + '/occupancy/current');
  const historyJson = await getJson(apiBase + '/occupancy/history?hours=' + historyHours);
  const nodesJson = await getJson(apiBase + '/nodes');
  const points = [];
  const rawPoints = historyJson.points || [];
  for (let i = 0; i < rawPoints.length; i++) {
    points.push(normalizePoint(rawPoints[i]));
  }
  const nodes = [];
  const rawNodes = nodesJson.nodes || [];
  for (let i = 0; i < rawNodes.length; i++) {
    nodes.push(normalizeNode(rawNodes[i]));
  }
  return {
    current: normalizeCurrent(currentJson),
    points: points,
    nodes: nodes,
  };
}

/*
 * applyLiveMessage
 * WebSocket karesi. 20 sn'den sik gelen ornek son noktayi gunceller.
 */
function applyLiveMessage(prev, msg) {
  const current = normalizeCurrent(msg);
  const parsed = Date.parse(current.updatedAt);
  const stamp = Number.isFinite(parsed) ? parsed : Date.now();
  const sample = {
    t: stamp,
    headcount: current.headcount,
    activeDevices: current.activeDevices,
  };
  const cutoff = stamp - HISTORY_KEEP_MS;
  const points = [];
  const previous = prev.points || [];
  for (let i = 0; i < previous.length; i++) {
    if (previous[i].t >= cutoff) {
      points.push(previous[i]);
    }
  }
  const last = points[points.length - 1];
  if (!last || stamp - last.t > 20000) {
    points.push(sample);
  } else {
    points[points.length - 1] = sample;
  }
  let nodes = prev.nodes;
  if (msg && Array.isArray(msg.nodes)) {
    nodes = [];
    for (let i = 0; i < msg.nodes.length; i++) {
      nodes.push(normalizeNode(msg.nodes[i]));
    }
  }
  return { current: current, points: points, nodes: nodes };
}

/*
 * openLiveSocket
 * /ws/live. Bozuk JSON yutulur; REST yoklamasi yedektir.
 */
function openLiveSocket(wsUrl, onMessage) {
  if (!wsUrl) {
    return null;
  }
  const socket = new WebSocket(wsUrl);
  socket.onmessage = function (event) {
    try {
      onMessage(JSON.parse(event.data));
    } catch (err) {
      // Tek bozuk kare panoyu dusurmesin.
    }
  };
  return socket;
}

/*
 * lineValue
 * Formul kartindaki yuvarlanmis sonuc. Buyuk sayi sunucunun headcount alanidir.
 */
function lineValue(current) {
  const raw = current.slope * (current.activeDevices - current.zeroOffset) + current.intercept;
  const rounded = Math.round(raw);
  if (rounded < 0) {
    return 0;
  }
  return rounded;
}

/*
 * dayStart
 * "YYYY-MM-DD" degerini yerel gunun basina (00:00) cevirir. Milisaniye.
 */
function dayStart(value) {
  const parts = String(value || '').split('-');
  if (parts.length !== 3) {
    return null;
  }
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  const day = Number(parts[2]);
  if (!year || !month || !day) {
    return null;
  }
  return new Date(year, month - 1, day, 0, 0, 0, 0).getTime();
}

/*
 * dayEnd
 * Secilen gunun son anı. Bitis tarihi grafige dahil kalsin.
 */
function dayEnd(value) {
  const start = dayStart(value);
  if (start === null) {
    return null;
  }
  return start + 24 * 60 * 60 * 1000 - 1;
}

/*
 * toInputDate
 * Date nesnesini input[type=date] degerine cevirir.
 */
function toInputDate(date) {
  const month = String(date.getMonth() + 1);
  const day = String(date.getDate());
  const mm = month.length < 2 ? '0' + month : month;
  const dd = day.length < 2 ? '0' + day : day;
  return date.getFullYear() + '-' + mm + '-' + dd;
}

/*
 * windowBounds
 * Grafik penceresi. Preset simdiden geriye sayar. Custom iki takvim gununu kapsar.
 * Donus: { start, end } milisaniye.
 */
function windowBounds() {
  if (rangeMode === 'custom' && rangeStart !== null && rangeEnd !== null) {
    return { start: rangeStart, end: rangeEnd };
  }
  const end = Date.now();
  return {
    start: end - presetHours * 60 * 60 * 1000,
    end: end,
  };
}

/*
 * visiblePoints
 * Tutulan gecmisten secilen pencereyi keser.
 */
function visiblePoints() {
  if (!room) {
    return [];
  }
  const bounds = windowBounds();
  const visible = [];
  for (let i = 0; i < room.points.length; i++) {
    const t = room.points[i].t;
    if (t >= bounds.start && t <= bounds.end) {
      visible.push(room.points[i]);
    }
  }
  return visible;
}

/*
 * statusCopy
 * Rozet metni. Demo sayilar canli olcum gibi gorunmesin.
 */
function statusCopy(kind) {
  if (kind === 'live') {
    return { badge: 'Live', cls: 'badge live' };
  }
  if (kind === 'connecting') {
    return { badge: 'Connecting', cls: 'badge connecting' };
  }
  if (kind === 'stale') {
    return { badge: 'Link interrupted', cls: 'badge warn' };
  }
  if (kind === 'fallback') {
    return { badge: 'API offline', cls: 'badge warn' };
  }
  if (kind === 'unconfigured') {
    return { badge: 'No API', cls: 'badge demo' };
  }
  return { badge: 'Demo data', cls: 'badge demo' };
}

/*
 * svgEl
 * SVG dugumu. class dahil nitelikleri yazar.
 */
function svgEl(name, attrs) {
  const node = document.createElementNS(SVG_NS, name);
  const keys = Object.keys(attrs);
  for (let i = 0; i < keys.length; i++) {
    node.setAttribute(keys[i], attrs[keys[i]]);
  }
  return node;
}

/*
 * paintGapNote
 * Secilen pencere ilk gercek ornekten once basliyorsa bos gunleri yazar.
 * Canli veride eksik tarih sinus ile doldurulmaz.
 */
function paintGapNote(points, windowStart) {
  const note = document.getElementById('chart-note');
  if (!note) {
    return;
  }
  if (status !== 'live' || !points || points.length === 0) {
    note.hidden = true;
    note.textContent = '';
    return;
  }
  const oldest = points[0].t;
  if (oldest - windowStart <= 60 * 60 * 1000) {
    note.hidden = true;
    note.textContent = '';
    return;
  }
  note.hidden = false;
  note.textContent =
    'No samples before ' +
    formatAxis(oldest, oldest - windowStart) +
    '. The server keeps 48 hours, so earlier dates stay empty.';
}

/*
 * drawChart
 * Kisi (altin) ve aktif cihaz (yesil) cizgileri. points bos ise bekleme metni.
 */
function drawChart() {
  const svg = document.getElementById('chart');
  const empty = document.getElementById('chart-empty');
  const tip = document.getElementById('chart-tip');
  const points = visiblePoints();
  svg.replaceChildren();

  if (points.length === 0) {
    empty.textContent = rangeMode === 'custom' ? 'No samples in this date range.' : 'Waiting for samples.';
    empty.hidden = false;
    svg.hidden = true;
    tip.hidden = true;
    paintGapNote([], 0);
    return;
  }

  empty.hidden = true;
  svg.hidden = false;

  let peak = 4;
  for (let i = 0; i < points.length; i++) {
    const high = Math.max(points[i].headcount, points[i].activeDevices);
    if (high > peak) {
      peak = high;
    }
  }
  peak = Math.ceil(peak);

  const bounds = windowBounds();
  const t0 = bounds.start;
  const t1 = bounds.end;
  const span = Math.max(1, t1 - t0);
  paintGapNote(points, t0);
  const innerW = CHART_W - CHART_PAD.l - CHART_PAD.r;
  const innerH = CHART_H - CHART_PAD.t - CHART_PAD.b;

  function xOf(t) {
    return CHART_PAD.l + ((t - t0) / span) * innerW;
  }
  function yOf(value) {
    return CHART_PAD.t + (1 - value / peak) * innerH;
  }

  /*
   * lineSegments
   * Uzun boslugu duz cizgiyle birlestirmez. Veri olmayan gunler bos kalir.
   */
  function lineSegments(key) {
    const paths = [];
    let d = '';
    let count = 0;
    let firstX = 0;
    let lastX = 0;
    for (let i = 0; i < points.length; i++) {
      const broken = i > 0 && points[i].t - points[i - 1].t > HISTORY_GAP_MS;
      if (broken && count > 1) {
        paths.push({
          d: d.trim(),
          area:
            d.trim() +
            ' L' +
            lastX.toFixed(1) +
            ' ' +
            yOf(0).toFixed(1) +
            ' L' +
            firstX.toFixed(1) +
            ' ' +
            yOf(0).toFixed(1) +
            ' Z',
        });
      }
      if (broken || count === 0) {
        d = '';
        count = 0;
        firstX = xOf(points[i].t);
      }
      const cmd = count === 0 ? 'M' : 'L';
      const x = xOf(points[i].t);
      d += cmd + x.toFixed(1) + ' ' + yOf(points[i][key]).toFixed(1) + ' ';
      lastX = x;
      count += 1;
    }
    if (count > 1) {
      paths.push({
        d: d.trim(),
        area:
          d.trim() +
          ' L' +
          lastX.toFixed(1) +
          ' ' +
          yOf(0).toFixed(1) +
          ' L' +
          firstX.toFixed(1) +
          ' ' +
          yOf(0).toFixed(1) +
          ' Z',
      });
    }
    return paths;
  }

  const yTicks = [0, Math.round(peak / 2), peak];
  for (let i = 0; i < yTicks.length; i++) {
    const y = yOf(yTicks[i]);
    svg.appendChild(
      svgEl('line', {
        class: 'grid-line',
        x1: CHART_PAD.l,
        x2: CHART_W - CHART_PAD.r,
        y1: y,
        y2: y,
      })
    );
    const label = svgEl('text', {
      class: 'axis-label',
      x: CHART_PAD.l - 8,
      y: y + 4,
      'text-anchor': 'end',
    });
    label.textContent = String(yTicks[i]);
    svg.appendChild(label);
  }

  const peoplePaths = lineSegments('headcount');
  const devicePaths = lineSegments('activeDevices');
  for (let i = 0; i < peoplePaths.length; i++) {
    svg.appendChild(svgEl('path', { d: peoplePaths[i].area, class: 'people-area' }));
  }
  for (let i = 0; i < devicePaths.length; i++) {
    svg.appendChild(svgEl('path', { d: devicePaths[i].d, class: 'device-line' }));
  }
  for (let i = 0; i < peoplePaths.length; i++) {
    svg.appendChild(svgEl('path', { d: peoplePaths[i].d, class: 'people-line' }));
  }

  const labelCount = span > 12 * 60 * 60 * 1000 ? 4 : 5;
  for (let i = 0; i < labelCount; i++) {
    const ratio = labelCount === 1 ? 0 : i / (labelCount - 1);
    const t = t0 + ratio * span;
    let anchor = 'middle';
    if (i === 0) {
      anchor = 'start';
    } else if (i === labelCount - 1) {
      anchor = 'end';
    }
    const tick = svgEl('text', {
      class: 'axis-label',
      x: xOf(t),
      y: CHART_H - 8,
      'text-anchor': anchor,
    });
    tick.textContent = formatAxis(t, span);
    svg.appendChild(tick);
  }

  const last = points[points.length - 1];
  svg.appendChild(
    svgEl('circle', {
      class: 'now-dot',
      cx: xOf(last.t),
      cy: yOf(last.headcount),
      r: 4,
    })
  );
  svg.setAttribute(
    'aria-label',
    'Occupancy history. Latest estimate ' + last.headcount + ' people, ' + last.activeDevices + ' devices.'
  );

  if (hoverIndex !== null && points[hoverIndex]) {
    const x = xOf(points[hoverIndex].t);
    svg.appendChild(
      svgEl('line', {
        class: 'hover-line',
        x1: x,
        x2: x,
        y1: CHART_PAD.t,
        y2: CHART_H - CHART_PAD.b,
      })
    );
    let leftPct = (x / CHART_W) * 100;
    if (leftPct < 4) {
      leftPct = 4;
    }
    if (leftPct > 96) {
      leftPct = 96;
    }
    tip.hidden = false;
    tip.style.left = leftPct + '%';
    tip.style.transform = leftPct > 72 ? 'translateX(-100%)' : 'translateX(0)';
    document.getElementById('tip-time').textContent = formatClock(points[hoverIndex].t);
    document.getElementById('tip-people').textContent = 'People ' + points[hoverIndex].headcount;
    document.getElementById('tip-devices').textContent = 'Devices ' + points[hoverIndex].activeDevices;
  } else {
    tip.hidden = true;
  }
}

/*
 * barWidth
 * Gozlem sayisini cubuk yuzdesine cevirir. full: %100 kabul edilen adet.
 */
function barWidth(count, full) {
  if (count <= 0) {
    return 0;
  }
  const pct = (count / full) * 100;
  if (pct < 6) {
    return 6;
  }
  if (pct > 100) {
    return 100;
  }
  return pct;
}

/*
 * nodeSlot
 * Eksik NODE_ID kartini cevrimdisi doldurur. Her zaman 1, 2, 3 gosterilir.
 */
function nodeSlot(nodes, id) {
  for (let i = 0; i < nodes.length; i++) {
    if (nodes[i].nodeId === id) {
      return nodes[i];
    }
  }
  return {
    nodeId: id,
    online: false,
    lastSeen: null,
    wifiSightings: 0,
    bleSightings: 0,
  };
}

/*
 * drawNodes
 * Uc ESP32 karti. waiting: ilk baglantida "offline" dememek icin.
 */
function drawNodes(waiting) {
  const root = document.getElementById('nodes');
  root.replaceChildren();
  const nodes = room && room.nodes ? room.nodes : [];
  for (let id = 1; id <= 3; id++) {
    const node = nodeSlot(nodes, id);
    const online = node.online && !waiting;
    const card = document.createElement('article');
    card.className = online ? 'node' : 'node offline';

    const head = document.createElement('header');
    head.className = 'node-head';
    const title = document.createElement('h3');
    title.textContent = 'Node ' + id;
    const dot = document.createElement('span');
    dot.className = online ? 'dot on' : 'dot';
    const state = document.createElement('span');
    state.className = 'node-state';
    if (waiting) {
      state.textContent = 'Waiting';
    } else if (online) {
      state.textContent = 'Online';
    } else {
      state.textContent = 'Offline';
    }
    head.append(title, dot, state);

    const seen = document.createElement('p');
    seen.className = 'node-seen';
    seen.textContent = waiting ? 'Waiting for the first batch' : 'Last batch ' + formatAgo(node.lastSeen);

    card.append(head, seen, meterRow('Wi-Fi probes', waiting ? null : node.wifiSightings, WIFI_FULL, false));
    card.append(meterRow('BLE adverts', waiting ? null : node.bleSightings, BLE_FULL, true));
    root.appendChild(card);
  }
}

/*
 * meterRow
 * Bir RF kaynagi icin etiket + cubuk. count null ise deger gizlenir.
 */
function meterRow(label, count, full, ble) {
  const row = document.createElement('div');
  row.className = 'meter-row';
  const line = document.createElement('div');
  line.className = 'meter-label';
  const name = document.createElement('span');
  name.textContent = label;
  const value = document.createElement('span');
  value.textContent = count === null ? '—' : String(count);
  line.append(name, value);
  const meter = document.createElement('div');
  meter.className = ble ? 'meter ble' : 'meter';
  meter.setAttribute('aria-hidden', 'true');
  const fill = document.createElement('span');
  fill.style.width = (count === null ? 0 : barWidth(count, full)) + '%';
  meter.appendChild(fill);
  row.append(line, meter);
  return row;
}

/*
 * drawHeatmap
 * current.heatmap 10x10 payini boyar (0 sayfa zemini, 1 teal #6ec8b0).
 * Hucreler satir-major, ust satir once. Nokta x,y odanin kesri, y=0 ust.
 * Harita yoksa veya tum hucreler 0 ise iceride cihaz yok yazilir.
 */
function drawHeatmap() {
  const grid = document.getElementById('heat-grid');
  const stage = document.getElementById('heat-stage');
  const note = document.getElementById('heat-note');
  if (!grid || !stage || !note) {
    return;
  }

  const oldDots = stage.querySelectorAll('.heat-node');
  for (let i = 0; i < oldDots.length; i++) {
    oldDots[i].remove();
  }
  grid.replaceChildren();

  const current = room && room.current ? room.current : null;
  const heat = current && current.heatmap ? current.heatmap : null;
  const cells = heat && Array.isArray(heat.cells) ? heat.cells : [];
  const rows = heat && Number(heat.rows) > 0 ? Number(heat.rows) : 10;
  const cols = heat && Number(heat.cols) > 0 ? Number(heat.cols) : 10;

  // Pay > 0 yoksa oda ici cihaz yok. Panel yine de durur.
  let anyInside = false;
  for (let i = 0; i < cells.length; i++) {
    if (Number(cells[i]) > 0) {
      anyInside = true;
      break;
    }
  }
  const empty = !heat || cells.length === 0 || !anyInside;
  note.hidden = !empty;
  grid.setAttribute(
    'aria-label',
    empty ? 'Room heatmap. The room has no inside devices.' : 'Room heatmap'
  );

  grid.style.gridTemplateColumns = 'repeat(' + cols + ', 1fr)';
  grid.style.gridTemplateRows = 'repeat(' + rows + ', 1fr)';

  const count = rows * cols;
  for (let i = 0; i < count; i++) {
    const cell = document.createElement('div');
    cell.className = 'heat-cell';
    let share = 0;
    if (i < cells.length) {
      share = Number(cells[i]);
    }
    if (!Number.isFinite(share) || share < 0) {
      share = 0;
    }
    if (share > 1) {
      share = 1;
    }
    // #101614 (zemin) ile #6ec8b0 (teal) arasinda dogrusal karisim.
    const red = Math.round(16 + (110 - 16) * share);
    const green = Math.round(22 + (200 - 22) * share);
    const blue = Math.round(20 + (176 - 20) * share);
    cell.style.background = 'rgb(' + red + ', ' + green + ', ' + blue + ')';
    grid.appendChild(cell);
  }

  const nodes = heat && Array.isArray(heat.nodes) ? heat.nodes : [];
  for (let n = 0; n < nodes.length; n++) {
    const node = nodes[n] || {};
    const x = Number(node.x);
    const y = Number(node.y);
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      continue;
    }
    const dot = document.createElement('span');
    dot.className = 'heat-node';
    dot.style.left = x * 100 + '%';
    dot.style.top = y * 100 + '%';
    const id = node.id === undefined || node.id === null ? '' : String(node.id);
    dot.textContent = id;
    dot.setAttribute('aria-label', 'Node ' + id);
    stage.appendChild(dot);
  }
}

/*
 * paint
 * Ekrandaki sayilari, rozeti, grafigi, isi haritasini ve node kartlarini yazar.
 */
function paint() {
  const copy = statusCopy(status);
  const badge = document.getElementById('badge');
  badge.textContent = copy.badge;
  badge.className = copy.cls;

  const modeButtons = document.querySelectorAll('[data-mode]');
  for (let i = 0; i < modeButtons.length; i++) {
    const on = modeButtons[i].getAttribute('data-mode') === mode;
    modeButtons[i].setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  const hourButtons = document.querySelectorAll('[data-hours]');
  for (let i = 0; i < hourButtons.length; i++) {
    const on = rangeMode === 'preset' && Number(hourButtons[i].getAttribute('data-hours')) === presetHours;
    hourButtons[i].setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  const rangeForm = document.getElementById('range-form');
  if (rangeForm) {
    if (rangeMode === 'custom') {
      rangeForm.classList.add('is-active');
    } else {
      rangeForm.classList.remove('is-active');
    }
  }

  const current = room ? room.current : null;
  document.getElementById('headcount').textContent = current ? String(current.headcount) : '—';
  document.getElementById('updated').textContent = current
    ? 'Updated ' + formatAgo(current.updatedAt)
    : 'Waiting for the first sample';
  document.getElementById('active').textContent = current ? String(current.activeDevices) : '—';
  document.getElementById('rejected').textContent = current ? String(current.filteredOut) : '—';
  document.getElementById('nodes-online').textContent = current
    ? current.nodesOnline + '/' + current.nodeCount
    : '—';
  document.getElementById('vote-line').textContent = current
    ? 'Vote needs ' + current.consensusRequired + ' of ' + current.nodeCount
    : 'Vote needs 2 of 3';

  if (current) {
    document.getElementById('formula').textContent =
      'round( ' +
      fmt(current.slope) +
      ' × (' +
      fmt(current.activeDevices) +
      ' − ' +
      fmt(current.zeroOffset) +
      ') + ' +
      fmt(current.intercept) +
      ' )';
    document.getElementById('formula-result').textContent = String(lineValue(current));
    document.getElementById('slope').textContent = fmt(current.slope);
    document.getElementById('offset').textContent = fmt(current.zeroOffset);
    document.getElementById('intercept').textContent = fmt(current.intercept);
  }

  paintTeaching(current);
  paintOffset(current);
  drawChart();
  drawHeatmap();
  drawNodes(!room);
}

/*
 * stopDemo
 * Simule oda zamanlayicisini keser. Canli veri gelince cagrilir.
 */
function stopDemo() {
  window.clearInterval(demoTimer);
  demoTimer = 0;
}

/*
 * beginDemo
 * Simule odayi baslatir ve 4 saniyede bir bir adim ilerletir.
 */
function beginDemo(nextStatus) {
  stopDemo();
  room = createDemoRoom();
  status = nextStatus;
  paint();
  demoTimer = window.setInterval(function () {
    room = stepDemo(room);
    paint();
  }, 4000);
}

/*
 * pull
 * REST anlik + gecmis + node. Basarida demo sayacini keser ve soketi acar.
 */
async function pull() {
  const snap = await fetchSnapshot(API_BASE, HISTORY_FETCH_HOURS);
  stopDemo();
  room = snap;
  status = 'live';
  const closed = !ws || ws.readyState === WebSocket.CLOSED;
  if (closed) {
    ws = openLiveSocket(WS_URL, function (msg) {
      if (!room) {
        return;
      }
      room = applyLiveMessage(room, msg);
      paint();
    });
  }
  paint();
}

/*
 * startSource
 * Live API dener. Adres yoksa veya Demo seciliyse simule oda acilir.
 */
function startSource() {
  stopDemo();
  window.clearInterval(pollTimer);
  pollTimer = 0;
  if (ws) {
    ws.close();
    ws = null;
  }
  hoverIndex = null;

  if (mode === 'demo') {
    beginDemo('demo');
    return;
  }
  if (!API_BASE) {
    beginDemo('unconfigured');
    return;
  }

  status = 'connecting';
  room = null;
  paint();
  pull().catch(function () {
    beginDemo('fallback');
  });
  pollTimer = window.setInterval(function () {
    pull().catch(function () {
      if (status === 'live') {
        status = 'stale';
        paint();
      }
    });
  }, 10000);
}

/*
 * onChartMove
 * Fare x'ini ornek indeksine cevirir. Tooltip drawChart icinde cizilir.
 */
function onChartMove(event) {
  const points = visiblePoints();
  const svg = event.currentTarget;
  if (points.length < 2) {
    return;
  }
  const rect = svg.getBoundingClientRect();
  const touch = event.touches && event.touches.length > 0 ? event.touches[0] : null;
  const clientX = touch ? touch.clientX : event.clientX;
  const x = ((clientX - rect.left) / rect.width) * CHART_W;
  const innerW = CHART_W - CHART_PAD.l - CHART_PAD.r;
  if (x < CHART_PAD.l || x > CHART_W - CHART_PAD.r) {
    hoverIndex = null;
    drawChart();
    return;
  }
  const ratio = (x - CHART_PAD.l) / innerW;
  const bounds = windowBounds();
  const span = Math.max(1, bounds.end - bounds.start);
  const time = bounds.start + ratio * span;
  let index = 0;
  let best = Math.abs(points[0].t - time);
  for (let i = 1; i < points.length; i++) {
    const dist = Math.abs(points[i].t - time);
    if (dist < best) {
      best = dist;
      index = i;
    }
  }
  const nearPx = (best / span) * innerW;
  if (nearPx > 28) {
    hoverIndex = null;
    drawChart();
    return;
  }
  hoverIndex = index;
  drawChart();
}

/*
 * teachNote
 * Her ders, o anki tahmini girilen kisiye yaklastirir. Uc nokta gerekmez.
 */
function teachNote(samples) {
  const count = num(samples, 0);
  if (count < 1) {
    return 'No lessons yet. A positive count moves the slope and intercept. Zero sets the background to the radios heard now.';
  }
  if (count === 1) {
    return '1 lesson applied. The slope and intercept moved toward that count.';
  }
  return count + ' lessons applied. Each one pulled the slope and intercept toward the count you entered.';
}

/*
 * paintTeaching
 * Canli degilken form kapali. Canliyken ders sayisini yazar.
 */
function paintTeaching(current) {
  const note = document.getElementById('teach-note');
  const button = document.getElementById('teach-save');
  const reset = document.getElementById('teach-reset');
  const input = document.getElementById('teach-people');
  if (!note || !button || !input) {
    return;
  }
  const live = mode === 'live' && status === 'live';
  button.disabled = !live;
  input.disabled = !live;
  if (reset) {
    reset.disabled = !live;
  }
  if (!live) {
    note.textContent = 'Switch to Live, then count the people actually in the room.';
    return;
  }
  note.textContent = teachNote(current ? current.teachingSamples : 0);
}

/*
 * saveLesson
 * POST /calibration/sample. Sunucu o anki cihaz sayisi ile kisiyi kaydeder ve dogruyu yeniler.
 */
async function saveLesson(event) {
  event.preventDefault();
  const note = document.getElementById('teach-note');
  const button = document.getElementById('teach-save');
  const input = document.getElementById('teach-people');
  const people = Number(input.value);
  if (!API_BASE || mode !== 'live' || status !== 'live') {
    note.textContent = 'Switch to Live, then count the people actually in the room.';
    return;
  }
  if (!Number.isFinite(people) || people < 0 || people > 500) {
    note.textContent = 'Enter a count from 0 to 500.';
    return;
  }
  button.disabled = true;
  note.textContent = 'Saving this count against the current device reading.';
  const ctrl = new AbortController();
  const timer = setTimeout(function () {
    ctrl.abort();
  }, 15000);
  try {
    const res = await fetch(API_BASE + '/calibration/sample', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ people: Math.round(people) }),
      signal: ctrl.signal,
    });
    if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    }
    await pull();
  } catch (err) {
    note.textContent = 'The count was not saved. The API did not answer.';
    button.disabled = false;
  } finally {
    clearTimeout(timer);
  }
}

/*
 * resetLessons
 * POST /calibration/reset. Dersler silinir, dogru varsayilana doner. Grafik durur.
 */
async function resetLessons() {
  const note = document.getElementById('teach-note');
  const reset = document.getElementById('teach-reset');
  if (!API_BASE || mode !== 'live' || status !== 'live') {
    note.textContent = 'Switch to Live before resetting the lessons.';
    return;
  }
  reset.disabled = true;
  note.textContent = 'Clearing the saved lessons.';
  const ctrl = new AbortController();
  const timer = setTimeout(function () {
    ctrl.abort();
  }, 15000);
  try {
    const res = await fetch(API_BASE + '/calibration/reset', {
      method: 'POST',
      signal: ctrl.signal,
    });
    if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    }
    await pull();
  } catch (err) {
    note.textContent = 'The lessons were not cleared. The API did not answer.';
    reset.disabled = false;
  } finally {
    clearTimeout(timer);
  }
}

/*
 * paintOffset
 * Elle dara alani. Canli degilken kapali. Odak disindayken kutuyu guncel sayiya yazar.
 */
function paintOffset(current) {
  const note = document.getElementById('offset-note');
  const input = document.getElementById('offset-input');
  const save = document.getElementById('offset-save');
  const auto = document.getElementById('offset-auto');
  if (!note || !input) {
    return;
  }
  const live = mode === 'live' && status === 'live';
  input.disabled = !live;
  if (save) {
    save.disabled = !live;
  }
  if (auto) {
    auto.disabled = !live;
  }
  if (!live) {
    note.textContent = 'Switch to Live, then enter the background in devices.';
    return;
  }
  if (document.activeElement !== input && current) {
    input.value = fmt(current.zeroOffset);
  }
  if (current && current.backgroundPinned) {
    note.textContent = 'Background is the number you entered. The quiet-room floor will not change it.';
  } else {
    note.textContent = 'Background follows the quiet floor. It drops when the room is quiet and rises by at most one device per hour.';
  }
}

/*
 * saveOffset
 * POST /calibration/background. Girilen cihaz adedi kilitlenir.
 */
async function saveOffset(event) {
  event.preventDefault();
  const note = document.getElementById('offset-note');
  const button = document.getElementById('offset-save');
  const input = document.getElementById('offset-input');
  const offset = Number(input.value);
  if (!API_BASE || mode !== 'live' || status !== 'live') {
    note.textContent = 'Switch to Live, then enter the background in devices.';
    return;
  }
  if (!Number.isFinite(offset) || offset < 0 || offset > 500) {
    note.textContent = 'Enter a background from 0 to 500.';
    return;
  }
  button.disabled = true;
  note.textContent = 'Saving this background.';
  const ctrl = new AbortController();
  const timer = setTimeout(function () {
    ctrl.abort();
  }, 15000);
  try {
    const res = await fetch(API_BASE + '/calibration/background', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ offset: Math.round(offset * 100) / 100 }),
      signal: ctrl.signal,
    });
    if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    }
    await pull();
  } catch (err) {
    note.textContent = 'The background was not saved. The API did not answer.';
    button.disabled = false;
  } finally {
    clearTimeout(timer);
  }
}

/*
 * releaseOffset
 * POST /calibration/background/auto. Kilit acilir, sessiz taban yine devreye girer.
 */
async function releaseOffset() {
  const note = document.getElementById('offset-note');
  const button = document.getElementById('offset-auto');
  if (!API_BASE || mode !== 'live' || status !== 'live') {
    note.textContent = 'Switch to Live, then enter the background in devices.';
    return;
  }
  button.disabled = true;
  note.textContent = 'Returning the background to the quiet floor.';
  const ctrl = new AbortController();
  const timer = setTimeout(function () {
    ctrl.abort();
  }, 15000);
  try {
    const res = await fetch(API_BASE + '/calibration/background/auto', {
      method: 'POST',
      signal: ctrl.signal,
    });
    if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    }
    await pull();
  } catch (err) {
    note.textContent = 'Automatic background was not restored. The API did not answer.';
    button.disabled = false;
  } finally {
    clearTimeout(timer);
  }
}

/*
 * applyCustomRange
 * From/To takvim gunlerini grafik penceresi yapar. Ters sirada yazilirsa yer degistirir.
 */
function applyCustomRange(event) {
  event.preventDefault();
  const fromValue = document.getElementById('range-from').value;
  const toValue = document.getElementById('range-to').value;
  let start = dayStart(fromValue);
  let end = dayEnd(toValue);
  if (start === null || end === null) {
    return;
  }
  if (start > end) {
    start = dayStart(toValue);
    end = dayEnd(fromValue);
  }
  rangeMode = 'custom';
  rangeStart = start;
  rangeEnd = end;
  hoverIndex = null;
  paint();
}

/*
 * bindControls
 * Live/Demo, hazir pencereler ve tarih araligi. Grafik fare ve dokunmatik okumasi.
 */
function bindControls() {
  const modeButtons = document.querySelectorAll('[data-mode]');
  for (let i = 0; i < modeButtons.length; i++) {
    modeButtons[i].addEventListener('click', function (event) {
      mode = event.currentTarget.getAttribute('data-mode');
      startSource();
    });
  }
  const hourButtons = document.querySelectorAll('[data-hours]');
  for (let i = 0; i < hourButtons.length; i++) {
    hourButtons[i].addEventListener('click', function (event) {
      presetHours = Number(event.currentTarget.getAttribute('data-hours'));
      rangeMode = 'preset';
      hoverIndex = null;
      paint();
    });
  }
  const rangeForm = document.getElementById('range-form');
  if (rangeForm) {
    const today = new Date();
    const weekAgo = new Date(today.getTime() - 6 * 24 * 60 * 60 * 1000);
    document.getElementById('range-to').value = toInputDate(today);
    document.getElementById('range-from').value = toInputDate(weekAgo);
    rangeForm.addEventListener('submit', applyCustomRange);
  }
  const chart = document.getElementById('chart');
  chart.addEventListener('mousemove', onChartMove);
  chart.addEventListener('mouseleave', function () {
    hoverIndex = null;
    drawChart();
  });
  chart.addEventListener('touchstart', onChartMove, { passive: true });
  chart.addEventListener('touchmove', onChartMove, { passive: true });
  const teachForm = document.getElementById('teach-form');
  if (teachForm) {
    teachForm.addEventListener('submit', function (event) {
      saveLesson(event);
    });
  }
  const teachReset = document.getElementById('teach-reset');
  if (teachReset) {
    teachReset.addEventListener('click', function () {
      resetLessons();
    });
  }
  const offsetForm = document.getElementById('offset-form');
  if (offsetForm) {
    offsetForm.addEventListener('submit', function (event) {
      saveOffset(event);
    });
  }
  const offsetAuto = document.getElementById('offset-auto');
  if (offsetAuto) {
    offsetAuto.addEventListener('click', function () {
      releaseOffset();
    });
  }
}

bindControls();
startSource();
