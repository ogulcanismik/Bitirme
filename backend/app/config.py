"""
config.py
---------
Esikler ve adresler. Firmware ve panel bu sayilara bagli:
  - 3 node, en az 2 oy
  - RSSI esigi dBm
  - panel demo dogrusu (slope 0.68, intercept 0.2, dara 1.6)
"""

import os
from pathlib import Path


def load_env_file() -> None:
    """
    backend/.env varsa oku. uvicorn --env-file gerekmez.
    Kabukta zaten duran degiskenin uzerine yazma.
    """

    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


# .env, Settings okunmadan once ortama girer.
load_env_file()


class Settings:
    """Ortam degiskenleri. Eksik olanlar yerel demo varsayilanina duser."""

    def __init__(self) -> None:
        # backend_dir: app/ klasorunun bir ustu. SQLite yolu buradan cozulur.
        backend_dir = Path(__file__).resolve().parent.parent

        # redis_url: kayan pencere ve node son gorulme. Birim: redis URI.
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

        # rssi_threshold_dbm: bu deger ve ustu "odanin icinde" oyu (dBm).
        # Daha zayif sinyal koridor / kapi disi sayilir.
        self.rssi_threshold_dbm = int(os.getenv("RSSI_THRESHOLD_DBM", "-70"))

        # rssi_release_dbm: icerdeki cihaz bu degerin altina inene kadar icerde kalir (dBm).
        # -70 ile -82 arasi cep veya ekran titremesidir; hemen sayidan dusmesin.
        self.rssi_release_dbm = int(os.getenv("RSSI_RELEASE_DBM", "-82"))

        # consensus_window_sec: gozlem anahtarinin omru (saniye).
        # Bir node turu ~20 sn; 90 sn uc kartin ayni cihazi bildirmesine yeter.
        self.consensus_window_sec = int(os.getenv("CONSENSUS_WINDOW_SEC", "90"))

        # node_online_sec: son batch bu sureden yeniyse kart cevrimici (saniye).
        # Bir tur ~20-40 sn. Bir STA denemesi kacarsa aralik 60 sn'yi asar; kart yanlis offline gorunur.
        self.node_online_sec = int(os.getenv("NODE_ONLINE_SEC", "150"))

        # consensus_required: kac node ayni esigi gecmeli (2 / 3).
        self.consensus_required = 2

        # node_count: dagitik kart sayisi. Panel her zaman 3 yuva cizer.
        self.node_count = 3

        # Varsayilan dogru, etiket yokken paneldeki demo ile ayni:
        # headcount = round(slope * (cihaz - dara) + intercept)
        self.default_slope = 0.68
        self.default_intercept = 0.2
        self.default_zero_offset = 1.6

        # dara_floor_samples: kapanmis kova tepesi, son 5 dk (15 * 20 sn).
        # Bu listenin %10'u tabandir. Tek kacmis tarama tabani sifira cekmez.
        self.dara_floor_samples = 15

        # dara_rise_step: taban tutulan daradan yuksekse saatte en fazla bu kadar cihaz.
        # Dolu bir ders saati darayi kalabaliga tasimaz.
        self.dara_rise_step = 1.0

        # dara_rise_interval_ms: bir yukselme adimi (milisaniye). Bir saat.
        self.dara_rise_interval_ms = 60 * 60 * 1000

        # average_window: ortanca kac ham sayima bakar (adet).
        # Yeni satir ~20 sn'de bir; 9 ornek yaklasik 3 dk. Tek ziplama ortancayi oynatmaz.
        self.average_window = int(os.getenv("AVERAGE_WINDOW", "9"))

        # stable_lock_after: kac kapanmis kovadan sonra cihaz sayisi kilitlenir.
        # 1: ilk oturmus sayimdan sonra ekran anlik oyu takip etmez.
        self.stable_lock_after = 1

        # stable_confirm: kilitli sayi kac kova boyunca ayni yeni tam sayiyi gormeli.
        # 4 kova ~80 sn. Canli sayim artk level_window yuzdeligini kullanir.
        self.stable_confirm = 4

        # level_window: cihaz sayisi kac kova tepesine bakar (adet).
        # 18 kova * 20 sn yaklasik 6 dakika. Eski 30 kova dususu ~7 dk bekletiyordu.
        self.level_window = int(os.getenv("LEVEL_WINDOW", "18"))

        # level_percentile: siralanmis tepelerin hangi noktasi yayinlanir (0 ile 1).
        # 0.60: kalici yukselis ~3 dk, kalici dusus ~4 dk. Tek kova ikisini de oynatmaz.
        # Eski 0.75 dususu bilerek yavaslatiyordu; o bosluk burada kisaldi.
        self.level_percentile = float(os.getenv("LEVEL_PERCENTILE", "0.60"))

        # heat_rows, heat_cols: oda izgarasi (adet). 10x10, masa cozunurlugu degil.
        self.heat_rows = 10
        self.heat_cols = 10

        # heat_sigma: leke yayilimi, oda kenarinin orani (birimsiz).
        # 0.15 yaklasik bir-iki hucre. Eski 0.28 tum kareyi yesile boyuyordu.
        self.heat_sigma = 0.15

        # heat_window: harita kac kova ortalamasi (adet). 20 sn * 9 ~ 3 dk.
        # Cihaz sayisi 30 kova kalir. Harita yer degistirince daha cabuk oturur.
        self.heat_window = 9

        # heat_rssi_floor_dbm: leke agirliginin tabani (dBm).
        # Agirlik = rssi - floor. -95 ve alti (sifir veya negatif) yok sayilir.
        self.heat_rssi_floor_dbm = -95

        # node_positions: sanal ucgen. x ve y, kenari 1 olan karenin orani.
        # y=0 haritanin ust kenari. Zemin plani olculmez.
        # node 1 sol alt, node 2 sag alt, node 3 ust orta.
        self.node_positions = [
            {"id": 1, "x": 0.15, "y": 0.85},
            {"id": 2, "x": 0.85, "y": 0.85},
            {"id": 3, "x": 0.50, "y": 0.15},
        ]

        # history_interval_ms: grafik noktasi en sik bu aralikla yazilir (milisaniye).
        # Panel 20 sn'den sik kareleri zaten tek noktada birlestirir.
        self.history_interval_ms = 20000

        # history_keep_ms: bundan eski satirlar silinir (7 gun, milisaniye).
        self.history_keep_ms = 7 * 24 * 60 * 60 * 1000

        # sqlite_path: gecmis ve kalibrasyon etiketleri. Redis restart yemez.
        sqlite_env = os.getenv("SQLITE_PATH", "")
        if sqlite_env:
            sqlite_path = Path(sqlite_env)
            if not sqlite_path.is_absolute():
                sqlite_path = backend_dir / sqlite_path
            self.sqlite_path = sqlite_path
        else:
            self.sqlite_path = backend_dir / "data" / "occupancy.db"

        # database_url: bos ise SQLite. postgres:// ise gecmis ve ogretim etiketleri Postgres'te.
        # Fly secret olarak gelir; toml'a yazilmaz.
        self.database_url = os.getenv("DATABASE_URL", "").strip()

        # cors_origins: panel baska porttan (Live Server) veya file:// gelebilir.
        # 8000: API'nin kendisi. 5173: eski Vite. "null": dosyadan acilan sayfa.
        raw_origins = os.getenv(
            "CORS_ORIGINS",
            "http://localhost:8000,http://127.0.0.1:8000,"
            "http://localhost:5173,http://127.0.0.1:5173,null",
        )
        origins = []
        for item in raw_origins.split(","):
            cleaned = item.strip()
            if cleaned:
                origins.append(cleaned)
        self.cors_origins = origins


# settings: surec boyunca tek nesne. Testler alani monkeypatch eder.
settings = Settings()
