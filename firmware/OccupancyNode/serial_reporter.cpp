/*
 * serial_reporter.cpp
 * -------------------
 * Batch'i Serial Monitor'a doker (115200 baud).
 * Amac: FastAPI hazir olmadan sniff/BLE dogrulamak ve savunu demosu yapmak.
 */

#include "serial_reporter.h"

#include <Arduino.h>
#include "config.h"
#include "wifi_config.h"

// g_wifi_batch: Rapor aninda Wi-Fi kopyasi (static; malloc yok).
static WifiSighting g_wifi_batch[WIFI_RING_CAPACITY];

// g_ble_batch: Rapor aninda BLE kopyasi (static; malloc yok).
static BleSighting g_ble_batch[BLE_RING_CAPACITY];

/*
 * print_wifi_table
 * Her Wi-Fi gozlemini tek satirda gosterir: index, MAC, RSSI(dBm), kanal, zaman(ms).
 */
static void print_wifi_table(uint16_t n) {
  Serial.println(F("--- Wi-Fi probe sightings ---"));
  Serial.println(F("idx | mac               | rssi | ch | seen_at_ms"));

  for (uint16_t i = 0; i < n; i++) {
    Serial.print(i);
    Serial.print(F("   | "));
    Serial.print(g_wifi_batch[i].mac);
    Serial.print(F(" | "));
    Serial.print((int)g_wifi_batch[i].rssi);
    Serial.print(F("  | "));
    Serial.print((unsigned)g_wifi_batch[i].channel);
    Serial.print(F("  | "));
    Serial.println((unsigned long)g_wifi_batch[i].seen_at_ms);
  }

  if (n == 0) {
    Serial.println(F("(none)"));
  }
}

/*
 * print_ble_table
 * Her BLE gozlemini tek satirda gosterir: index, MAC, RSSI(dBm), zaman(ms).
 */
static void print_ble_table(uint16_t n) {
  Serial.println(F("--- BLE advertisement sightings ---"));
  Serial.println(F("idx | mac               | rssi | seen_at_ms"));

  for (uint16_t i = 0; i < n; i++) {
    Serial.print(i);
    Serial.print(F("   | "));
    Serial.print(g_ble_batch[i].mac);
    Serial.print(F(" | "));
    Serial.print((int)g_ble_batch[i].rssi);
    Serial.print(F("  | "));
    Serial.println((unsigned long)g_ble_batch[i].seen_at_ms);
  }

  if (n == 0) {
    Serial.println(F("(none)"));
  }
}

/*
 * print_json_preview
 * Ileride /ingest'e gidecek JSON'a benzer bir onizleme (okunabilirlik icin).
 * Not: Tam kacis/escape yok; sadece Serial demo icin yeterli.
 */
static void print_json_preview(uint16_t wifi_n, uint16_t ble_n) {
  Serial.println(F("--- JSON preview (future /ingest body) ---"));
  Serial.print(F("{\"node_id\":"));
  Serial.print(wifi_config_node_id());
  Serial.print(F(",\"sent_at_ms\":"));
  Serial.print((unsigned long)millis());
  Serial.print(F(",\"wifi\":["));

  // Wi-Fi dizisi
  for (uint16_t i = 0; i < wifi_n; i++) {
    if (i > 0) {
      Serial.print(',');
    }
    Serial.print(F("{\"mac\":\""));
    Serial.print(g_wifi_batch[i].mac);
    Serial.print(F("\",\"rssi\":"));
    Serial.print((int)g_wifi_batch[i].rssi);
    Serial.print(F(",\"channel\":"));
    Serial.print((unsigned)g_wifi_batch[i].channel);
    Serial.print(F(",\"seen_at_ms\":"));
    Serial.print((unsigned long)g_wifi_batch[i].seen_at_ms);
    Serial.print('}');
  }

  Serial.print(F("],\"ble\":["));

  // BLE dizisi
  for (uint16_t i = 0; i < ble_n; i++) {
    if (i > 0) {
      Serial.print(',');
    }
    Serial.print(F("{\"mac\":\""));
    Serial.print(g_ble_batch[i].mac);
    Serial.print(F("\",\"rssi\":"));
    Serial.print((int)g_ble_batch[i].rssi);
    Serial.print(F(",\"seen_at_ms\":"));
    Serial.print((unsigned long)g_ble_batch[i].seen_at_ms);
    Serial.print('}');
  }

  Serial.println(F("]}"));
}

/* serial_report_batch: Kopyala -> yazdir -> halkalari temizle. */
void serial_report_batch(WifiRing *wifi_ring, BleRing *ble_ring) {
  // Adim 1: Halkalardan snapshot al (sonra temizleyecegiz).
  uint16_t wifi_n = wifi_ring_copy_all(wifi_ring, g_wifi_batch, WIFI_RING_CAPACITY);
  uint16_t ble_n = ble_ring_copy_all(ble_ring, g_ble_batch, BLE_RING_CAPACITY);

  // Adim 2: Ozet baslik (node + sayaclar).
  Serial.println(F("========== SERIAL BATCH REPORT =========="));
  Serial.print(F("node_id="));
  Serial.print(wifi_config_node_id());
  Serial.print(F("  wifi_count="));
  Serial.print(wifi_n);
  Serial.print(F("  ble_count="));
  Serial.println(ble_n);

  // Adim 3: Tablo + JSON onizleme.
  print_wifi_table(wifi_n);
  print_ble_table(ble_n);
  print_json_preview(wifi_n, ble_n);
  Serial.println(F("========================================="));

  // Adim 4: Serial sink her zaman basarili sayilir -> halkayi bosalt.
  wifi_ring_init(wifi_ring);
  ble_ring_init(ble_ring);
}
