/*
 * http_uploader.h
 * ---------------
 * Halka tampondaki gozlemleri tek bir JSON batch haline getirip FastAPI'ye POST eder.
 *
 * Privacy notu: MAC'ler yerel backend'e gider; public internet'e acilmaz (tasarim geregi).
 * Consensus ve Redis TTL dedup sunucu tarafinda yapilir.
 */

#ifndef OCCUPANCY_HTTP_UPLOADER_H
#define OCCUPANCY_HTTP_UPLOADER_H

#include "ring_buffer.h"

/*
 * http_upload_batch
 * Wi-Fi STA baglan -> JSON olustur -> POST /ingest -> halkalari bosalt (basariysa).
 * Donus: true = HTTP 2xx, false = baglanti/HTTP hatasi.
 */
bool http_upload_batch(WifiRing *wifi_ring, BleRing *ble_ring);

#endif /* OCCUPANCY_HTTP_UPLOADER_H */
