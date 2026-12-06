/*
 * config.h
 * ---------
 * Merkezi ayar dosyasi / central configuration for one ESP32-WROOM-32D node.
 *
 * Wi-Fi SSID/sifre tercihen SoftAP dashboard ile NVS'e yazilir:
 *   AP: OccupancyNode-Setup / occupancy  ->  http://192.168.4.1
 * secrets.h varsa ilk seferde seed olarak kullanilir; dashboard ustune yazar.
 * NODE_ID derleme varsayilanidir; dashboard'dan 1..3 secilince NVS onceliklidir.
 */

#ifndef OCCUPANCY_CONFIG_H
#define OCCUPANCY_CONFIG_H

//CHANGE EVERY TİME
#ifndef NODE_ID
#define NODE_ID 2
#endif

// secrets.h: Wi-Fi adi ve sifre. Repoya girmez.
#if __has_include("secrets.h")
#include "secrets.h"
#endif

/*
 * USE_SERIAL_OUTPUT
 * 0 = STA baglanip FastAPI'ye HTTP POST (http_uploader).
 * 1 = Sunucu yokken batch'i Serial Monitor'a yaz.
 */
#ifndef USE_SERIAL_OUTPUT
#define USE_SERIAL_OUTPUT 0
#endif

// WIFI_SSID: Yerel erisim noktasi adi (sniff sonrasi HTTP POST icin STA baglantisi).
#ifndef WIFI_SSID
#define WIFI_SSID "YOUR_WIFI_SSID"
#endif

// WIFI_PASSWORD: Yerel erisim noktasi sifresi.
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#endif

#ifndef SERVER_INGEST_URL
#define SERVER_INGEST_URL "https://winter-sunrise-5707.fly.dev/ingest"
#endif

// WIFI_SNIFF_DURATION_MS: Probe request dinleme suresi (milisaniye).
// Biraz uzun: bagli telefonlar seyrek probe gonderir.
#define WIFI_SNIFF_DURATION_MS 12000

// BLE_SCAN_DURATION_MS: BLE GAP passive scan suresi (milisaniye).
#define BLE_SCAN_DURATION_MS 5000

// CHANNEL_DWELL_MS: Her Wi-Fi kanalinda kalma suresi (milisaniye).
#define CHANNEL_DWELL_MS 500

// WIFI_CHANNEL_MIN / MAX: 2.4 GHz kanal araligi (Turkiye/EU tipik: 1..13).
#define WIFI_CHANNEL_MIN 1
#define WIFI_CHANNEL_MAX 13

// WIFI_RING_CAPACITY: Wi-Fi gozlem halka tamponu kapasitesi (kayit sayisi).
#define WIFI_RING_CAPACITY 64

// BLE_RING_CAPACITY: BLE gozlem halka tamponu kapasitesi (kayit sayisi).
#define BLE_RING_CAPACITY 64

// MAC_STR_LEN: "AA:BB:CC:DD:EE:FF" + null terminator icin byte boyutu.
#define MAC_STR_LEN 18

// JSON_BODY_MAX: HTTP POST govdesi (byte). 64 Wi-Fi + 64 BLE kaydi ~9 KB;
// 4096 dolunca build_json susuyor ve kart bir daha POST atamadan offline kaliyor.
#define JSON_BODY_MAX 12288

// WIFI_CONNECT_TIMEOUT_MS: STA baglantisi icin maksimum bekleme (milisaniye).
#define WIFI_CONNECT_TIMEOUT_MS 15000

//FOR RESTART WHEN ITS JAMMED (DONT KNOW WHY) 
#define UPLOAD_FAILS_FOR_RESTART 3

// HTTP_TIMEOUT_MS: HTTP/HTTPS (TLS handshake dahil) zaman asimi (milisaniye).
#define HTTP_TIMEOUT_MS 20000

// SERIAL_BAUD: Seri port hizi (debug loglari icin).
#define SERIAL_BAUD 115200

#endif /* OCCUPANCY_CONFIG_H */
