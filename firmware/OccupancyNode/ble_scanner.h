/*
 * ble_scanner.h
 * -------------
 * BLE GAP passive scanning via NimBLE-Arduino 2.x (sadece dinleme, baglanti yok).
 *
 * Bluedroid <BLEDevice.h> KULLANILMAZ — flash asimina yol acar (~1.6MB).
 * Kurulum: Library Manager -> "NimBLE-Arduino" (2.x: setScanCallbacks API)
 * Partition: Tools -> Partition Scheme -> Huge APP (3MB No OTA/1MB SPIFFS)
 *
 * ESP32-WROOM-32D'de Wi-Fi ile ayni radyoyu paylasir:
 *  wifi_sniffer_end() sonrasi calistirilmalidir.
 */

#ifndef OCCUPANCY_BLE_SCANNER_H
#define OCCUPANCY_BLE_SCANNER_H

#include "ring_buffer.h"

/* ble_scanner_begin: BLE yiginini baslatir ve hedef halkayi baglar. */
void ble_scanner_begin(BleRing *ring);

/* ble_scanner_run: BLE_SCAN_DURATION_MS boyunca passive scan yapar. */
void ble_scanner_run(void);

/* ble_scanner_end: Tarama ve BLE yiginini durdurur (sonra Wi-Fi STA upload). */
void ble_scanner_end(void);

#endif /* OCCUPANCY_BLE_SCANNER_H */
