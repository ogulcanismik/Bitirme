/*
 * http_uploader.cpp
 * -----------------
 * Batch JSON -> FastAPI /ingest.
 *
 * Onemli: SERVER URL https:// ise WiFiClientSecure zorunlu.
 * Duz http.begin("https://...") TLS acmadan basarisiz olur (node "offline" gibi gorunur).
 */

#include "http_uploader.h"

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <string.h>
#include "config.h"
#include "wifi_config.h"
#include "wifi_sniffer.h"

// g_wifi_batch: Upload aninda Wi-Fi kopyasi.
static WifiSighting g_wifi_batch[WIFI_RING_CAPACITY];

// g_ble_batch: Upload aninda BLE kopyasi.
static BleSighting g_ble_batch[BLE_RING_CAPACITY];

// g_json_body: HTTP POST govdesi (static; malloc yok).
static char g_json_body[JSON_BODY_MAX];

/* append_str: C string ekle; tasarsa false. */
static bool append_str(char *dest, size_t capacity, size_t *used, const char *piece) {
  size_t piece_len = strlen(piece);
  if ((*used + piece_len + 1) > capacity) {
    return false;
  }
  memcpy(dest + *used, piece, piece_len);
  *used += piece_len;
  dest[*used] = '\0';
  return true;
}

/* build_json: /ingest govdesini static tampona yazar. */
static bool build_json(uint16_t wifi_n, uint16_t ble_n) {
  size_t used = 0;
  char num[32];

  g_json_body[0] = '\0';

  if (!append_str(g_json_body, JSON_BODY_MAX, &used, "{\"node_id\":")) return false;
  sprintf(num, "%d", wifi_config_node_id());
  if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;

  if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"sent_at_ms\":")) return false;
  sprintf(num, "%lu", (unsigned long)millis());
  if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;

  if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"wifi\":[")) return false;
  for (uint16_t i = 0; i < wifi_n; i++) {
    if (i > 0) {
      if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",")) return false;
    }
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "{\"mac\":\"")) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, g_wifi_batch[i].mac)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "\",\"rssi\":")) return false;
    sprintf(num, "%d", (int)g_wifi_batch[i].rssi);
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"channel\":")) return false;
    sprintf(num, "%u", (unsigned)g_wifi_batch[i].channel);
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"seen_at_ms\":")) return false;
    sprintf(num, "%lu", (unsigned long)g_wifi_batch[i].seen_at_ms);
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "}")) return false;
  }
  if (!append_str(g_json_body, JSON_BODY_MAX, &used, "]")) return false;

  if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"ble\":[")) return false;
  for (uint16_t i = 0; i < ble_n; i++) {
    if (i > 0) {
      if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",")) return false;
    }
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "{\"mac\":\"")) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, g_ble_batch[i].mac)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "\",\"rssi\":")) return false;
    sprintf(num, "%d", (int)g_ble_batch[i].rssi);
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, ",\"seen_at_ms\":")) return false;
    sprintf(num, "%lu", (unsigned long)g_ble_batch[i].seen_at_ms);
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, num)) return false;
    if (!append_str(g_json_body, JSON_BODY_MAX, &used, "}")) return false;
  }
  if (!append_str(g_json_body, JSON_BODY_MAX, &used, "]}")) return false;

  Serial.print(F("[http] json_bytes="));
  Serial.println((unsigned long)used);
  return true;
}

/*
 * url_is_https
 * true = https:// ile basliyor (TLS istemcisi lazim).
 */
static bool url_is_https(const char *url) {
  return (url != NULL) && (strncmp(url, "https://", 8) == 0);
}

/*
 * connect_sta
 * BLE/sniff sonrasi radyoyu temizleyip ev Wi-Fi'sine baglan.
 */
static bool connect_sta(void) {
  // Adim 1: Onceki fazdan kalan Wi-Fi durumunu sifirla.
  wifi_radio_off();
  delay(400);

  const char *ssid = wifi_config_ssid();
  const char *pass = wifi_config_password();

  Serial.print(F("[http] connecting SSID="));
  Serial.print(ssid);
  Serial.print(F(" heap="));
  Serial.println(ESP.getFreeHeap());

  if (ssid == NULL || ssid[0] == '\0') {
    Serial.println(F("[http] empty SSID — open setup portal"));
    return false;
  }

  // Adim 2: STA baslat.
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  delay(100);
  WiFi.begin(ssid, pass);

  uint32_t started = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if ((millis() - started) > WIFI_CONNECT_TIMEOUT_MS) {
      Serial.print(F("[http] Wi-Fi connect timeout, status="));
      Serial.println((int)WiFi.status());
      // 0=IDLE 1=NO_SSID 4=CONNECT_FAILED 5=CONNECTION_LOST 6=DISCONNECTED
      return false;
    }
    delay(250);
  }

  Serial.print(F("[http] connected ip="));
  Serial.print(WiFi.localIP());
  Serial.print(F(" rssi="));
  Serial.println(WiFi.RSSI());
  return true;
}

/*
 * post_json
 * HTTP veya HTTPS POST. HTTPS icin setInsecure (ogrenci demosu; Fly.dev TLS).
 * Donus: HTTP status (>=200) veya negatif HTTPClient hata kodu.
 */
static int post_json(const char *url) {
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  http.setReuse(false);

  Serial.print(F("[http] POST "));
  Serial.println(url);
  Serial.print(F("[http] free_heap_before_tls="));
  Serial.println(ESP.getFreeHeap());

  bool begun = false;
  WiFiClientSecure secure_client;
  WiFiClient plain_client;

  if (url_is_https(url)) {
    // Sertifika dogrulama kapali: capstone icin yeterli; production'da CA eklenir.
    secure_client.setInsecure();
    secure_client.setTimeout(HTTP_TIMEOUT_MS / 1000);
    begun = http.begin(secure_client, url);
  } else {
    begun = http.begin(plain_client, url);
  }

  if (!begun) {
    Serial.println(F("[http] begin() failed — bad URL or no TLS heap"));
    return -1000;
  }

  http.addHeader("Content-Type", "application/json");
  http.addHeader("Connection", "close");

  int code = http.POST((uint8_t *)g_json_body, strlen(g_json_body));

  Serial.print(F("[http] POST status="));
  Serial.print(code);
  if (code < 0) {
    Serial.print(F(" err="));
    Serial.print(http.errorToString(code));
  }
  Serial.println();

  // Sunucu govde ozeti (kisa) — debug icin.
  if (code > 0) {
    String resp = http.getString();
    if (resp.length() > 0) {
      Serial.print(F("[http] body="));
      if (resp.length() > 120) {
        Serial.println(resp.substring(0, 120));
      } else {
        Serial.println(resp);
      }
    }
  }

  http.end();
  return code;
}

/* http_upload_batch: snapshot -> STA -> POST -> temizle. */
bool http_upload_batch(WifiRing *wifi_ring, BleRing *ble_ring) {
  uint16_t wifi_n = wifi_ring_copy_all(wifi_ring, g_wifi_batch, WIFI_RING_CAPACITY);
  uint16_t ble_n = ble_ring_copy_all(ble_ring, g_ble_batch, BLE_RING_CAPACITY);

  Serial.print(F("[http] preparing batch wifi="));
  Serial.print(wifi_n);
  Serial.print(F(" ble="));
  Serial.println(ble_n);

  if (!build_json(wifi_n, ble_n)) {
    Serial.println(F("[http] JSON buffer overflow — keep rings"));
    return false;
  }

  if (!connect_sta()) {
    wifi_radio_off();
    return false;
  }

  // Kisa DNS/stack nefes payi (TLS oncesi).
  delay(200);

  int code = post_json(wifi_config_server_url());
  bool ok = (code >= 200 && code < 300);

  if (ok) {
    wifi_ring_init(wifi_ring);
    ble_ring_init(ble_ring);
  }

  wifi_radio_off();
  return ok;
}
