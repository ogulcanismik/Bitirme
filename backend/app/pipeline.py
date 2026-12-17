"""
pipeline.py
-----------
Saf hesap: hash, oy, dara yuzdeligi, dogru, kisi tahmini, isi izgarasi.
Redis ve SQLite burada yok; store.py yazar, main.py birlestirir.
"""

import hashlib
import math
from datetime import datetime, timezone

from app.config import settings


def hash_mac(mac: str) -> str:
    """
    Ham MAC'i kisaltılmis SHA-256 yapar.
    Neden: Redis anahtarinda ve logda adres durmasin.
    Ayni metin her seferinde ayni hash'i verir (dedup icin sart).
    Donus: 16 hex karakter (64 bit). Oda olceginde cakisma pratik degil.
    """

    # normalized: firmware "AA:BB:..." gonderir. Buyuk harf, kenar bosluk yok.
    normalized = mac.strip().upper()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return digest[:16]


def classify_votes(
    node_rssi: list[int],
    threshold_dbm: int,
    consensus_required: int,
    release_dbm: int = -82,
    was_inside: bool = False,
) -> str:
    """
    Bir cihaz icin 2/3 RSSI oyu.
    node_rssi: pencere icinde hala canli olan node'larin RSSI listesi (dBm).
    Bos liste: anahtarlar doldu, cihaz pencereden dustu.
    release_dbm: icerde sayilmis cihaz bu degerin ustunde kaldikca icerde kalir.
    was_inside: onceki sayimda bu kimlik icerdeydi. Cep / ekran yuzunden
    birkac dBm dusus onu hemen disari atmasin.
    Donus: "inside" | "filtered" | "expired".
    """

    # Adim 1: hic canli gozlem yoksa sayma.
    if len(node_rssi) == 0:
        return "expired"

    # Adim 2: kac node esigi geciyor, en guclu sinyal kac dBm.
    votes = 0
    strongest = int(node_rssi[0])
    for rssi in node_rssi:
        reading = int(rssi)
        if reading > strongest:
            strongest = reading
        if reading >= threshold_dbm:
            votes = votes + 1

    # Adim 3: en az 2 node esigi gecerse iceride.
    if votes >= consensus_required:
        return "inside"

    # Adim 4: iki kart da duydu, yalniz biri esikte.
    # Uzak kart ayni telefonu daha zayif alir. Tek kart yine koridor sayilir.
    # Iki kart da esigin altindaysa (koridor) filtered kalir.
    if len(node_rssi) >= consensus_required and strongest >= threshold_dbm:
        return "inside"

    # Adim 5: bir kez iceri girdiyse, en guclu sinyal release_dbm ustundeyken
    # ve en az 2 kart duymaya devam ederken icerde kal.
    # -70 ile -82 arasi cep / masa titremesidir, odadan cikis degil.
    if was_inside and len(node_rssi) >= consensus_required and strongest >= release_dbm:
        return "inside"
    return "filtered"


def moving_average(current: int, previous: list[int], window: int) -> float:
    """
    Son cihaz sayimlarinin aritmetik ortalamasi (kayan ortalama).
    current: bu andaki 2/3 oy sonucu (adet).
    previous: daha eski ham sayimlar, yeniden eskiye. En fazla window-1 tanesi alinir.
    window: kac ornek (adet). 1 ise yalniz current doner.
    Ortalama oy ve Redis penceresinin yerine gecmez; ikisinin ardindan uygulanir.
    """

    # Pencere en az 1. Negatif veya 0 ayar, anlik sayima duser.
    size = int(window)
    if size < 1:
        size = 1

    # En yeni onceki ornekler. current ayri eklenecegi icin window-1 yeter.
    chosen: list[int] = []
    for value in previous:
        if len(chosen) >= size - 1:
            break
        chosen.append(int(value))
    chosen.append(int(current))

    # Adim: topla, ornek sayisina bol. Tek ornekte ortalama = current.
    total = 0
    for value in chosen:
        total = total + value
    mean = float(total) / float(len(chosen))
    # Panelde 4.7500000001 gibi gurultu olmasin (2 ondalik).
    return round(mean, 2)


def median_devices(current: int, previous: list[int], window: int) -> float:
    """
    Son ham cihaz sayimlarinin ortancasi.
    Aritmetik ortalama sabit odada 5, 6, 7 diye gezer. Ortanca tek ziplamayi yok sayar.
    current: bu andaki 2/3 oy sonucu (adet).
    previous: daha eski ham sayimlar, yeniden eskiye. En fazla window-1 tanesi alinir.
    window: kac ornek (adet).
    """

    size = int(window)
    if size < 1:
        size = 1

    # current ayri eklenecegi icin onceki orneklerden window-1 yeter.
    chosen: list[int] = []
    for value in previous:
        if len(chosen) >= size - 1:
            break
        chosen.append(int(value))
    chosen.append(int(current))

    # Adim: kucukten buyuge sirala, ortadan birini al.
    ordered = sorted(chosen)
    count = len(ordered)
    mid = count // 2
    if count % 2 == 1:
        return float(ordered[mid])
    # Cift adette iki ortadaki sayinin ortasi (6 ve 7 -> 6.5).
    left = float(ordered[mid - 1])
    right = float(ordered[mid])
    return (left + right) / 2.0


def controlled_count(ble_inside: int, wifi_inside: int) -> int:
    """
    Bluetooth seviye, Wi-Fi kontrol. Ikisi de 2/3 oy sonrasi adet.
    Ayni telefonun iki radyosu toplanmaz: sonuc ikisinin buyugudur.
    Wi-Fi daha yuksekse (Bluetooth kapali telefon) sayiyi oraya cikarir.
    Wi-Fi sessizse (ekran kilitli, probe yok) Bluetooth sayisi oldugu gibi kalir.
    """

    ble = int(ble_inside)
    wifi = int(wifi_inside)
    if wifi > ble:
        return wifi
    return ble


def percentile_level(current: int, previous: list[int], window: int, fraction: float) -> float:
    """
    Son kova tepelerinin yuzdeligi. Kisa kilit ve kisa MAC degisimi bu cizgiyi oynatmaz.
    current: bu andaki kontrollu sayim (adet).
    previous: kova tepeleri, yeniden eskiye. Ilk eleman acik kovanin tepesidir.
    window: kac kova. 18 kova * 20 sn yaklasik 6 dakika.
    fraction: 0.60 ise sirali listenin ortaya yakin ust noktasi.
    Yukselis icin yaklasik 8 yeni kova yeter (~3 dk).
    Dusus icin yaklasik 12 kova yeter (~4 dk). Eski 0.75 / 30 kova dususu ~7 dk tutuyordu.
    """

    size = int(window)
    if size < 1:
        size = 1
    if fraction < 0:
        fraction = 0.0
    if fraction > 1:
        fraction = 1.0

    # En yeni `size` tepe. current ayri ornek degil: acik kovanin tepesini yukari ceker.
    chosen: list[int] = []
    for value in previous:
        if len(chosen) >= size:
            break
        chosen.append(int(value))
    if len(chosen) == 0:
        chosen.append(int(current))
    elif int(current) > chosen[0]:
        chosen[0] = int(current)

    # Adim: sirala, fraction konumunu iki komsu arasinda dogrusal bol.
    ordered = sorted(chosen)
    count = len(ordered)
    if count == 1:
        return float(ordered[0])
    rank = (count - 1) * fraction
    low_index = int(rank)
    high_index = low_index + 1
    if high_index >= count:
        return float(ordered[count - 1])
    weight = rank - float(low_index)
    low = float(ordered[low_index])
    high = float(ordered[high_index])
    return low * (1.0 - weight) + high * weight


def round_devices(value: float) -> int:
    """
    Cihaz adedini tam sayiya cevir.
    0 ve alti 0. Pozitifte 0.5 yukari (3.5 -> 4), paneldeki Math.round ile ayni yon.
    """

    if value <= 0:
        return 0
    return int(float(value) + 0.5)


def next_stable(
    held: int | None,
    pending: int | None,
    hits: int,
    ticks: int,
    candidate: int,
    new_tick: bool,
    lock_after: int,
    confirm: int,
) -> tuple[int, int | None, int | None, int, int]:
    """
    Yayinlanan cihaz sayisi. Sabit odada bu sayi ziplayamaz.
    Ilk lock_after kapanmis kovadan once aday oldugu gibi gosterilir
    (acilista kismi oy duzelene kadar).
    Sonra tam sayi kilitlenir. Yeni aday, confirm kez ust uste gelmeden yayinlanmaz.
    new_tick: bu cagri kapanmis bir 20 sn kovasi mi. Ayni kova icindeki POST sayilmaz.
    Donus: published, held, pending, hits, ticks.
    """

    if confirm < 1:
        confirm = 1
    if lock_after < 1:
        lock_after = 1

    # Isinma sayaci yalniz kapanmis kovada artar. Arka arkaya gelen node'lar bir tur sayilir.
    if new_tick:
        ticks = ticks + 1

    if ticks < lock_after:
        return int(candidate), int(candidate), int(candidate), 0, ticks

    if held is None:
        held = int(candidate)

    # Acik kovada kilitli sayi durur. Anlik 0 veya 8 ekrani oynatmaz.
    if not new_tick:
        return int(held), held, pending, hits, ticks

    if int(candidate) == int(held):
        return int(held), held, held, 0, ticks

    # Ayni yeni tam sayi ust uste gelmeli. 6, 8, 6 gurultusu sayaci sifirlar.
    if pending == int(candidate):
        hits = hits + 1
    else:
        pending = int(candidate)
        hits = 1

    if hits >= confirm:
        return int(candidate), int(candidate), int(candidate), 0, ticks
    return int(held), held, pending, hits, ticks


def estimate_headcount(active_devices: float, zero_offset: float, slope: float, intercept: float) -> int:
    """
    Filtrelenmis cihaz sayisini kisiye cevirir.
    Formul (panel demo.js ile ayni):
      headcount = round(slope * (active_devices - zero_offset) + intercept)
    Sonuc 0'in altina inmez.
    active_devices: kilitli cihaz adedi (tam sayi; isinmada ortanca).
    zero_offset: cihaz cinsinden dara.
    """

    # raw: yuvarlanmamis kisi tahmini (kesirli).
    raw = (slope * (float(active_devices) - zero_offset)) + intercept
    if raw <= 0:
        return 0
    # 0.5 yukari: pozitif sayida Math.round ile ayni yon.
    return int(raw + 0.5)


def percentile_10(values: list[int]) -> float:
    """
    Sirali dizinin %10'luk degeri (lineer ara deger).
    Neden dara: bos odaya yakin en dusuk cihaz sayilari burada toplanir.
    Yazici / AP gibi sabit radyolar bu tabanda kalir; insan girince sayi yukselir.
    """

    ordered = sorted(values)
    count = len(ordered)
    if count == 0:
        return 0.0
    if count == 1:
        return float(ordered[0])

    # rank: 0 ile n-1 arasinda %10'luk konum (birimsiz indeks, kesirli).
    rank = (count - 1) * 0.10
    low = int(rank)
    high = low + 1
    if high >= count:
        return float(ordered[low])
    weight = rank - low
    return (ordered[low] * (1.0 - weight)) + (ordered[high] * weight)


def zero_offset(samples: list[int], default_offset: float, minimum_samples: int) -> float:
    """
    Kisa listenin %10'u. Yeterli ornek yoksa panel varsayilani (1.6 cihaz).
    samples: kapanmis kova tepeleri (cihaz).
    Yayinlanan dara bu fonksiyon degil, hold_background ile tutulur.
    """

    if len(samples) < minimum_samples:
        return default_offset
    return percentile_10(samples)


def hold_background(
    held: float,
    floor: float,
    now_ms: int,
    raised_at_ms: int,
    rise_step: float,
    rise_interval_ms: int,
) -> tuple[float, int]:
    """
    Tutulan dara (cihaz).
    floor: son 5 dk kapanmis kova tepelerinin %10'u.
    floor daha kucukse hemen onu al. Sessiz oda bir saati beklemez.
    floor daha buyukse saatte en fazla rise_step cihaz cik.
    Dolu bir saat kalabaligi dara yapmasin diye yukselme yavastir.
    Donus: (yeni dara, yukselmenin sayildigi zaman, unix milisaniye).
    """

    # Sessiz taban hemen kazanir. Saat beklemek dolu odayi dara yapardi.
    if floor < held:
        return float(floor), int(now_ms)
    if floor == held:
        return float(held), int(raised_at_ms)
    if rise_interval_ms <= 0 or rise_step <= 0:
        return float(held), int(raised_at_ms)

    # elapsed: son yukselmeden beri gecen sure (milisaniye). Negatif saat kaymasinda bekle.
    elapsed = int(now_ms) - int(raised_at_ms)
    if elapsed < rise_interval_ms:
        return float(held), int(raised_at_ms)

    # steps: kac tam saat. Her saat en fazla rise_step cihaz. Tabanin ustune cikilmaz.
    steps = elapsed // int(rise_interval_ms)
    raised = float(held) + (steps * float(rise_step))
    if raised > floor:
        raised = float(floor)
    new_raised_at = int(raised_at_ms) + (steps * int(rise_interval_ms))
    return raised, new_raised_at


def nudge_line(
    slope: float,
    intercept: float,
    zero_offset_value: float,
    active_devices: float,
    people: int,
    rate: float = 0.5,
) -> tuple[float, float]:
    """
    Tek dogruluk dersi mevcut tahmini gercege yaklastirir.
    Tahmin: slope * (cihaz - dara) + intercept. people: odada sayilan kisi.
    rate: bu ders, farkin ne kadarini kapatsin (0 ile 1). 0.5 = yolun yarisi.
    Egim ve kayma birlikte oynar. Uc nokta beklenmez.
    Dara burada degismez; o, sessiz oda olcumudur.
    """

    # x: darasi dusulmus cihaz sayisi. Tahmin bu eksende.
    excess = float(active_devices) - float(zero_offset_value)
    estimated = (float(slope) * excess) + float(intercept)
    # error: gercek eksi tahmin (kisi). Pozitifse cizgi yukari cekilmeli.
    error = float(people) - estimated
    step = float(rate) * error

    new_slope = float(slope)
    new_intercept = float(intercept)
    if abs(excess) < 0.25:
        # Cihaz sayisi daraya cok yakin. Egim bolumu siser; fark kaymaya gider.
        new_intercept = new_intercept + step
    else:
        # Yarisini kayma, yarisini egim tasir. Ikisi de ayni dersle degisir.
        new_intercept = new_intercept + (step * 0.5)
        new_slope = new_slope + ((step * 0.5) / excess)

    # Egim negatif olursa daha cok cihaz daha az kisi demektir. Alt sinir 0.05.
    if new_slope < 0.05:
        new_slope = 0.05
    if new_slope > 3.0:
        new_slope = 3.0
    if new_intercept < -10.0:
        new_intercept = -10.0
    if new_intercept > 30.0:
        new_intercept = 30.0
    return new_slope, new_intercept


def iso_from_ms(now_ms: int) -> str:
    """Unix milisaniyeyi UTC ISO yazar. Panel Date.parse ile okur. Ornek: ...Z"""

    moment = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def node_xy(node_id: int) -> tuple[float, float] | None:
    """
    Kartin sabit yeri (x, y). Birim: oda kenarinin orani, 0 ile 1.
    y=0 haritanin ustu. Bilinmeyen node lekeye katilmaz.
    """

    for item in settings.node_positions:
        if int(item["id"]) == int(node_id):
            return float(item["x"]), float(item["y"])
    return None


def device_position(rssi_by_node: dict) -> tuple[float, float] | None:
    """
    Bir ic kimligin sanal odadaki yeri.
    rssi_by_node: {node_id: rssi_dBm}. Ham adres bu fonksiyona girmez.
    Agirlik, tabanin ustundeki guc orani: her 10 dBm cekim 10 kat.
    -95 ve alti yok sayilir. Dogrusal (rssi - taban) kucuk odayi yutuyordu:
    -55 ile -70 neredeyse ayni yere dusuyor, leke ortada kaliyordu.
    Konum, kalan kartlarin koordinatlarinin agirlikli ortalamasi.
    Tek kart da konur: konum o kartin koordinatidir.
    Telefon cogu zaman yalniz yanindaki kartta duyulur.
    """

    # weight_sum: guc oranlarinin toplami (birimsiz). Konum bolumunde kullanilir.
    weight_sum = 0.0
    x_sum = 0.0
    y_sum = 0.0
    used = 0
    floor_dbm = float(settings.heat_rssi_floor_dbm)

    for node_id, rssi in rssi_by_node.items():
        xy = node_xy(int(node_id))
        if xy is None:
            continue
        # excess_db: tabanin kac dB ustu. -55 ve taban -95 ise 40.
        excess_db = float(rssi) - floor_dbm
        if excess_db <= 0:
            continue
        # weight: 10^(excess/10). 10 dB daha guclu kart 10 kat daha cok ceker.
        weight = 10.0 ** (excess_db / 10.0)
        weight_sum = weight_sum + weight
        x_sum = x_sum + (weight * xy[0])
        y_sum = y_sum + (weight * xy[1])
        used = used + 1

    if used < 1 or weight_sum <= 0:
        return None
    return (x_sum / weight_sum, y_sum / weight_sum)


def cell_points() -> list[tuple[float, float]]:
    """
    Izgara ornek noktalari, satir oncelikli, ust satir basta.
    Her nokta oda kenarinin oranidir. Ilk hucre (0, 0), son hucre (1, 1).
    On hucrede adim 1/9. Cift sayida tek bir orta hucre yoktur.
    Uc esit RSSI'nin agirlik merkezi yaklasik (0.50, 0.62)'dir.
    """

    rows = int(settings.heat_rows)
    cols = int(settings.heat_cols)
    points = []
    for row_index in range(rows):
        for col_index in range(cols):
            # x, y: bu hucrenin ornek noktasi. y buyudukce haritada asagi iner.
            if cols <= 1:
                x = 0.5
            else:
                x = float(col_index) / float(cols - 1)
            if rows <= 1:
                y = 0.5
            else:
                y = float(row_index) / float(rows - 1)
            points.append((x, y))
    return points


def on_the_map(rssi_by_node: dict, counted_inside: bool) -> bool:
    """
    Bu kimlik haritaya konur mu.
    Iceride sayilan (en az iki kart) her zaman konur.
    Tek kart, son RSSI esik kadar gucluyse de konur. Sayima girmez.
    Esik alti tek kart koridordur: leke yok.
    rssi_by_node: {node_id: rssi_dBm}. Adres yok.
    """

    if not isinstance(rssi_by_node, dict) or len(rssi_by_node) == 0:
        return False
    if counted_inside and len(rssi_by_node) >= 2:
        return True
    if len(rssi_by_node) != 1:
        return False
    rssi = 0
    for value in rssi_by_node.values():
        rssi = int(value)
    return rssi >= int(settings.rssi_threshold_dbm)


def heat_grid(node_rssi_rows: list) -> list[float]:
    """
    Icerideki her kimlik icin 10x10 yumusak leke.
    node_rssi_rows: {node_id: rssi_dBm} sozlukleri. Adres arguman degildir.
    Bluetooth ve Wi-Fi ayri elemandir; ayni telefon iki leke birakabilir.
    sigma yaklasik 0.15 oda kenari. Lekeler toplanir, leke sayisina bolunur.
    Boylece hucre, duyulan radyolarin payidir (0 ile 1). Kimlik yoksa 100 sifir.
    """

    rows = int(settings.heat_rows)
    cols = int(settings.heat_cols)
    cell_count = rows * cols
    # sigma: leke genisligi, oda kenarina oran. Cok kucukse tek hucreye yapisir.
    sigma = float(settings.heat_sigma)
    if sigma < 0.05:
        sigma = 0.05
    two_sigma_sq = 2.0 * sigma * sigma

    points = cell_points()
    totals = []
    for _ in range(cell_count):
        totals.append(0.0)

    blob_count = 0
    if node_rssi_rows is None:
        node_rssi_rows = []

    for row in node_rssi_rows:
        if not isinstance(row, dict):
            continue
        place = device_position(row)
        if place is None:
            continue
        px = place[0]
        py = place[1]
        blob_count = blob_count + 1
        for index in range(cell_count):
            dx = points[index][0] - px
            dy = points[index][1] - py
            dist_sq = (dx * dx) + (dy * dy)
            # Gauss: tam konumda 1, sigma kadar ote yaklasik 0.6.
            totals[index] = totals[index] + math.exp(-dist_sq / two_sigma_sq)

    cells = []
    if blob_count == 0:
        for _ in range(cell_count):
            cells.append(0.0)
        return cells

    # Pay: toplam / leke sayisi. Iki ayni leke hucreyi 1'in ustune cikarmaz.
    for index in range(cell_count):
        share = totals[index] / float(blob_count)
        if share < 0.0:
            share = 0.0
        if share > 1.0:
            share = 1.0
        cells.append(share)
    return cells


def mean_heat_grids(grids: list) -> list[float]:
    """
    Saklanan izgaralarin hucre hucre ortalamasi.
    grids: her biri 100 sayi, yeniden eskiye. Bos liste 100 sifir.
    Canli harita bunu kullanmaz. Bos liste 100 sifir dondurur.
    """

    rows = int(settings.heat_rows)
    cols = int(settings.heat_cols)
    cell_count = rows * cols

    totals = []
    for _ in range(cell_count):
        totals.append(0.0)

    used = 0
    if grids is None:
        grids = []
    for grid in grids:
        if len(grid) != cell_count:
            continue
        used = used + 1
        for index in range(cell_count):
            totals[index] = totals[index] + float(grid[index])

    cells = []
    if used == 0:
        for _ in range(cell_count):
            cells.append(0.0)
        return cells

    for index in range(cell_count):
        cells.append(totals[index] / float(used))
    return cells


def heatmap_view(cells: list) -> dict:
    """
    Kamu heatmap alani. Panel current.heatmap diye okur.
    rows ve cols 10. cells 100 sayi, 0 ile 1, satir oncelikli, ust satir basta.
    nodes yalniz id, x, y. RSSI ve MAC yok.
    """

    nodes = []
    for item in settings.node_positions:
        nodes.append(
            {
                "id": int(item["id"]),
                "x": float(item["x"]),
                "y": float(item["y"]),
            }
        )

    rows = int(settings.heat_rows)
    cols = int(settings.heat_cols)
    cell_count = rows * cols
    published = []
    for index in range(cell_count):
        if index < len(cells):
            number = float(cells[index])
        else:
            number = 0.0
        if number < 0.0:
            number = 0.0
        if number > 1.0:
            number = 1.0
        # Dort basamak: panelde uzun kesir gurultusu olmasin.
        published.append(round(number, 4))

    return {
        "rows": rows,
        "cols": cols,
        "cells": published,
        "nodes": nodes,
    }


def compose_current(
    active_devices: float,
    filtered_out: int,
    zero_offset_value: float,
    slope: float,
    intercept: float,
    consensus_required: int,
    node_count: int,
    nodes_online: int,
    updated_at: str,
    teaching_samples: int = 0,
    heatmap: dict | None = None,
    background_pinned: bool = False,
) -> dict:
    """
    Panelin GET /occupancy/current sozlesmesi.
    Anahtar isimleri yilan_case; MAC alani eklenmez.
    teaching_samples: ogretim modunda kaydedilen kisi sayisi adedi.
    heatmap: 10x10 pay. Verilmezse bos oda (100 sifir ve uc kart noktasi).
    background_pinned: True ise dara elle girildi, otomatik taban onu degistirmez.
    """

    headcount = estimate_headcount(active_devices, zero_offset_value, slope, intercept)
    if heatmap is None:
        heatmap = heatmap_view(mean_heat_grids([]))
    return {
        "headcount": headcount,
        "active_devices": active_devices,
        "filtered_out": filtered_out,
        "zero_offset": zero_offset_value,
        "slope": slope,
        "intercept": intercept,
        "consensus_required": consensus_required,
        "node_count": node_count,
        "nodes_online": nodes_online,
        "updated_at": updated_at,
        "teaching_samples": int(teaching_samples),
        "background_pinned": bool(background_pinned),
        "heatmap": heatmap,
    }
