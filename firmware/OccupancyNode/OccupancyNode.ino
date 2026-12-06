/*
 * OccupancyNode.ino
 * -----------------
 * Privacy-Preserving Indoor Occupancy — ESP32-WROOM-32D dugum firmware'i.
 *
 * Boot sirasi:
 *  1) NVS'den Wi-Fi / node / URL yukle
 *  2) SSID yoksa VEYA BOOT (GPIO0) basiliysa SoftAP dashboard ac
 *  3) Aksi halde: Wi-Fi sniff -> BLE scan -> Serial veya HTTP
 *
 * Dashboard:
 *  AP: OccupancyNode-Setup / occupancy
 *  URL: http://192.168.4.1
 *  Yeniden acmak: BOOT basili tut + RESET
 */

#include "config.h"
#include "wifi_config.h"
#include "config_portal.h"
#include "ring_buffer.h"
#include "wifi_sniffer.h"
#include "ble_scanner.h"

#if USE_SERIAL_OUTPUT
#include "serial_reporter.h"
#else
#include "http_uploader.h"
#endif

// g_wifi_ring: Wi-Fi probe gozlemleri icin static halka tampon.
static WifiRing g_wifi_ring;

// g_ble_ring: BLE advertisement gozlemleri icin static halka tampon.
static BleRing g_ble_ring;

// g_cycle: Kac tur tamamlandigini sayar (debug / Serial log).
static uint32_t g_cycle = 0;

// g_upload_fails: Ust uste basarisiz POST sayisi. Esik asilinca kart yeniden baslar.
static uint8_t g_upload_fails = 0;

/*
 * setup
 * Seri + NVS ayarlar + istege bagli SoftAP portal; sonra halka tamponlar.
 */
void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(500);

  Serial.println();
  Serial.println(F("=== OccupancyNode (ESP32-WROOM-32D) ==="));

  // Adim 1: Kayitli (veya secrets.h seed) ayarlari RAM'e al.
  wifi_config_load();

  // Adim 2: Portal gerekiyorsa sniff'e girme (blocking; Save sonrasi restart).
  if (config_portal_should_start()) {
    config_portal_run();
    // buraya gelinmez
  }

  Serial.print(F("NODE_ID="));
  Serial.println(wifi_config_node_id());
  Serial.print(F("SSID="));
  Serial.println(wifi_config_ssid());

#if USE_SERIAL_OUTPUT
  Serial.println(F("OUTPUT=Serial Monitor (no server)"));
#else
  Serial.print(F("OUTPUT=HTTP "));
  Serial.println(wifi_config_server_url());
#endif

  // Halka tamponlari bos baslat (static bellek; malloc yok).
  wifi_ring_init(&g_wifi_ring);
  ble_ring_init(&g_ble_ring);
}

/* loop: Wi-Fi sniff -> BLE scan -> Serial veya HTTP. */
void loop() {
  g_cycle++;
  Serial.println();
  Serial.print(F("---- cycle "));
  Serial.print(g_cycle);
  Serial.println(F(" ----"));

  // ========== phase 1: Wi-Fi probe sniff ==========
  wifi_sniffer_begin(&g_wifi_ring);
  wifi_sniffer_run();
  wifi_sniffer_end();

  // ========== phase 2: BLE GAP scan ==========
  ble_scanner_begin(&g_ble_ring);
  ble_scanner_run();
  ble_scanner_end();

  // ========== phase 3: output ==========
#if USE_SERIAL_OUTPUT
  serial_report_batch(&g_wifi_ring, &g_ble_ring);
#else
  bool uploaded = http_upload_batch(&g_wifi_ring, &g_ble_ring);
  if (uploaded) {
    g_upload_fails = 0;
    Serial.println(F("[main] upload OK"));
  } else {
    g_upload_fails++;
    Serial.print(F("[main] upload FAILED — rings kept, fails="));
    Serial.println(g_upload_fails);
    if (g_upload_fails >= UPLOAD_FAILS_FOR_RESTART) {
      Serial.println(F("[main] restarting"));
      delay(200);
      ESP.restart();
    }
  }
#endif
  delay(500);
}
