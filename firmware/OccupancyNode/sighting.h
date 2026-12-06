/*
 * sighting.h
 * ----------
 * Tek bir RF gozlemini (Wi-Fi probe veya BLE advert) temsil eden yapilar.
 * Backend consensus ve Redis dedup icin MAC + RSSI + zaman damgasi gonderilir.
 */

#ifndef OCCUPANCY_SIGHTING_H
#define OCCUPANCY_SIGHTING_H

#include <stdint.h>
#include "config.h"

/*
 * WifiSighting
 * Bir cihazdan yakalanan 802.11 probe request ozeti.
 * Consensus: ayni MAC birden fazla node'da esik RSSI ile gorulurse "iceri" sayilir.
 */
struct WifiSighting {
  char mac[MAC_STR_LEN];   // mac: Cihaz MAC adresi, "AA:BB:..." metin formati
  int8_t rssi;             // rssi: Alinan sinyal gucu (dBm), daha yuksek = daha yakin
  uint8_t channel;         // channel: Gozlemin yapildigi 2.4 GHz kanal numarasi (1..13)
  uint32_t seen_at_ms;     // seen_at_ms: millis() zaman damgasi (boot'tan beri ms)
};

/*
 * BleSighting
 * BLE GAP advertisement / scan response ozeti (passive scan).
 * Wi-Fi randomize MAC etkisini tamamlamak icin ikinci RF kaynagi olarak kullanilir.
 */
struct BleSighting {
  char mac[MAC_STR_LEN];   // mac: BLE adres metni (public veya random)
  int8_t rssi;             // rssi: BLE sinyal gucu (dBm)
  uint32_t seen_at_ms;     // seen_at_ms: millis() zaman damgasi (boot'tan beri ms)
};

#endif /* OCCUPANCY_SIGHTING_H */
