"""
test_pipeline.py
----------------
Oy kurali, dara, dogru ve HTTP sozlesmesi.
Kamu JSON'da MAC olmamali. Redis anahtarinda da ham adres olmamali.
"""

import time

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app import pipeline
from app import store
from app.main import app

# Panoda aranacak ham adresler. Hash'lenmis halleri bu metni icermez.
INSIDE = "DE:AD:BE:EF:00:01"
PASSERBY = "11:22:33:44:55:66"
WEAK = "CA:FE:BA:BE:00:02"
PHONE = "B0:00:00:00:00:0B"


def test_one_node_is_filtered() -> None:
    """Tek node esigi gecse de 2 oy yok: koridor."""

    kind = pipeline.classify_votes([-50], settings.rssi_threshold_dbm, 2)
    assert kind == "filtered"


def test_two_nodes_are_inside() -> None:
    """Iki node -70 dBm ve ustu: iceride."""

    kind = pipeline.classify_votes([-60, -65], -70, 2)
    assert kind == "inside"


def test_weak_rssi_is_filtered() -> None:
    """Uc node da esigin altinda: filtered, iceride degil."""

    kind = pipeline.classify_votes([-90, -88, -85], -70, 2)
    assert kind == "filtered"


def test_weaker_second_node_still_counts() -> None:
    """
    En guclu -60 dBm (odada), ikinci kart -85 dBm (daha uzak kose).
    Iki kart duydu ve biri esikte: iceride. Tek kart olsaydi filtered kalirdi.
    """

    kind = pipeline.classify_votes([-60, -85], -70, 2)
    assert kind == "inside"


def test_two_weak_nodes_stay_out() -> None:
    """Iki kart da -70 altinda: koridor, iceri sayilmaz."""

    kind = pipeline.classify_votes([-80, -85], -70, 2)
    assert kind == "filtered"


def test_inside_device_stays_until_release() -> None:
    """
    Icerdeyken -75 ve -78 dBm (esik -70, birakma -82) hala iceride.
    -85'e dusunce veya hic iceri girmemisse filtered.
    """

    held = pipeline.classify_votes([-75, -78], -70, 2, -82, True)
    assert held == "inside"
    released = pipeline.classify_votes([-85, -88], -70, 2, -82, True)
    assert released == "filtered"
    fresh = pipeline.classify_votes([-75, -78], -70, 2, -82, False)
    assert fresh == "filtered"


def test_wifi_controls_without_adding_a_second_copy() -> None:
    """
    Bluetooth 6, Wi-Fi 2: ekran kilitli oda, sayi 6 kalir.
    Bluetooth 3, Wi-Fi 5: Wi-Fi daha cok telefon goruyor, sayi 5'e cikar.
    Toplam 6+2 veya 3+5 degil.
    """

    assert pipeline.controlled_count(6, 2) == 6
    assert pipeline.controlled_count(3, 5) == 5
    assert pipeline.controlled_count(0, 0) == 0


def test_percentile_ignores_a_short_burst() -> None:
    """
    30 kova 6 cihazda. Bir kova 9'a ziplasa %75 hala 6.
    Tek ornekte sonuc o ornektir (acilistaki test).
    """

    previous = [6] * 30
    assert pipeline.percentile_level(9, previous, 30, 0.75) == 6.0
    assert pipeline.percentile_level(4, [], 30, 0.75) == 4.0


def test_shorter_window_drops_sooner_than_the_old_gap() -> None:
    """
    18 kova ve %60. Sekiz yuksek kova sayiyi yukari alir (~3 dk).
    On iki alcak kova sayiyi asagi alir (~4 dk). Eski %75 / 30 kova degil.
    """

    risen = pipeline.percentile_level(10, [10] * 8 + [6] * 10, 18, 0.60)
    assert risen == 10.0
    dropped = pipeline.percentile_level(4, [4] * 12 + [10] * 6, 18, 0.60)
    assert dropped == 4.0


def test_empty_votes_expired() -> None:
    """Canli anahtar yoksa cihaz pencere disi."""

    kind = pipeline.classify_votes([], -70, 2)
    assert kind == "expired"


def test_headcount_clamps_at_zero() -> None:
    """Dara cihaz sayisindan buyukse kisi 0'a yapisir, eksi olmaz."""

    # slope 1, intercept 0, dara 10, cihaz 0 -> -10 -> 0
    assert pipeline.estimate_headcount(0, 10.0, 1.0, 0.0) == 0


def test_headcount_matches_dashboard_line() -> None:
    """round(0.68 * (7 - 1.6) + 0.2) = 4. demo.js ile ayni."""

    assert pipeline.estimate_headcount(7, 1.6, 0.68, 0.2) == 4


def test_moving_average_smooths_jumps() -> None:
    """
    Anlik 3, oncekiler yeniden eskiye 7, 3, 7 (daha eski 9 sayilmaz).
    (7 + 3 + 7 + 3) / 4 = 5. Tek ornekte ortalama kendisidir.
    """

    assert pipeline.moving_average(3, [], 4) == 3.0
    assert pipeline.moving_average(3, [7, 3, 7, 9], 4) == 5.0
    assert pipeline.moving_average(8, [], 1) == 8.0


def test_median_ignores_a_single_spike() -> None:
    """
    Sabit 6 cihaz, bir kova 2'ye duser. 9 ornekte ortanca 6 kalir.
    Sirali: 2,6,6,6,6,6,6,6,6.
    """

    previous = [6, 6, 6, 6, 6, 6, 6, 6]
    assert pipeline.median_devices(2, previous, 9) == 6.0


def test_stable_count_stays_put_until_a_new_number_holds() -> None:
    """
    Ilk kapanmis kova 6'yi kilitler.
    Tek bir 8 sayaci artirir ama ekran 6 kalir. 6'ya donus sayaci siler.
    Dort ust uste 8 gelince sayi bir kez 8 olur, arada ziplamaz.
    """

    published, held, pending, hits, ticks = pipeline.next_stable(
        None, None, 0, 0, 6, True, 1, 4
    )
    assert published == 6
    assert ticks == 1

    published, held, pending, hits, ticks = pipeline.next_stable(
        held, pending, hits, ticks, 8, True, 1, 4
    )
    assert published == 6
    assert hits == 1

    published, held, pending, hits, ticks = pipeline.next_stable(
        held, pending, hits, ticks, 6, True, 1, 4
    )
    assert published == 6
    assert hits == 0

    for _ in range(3):
        published, held, pending, hits, ticks = pipeline.next_stable(
            held, pending, hits, ticks, 8, True, 1, 4
        )
        assert published == 6
    published, held, pending, hits, ticks = pipeline.next_stable(
        held, pending, hits, ticks, 8, True, 1, 4
    )
    assert published == 8
    assert hits == 0


def test_zero_offset_uses_default_until_enough_samples() -> None:
    """10 ornek yokken dara 1.6 kalir (acilistaki sifirlar tabani ezmesin)."""

    assert pipeline.zero_offset([0, 0, 0], 1.6, 10) == 1.6


def test_hold_background_drops_immediately_and_rises_slowly() -> None:
    """
    Sessiz taban hemen iner. Dolu saat saatte 1 cihazdan fazla cikamaz.
    3 saat ve taban 6 ise 4'ten 6'ya gelir, 7'ye degil.
    """

    hour = 60 * 60 * 1000
    dropped, dropped_at = pipeline.hold_background(37.0, 4.0, 5_000, 0, 1.0, hour)
    assert dropped == 4.0
    assert dropped_at == 5_000

    held, raised_at = pipeline.hold_background(4.0, 40.0, hour // 2, 0, 1.0, hour)
    assert held == 4.0
    assert raised_at == 0

    held, raised_at = pipeline.hold_background(4.0, 40.0, hour, 0, 1.0, hour)
    assert held == 5.0
    assert raised_at == hour

    held, raised_at = pipeline.hold_background(4.0, 40.0, 3 * hour, 0, 1.0, hour)
    assert held == 7.0
    assert raised_at == 3 * hour

    capped, capped_at = pipeline.hold_background(4.0, 6.0, 5 * hour, 0, 1.0, hour)
    assert capped == 6.0
    assert capped_at == 5 * hour


def test_one_lesson_moves_slope_and_intercept() -> None:
    """
    Tek ders, su anki tahmini gercege yarim yol ceker.
    7 cihaz, dara 1.6, eski tahmin 3.872. Gercek 6 ise egim ve kayma yukari gider.
    """

    slope, intercept = pipeline.nudge_line(0.68, 0.2, 1.6, 7.0, 6)
    assert slope > 0.68
    assert intercept > 0.2
    # Yeni tahmin eski ile gercek arasinda, gercege daha yakin.
    updated = (slope * (7.0 - 1.6)) + intercept
    assert updated > 3.872
    assert updated < 6.0


def _heat_cell_count() -> int:
    """Yayinlanan izgara boyutu. 10 satir * 10 sutun = 100 hucre."""

    return int(settings.heat_rows) * int(settings.heat_cols)


def _peak_index(cells: list[float]) -> int:
    """En buyuk hucrenin indeksi. Esitlikte ilk (kucuk) indeks kalir."""

    peak = 0
    for index in range(len(cells)):
        if cells[index] > cells[peak]:
            peak = index
    return peak


def test_heat_equal_rssi_peaks_in_the_center() -> None:
    """
    Uc node ayni dBm: leke odanin ortasina yakin.
    Agirlik merkezi (0.50, 0.62). 10 cift oldugu icin tepe iki sutunun
    arasina denk gelir; tam bir orta kare beklemiyoruz.
    """

    cells = pipeline.heat_grid([{1: -60, 2: -60, 3: -60}])
    cols = int(settings.heat_cols)
    rows = int(settings.heat_rows)
    assert len(cells) == _heat_cell_count()
    peak = _peak_index(cells)
    row = peak // cols
    col = peak % cols
    # Sutun, 0.50'ye yakin (10 sutunda 4 veya 5).
    assert abs(col - ((cols - 1) / 2.0)) <= 1.0
    # Satir, 0.62'ye yakin: ortanin biraz alti, odanin yarisindan asagida degil.
    assert row >= (rows // 2) - 1
    assert row <= (rows // 2) + 2
    # Kose hucreler daha soluk.
    assert cells[peak] > cells[0]
    assert cells[peak] > cells[-1]


def test_heat_strong_node_one_pulls_toward_corner() -> None:
    """
    Node 1 cok daha guclu: tepe ortadan sol alta kayar.
    Sol alt, yuksek satir ve dusuk sutundur (y=0 haritanin ustu).
    """

    cells = pipeline.heat_grid([{1: -40, 2: -90, 3: -90}])
    cols = int(settings.heat_cols)
    rows = int(settings.heat_rows)
    peak = _peak_index(cells)
    row = peak // cols
    col = peak % cols
    assert row > rows // 2
    assert col < cols // 2
    middle = (rows // 2) * cols + (cols // 2)
    assert cells[peak] > cells[middle]


def test_heat_loud_node_three_leaves_the_middle() -> None:
    """
    Node 3 digerlerinden 15 dB guclu. Her 10 dB cekimi 10 kat artirir,
    yani bu kart yaklasik 32 kat daha agir. Tepe ust ortadadir.
    Eski dogrusal agirlik ayni okumayi odanin ortasinda birakirdi.
    """

    cells = pipeline.heat_grid([{1: -70, 2: -70, 3: -55}])
    cols = int(settings.heat_cols)
    rows = int(settings.heat_rows)
    peak = _peak_index(cells)
    row = peak // cols
    col = peak % cols
    # Ust orta: node 3 y=0.15. Ilk birkac satir.
    assert row <= 3
    assert abs(col - ((cols - 1) / 2.0)) <= 1.5
    # Eski yapisilan orta (yaklasik y=0.62) bu tepeden belirgin soluk.
    stuck = (rows * 2 // 3) * cols + (cols // 2)
    assert cells[peak] > cells[stuck] * 2
    # Leke dar: alt kose neredeyse bos.
    assert cells[-1] < cells[peak] * 0.25


def test_heat_empty_is_all_zeros() -> None:
    """Kimlik yoksa 100 sifir. Tek pozitif kart kendi koordinatina oturur."""

    zeros = [0.0] * _heat_cell_count()
    assert pipeline.heat_grid([]) == zeros
    # -96 agirligi yok. Geri kalan tek kart (node 3) kendi yerine oturur.
    only_three = pipeline.heat_grid([{1: -96, 2: -96, 3: -50}])
    assert _peak_index(only_three) // int(settings.heat_cols) <= 2


def test_heat_blobs_are_averaged() -> None:
    """Iki ayni leke toplanip sayiya bolununce tek leke ile ayni pay kalir."""

    one = pipeline.heat_grid([{1: -60, 2: -60, 3: -60}])
    two = pipeline.heat_grid(
        [
            {1: -60, 2: -60, 3: -60},
            {1: -60, 2: -60, 3: -60},
        ]
    )
    for index in range(_heat_cell_count()):
        assert abs(one[index] - two[index]) < 1e-9


def test_mean_heat_grids_is_cellwise() -> None:
    """Yayinlanan harita, saklanan izgaralarin hucre hucre ortalamasidir."""

    count = _heat_cell_count()
    left = [0.0] * count
    right = [0.0] * count
    left[0] = 1.0
    right[1] = 1.0
    mean = pipeline.mean_heat_grids([left, right])
    assert abs(mean[0] - 0.5) < 1e-9
    assert abs(mean[1] - 0.5) < 1e-9
    assert mean[2] == 0.0
    assert pipeline.mean_heat_grids([]) == [0.0] * count


def test_repeat_mac_counts_once(tmp_path, monkeypatch) -> None:
    """
    Ayni MAC ayni node'dan iki kez gelse de bir kimliktir.
    Ikinci node oyu tamamlayinca active=1. Anahtarda ham MAC yok. TTL var.
    """

    monkeypatch.setattr(settings, "sqlite_path", tmp_path / "dedup.db")
    store._redis = fakeredis.FakeRedis(decode_responses=True)
    try:
        now_ms = 1700000000000
        mac = "AA:AA:AA:AA:AA:01"
        store.record_batch(1, [{"mac": mac, "rssi": -80}], [], now_ms)
        # Esik alti tek kart koridor: haritada da yok.
        _ble, _wifi, _filtered, _inside, weak_map = store.window_counts()
        assert weak_map == []
        # Daha guclu tekrar: RSSI -55 tutulur, sayim yine 1 node.
        store.record_batch(1, [{"mac": mac, "rssi": -55}], [], now_ms)
        ble, wifi, filtered, inside_rows, map_rows = store.window_counts()
        assert ble == 0
        assert wifi == 0
        assert filtered == 1
        # Tek kart sayima girmez. -55 esik ustu: leke node 1'in ustune.
        assert inside_rows == []
        assert len(map_rows) == 1
        assert map_rows[0][1] == -55
        alone = _peak_index(pipeline.heat_grid(map_rows))
        assert alone // int(settings.heat_cols) > int(settings.heat_rows) // 2
        assert alone % int(settings.heat_cols) < int(settings.heat_cols) // 2

        store.record_batch(2, [{"mac": mac, "rssi": -58}], [], now_ms)
        ble, wifi, filtered, inside_rows, map_rows = store.window_counts()
        assert ble == 0
        assert wifi == 1
        assert filtered == 0
        # Leke son RSSI'yi tasir. Bu ornekte son paket ayni zamanda tepe.
        assert len(inside_rows) == 1
        assert inside_rows[0][1] == -55
        assert inside_rows[0][2] == -58
        assert map_rows == inside_rows

        # Daha zayif tekrar: oy tepede kalir, leke yeni yere kayar.
        store.record_batch(1, [{"mac": mac, "rssi": -78}], [], now_ms)
        store.record_batch(3, [{"mac": mac, "rssi": -48}], [], now_ms)
        ble, wifi, filtered, inside_rows, map_rows = store.window_counts()
        assert wifi == 1
        assert inside_rows[0][1] == -78
        assert inside_rows[0][3] == -48
        assert len(map_rows) == 1
        moved = pipeline.heat_grid(map_rows)
        peak = _peak_index(moved)
        assert peak // int(settings.heat_cols) <= 3

        client = store.get_redis()
        keys = client.keys("*")
        joined = " ".join(keys)
        assert "AA:AA" not in joined

        sight_keys = client.keys("sight:*")
        place_keys = client.keys("place:*")
        # Uc kart da duydu. Oy anahtari ve leke anahtari ayri durur.
        assert len(sight_keys) == 3
        assert len(place_keys) == 3
        for key in sight_keys + place_keys:
            ttl = client.ttl(key)
            assert ttl > 0
            assert ttl <= settings.consensus_window_sec
    finally:
        store.close_redis()


def _assert_no_mac(value) -> None:
    """Sozlukte mac anahtari ve bilinen adres metni olmasin."""

    if isinstance(value, dict):
        assert "mac" not in value
        for item in value.values():
            _assert_no_mac(item)
    elif isinstance(value, list):
        for item in value:
            _assert_no_mac(item)


def _body_hides_addresses(payload) -> None:
    """Ham MAC dizeleri kamu JSON'unda gecmesin."""

    text = str(payload)
    assert INSIDE not in text
    assert PASSERBY not in text
    assert WEAK not in text
    assert PHONE not in text
    _assert_no_mac(payload)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Bellek Redis + gecici SQLite. Gercek 6379 gerekmez."""

    monkeypatch.setattr(settings, "sqlite_path", tmp_path / "occupancy.db")
    store._redis = fakeredis.FakeRedis(decode_responses=True)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        store.close_redis()


def test_idle_get_routes(client) -> None:
    """Node yokken uc GET ayakta. Gecmis bos, uc kart da kapali."""

    current = client.get("/occupancy/current")
    assert current.status_code == 200
    body = current.json()
    assert body["headcount"] == 0
    assert body["active_devices"] == 0
    assert body["nodes_online"] == 0
    assert body["consensus_required"] == 2
    assert body["node_count"] == 3
    assert body["zero_offset"] == 1.6
    heat = body["heatmap"]
    assert heat["rows"] == 10
    assert heat["cols"] == 10
    assert heat["cells"] == [0.0] * 100
    assert [node["id"] for node in heat["nodes"]] == [1, 2, 3]
    assert heat["nodes"][0]["x"] == 0.15
    assert heat["nodes"][0]["y"] == 0.85
    assert heat["nodes"][1]["x"] == 0.85
    assert heat["nodes"][1]["y"] == 0.85
    assert heat["nodes"][2]["x"] == 0.5
    assert heat["nodes"][2]["y"] == 0.15
    _body_hides_addresses(body)

    history = client.get("/occupancy/history?hours=24")
    assert history.status_code == 200
    assert history.json()["points"] == []

    nodes = client.get("/nodes")
    assert nodes.status_code == 200
    board = nodes.json()["nodes"]
    assert len(board) == 3
    assert board[0]["node_id"] == 1
    assert board[2]["online"] is False
    _body_hides_addresses(nodes.json())


def _wifi(mac: str, rssi: int) -> dict:
    """Ingest wifi elemani."""

    return {"mac": mac, "rssi": rssi, "channel": 6, "seen_at_ms": 1}


def _ble(mac: str, rssi: int) -> dict:
    """Ingest ble elemani."""

    return {"mac": mac, "rssi": rssi, "seen_at_ms": 1}


def test_consensus_and_public_routes_hide_mac(client) -> None:
    """
    Wi-Fi ve Bluetooth ayri kimlik. Sayi toplami degil, buyugu (kontrol).
    Tek node ve zayif RSSI filtered.
    GET current, history, nodes ve WS govdesinde MAC yok.
    """

    node1 = client.post(
        "/ingest",
        json={
            "node_id": 1,
            "sent_at_ms": 10,
            "wifi": [_wifi(INSIDE, -60), _wifi(PASSERBY, -40), _wifi(WEAK, -90)],
            "ble": [_ble(PHONE, -64)],
        },
    )
    assert node1.status_code == 200

    node2 = client.post(
        "/ingest",
        json={
            "node_id": 2,
            "sent_at_ms": 20,
            "wifi": [_wifi(INSIDE, -62), _wifi(WEAK, -88)],
            "ble": [_ble(PHONE, -66)],
        },
    )
    assert node2.status_code == 200

    current_response = client.get("/occupancy/current")
    history_response = client.get("/occupancy/history?hours=24")
    nodes_response = client.get("/nodes")
    assert current_response.status_code == 200
    assert history_response.status_code == 200
    assert nodes_response.status_code == 200

    current = current_response.json()
    history = history_response.json()
    nodes = nodes_response.json()

    # INSIDE wifi 1, PHONE ble 1. Kontrol toplami degil buyugu: 1.
    # PASSERBY ve WEAK = filtered.
    assert current["active_devices"] == 1
    assert current["filtered_out"] == 2
    assert current["nodes_online"] == 2
    assert current["consensus_required"] == 2

    assert len(history["points"]) >= 1
    assert history["points"][-1]["active_devices"] == 1

    assert len(nodes["nodes"]) == 3
    assert nodes["nodes"][0]["online"] is True
    assert nodes["nodes"][0]["wifi_sightings"] == 3
    assert nodes["nodes"][0]["ble_sightings"] == 1
    assert nodes["nodes"][1]["wifi_sightings"] == 2
    assert nodes["nodes"][2]["online"] is False

    heat = current["heatmap"]
    assert set(heat.keys()) == {"rows", "cols", "cells", "nodes"}
    assert heat["rows"] == 10
    assert heat["cols"] == 10
    assert len(heat["cells"]) == 100
    for value in heat["cells"]:
        assert 0.0 <= value <= 1.0
    for node in heat["nodes"]:
        assert set(node.keys()) == {"id", "x", "y"}

    _body_hides_addresses(current)
    _body_hides_addresses(history)
    _body_hides_addresses(nodes)

    # Redis anahtarlari da ham adresi tasimasin.
    joined = " ".join(store.get_redis().keys("*"))
    assert INSIDE not in joined
    assert PASSERBY not in joined
    assert PHONE not in joined

    with client.websocket_connect("/ws/live") as websocket:
        frame = websocket.receive_json()
    assert frame["active_devices"] == 1
    assert len(frame["nodes"]) == 3
    _body_hides_addresses(frame)


def test_calibration_one_lesson_moves_the_line(client) -> None:
    """
    Bir ders yeter. Sayilan 5 kisi, mevcut tahmini yukari ceker.
    Sifirlama varsayilan 0.68 ve 0.2 degerine doner.
    """

    client.post(
        "/ingest",
        json={
            "node_id": 1,
            "sent_at_ms": 1,
            "wifi": [_wifi(INSIDE, -55)],
            "ble": [],
        },
    )
    client.post(
        "/ingest",
        json={
            "node_id": 2,
            "sent_at_ms": 2,
            "wifi": [_wifi(INSIDE, -57)],
            "ble": [],
        },
    )

    labeled = client.post("/calibration/sample", json={"people": 5})
    assert labeled.status_code == 200

    result = labeled.json()
    assert result["samples"] == 1
    assert result["active_devices"] == 1
    assert abs(result["slope"] - 0.68) > 0.01 or abs(result["intercept"] - 0.2) > 0.01

    current = client.get("/occupancy/current").json()
    assert current["teaching_samples"] == 1
    assert current["headcount"] > 0
    _body_hides_addresses(current)

    reset = client.post("/calibration/reset")
    assert reset.status_code == 200
    assert abs(reset.json()["slope"] - 0.68) < 1e-6
    assert abs(reset.json()["intercept"] - 0.2) < 1e-6


def test_busy_samples_do_not_raise_background(client) -> None:
    """Son 5 dk 50 cihaz olsa da dara 1.6'da kalir. Saat dolmadan yukselmez."""

    for _ in range(20):
        store.push_dara_sample(50)
    assert len(store.dara_samples()) == settings.dara_floor_samples

    current = client.get("/occupancy/current")
    assert current.status_code == 200
    assert current.json()["zero_offset"] == 1.6

    again = client.get("/occupancy/current")
    assert again.json()["zero_offset"] == 1.6


def test_quiet_floor_drops_held_background(client) -> None:
    """Tutulan 37, 5 dk tabani 4 olunca hemen 4 olur."""

    store.save_background(37.0, 0)
    for _ in range(settings.dara_floor_samples):
        store.push_dara_sample(4)

    current = client.get("/occupancy/current")
    assert current.status_code == 200
    assert current.json()["zero_offset"] == 4.0


def test_background_rises_one_device_per_hour(client) -> None:
    """Tavan yuksekken iki saat, darayi 4'ten 6'ya cikarir. 50'ye ziplamaz."""

    now_ms = int(time.time() * 1000)
    store.save_background(4.0, now_ms - (2 * settings.dara_rise_interval_ms))
    for _ in range(settings.dara_floor_samples):
        store.push_dara_sample(50)

    current = client.get("/occupancy/current")
    assert current.status_code == 200
    assert current.json()["zero_offset"] == 6.0


def test_zero_people_sets_background_and_keeps_the_line(client) -> None:
    """
    0 kisi bos oda olcumudur. Dara o an duyulan cihaza cekilir.
    Egim oynamaz, ders sayisi artmaz. Sifirlama darayi silmez.
    Node yokken 0 kisi 400 doner.
    """

    idle = client.post("/calibration/sample", json={"people": 0})
    assert idle.status_code == 400
    assert client.get("/occupancy/current").json()["zero_offset"] == 1.6

    client.post(
        "/ingest",
        json={
            "node_id": 1,
            "sent_at_ms": 1,
            "wifi": [_wifi(INSIDE, -55)],
            "ble": [],
        },
    )
    client.post(
        "/ingest",
        json={
            "node_id": 2,
            "sent_at_ms": 2,
            "wifi": [_wifi(INSIDE, -57)],
            "ble": [],
        },
    )

    labeled = client.post("/calibration/sample", json={"people": 0})
    assert labeled.status_code == 200
    result = labeled.json()
    assert result["samples"] == 0
    assert result["people"] == 0
    assert abs(result["slope"] - 0.68) < 1e-6
    assert abs(result["intercept"] - 0.2) < 1e-6
    assert result["zero_offset"] == 1.0

    reset = client.post("/calibration/reset")
    assert reset.status_code == 200
    assert abs(reset.json()["zero_offset"] - 1.0) < 1e-6


def test_hand_background_ignores_the_busy_floor(client) -> None:
    """
    Elle girilen dara, dolu 5 dk tabaninin altinda da ustunde de kalir.
    Otomatik dugmesi kilidi acar. Negatif sayi kabul edilmez.
    """

    saved = client.post("/calibration/background", json={"offset": 3.5})
    assert saved.status_code == 200
    assert abs(saved.json()["zero_offset"] - 3.5) < 1e-6

    for _ in range(settings.dara_floor_samples):
        store.push_dara_sample(50)
    current = client.get("/occupancy/current").json()
    assert abs(current["zero_offset"] - 3.5) < 1e-6
    assert current["background_pinned"] is True

    for _ in range(settings.dara_floor_samples):
        store.push_dara_sample(1)
    held = client.get("/occupancy/current").json()
    assert abs(held["zero_offset"] - 3.5) < 1e-6

    released = client.post("/calibration/background/auto")
    assert released.status_code == 200
    after = client.get("/occupancy/current").json()
    assert after["background_pinned"] is False
    assert abs(after["zero_offset"] - 1.0) < 1e-6

    rejected = client.post("/calibration/background", json={"offset": -2})
    assert rejected.status_code == 422


def test_open_heat_bucket_is_replaced(tmp_path, monkeypatch) -> None:
    """Ayni 20 sn kovasinda ikinci izgara birincinin yerini alir. Postgres yok."""

    monkeypatch.setattr(settings, "sqlite_path", tmp_path / "heat.db")
    store._redis = fakeredis.FakeRedis(decode_responses=True)
    try:
        count = _heat_cell_count()
        store.push_heat_sample([0.0] * count)
        newer = [0.0] * count
        newer[count // 2] = 1.0
        store.replace_latest_heat_sample(newer)
        stored = store.heat_samples()
        assert len(stored) == 1
        assert stored[0][count // 2] == 1.0
        # Kirpma: heat_window kadar kova. Bir fazla itis en eskisini atar.
        for _ in range(settings.heat_window):
            store.push_heat_sample([0.0] * count)
        assert len(store.heat_samples()) == settings.heat_window
    finally:
        store.close_redis()


def test_current_heatmap_center_and_no_mac(client) -> None:
    """
    Uc kart ayni RSSI: GET /occupancy/current tepesi orta hucre.
    Govdede ham MAC, mac anahtari ve kart RSSI'si yok.
    """

    mac = "DE:AD:BE:EF:00:11"
    for node_id in (1, 2, 3):
        posted = client.post(
            "/ingest",
            json={
                "node_id": node_id,
                "sent_at_ms": node_id,
                "wifi": [_wifi(mac, -60)],
                "ble": [],
            },
        )
        assert posted.status_code == 200

    current = client.get("/occupancy/current")
    assert current.status_code == 200
    body = current.json()
    text = str(body)
    assert mac not in text
    assert "DE:AD" not in text
    _assert_no_mac(body)

    heat = body["heatmap"]
    assert heat["rows"] == 10
    assert heat["cols"] == 10
    assert len(heat["cells"]) == 100
    assert "rssi" not in heat
    peak = 0
    for index in range(100):
        assert 0.0 <= heat["cells"][index] <= 1.0
        if heat["cells"][index] > heat["cells"][peak]:
            peak = index
    # Esit RSSI: tepe orta sutunlarda ve ortanin biraz altinda.
    assert abs((peak % 10) - 4.5) <= 1
    assert 4 <= (peak // 10) <= 7
    assert [node["id"] for node in heat["nodes"]] == [1, 2, 3]
