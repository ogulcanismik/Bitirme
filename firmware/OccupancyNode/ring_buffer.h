/*
 * ring_buffer.h
 * -------------
 * Sabit boyutlu halka tamponlar (static ring buffers).
 * malloc/new YOK: ESP32 heap fragmentation riskini onlemek icin tum bellek static.
 *
 * Ayni MAC yeni slot acmaz; daha guclu RSSI eskisinin ustune yazilir.
 * Yeni bir MAC gelince ve tampon doluysa en eski kayit ezilir.
 */

#ifndef OCCUPANCY_RING_BUFFER_H
#define OCCUPANCY_RING_BUFFER_H

#include <stdint.h>
#include <string.h>
#include "config.h"
#include "sighting.h"

/*
 * WifiRing
 * Wi-Fi probe gozlemleri icin fixed-capacity FIFO halka tampon.
 */
struct WifiRing {
  WifiSighting items[WIFI_RING_CAPACITY]; // items: Statik gozlem dizisi
  uint16_t head;                          // head: Sonraki yazma indeksi (0..CAPACITY-1)
  uint16_t count;                         // count: Dolu eleman sayisi (0..CAPACITY)
};

/*
 * BleRing
 * BLE advertisement gozlemleri icin fixed-capacity FIFO halka tampon.
 */
struct BleRing {
  BleSighting items[BLE_RING_CAPACITY]; // items: Statik gozlem dizisi
  uint16_t head;                        // head: Sonraki yazma indeksi
  uint16_t count;                       // count: Dolu eleman sayisi
};

/* wifi_ring_init: Wi-Fi halka tamponunu sifirlar (baslangic / upload sonrasi). */
void wifi_ring_init(WifiRing *ring);

/* wifi_ring_push: Yeni Wi-Fi gozlemi ekler; doluysa en eskiyi ezer. */
void wifi_ring_push(WifiRing *ring, const WifiSighting *sighting);

/* wifi_ring_copy_all: Kayitlari out[]'a kopyalar; halkayi SILMEZ (upload basarisiz olursa veri korunur). */
uint16_t wifi_ring_copy_all(const WifiRing *ring, WifiSighting *out, uint16_t max_out);

/* ble_ring_init: BLE halka tamponunu sifirlar. */
void ble_ring_init(BleRing *ring);

/* ble_ring_push: Yeni BLE gozlemi ekler; doluysa en eskiyi ezer. */
void ble_ring_push(BleRing *ring, const BleSighting *sighting);

/* ble_ring_copy_all: BLE kayitlarini kopyalar; halkayi SILMEZ. */
uint16_t ble_ring_copy_all(const BleRing *ring, BleSighting *out, uint16_t max_out);

#endif /* OCCUPANCY_RING_BUFFER_H */
