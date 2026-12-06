/*
 * ble_scanner.cpp
 * ---------------
 * NimBLE-Arduino 2.x ile passive GAP taramasi.
 *
 * 2.x API notlari (1.x'ten farkli):
 *  - setScanCallbacks(NimBLEScanCallbacks*)  [eski: setAdvertisedDeviceCallbacks]
 *  - getResults(duration_ms) blocking tarama [eski: start(seconds) deger dondururdu]
 *  - onResult(const NimBLEAdvertisedDevice*)
 *
 * Arduino IDE: Library Manager -> "NimBLE-Arduino"
 * Partition: Tools -> Huge APP (3MB No OTA/1MB SPIFFS)
 */

#include "ble_scanner.h"

#include <Arduino.h>
#include <NimBLEDevice.h>

// g_ble_ring: Tarama callback'inin yazdigi hedef tampon.
static BleRing *g_ble_ring = NULL;

// g_scan: Aktif NimBLEScan nesnesi (begin/end arasinda yasam).
static NimBLEScan *g_scan = NULL;

/*
 * OccupancyBleCallbacks
 * NimBLE 2.x tarama olaylari. Passive: baglanti yok, sadece reklam dinleme.
 */
class OccupancyBleCallbacks : public NimBLEScanCallbacks {
 public:
  /*
   * onResult
   * Tam advertisement (ve varsa scan response) hazir olunca cagirilir.
   * Her sonuc halkaya MAC + RSSI olarak yazilir.
   */
  void onResult(const NimBLEAdvertisedDevice *advertisedDevice) override {
    // Adim 1: Guvenlik kontrolleri.
    if (g_ble_ring == NULL || advertisedDevice == NULL) {
      return;
    }

    // Adim 2: Adres string'ini al ve hex harflerini buyut.
    BleSighting sighting;
    std::string addr = advertisedDevice->getAddress().toString();
    for (size_t i = 0; i < addr.size(); i++) {
      if (addr[i] >= 'a' && addr[i] <= 'f') {
        addr[i] = (char)(addr[i] - 'a' + 'A');
      }
    }

    // Adim 3: Sabit C string'e kopyala.
    strncpy(sighting.mac, addr.c_str(), MAC_STR_LEN - 1);
    sighting.mac[MAC_STR_LEN - 1] = '\0';

    // Adim 4: RSSI (dBm) + zaman damgasi (ms).
    sighting.rssi = advertisedDevice->getRSSI();
    sighting.seen_at_ms = millis();

    // Adim 5: Static halkaya ekle.
    ble_ring_push(g_ble_ring, &sighting);
  }
};

// g_callbacks: Static callback nesnesi (heap new yok).
static OccupancyBleCallbacks g_callbacks;

/* ble_scanner_begin: NimBLE init + 2.x scan ayarlari. */
void ble_scanner_begin(BleRing *ring) {
  g_ble_ring = ring;

  // Adim 1: NimBLE yiginini baslat.
  NimBLEDevice::init("");

  // Adim 2: Scan nesnesi — callback + passive + duplicate rapor.
  g_scan = NimBLEDevice::getScan();
  // true: ayni MAC tekrar gelsin. Halka onu tek slota indirir, RSSI guncellenir.
  g_scan->setScanCallbacks(&g_callbacks, true);
  g_scan->setActiveScan(false);                 // passive: sadece dinle
  g_scan->setInterval(100);                     // scan interval (ms, NimBLE 2.x)
  g_scan->setWindow(99);                        // window <= interval
  g_scan->setMaxResults(0);                     // 0 = sonuclari kutuphanede tutma; sadece callback

  Serial.println(F("[ble] NimBLE 2.x scanner ready"));
}

/*
 * ble_scanner_run
 * Blocking tarama: BLE_SCAN_DURATION_MS milisaniye.
 * onResult sure boyunca halkayi doldurur.
 */
void ble_scanner_run(void) {
  if (g_scan == NULL) {
    Serial.println(F("[ble] scan object missing"));
    return;
  }

  // Adim 1: NimBLE 2.x getResults suresi MILISANIYE cinsinden.
  Serial.println(F("[ble] passive scan start"));
  g_scan->getResults(BLE_SCAN_DURATION_MS, false);

  // Adim 2: Kutuphane listesini temizle (bizim halka ayri).
  g_scan->clearResults();

  Serial.print(F("[ble] scan done, buffered="));
  Serial.println(g_ble_ring != NULL ? g_ble_ring->count : 0);
}

/* ble_scanner_end: Durdur + deinit; Wi-Fi fazina radyo birak. */
void ble_scanner_end(void) {
  if (g_scan != NULL) {
    g_scan->stop();
    g_scan->clearResults();
    g_scan = NULL;
  }

  // true: BLE kontrolcusunu birak; sonraki HTTPS STA baglantisi icin radyo serbest kalsin.
  NimBLEDevice::deinit(true);
  delay(500);

  Serial.println(F("[ble] scanner stopped"));
}
