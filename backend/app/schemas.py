"""
schemas.py
----------
Firmware POST govdesi ve panelin okudugu JSON.
Halka cevaplarda MAC alani yoktur (gizlilik).
"""

from pydantic import BaseModel, Field


class WifiSighting(BaseModel):
    """Tek Wi-Fi probe gozlemi. rssi birimi dBm, seen_at_ms ESP millis()."""

    # mac: ham adres. Sunucu hash'ler; Redis ve cevaplara yazilmaz.
    mac: str = Field(min_length=1, max_length=32)
    # rssi: sinyal gucu (dBm). Yuksek (ornegin -50) yakin, -90 uzak.
    rssi: int = Field(ge=-127, le=20)
    # channel: 2.4 GHz kanal. Oy kullanmaz; firmware gonderdigi icin kabul edilir.
    channel: int = Field(ge=0, le=255)
    # seen_at_ms: kartin acilisindan beri milisaniye. Duvar saati degildir.
    seen_at_ms: int = Field(ge=0, le=4294967295)


class BleSighting(BaseModel):
    """Tek BLE reklam gozlemi. Wi-Fi ile ayni kisi ayri cihaz sayilabilir."""

    mac: str = Field(min_length=1, max_length=32)
    rssi: int = Field(ge=-127, le=20)
    seen_at_ms: int = Field(ge=0, le=4294967295)


class IngestBatch(BaseModel):
    """
    ESP32 batch'i. config.h SERVER_INGEST_URL bu govdeyi POST eder.
    Bos wifi/ble dizisi yine de heartbeat'tir (node ayakta).
    """

    # node_id: 1..3. Majority vote bu kimlige bakar.
    node_id: int = Field(ge=1, le=3)
    # sent_at_ms: kart millis(). Pencere sunucu saatine gore tutulur.
    sent_at_ms: int = Field(ge=0, le=4294967295)
    # wifi / ble: bu turdaki gozlemler. Halka 256. Daha uzunu 422 olur.
    wifi: list[WifiSighting] = Field(default_factory=list, max_length=256)
    ble: list[BleSighting] = Field(default_factory=list, max_length=256)


class IngestResult(BaseModel):
    """2xx govde. Firmware yalniz status koduna bakar; sayilar log icindir."""

    ok: bool
    node_id: int
    wifi_accepted: int
    ble_accepted: int


class HeatmapNode(BaseModel):
    """Isi haritasindaki kart noktasi. x ve y oda karesinin orani. y=0 ust kenar."""

    id: int
    x: float
    y: float


class Heatmap(BaseModel):
    """
    10x10 yogunluk. cells 100 sayi, satir oncelikli, ust satir basta.
    Deger 0 ile 1: anlik leke. Tek guclu kart o kartin ustundedir. Adres yok.
    """

    rows: int
    cols: int
    cells: list[float]
    nodes: list[HeatmapNode]


class CurrentResponse(BaseModel):
    """GET /occupancy/current ve WebSocket govdesinin sayim kismi. MAC yok."""

    headcount: int
    # active_devices: kayan ortalama (kesirli adet). Panel formulu ayni sayiyi kullanir.
    active_devices: float
    filtered_out: int
    zero_offset: float
    slope: float
    intercept: float
    consensus_required: int
    node_count: int
    nodes_online: int
    updated_at: str
    # teaching_samples: uygulanan ders adedi. Ilk ders de egim ve kaymayi oynatir.
    teaching_samples: int = 0
    # background_pinned: True ise dara elle girildi. Otomatik taban onu degistirmez.
    background_pinned: bool = False
    # heatmap: odanin hangi bolgesi daha dolu. Cihaz listesi degil.
    heatmap: Heatmap


class HistoryPoint(BaseModel):
    """Grafik noktasi. t ISO-8601, headcount kisi, active_devices adet."""

    t: str
    headcount: int
    # active_devices: o andaki kayan ortalama (kesirli adet).
    active_devices: float


class HistoryResponse(BaseModel):
    """GET /occupancy/history. Panel 24 saat ister, dilimi kendisi keser."""

    points: list[HistoryPoint]


class NodeStatus(BaseModel):
    """Son batch ozeti. wifi_sightings / ble_sightings adet, MAC listesi degil."""

    node_id: int
    online: bool
    last_seen: str | None
    wifi_sightings: int
    ble_sightings: int


class NodesResponse(BaseModel):
    """GET /nodes. Her zaman 1, 2 ve 3. Sessiz kart online=false."""

    nodes: list[NodeStatus]


class BackgroundOffsetBody(BaseModel):
    """Elle girilen dara. Birim: cihaz. 5 dk tabani bu sayiyi ezmez."""

    # offset: bos odada hep duyulan radyo adedi. 0 da gecerli (sabit radyo yok).
    offset: float = Field(ge=0, le=500)


class CalibrationSample(BaseModel):
    """Savunma etiketi: odada sayilan kisi. Panel bu ucu cagirmaz."""

    # people: gercek kisi sayisi (adet). Cihaz sayisi sunucunun o anki penceresidir.
    people: int = Field(ge=0, le=500)


class CalibrationResult(BaseModel):
    """Etiket kaydi ve guncel dogru katsayilari."""

    ok: bool
    samples: int
    active_devices: int
    people: int
    slope: float
    intercept: float
    zero_offset: float
