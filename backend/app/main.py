"""
main.py
-------
Yerel FastAPI. ESP32 POST /ingest, panel REST + /ws/live.

Calistirma (backend/ klasorunden):
  python run_local.py
Panel: http://127.0.0.1:8000/
Sahte node: python simulate_nodes.py

Redis kapaliysa bellek ici TTL penceresi acilir (ayni komutlar).

Tahmin adimlari her batch ve her GET /occupancy/current icinde:
  oy -> TTL dedup -> Wi-Fi kontrollu Bluetooth sayimi -> 10 dk yuzdelik -> dara -> dogru -> kisi -> gecmis.
"""

import logging
import time
from urllib.parse import urlparse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.config import settings
from app.pipeline import (
    compose_current,
    controlled_count,
    estimate_headcount,
    heat_grid,
    heatmap_view,
    hold_background,
    iso_from_ms,
    nudge_line,
    percentile_10,
    percentile_level,
    round_devices,
)
from app.schemas import (
    BackgroundOffsetBody,
    CalibrationResult,
    CalibrationSample,
    CurrentResponse,
    HistoryResponse,
    IngestBatch,
    IngestResult,
    NodesResponse,
)
from app import store

# log: uvicorn ile ayni kanala duser. MAC yazilmaz, yalniz sayim.
log = logging.getLogger("uvicorn.error")

# sockets: acik /ws/live istemcileri. Tek surec, oda basi birkac panel.
sockets: set[WebSocket] = set()


def background_for_estimate(now_ms: int) -> float:
    """
    Yayinlanan dara (cihaz).
    Postgres'te tutulan deger vardir. Yoksa 1.6.
    Son 5 dk doluysa taban bu degeri hemen asagi ceker, saatte en fazla 1 yukari.
    Elle kilit acikken kayitli sayi doner; taban onu degistirmez.
    Redis listesi kisa penceredir. Makine yeniden baslayinca silinir; tutulan sayi kalir.
    """

    # Elle kilit varsa 5 dk tabani bu sayiyi ezmez. Saat de ilerlemez.
    if store.background_is_hand():
        stored_hand = store.load_background()
        if stored_hand is not None:
            return float(stored_hand[0])

    stored = store.load_background()
    if stored is None:
        # held: henuz olculmemis bos oda. Panel varsayilani 1.6 cihaz.
        held = float(settings.default_zero_offset)
        # raised_at: saat bu pencereden sonra baslar. Eski bir kalabalik hemen eklenmesin.
        raised_at = int(now_ms)
    else:
        held = float(stored[0])
        raised_at = int(stored[1])

    samples = store.dara_samples()
    # 5 dk dolmadan taban guvenilmez. Tutulan sayi (veya 1.6) oldugu gibi kalir.
    if len(samples) < settings.dara_floor_samples:
        return held

    # floor: son 5 dk kapanmis kova tepelerinin %10'u (cihaz).
    floor = percentile_10(samples)
    new_held, new_raised = hold_background(
        held,
        floor,
        now_ms,
        raised_at,
        settings.dara_rise_step,
        settings.dara_rise_interval_ms,
    )
    # Ilk dolu pencerede saati yaz. Sonra yalniz deger veya saat degisince yaz.
    must_save = stored is None
    if abs(new_held - held) >= 0.001 or new_raised != raised_at:
        must_save = True
    if must_save:
        store.save_background(new_held, new_raised)
    return new_held


def line_for_estimate(offset: float) -> tuple[float, float]:
    """
    Ogretim cizgisi. Kayitli egim varsa onu doner.
    Dersler var ama cizgi henuz yazilmadiysa dersleri sirayla uygular.
    Hic ders yoksa panel varsayilani (0.68, 0.2).
    offset: dara, cihaz cinsinden.
    """

    taught = store.load_taught_line()
    if taught is not None:
        return taught[0], taught[1]

    slope = settings.default_slope
    intercept = settings.default_intercept
    labels = store.load_labels()
    if not labels:
        return slope, intercept

    # Eski dersler, o gun kaydedilen tahminin uzerine sirayla cekilir.
    for devices, people in labels:
        slope, intercept = nudge_line(slope, intercept, offset, devices, people)
    store.save_taught_line(slope, intercept)
    return slope, intercept


def refresh_estimate(now_ms: int | None = None) -> dict:
    """
    Redis penceresinden kamu anligini uret.
    now_ms: unix milisaniye. None ise su an.
    Donus: {"current": panel JSON, "nodes": 3 kart}.
    Onlarca cihaz oldugu icin bu dongu event loop uzerinde kalir.
    """

    if now_ms is None:
        now_ms = int(time.time() * 1000)

    # Adim 1: 2/3 oy + TTL dedup. BLE ve Wi-Fi ayri sayilir, filtered disarida.
    # map_rows: harita. inside sayisi ayri; tek guclu kart sayida degil, haritada.
    ble_inside, wifi_inside, filtered_out, _inside_rows, map_rows = store.window_counts()
    # Adim 1b: Wi-Fi kontrol. Toplam degil, iki radyonun buyugu.
    # Ekran kilitliyken probe kesilir; Bluetooth sayisi durur.
    # Bluetooth kapali telefonda Wi-Fi sayiyi yukari ceker.
    raw_devices = controlled_count(ble_inside, wifi_inside)
    # Adim 1c: son ~6 dk kova tepelerinin %60'i. Kisa ziplama ve kisa sessizlik yok.
    previous = store.average_samples()
    nodes, nodes_online = store.node_board(now_ms)
    center = percentile_level(
        raw_devices,
        previous,
        settings.level_window,
        settings.level_percentile,
    )
    active_devices = float(round_devices(center))

    # Kova kapaniyorsa oturmus tepeyi 5 dk tabanina yaz. Sonra dara okunur.
    # Acilis anindaki kismi sayim (yalniz ilk kart) tabani asagi cekmesin.
    if store.history_bucket_due(now_ms, nodes_online):
        settled = store.latest_average_sample()
        if settled is not None:
            store.push_dara_sample(settled)

    # Adim 2: tutulan dara. 5 dk dolmadan 1.6 veya onceki kayit.
    offset = background_for_estimate(now_ms)

    # Adim 3: ogretim cizgisi. Ders yoksa panel varsayilani.
    slope, intercept = line_for_estimate(offset)

    # Adim 4: kisi tahmini. Grafik satiri bu sayiyi ister; compose ayni formulu kullanir.
    headcount = estimate_headcount(active_devices, offset, slope, intercept)

    # Harita anlik. Iki kart agirlikli yer. Tek guclu kart o kartin ustune.
    # Sayim hala 2/3. Telefon yalniz node 1'deyse leke orada, kisi sayisinda degil.
    snapshot_grid = heat_grid(map_rows)
    heatmap = heatmap_view(snapshot_grid)

    # Adim 5: en fazla 20 sn'de bir grafik noktasi. Node yokken yazma.
    history_kind = store.append_history_if_due(
        now_ms,
        headcount,
        active_devices,
        nodes_online,
    )
    if history_kind == "insert":
        # Yeni 20 sn kovasi. Ilk deger kismi olabilir; sonraki POST tepesini yukari ceker.
        # Dara ornegi burada degil, kova kapanirken (yukarida) yazildi.
        store.push_average_sample(raw_devices)
    elif history_kind == "update":
        # Ayni kova: sayim yalniz yukari cikar. Sonraki kismi POST tepeyi silmez.
        store.raise_latest_average_sample(raw_devices)

    current = compose_current(
        active_devices,
        filtered_out,
        offset,
        slope,
        intercept,
        settings.consensus_required,
        settings.node_count,
        nodes_online,
        iso_from_ms(now_ms),
        store.label_count(),
        heatmap,
        store.background_is_hand(),
    )

    # raw_devices: simdi duyulan kontrollu sayim. 0 kisi dersi darayi buna ceker.
    # Kamu JSON'una girmez; 10 dk yuzdeligi ekranda active_devices olarak kalir.
    return {"current": current, "nodes": nodes, "raw_devices": raw_devices}


def ws_payload(snapshot: dict) -> dict:
    """Current alanlari + nodes. Panel applyLiveMessage nodes dizisini okur."""

    payload = dict(snapshot["current"])
    payload["nodes"] = snapshot["nodes"]
    return payload


async def broadcast(payload: dict) -> None:
    """Acik soketlere ayni kareyi yolla. Kopuk soketi listeden cikar."""

    dead = []
    for socket in list(sockets):
        try:
            await socket.send_json(payload)
        except Exception:
            # Tek panelin kopmasi ingest'i 500 yapmasin.
            dead.append(socket)
    for socket in dead:
        sockets.discard(socket)


# frontend_dir: panel dosyalari. API ile ayni portta sunulur (yerel test).
frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Acilista SQLite tablolari ve Redis PING. Kapanista soket."""

    store.init_db()
    if settings.database_url.lower().startswith("postgres"):
        # Sifre yok. Yalniz gecmisin nerede durdugunu soyler.
        log.info("Gecmis ve ogretim etiketleri Postgres'te")
    else:
        log.info("Gecmis SQLite dosyasinda")
    store.ensure_redis()
    if store.redis_is_memory():
        log.warning(
            "Redis sunucusu yok; bellek ici TTL penceresi acildi. "
            "Kalici Redis: REDIS_URL=redis://localhost:6379/0 ve docker compose up -d."
        )
    else:
        # Sifre loga dusmesin. Yalniz host (Fly Redis / Upstash).
        host = urlparse(settings.redis_url).hostname or "redis"
        log.info("Redis baglandi: %s", host)
    log.info("Panel: http://127.0.0.1:8000/")
    yield
    store.close_redis()


app = FastAPI(title="Indoor occupancy", lifespan=lifespan)

# Panel baska porttan veya dosyadan acilabilir. MAC iceren bir cevap yok.
# regex: localhost / 127.0.0.1 herhangi bir port (Live Server vb.).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.post("/ingest", response_model=IngestResult)
async def ingest(batch: IngestBatch) -> IngestResult:
    """
    ESP32 batch'i. 2xx donerse kart halka tamponu temizler.
    Ham MAC hash'lenir; cevapta adres yoktur.
    """

    now_ms = int(time.time() * 1000)
    wifi_rows = []
    for row in batch.wifi:
        wifi_rows.append({"mac": row.mac, "rssi": row.rssi})
    ble_rows = []
    for row in batch.ble:
        ble_rows.append({"mac": row.mac, "rssi": row.rssi})

    store.record_batch(batch.node_id, wifi_rows, ble_rows, now_ms)
    snapshot = refresh_estimate(now_ms)
    await broadcast(ws_payload(snapshot))

    log.info(
        "ingest node=%s wifi=%s ble=%s active=%s",
        batch.node_id,
        len(wifi_rows),
        len(ble_rows),
        snapshot["current"]["active_devices"],
    )
    return IngestResult(
        ok=True,
        node_id=batch.node_id,
        wifi_accepted=len(wifi_rows),
        ble_accepted=len(ble_rows),
    )


@app.get("/occupancy/current", response_model=CurrentResponse)
def occupancy_current() -> dict:
    """Anlik kisi, cihaz, dara ve dogru. TTL doldukca sayim burada da duser."""

    snapshot = refresh_estimate()
    return snapshot["current"]


@app.get("/occupancy/history", response_model=HistoryResponse)
def occupancy_history(hours: int = Query(default=24, ge=1, le=48)) -> dict:
    """Son N saat. hours birimi saat. Panel 24 ister."""

    now_ms = int(time.time() * 1000)
    points = store.load_history(hours, now_ms)
    return {"points": points}


@app.get("/nodes", response_model=NodesResponse)
def nodes() -> dict:
    """Uc ESP32. Sessiz kart online=false. Gozlem sayilari son batch adedidir."""

    now_ms = int(time.time() * 1000)
    board, _online = store.node_board(now_ms)
    return {"nodes": board}


@app.post("/calibration/sample", response_model=CalibrationResult)
async def calibration_sample(body: CalibrationSample) -> CalibrationResult:
    """
    Ogretim: sayilan kisiyi, su anki tahminle karsilastir.
    Pozitif sayi egim ve kaymayi ceker. 0 kisi bos oda olcumudur: dara,
    o an duyulan cihaz sayisina cekilir. Cizgi o derste oynamaz.
    """

    now_ms = int(time.time() * 1000)
    # Ders, panelin gordugu kilitli sayiya yazilir. Once tahmini uret, sonra cizgiyi cek.
    snapshot_before = refresh_estimate(now_ms)
    before = snapshot_before["current"]
    if int(body.people) == 0:
        # Node yokken ham sayim 0'dir; bu bos oda degil, sessiz karttir. Darayi ezme.
        if int(before["nodes_online"]) <= 0:
            raise HTTPException(status_code=400, detail="no node online")
        # raw_devices: simdi icerde sayilan radyolar. Ekran kilitli yuzdelik degil.
        store.save_background(float(snapshot_before["raw_devices"]), now_ms)
        snapshot = refresh_estimate(now_ms)
        await broadcast(ws_payload(snapshot))
        current = snapshot["current"]
        return CalibrationResult(
            ok=True,
            samples=store.label_count(),
            active_devices=int(float(current["active_devices"]) + 0.5),
            people=0,
            slope=current["slope"],
            intercept=current["intercept"],
            zero_offset=current["zero_offset"],
        )

    smoothed = float(before["active_devices"])
    offset = float(before["zero_offset"])
    slope = float(before["slope"])
    intercept = float(before["intercept"])
    # Ders, onceki tahmini (mevcut cizgi) gercege yaklastirir. Dara ayni kalir.
    new_slope, new_intercept = nudge_line(slope, intercept, offset, smoothed, body.people)
    store.save_taught_line(new_slope, new_intercept)
    # labels.active_devices INTEGER. Pozitif sayida 0.5 yukari.
    active_devices = int(smoothed + 0.5)
    store.add_label(active_devices, body.people, iso_from_ms(now_ms))
    snapshot = refresh_estimate(now_ms)
    await broadcast(ws_payload(snapshot))
    current = snapshot["current"]
    return CalibrationResult(
        ok=True,
        samples=store.label_count(),
        active_devices=active_devices,
        people=body.people,
        slope=current["slope"],
        intercept=current["intercept"],
        zero_offset=current["zero_offset"],
    )


@app.post("/calibration/reset", response_model=CalibrationResult)
async def calibration_reset() -> CalibrationResult:
    """
    Ogretim derslerini siler. Dogru varsayilan katsayiya doner.
    Grafik gecmisi silinmez.
    """

    now_ms = int(time.time() * 1000)
    store.clear_labels()
    store.clear_taught_line()
    snapshot = refresh_estimate(now_ms)
    await broadcast(ws_payload(snapshot))
    current = snapshot["current"]
    return CalibrationResult(
        ok=True,
        samples=0,
        active_devices=0,
        people=0,
        slope=current["slope"],
        intercept=current["intercept"],
        zero_offset=current["zero_offset"],
    )


@app.post("/calibration/background", response_model=CalibrationResult)
async def calibration_background(body: BackgroundOffsetBody) -> CalibrationResult:
    """
    Darayi elle yazar ve kilitler.
    5 dk sessiz taban bu sayiyi ezmez. Otomatik dugmesi kilidi acar.
    offset: cihaz adedi.
    """

    now_ms = int(time.time() * 1000)
    store.save_background(float(body.offset), now_ms)
    store.set_background_hand(True)
    snapshot = refresh_estimate(now_ms)
    await broadcast(ws_payload(snapshot))
    current = snapshot["current"]
    return CalibrationResult(
        ok=True,
        samples=store.label_count(),
        active_devices=int(float(current["active_devices"]) + 0.5),
        people=0,
        slope=current["slope"],
        intercept=current["intercept"],
        zero_offset=current["zero_offset"],
    )


@app.post("/calibration/background/auto", response_model=CalibrationResult)
async def calibration_background_auto() -> CalibrationResult:
    """
    Elle dara kilidini acar.
    Sonraki tahmin yine 5 dk tabanini kullanir. Girilen sayi baslangic olarak kalir.
    """

    now_ms = int(time.time() * 1000)
    store.set_background_hand(False)
    snapshot = refresh_estimate(now_ms)
    await broadcast(ws_payload(snapshot))
    current = snapshot["current"]
    return CalibrationResult(
        ok=True,
        samples=store.label_count(),
        active_devices=int(float(current["active_devices"]) + 0.5),
        people=0,
        slope=current["slope"],
        intercept=current["intercept"],
        zero_offset=current["zero_offset"],
    )


def _frontend_file(name: str, media_type: str) -> FileResponse:
    """Panel dosyasi. media_type: Windows .js dosyasini script sanmazsa diye acik."""

    path = frontend_dir / name
    if not path.is_file():
        # Dosya yoksa 404. API rotalari bu fonksiyona dusmez.
        raise HTTPException(status_code=404, detail="frontend file missing")
    return FileResponse(path, media_type=media_type)


@app.get("/")
def dashboard_page() -> FileResponse:
    """Yerel panel. Ayni porttaki API'ye baglanir: http://127.0.0.1:8000/"""

    return _frontend_file("index.html", "text/html")


@app.get("/dashboard.js")
def dashboard_script() -> FileResponse:
    """Panel betigi. index.html bu yolu ister."""

    return _frontend_file("dashboard.js", "text/javascript")


@app.get("/dashboard.css")
def dashboard_style() -> FileResponse:
    """Panel stili."""

    return _frontend_file("dashboard.css", "text/css")


@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket) -> None:
    """
    Canli kare. Ilk mesaj guncel sayimdir; sonrakiler her ingest'te gider.
    Govde current ile ayni, ustune nodes dizisi eklenir. MAC yok.
    """

    await websocket.accept()
    sockets.add(websocket)
    try:
        snapshot = refresh_estimate()
        await websocket.send_json(ws_payload(snapshot))
        while True:
            # Panel mesaj gondermez. Kopunca WebSocketDisconnect cikar.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sockets.discard(websocket)
