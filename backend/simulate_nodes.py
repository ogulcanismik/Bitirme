"""
simulate_nodes.py
-----------------
Uc sahte ESP32. Donanim yokken paneli Live moda almak icin.

Ortak MAC'ler 2/3 RSSI oyunu gecer (iceride).
Tek node'un gordugu MAC koridordur (filtered).
Uc node'da da zayif RSSI esigin altinda kalir (filtered).

Calistirma (backend/ klasorunden, API ayaktayken):
  python simulate_nodes.py --once
  python simulate_nodes.py
"""

import argparse
import json
import time
import urllib.error
import urllib.request

# INSIDE_WIFI: uc node da guclu duyar. Oy 3/3, iceride.
INSIDE_WIFI = "DE:AD:BE:EF:00:01"

# INSIDE_BLE: ayni telefonun BLE kimligi. Wi-Fi'den ayri cihaz; dogru bunu yutar.
INSIDE_BLE = "B0:00:00:00:00:0B"

# PASSERBY: yalniz 1. node, guclu sinyal. Tek oy, oda disi.
PASSERBY = "11:22:33:44:55:66"

# WEAK: uc node da duyar ama -86 dBm < -70 esik. Oy yok, filtered.
WEAK = "CA:FE:BA:BE:00:02"


def wifi_row(mac: str, rssi: int) -> dict:
    """Firmware wifi elemani. rssi dBm. seen_at_ms kullanilmaz (sunucu saati sayar)."""

    return {"mac": mac, "rssi": rssi, "channel": 6, "seen_at_ms": 0}


def ble_row(mac: str, rssi: int) -> dict:
    """Firmware ble elemani. Kanal alani yok."""

    return {"mac": mac, "rssi": rssi, "seen_at_ms": 0}


def post_json(url: str, payload: dict) -> int:
    """HTTP POST. Donus: status kodu. 2xx kartin basari saydigi aralik."""

    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        response.read()
        return int(response.status)


def current_url(ingest_url: str) -> str:
    """Ingest adresinden GET /occupancy/current uret."""

    if ingest_url.endswith("/ingest"):
        base = ingest_url[: -len("/ingest")]
    else:
        base = ingest_url.rstrip("/")
    return base + "/occupancy/current"


def one_round(ingest_url: str) -> None:
    """
    Uc node birer batch yollar.
    Node 1: icerideki wifi + koridor + zayif + icerideki ble.
    Node 2: icerideki wifi + zayif + icerideki ble (koridoru duymaz).
    Node 3: icerideki wifi + zayif (ble yok).
    """

    batches = [
        {
            "node_id": 1,
            "sent_at_ms": 1000,
            "wifi": [
                wifi_row(INSIDE_WIFI, -58),
                wifi_row(PASSERBY, -48),
                wifi_row(WEAK, -86),
            ],
            "ble": [ble_row(INSIDE_BLE, -64)],
        },
        {
            "node_id": 2,
            "sent_at_ms": 1100,
            "wifi": [
                wifi_row(INSIDE_WIFI, -61),
                wifi_row(WEAK, -88),
            ],
            "ble": [ble_row(INSIDE_BLE, -67)],
        },
        {
            "node_id": 3,
            "sent_at_ms": 1200,
            "wifi": [
                wifi_row(INSIDE_WIFI, -63),
                wifi_row(WEAK, -85),
            ],
            "ble": [],
        },
    ]

    for batch in batches:
        status = post_json(ingest_url, batch)
        print("node", batch["node_id"], "status", status)

    # Tur sonu kamu sayimi. MAC bu cevapta olmamali.
    with urllib.request.urlopen(current_url(ingest_url), timeout=5) as response:
        body = json.loads(response.read().decode("utf-8"))
    print(
        "active_devices",
        body.get("active_devices"),
        "filtered_out",
        body.get("filtered_out"),
        "headcount",
        body.get("headcount"),
    )


def main() -> None:
    """Argumanlari oku. --once tek tur; yoksa 5 sn'de bir (TTL 90 sn dolmasin)."""

    parser = argparse.ArgumentParser(description="Uc sahte occupancy node")
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000/ingest",
        help="POST /ingest adresi",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Tek tur gonder ve cik",
    )
    args = parser.parse_args()

    if args.once:
        one_round(args.url)
        return

    while True:
        try:
            one_round(args.url)
        except urllib.error.URLError as exc:
            print("API ulasilamadi:", exc.reason)
        time.sleep(5)


if __name__ == "__main__":
    main()
