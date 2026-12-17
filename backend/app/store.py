"""
store.py
--------
Redis: TTL'li gozlem, dedup anahtari, node son batch, dara listesi,
20 sn'lik isi izgarasi (heat:samples).
Postgres (yoksa SQLite): grafik noktalari ve ogretim etiketleri.
Ham MAC hicbir anahtara veya satira yazilmaz. Isi izgarasi Postgres'e gitmez.
"""

import json
import sqlite3
from urllib.parse import urlparse

import redis

from app.config import settings
from app.pipeline import classify_votes, hash_mac, iso_from_ms, on_the_map

# _redis: tek baglanti. Testler gercek sunucu yerine bellek istemcisi koyar.
_redis = None

# _memory: True ise fakeredis. Ayni TTL komutlari, ayri bir Redis sureci yok.
_memory = False


def get_redis():
    """Acik Redis istemcisi. Baglanti yoksa acik hata."""

    if _redis is None:
        raise RuntimeError("Redis bagli degil")
    return _redis


def redis_is_memory() -> bool:
    """Yerel test bellek Redis'i mi kullaniyor. Log satiri icin."""

    return _memory


def _open_memory_redis():
    """
    fakeredis: SET/EXPIRE/SADD ayni. Docker yokken yerel test sursun.
    Anahtarlar surec kapaninca gider; SQLite gecmisi dosyada kalir.
    """

    import fakeredis

    return fakeredis.FakeRedis(decode_responses=True)


def ensure_redis() -> None:
    """
    REDIS_URL ile baglan ve PING at.
    _redis onceden set edildiyse (test) dokunma.
    Sunucu yoksa veya URL "memory" ise bellek ici TTL penceresine gec.
    """

    global _redis
    global _memory
    if _redis is not None:
        return

    # memory: Docker kurulu olmayan makinede acik tercih.
    url = settings.redis_url.strip()
    if url == "memory" or url == "memory://":
        _redis = _open_memory_redis()
        _memory = True
        return

    client = redis.Redis.from_url(
        url,
        decode_responses=True,
        # Upstash TLS el sikismasi 1 sn'yi asabilir. Kapali yerel port hemen reddeder.
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    try:
        client.ping()
    except (redis.RedisError, OSError):
        try:
            client.close()
        except Exception:
            pass
        # Yerel 6379 kapaliysa bellege dus. Uzak URL'de dusme: Fly Redis hatasi gizlenmesin.
        host = urlparse(url).hostname or ""
        if host not in ("localhost", "127.0.0.1"):
            raise
        _redis = _open_memory_redis()
        _memory = True
        return
    _redis = client
    _memory = False


def close_redis() -> None:
    """Surec kapanirken soketi birak."""

    global _redis
    global _memory
    if _redis is None:
        return
    try:
        _redis.close()
    except Exception:
        # Kapanis hatasi sureci tutmasin (test istemcisi de buradan cikar).
        pass
    _redis = None
    _memory = False


def _using_postgres() -> bool:
    """DATABASE_URL postgres ise gecmis ve ogretim etiketleri orada durur."""

    url = settings.database_url.strip().lower()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _postgres_url() -> str:
    """psycopg semasi postgresql://. Fly bazen postgres:// yazar."""

    url = settings.database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def _connect_db():
    """
    Her cagri kendi baglantisini acar. Tek yazici, kisa islem.
    DATABASE_URL yoksa yerel SQLite dosyasi. Varsa Fly Postgres.
    """

    if _using_postgres():
        import psycopg

        # connect_timeout: saniye. Kapali sunucu sureci uzun tutmasin.
        return psycopg.connect(_postgres_url(), connect_timeout=5)

    path = settings.sqlite_path
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


def _exec(conn, sql: str, params: tuple = ()):
    """
    Cagiran '?' yazar. SQLite onu oldugu gibi kullanir, Postgres '%s' ister.
    """

    if _using_postgres():
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def init_db() -> None:
    """Gecmis ve ogretim etiket tablolari. Dosya veya Postgres yoksa olusur."""

    conn = _connect_db()
    try:
        if _using_postgres():
            # history: grafik. t_ms unix milisaniye. active_devices kesirli ortalama.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS history (
                    id BIGSERIAL PRIMARY KEY,
                    t_ms BIGINT NOT NULL,
                    headcount INTEGER NOT NULL,
                    active_devices DOUBLE PRECISION NOT NULL
                )
                """,
            )
            _exec(conn, "CREATE INDEX IF NOT EXISTS idx_history_t ON history (t_ms)")
            # labels: (cihaz, sayilan kisi). Cok etiket dogruyu iyilestirir.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS labels (
                    id BIGSERIAL PRIMARY KEY,
                    active_devices INTEGER NOT NULL,
                    people INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
            )
            # taught_line: son egim ve kayma. Tek satir. Ders yoksa tablo bos, varsayilan kullanilir.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS taught_line (
                    id INTEGER PRIMARY KEY,
                    slope DOUBLE PRECISION NOT NULL,
                    intercept DOUBLE PRECISION NOT NULL
                )
                """,
            )
            # background_offset: tutulan dara (cihaz) ve son yukselme zamani.
            # Redis bellegi silinse de bos oda tabani kalir. Tek satir (id=1).
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS background_offset (
                    id INTEGER PRIMARY KEY,
                    device_offset DOUBLE PRECISION NOT NULL,
                    raised_at_ms BIGINT NOT NULL
                )
                """,
            )
            # background_hand: 1 ise dara elle kilitli. 5 dk tabani o sayiyi ezmez.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS background_hand (
                    id INTEGER PRIMARY KEY,
                    pinned INTEGER NOT NULL
                )
                """,
            )
        else:
            # history: grafik. t_ms sunucu unix milisaniye.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    t_ms INTEGER NOT NULL,
                    headcount INTEGER NOT NULL,
                    active_devices INTEGER NOT NULL
                )
                """,
            )
            _exec(conn, "CREATE INDEX IF NOT EXISTS idx_history_t ON history (t_ms)")
            # labels: (o andaki cihaz sayisi, sayilan kisi). Dogru buradan uydurulur.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS labels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    active_devices INTEGER NOT NULL,
                    people INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
            )
            # taught_line: son egim ve kayma. Tek satir (id=1).
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS taught_line (
                    id INTEGER PRIMARY KEY,
                    slope REAL NOT NULL,
                    intercept REAL NOT NULL
                )
                """,
            )
            # background_offset: tutulan dara (cihaz) ve son yukselme zamani.
            # Bellek Redis silinse de bu satir kalir. Tek satir (id=1).
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS background_offset (
                    id INTEGER PRIMARY KEY,
                    device_offset REAL NOT NULL,
                    raised_at_ms INTEGER NOT NULL
                )
                """,
            )
            # background_hand: 1 ise dara elle kilitli. 5 dk tabani o sayiyi ezmez.
            _exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS background_hand (
                    id INTEGER PRIMARY KEY,
                    pinned INTEGER NOT NULL
                )
                """,
            )
        conn.commit()
    finally:
        conn.close()


def _observe(radio: str, mac: str, node_id: int, rssi: int) -> None:
    """
    Tek gozlemi pencereye yaz.
    radio: "wifi" veya "ble" — ayni telefon iki kimlik olabilir.
    Adimlar:
      1) MAC hash (ham adres atilir)
      2) dev:{radio}:{hash} TTL = kayan pencere dedup (ayni hash bir kez sayilir)
      3) sight:{radio}:{hash}:{node} = en guclu RSSI (dBm), ayni TTL. Oy bunu kullanir.
      4) place:{radio}:{hash}:{node} = son RSSI (dBm), ayni TTL. Isi haritasi bunu kullanir.
      5) seen:devices kumesine ekle (sayim SCAN yapmasin, duz dongu olsun)
    """

    client = get_redis()
    mac_hash = hash_mac(mac)
    window_sec = settings.consensus_window_sec

    # dedup_key: bu kimlik pencere dolana kadar tek cihazdir.
    # Rastgele yeni MAC yeni hash acar; kisi eslemesi regresyondadir.
    dedup_key = "dev:" + radio + ":" + mac_hash
    client.set(dedup_key, "1", ex=window_sec)

    # sight_key: bu node'un oyu. Daha guclu (daha az negatif) RSSI kazanir.
    # Zayif tekrar oyu dusurmesin; sure yine yenilenir.
    sight_key = "sight:" + radio + ":" + mac_hash + ":" + str(node_id)
    current = client.get(sight_key)
    if current is None or int(rssi) > int(current):
        client.set(sight_key, str(int(rssi)), ex=window_sec)
    else:
        client.expire(sight_key, window_sec)

    # place_key: haritanin yeri. Her paket eski degerin ustune yazar.
    # Tepede kalan oy, telefon yer degistirince lekeyi donduruyordu.
    place_key = "place:" + radio + ":" + mac_hash + ":" + str(node_id)
    client.set(place_key, str(int(rssi)), ex=window_sec)

    # seen:devices: "wifi:{hash}" / "ble:{hash}". Kumede TTL yok; dolunca dongu siler.
    client.sadd("seen:devices", radio + ":" + mac_hash)


def record_batch(node_id: int, wifi_rows: list, ble_rows: list, now_ms: int) -> None:
    """
    Bir ESP32 batch'ini isle.
    now_ms: sunucunun unix milisaniyesi (ESP millis() duvar saati degil).
    wifi_rows / ble_rows: mac + rssi sozlukleri. Ham mac yalniz hash'e gider.
    """

    client = get_redis()
    # node:{id}: son batch ozeti. Online karari last_seen_ms ile (60 sn).
    client.hset(
        "node:" + str(node_id),
        mapping={
            "last_seen_ms": str(now_ms),
            "wifi_sightings": str(len(wifi_rows)),
            "ble_sightings": str(len(ble_rows)),
        },
    )

    for row in wifi_rows:
        _observe("wifi", row["mac"], node_id, row["rssi"])
    for row in ble_rows:
        _observe("ble", row["mac"], node_id, row["rssi"])


def window_counts() -> tuple[int, int, int, list, list]:
    """
    Acik penceredeki benzersiz kimlikleri radyoya gore say.
    Donus: (ble_inside, wifi_inside, filtered_out, inside_rows, map_rows).
    ble_inside / wifi_inside: o radyoda 2/3 oyu gecen kimlik (adet).
    filtered: gorulmus ama oy yetmemis (tek node veya zayif RSSI).
    inside_rows: sayima giren kimlikler, {node_id: rssi_dBm}.
    map_rows: haritaya konanlar. Tek guclu kart da buradadir, sayida degildir.
    Bluetooth ve Wi-Fi ayri leke olur. Bu liste kamu JSON'a cikmaz.
    Toplam main tarafinda controlled_count ile alinir: Wi-Fi, Bluetooth'un
    ustune eklenmez. Icerde kalma durumu inside:{radio}:{hash} anahtarindadir.
    """

    client = get_redis()
    members = client.smembers("seen:devices")
    ble_inside = 0
    wifi_inside = 0
    filtered_out = 0
    # inside_rows: 2/3 oyu gecen kimliklerin kart RSSI haritasi. Siralama onemsiz.
    inside_rows = []
    # map_rows: ayni anlik harita. Tek kart esik ustundeyse yalniz buraya girer.
    map_rows = []

    for member in members:
        # Adim 1: bozuk uye.
        if ":" not in member:
            client.srem("seen:devices", member)
            continue

        radio, mac_hash = member.split(":", 1)
        dedup_key = "dev:" + radio + ":" + mac_hash
        # state_key: bu kimlik bir onceki sayimda icerde miydi. Ham MAC yok.
        state_key = "inside:" + radio + ":" + mac_hash

        # Adim 2: dedup TTL dolduysa kimlik pencerede degil.
        if not client.exists(dedup_key):
            client.srem("seen:devices", member)
            client.delete(state_key)
            continue

        # Adim 3: oy tepedeki RSSI'yi, leke son RSSI'yi okur (dBm).
        # rssi_by_node: leke konumu. place anahtari. Hash bu sozluge girmez.
        rssi_by_node = {}
        node_rssi = []
        for node_id in (1, 2, 3):
            sight_key = "sight:" + radio + ":" + mac_hash + ":" + str(node_id)
            raw = client.get(sight_key)
            if raw is not None:
                node_rssi.append(int(raw))
            place_key = "place:" + radio + ":" + mac_hash + ":" + str(node_id)
            placed = client.get(place_key)
            if placed is not None:
                rssi_by_node[node_id] = int(placed)

        was_inside = client.get(state_key) == "1"
        kind = classify_votes(
            node_rssi,
            settings.rssi_threshold_dbm,
            settings.consensus_required,
            settings.rssi_release_dbm,
            was_inside,
        )

        # Adim 4: node anahtarlari da dustuyse kumeden cikar.
        if kind == "expired":
            client.srem("seen:devices", member)
            client.delete(dedup_key)
            client.delete(state_key)
            continue
        if kind == "inside":
            # Pencere suresince "icerde" hatirlanir. Zayif tekrar bunu silmesin.
            client.set(state_key, "1", ex=settings.consensus_window_sec)
            # Leke girdisi. Anahtar node id, deger dBm. Kamu cevabina yazilmaz.
            inside_rows.append(rssi_by_node)
            if on_the_map(rssi_by_node, True):
                map_rows.append(rssi_by_node)
            if radio == "ble":
                ble_inside = ble_inside + 1
            else:
                wifi_inside = wifi_inside + 1
        else:
            client.delete(state_key)
            filtered_out = filtered_out + 1
            # Telefon yalniz yakin kartta. Sayim koridorda birakir, harita karta koyar.
            if on_the_map(rssi_by_node, False):
                map_rows.append(rssi_by_node)

    return ble_inside, wifi_inside, filtered_out, inside_rows, map_rows


def node_board(now_ms: int) -> tuple[list[dict], int]:
    """
    Uc kartin son batch ozeti.
    online: last_seen, NODE_ONLINE_SEC icindeyse true.
    Donus: (node listesi, cevrimici adet).
    """

    client = get_redis()
    nodes = []
    online_count = 0
    limit_ms = settings.node_online_sec * 1000

    for node_id in (1, 2, 3):
        data = client.hgetall("node:" + str(node_id))
        if not data or "last_seen_ms" not in data:
            nodes.append(
                {
                    "node_id": node_id,
                    "online": False,
                    "last_seen": None,
                    "wifi_sightings": 0,
                    "ble_sightings": 0,
                }
            )
            continue

        last_ms = int(data["last_seen_ms"])
        age_ms = now_ms - last_ms
        online = age_ms <= limit_ms
        if online:
            online_count = online_count + 1

        wifi_sightings = int(data.get("wifi_sightings", "0"))
        ble_sightings = int(data.get("ble_sightings", "0"))
        nodes.append(
            {
                "node_id": node_id,
                "online": online,
                "last_seen": iso_from_ms(last_ms),
                "wifi_sightings": wifi_sightings,
                "ble_sightings": ble_sightings,
            }
        )

    return nodes, online_count


def dara_samples() -> list[int]:
    """Son active_devices ornekleri (adet). Liste bos olabilir."""

    client = get_redis()
    raw_items = client.lrange("dara:samples", 0, -1)
    samples = []
    for item in raw_items:
        samples.append(int(item))
    return samples


def average_samples() -> list[int]:
    """
    Kayan ortalama icin onceki ham cihaz sayilari (adet).
    Liste yeniden eskiye. Dara listesinden ayri: baseline yumusatilmis sayiya donusmesin.
    """

    client = get_redis()
    raw_items = client.lrange("avg:samples", 0, -1)
    samples = []
    for item in raw_items:
        samples.append(int(item))
    return samples


def push_average_sample(active_devices: int) -> None:
    """
    Ham oy sayimini ortalama listesinin basina koy.
    Pencere kadar ornek tutulur; anlik sayim listeye ayri eklenir, burada cift yazilmaz.
    """

    client = get_redis()
    client.lpush("avg:samples", str(int(active_devices)))
    # LTRIM 0 .. window-1: en yeni `level_window` kova tepesi kalir (~6 dk).
    last_index = settings.level_window - 1
    if last_index < 0:
        last_index = 0
    client.ltrim("avg:samples", 0, last_index)


def replace_latest_average_sample(active_devices: int) -> None:
    """
    Acik 20 sn kovasindaki ham sayimi yenile.
    Node 1, 2 ve 3 arka arkaya POST eder; ilk kartin kismi 0'i pencerede kalmasin.
    Liste bossa dokunma (kova hic acilmadi).
    """

    client = get_redis()
    if client.llen("avg:samples") == 0:
        return
    # Indeks 0: LPUSH ile en yeni ornek, yani bu kova.
    client.lset("avg:samples", 0, str(int(active_devices)))


def _heat_payload(cells: list) -> str:
    """
    Bir isi izgarasini Redis metnine cevir.
    cells: 100 sayi. Adres veya kart RSSI'si yok; yalniz hucre paylari.
    """

    numbers = []
    for value in cells:
        numbers.append(float(value))
    return json.dumps(numbers)


def push_heat_sample(cells: list) -> None:
    """
    Yeni 20 sn kovasi icin bir isi izgarasi.
    Liste basi en yeni. heat_window (9) kova tutulur, yaklasik 3 dk.
    Postgres'e yazilmaz. Bellek Redis'i yeniden baslayinca liste silinir.
    """

    client = get_redis()
    # heat:samples: her eleman bir kovanin 10x10 izgarasi (JSON).
    client.lpush("heat:samples", _heat_payload(cells))
    last_index = settings.heat_window - 1
    if last_index < 0:
        last_index = 0
    client.ltrim("heat:samples", 0, last_index)


def replace_latest_heat_sample(cells: list) -> None:
    """
    Acik 20 sn kovasindaki izgarayi son goruntuyle degistir.
    Ilk kartin kismi (bos) lekesi kovada kalmasin.
    Sayim listesi yalniz yukari cikar; isi haritasi yerini tamamen birakir.
    Liste bossa bu goruntu ilk kova olur.
    """

    client = get_redis()
    payload = _heat_payload(cells)
    if client.llen("heat:samples") == 0:
        client.lpush("heat:samples", payload)
        return
    # Indeks 0: LPUSH ile en yeni kova, yani henuz kapanmamis 20 sn.
    client.lset("heat:samples", 0, payload)


def heat_samples() -> list:
    """
    Saklanan isi izgaralari, yeniden eskiye.
    Her eleman 100 hucre. Bozuk satir atlanir. Liste bos olabilir.
    """

    client = get_redis()
    raw_items = client.lrange("heat:samples", 0, -1)
    grids = []
    for item in raw_items:
        try:
            parsed = json.loads(item)
        except (TypeError, ValueError):
            continue
        if not isinstance(parsed, list):
            continue
        row = []
        for value in parsed:
            row.append(float(value))
        grids.append(row)
    return grids


def raise_latest_average_sample(active_devices: int) -> None:
    """
    Acik 20 sn kovasinin ham sayimini yalniz yukari ceker.
    Uc node arka arkaya POST edince sayim buyur. Ayni kovadaki sonraki
    kismi sayim (yeni turun ilk karti) o tepeyi silmesin. Kilit tepede kalsin.
    Liste bossa dokunma.
    """

    client = get_redis()
    if client.llen("avg:samples") == 0:
        return
    current = client.lindex("avg:samples", 0)
    stored = int(current) if current is not None else 0
    incoming = int(active_devices)
    if incoming > stored:
        client.lset("avg:samples", 0, str(incoming))


def history_bucket_due(now_ms: int, nodes_online: int) -> bool:
    """
    Bu cagri yeni bir 20 sn gecmis kovasi acacak mi.
    True ise onceki kova kapanmis sayilir: kilit o oturmus ham sayima bakar.
    Node yokken False. Acik kova icindeki ikinci POST False doner.
    """

    if nodes_online <= 0:
        return False
    client = get_redis()
    last_raw = client.get("history:last_ms")
    if last_raw is None:
        return True
    elapsed = now_ms - int(last_raw)
    return elapsed >= settings.history_interval_ms


def load_stable() -> tuple[int | None, int | None, int, int]:
    """
    Kilitli cihaz sayisinin durumu.
    Donus: held (yayindaki tam sayi), pending (bekleyen yeni tam sayi),
    hits (pending kac kova ust uste geldi), ticks (kapanmis kova sayisi).
    Bellek Redis surec durunca bunu da siler; acilista isinma bastan baslar.
    """

    client = get_redis()
    data = client.hgetall("stable:count")
    if not data:
        return None, None, 0, 0

    def _optional(key: str) -> int | None:
        raw = data.get(key)
        if raw is None or raw == "":
            return None
        return int(raw)

    hits_raw = data.get("hits")
    ticks_raw = data.get("ticks")
    hits = int(hits_raw) if hits_raw not in (None, "") else 0
    ticks = int(ticks_raw) if ticks_raw not in (None, "") else 0
    return _optional("held"), _optional("pending"), hits, ticks


def save_stable(held: int | None, pending: int | None, hits: int, ticks: int) -> None:
    """
    Kilit durumunu yaz. None alanlar bos string olur ki sonraki okuma None sansin.
    """

    client = get_redis()
    held_text = "" if held is None else str(int(held))
    pending_text = "" if pending is None else str(int(pending))
    client.hset(
        "stable:count",
        mapping={
            "held": held_text,
            "pending": pending_text,
            "hits": str(int(hits)),
            "ticks": str(int(ticks)),
        },
    )


def latest_average_sample() -> int | None:
    """
    Acik 20 sn kovasinin tepesi (cihaz). Kova hic acilmadiysa None.
    Dara, kova kapanirken bu tepeyi alir. Turun ilk kartinin kismi sayimi degil.
    """

    client = get_redis()
    if client.llen("avg:samples") == 0:
        return None
    current = client.lindex("avg:samples", 0)
    if current is None or current == "":
        return None
    return int(current)


def push_dara_sample(active_devices: int) -> None:
    """
    Kapanmis kovanin tepesini 5 dk taban listesinin basina koy.
    Yalniz en az bir node cevrimiciyken cagrilir; yoksa acilis 0'lari darayi ezer.
    Liste dara_floor_samples kadar kalir (15 kova, yaklasik 5 dk).
    """

    client = get_redis()
    client.lpush("dara:samples", str(int(active_devices)))
    # LTRIM 0 .. max-1: en yeni 5 dk kalir. Eski dolu saat listeden duser.
    last_index = settings.dara_floor_samples - 1
    if last_index < 0:
        last_index = 0
    client.ltrim("dara:samples", 0, last_index)


def append_history_if_due(
    now_ms: int,
    headcount: int,
    active_devices: float,
    nodes_online: int,
) -> str:
    """
    Grafik noktasi en fazla 20 sn'de bir YENI satir.
    Ayni kova icindeki yeni sayim satiri gunceller: panel 10 sn'de bir
    gecmisi bastan ceker, eski sifiri geri getirmesin.
    Hicbir node yokken yazma: bos sunucu grafigi duz sifira bogmasin.
    Donus: "insert" yeni satir, "update" acik kova, "skip" node yok.
    Dara ornegi kova kapanirken, ortalama ornegi bu kovanin tepesinde tutulur.
    """

    if nodes_online <= 0:
        return "skip"

    client = get_redis()
    last_raw = client.get("history:last_ms")
    if last_raw is not None:
        elapsed = now_ms - int(last_raw)
        if elapsed < settings.history_interval_ms:
            # Acik 20 sn kovasini guncelle. t degismez, sayim degisir.
            conn = _connect_db()
            try:
                _exec(conn, 
                    """
                    UPDATE history
                    SET headcount = ?, active_devices = ?
                    WHERE id = (SELECT id FROM history ORDER BY id DESC LIMIT 1)
                    """,
                    (int(headcount), float(active_devices)),
                )
                conn.commit()
            finally:
                conn.close()
            return "update"

    conn = _connect_db()
    try:
        _exec(conn, 
            "INSERT INTO history (t_ms, headcount, active_devices) VALUES (?, ?, ?)",
            (now_ms, int(headcount), float(active_devices)),
        )
        # 7 gunden eski noktalari at. history_keep_ms kadar satir kalir.
        cutoff = now_ms - settings.history_keep_ms
        _exec(conn, "DELETE FROM history WHERE t_ms < ?", (cutoff,))
        conn.commit()
    finally:
        conn.close()

    client.set("history:last_ms", str(now_ms))
    return "insert"


def load_history(hours: int, now_ms: int) -> list[dict]:
    """
    Son `hours` saatlik noktalar, eskiden yeniye.
    t alani ISO. MAC yok.
    """

    cutoff = now_ms - (hours * 60 * 60 * 1000)
    conn = _connect_db()
    try:
        rows = _exec(conn, 
            """
            SELECT t_ms, headcount, active_devices
            FROM history
            WHERE t_ms >= ?
            ORDER BY t_ms ASC
            """,
            (cutoff,),
        ).fetchall()
    finally:
        conn.close()

    points = []
    for t_ms, headcount, active_devices in rows:
        points.append(
            {
                "t": iso_from_ms(int(t_ms)),
                "headcount": int(headcount),
                "active_devices": float(active_devices),
            }
        )
    return points


def add_label(active_devices: int, people: int, created_at: str) -> None:
    """
    Savunma etiketi: o anki filtrelenmis cihaz sayisi + sayilan kisi.
    Ham adres tutulmaz.
    """

    conn = _connect_db()
    try:
        _exec(conn, 
            "INSERT INTO labels (active_devices, people, created_at) VALUES (?, ?, ?)",
            (int(active_devices), int(people), created_at),
        )
        conn.commit()
    finally:
        conn.close()


def load_labels() -> list[tuple[int, int]]:
    """Tum etiketler: (active_devices, people). Az satir; her tahminde okunur."""

    conn = _connect_db()
    try:
        rows = _exec(conn, 
            "SELECT active_devices, people FROM labels ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()

    labels = []
    for devices, people in rows:
        labels.append((int(devices), int(people)))
    return labels


def load_background() -> tuple[float, int] | None:
    """
    Tutulan dara ve son yukselme zamani. Kayit yoksa None; cagiran 1.6 kullanir.
    Donus: (offset cihaz, raised_at_ms unix milisaniye).
    """

    conn = _connect_db()
    try:
        row = _exec(
            conn,
            "SELECT device_offset, raised_at_ms FROM background_offset WHERE id = 1",
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return float(row[0]), int(row[1])


def save_background(offset: float, raised_at_ms: int) -> None:
    """
    Tutulan darayi tek satirda saklar. Varsa gunceller, yoksa id=1 ile yazar.
    offset: cihaz cinsinden bos oda tabani. raised_at_ms: son yukselmenin zamani.
    """

    conn = _connect_db()
    try:
        existing = _exec(conn, "SELECT id FROM background_offset WHERE id = 1").fetchone()
        if existing is None:
            _exec(
                conn,
                "INSERT INTO background_offset (id, device_offset, raised_at_ms) VALUES (1, ?, ?)",
                (float(offset), int(raised_at_ms)),
            )
        else:
            _exec(
                conn,
                "UPDATE background_offset SET device_offset = ?, raised_at_ms = ? WHERE id = 1",
                (float(offset), int(raised_at_ms)),
            )
        conn.commit()
    finally:
        conn.close()


def background_is_hand() -> bool:
    """
    Dara elle kilitli mi.
    True ise yayinlanan sayi kayitli cihaz adedidir. Sessiz taban onu degistirmez.
    Kayit yoksa False: otomatik taban kullanilir.
    """

    conn = _connect_db()
    try:
        row = _exec(
            conn,
            "SELECT pinned FROM background_hand WHERE id = 1",
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return False
    return int(row[0]) == 1


def set_background_hand(pinned: bool) -> None:
    """
    Elle dara kilidini yazar.
    pinned True: panelden girilen sayi durur. False: 5 dk tabani yine devreye girer.
    """

    flag = 1 if pinned else 0
    conn = _connect_db()
    try:
        existing = _exec(conn, "SELECT id FROM background_hand WHERE id = 1").fetchone()
        if existing is None:
            _exec(
                conn,
                "INSERT INTO background_hand (id, pinned) VALUES (1, ?)",
                (flag,),
            )
        else:
            _exec(
                conn,
                "UPDATE background_hand SET pinned = ? WHERE id = 1",
                (flag,),
            )
        conn.commit()
    finally:
        conn.close()


def load_taught_line() -> tuple[float, float] | None:
    """
    Kaydedilmis egim ve kayma. Ders hic yoksa None; cagiran varsayilani kullanir.
    """

    conn = _connect_db()
    try:
        row = _exec(
            conn,
            "SELECT slope, intercept FROM taught_line WHERE id = 1",
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return float(row[0]), float(row[1])


def save_taught_line(slope: float, intercept: float) -> None:
    """
    Ogretim sonrasi egim ve kaymayi tek satirda tutar.
    Varsa gunceller, yoksa id=1 ile yazar.
    """

    conn = _connect_db()
    try:
        existing = _exec(conn, "SELECT id FROM taught_line WHERE id = 1").fetchone()
        if existing is None:
            _exec(
                conn,
                "INSERT INTO taught_line (id, slope, intercept) VALUES (1, ?, ?)",
                (float(slope), float(intercept)),
            )
        else:
            _exec(
                conn,
                "UPDATE taught_line SET slope = ?, intercept = ? WHERE id = 1",
                (float(slope), float(intercept)),
            )
        conn.commit()
    finally:
        conn.close()


def clear_taught_line() -> None:
    """Ogretim cizgisini siler. Sonraki tahmin varsayilan egim ve kaymayi kullanir."""

    conn = _connect_db()
    try:
        _exec(conn, "DELETE FROM taught_line")
        conn.commit()
    finally:
        conn.close()


def clear_labels() -> None:
    """
    Ogretim derslerini siler.
    Uc kayit kalkinca dogru tekrar varsayilan egim ve kaymaya doner.
    Gecmis grafik satirlari durur.
    """

    conn = _connect_db()
    try:
        _exec(conn, "DELETE FROM labels")
        conn.commit()
    finally:
        conn.close()


def label_count() -> int:
    """Kac etiket var. 3'ten once varsayilan dogru durur."""

    conn = _connect_db()
    try:
        row = _exec(conn, "SELECT COUNT(*) FROM labels").fetchone()
    finally:
        conn.close()
    if row is None:
        return 0
    return int(row[0])
