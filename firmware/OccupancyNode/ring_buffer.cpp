/*
 * ring_buffer.cpp
 * ---------------
 * Static ring buffer ekleme / bosaltma islemleri.
 * Kritik: ISR veya callback icinden cagrilabilir; kilit yok (tek uretici varsayimi).
 * Wi-Fi promiscuous callback ve BLE callback ayri zaman dilimlerinde calisir
 * (tek radyo time-slice), bu yuzden paylasimli kilit gerekmez.
 */

#include "ring_buffer.h"

/* wifi_ring_init: head/count sifirlanir; eski veri okunmaz hale gelir. */
void wifi_ring_init(WifiRing *ring) {
  // Adim 1: Yazma basini sifirla.
  ring->head = 0;
  // Adim 2: Dolu sayacini sifirla (tampon bos kabul edilir).
  ring->count = 0;
}

/*
 * wifi_ring_push
 * Adimlar:
 *  1) head konumuna yeni kaydi kopyala
 *  2) head'i bir ilerlet (mod CAPACITY)
 *  3) count CAPACITY'ye ulasmadiysa artir; ulastiysa overwrite (count ayni kalir)
 */
void wifi_ring_push(WifiRing *ring, const WifiSighting *sighting) {
  // Ayni MAC zaten halkadaysa yeni slot acma. 12 sn probe ayni telefonda
  // tekrarlar; kapasite dolunca sessiz cihaz ezilmesin. Daha guclu RSSI kalsin.
  uint16_t seen = ring->count;
  uint16_t start = 0;
  if (seen == WIFI_RING_CAPACITY) {
    start = ring->head;
  }
  for (uint16_t i = 0; i < seen; i++) {
    uint16_t idx = (uint16_t)((start + i) % WIFI_RING_CAPACITY);
    if (strncmp(ring->items[idx].mac, sighting->mac, MAC_STR_LEN) == 0) {
      if (sighting->rssi > ring->items[idx].rssi) {
        ring->items[idx].rssi = sighting->rssi;
        ring->items[idx].channel = sighting->channel;
        ring->items[idx].seen_at_ms = sighting->seen_at_ms;
      }
      return;
    }
  }

  // Adim 1: Yeni gozlemi head indeksine yaz.
  ring->items[ring->head] = *sighting;

  // Adim 2: Halka indeksini dondur (CAPACITY asinca 0'a don).
  ring->head = (uint16_t)((ring->head + 1) % WIFI_RING_CAPACITY);

  // Adim 3: Kapasite dolmadiysa count artar; dolduysa en eski kayit ezilmistir.
  if (ring->count < WIFI_RING_CAPACITY) {
    ring->count = (uint16_t)(ring->count + 1);
  }
}

/*
 * wifi_ring_copy_all
 * Upload oncesi gozlemleri sirali diziye kopyalar; halka yerinde kalir.
 * Basarili HTTP sonrasi cagiran taraf wifi_ring_init ile temizler.
 */
uint16_t wifi_ring_copy_all(const WifiRing *ring, WifiSighting *out, uint16_t max_out) {
  // Adim 1: Kopyalanacak eleman sayisini sinirla.
  uint16_t n = ring->count;
  if (n > max_out) {
    n = max_out;
  }

  // Adim 2: En eski elemanin indeksi.
  uint16_t start = 0;
  if (ring->count == WIFI_RING_CAPACITY) {
    // Tam doluyken en eski = head (bir sonraki yazilacak yer ayni zamanda en eski).
    start = ring->head;
  } else {
    // Kismen doluyken push 0'dan doldurdugu icin start = 0.
    start = 0;
  }

  // Adim 3: n elemani out[] dizisine kopyala (halka bozulmaz).
  for (uint16_t i = 0; i < n; i++) {
    uint16_t idx = (uint16_t)((start + i) % WIFI_RING_CAPACITY);
    out[i] = ring->items[idx];
  }

  return n;
}

/* ble_ring_init: BLE tamponunu bosaltir. */
void ble_ring_init(BleRing *ring) {
  ring->head = 0;
  ring->count = 0;
}

/* ble_ring_push: Wi-Fi ile ayni overwrite-oldest mantigi. */
void ble_ring_push(BleRing *ring, const BleSighting *sighting) {
  // Ayni MAC tek slot. NimBLE ayni reklamı 5 sn icinde yuzlerce kez verir;
  // 64 kayit dolunca baska telefonlar dusuyordu ve 2/3 oy eksik kaliyordu.
  // Daha guclu RSSI (daha az negatif) kazanir.
  uint16_t seen = ring->count;
  uint16_t start = 0;
  if (seen == BLE_RING_CAPACITY) {
    start = ring->head;
  }
  for (uint16_t i = 0; i < seen; i++) {
    uint16_t idx = (uint16_t)((start + i) % BLE_RING_CAPACITY);
    if (strncmp(ring->items[idx].mac, sighting->mac, MAC_STR_LEN) == 0) {
      if (sighting->rssi > ring->items[idx].rssi) {
        ring->items[idx].rssi = sighting->rssi;
        ring->items[idx].seen_at_ms = sighting->seen_at_ms;
      }
      return;
    }
  }

  ring->items[ring->head] = *sighting;
  ring->head = (uint16_t)((ring->head + 1) % BLE_RING_CAPACITY);
  if (ring->count < BLE_RING_CAPACITY) {
    ring->count = (uint16_t)(ring->count + 1);
  }
}

/* ble_ring_copy_all: BLE kayitlarini FIFO sirasiyla kopyalar; halkayi silmez. */
uint16_t ble_ring_copy_all(const BleRing *ring, BleSighting *out, uint16_t max_out) {
  uint16_t n = ring->count;
  if (n > max_out) {
    n = max_out;
  }

  uint16_t start = 0;
  if (ring->count == BLE_RING_CAPACITY) {
    start = ring->head;
  } else {
    start = 0;
  }

  for (uint16_t i = 0; i < n; i++) {
    uint16_t idx = (uint16_t)((start + i) % BLE_RING_CAPACITY);
    out[i] = ring->items[idx];
  }

  return n;
}
