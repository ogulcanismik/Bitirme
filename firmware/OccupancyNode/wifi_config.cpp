/*
 * wifi_config.cpp
 * ---------------
 * Preferences (NVS) okuma/yazma. Heap new yok; static tamponlar.
 */

#include "wifi_config.h"

#include <Arduino.h>
#include <Preferences.h>
#include <string.h>
#include "config.h"

// g_prefs: ESP32 NVS erisim nesnesi (namespace: "occ").
static Preferences g_prefs;

// g_ssid: Aktif Wi-Fi ag adi (RAM kopyasi).
static char g_ssid[WIFI_SSID_MAX];

// g_password: Aktif Wi-Fi sifresi (RAM kopyasi).
static char g_password[WIFI_PASS_MAX];

// g_server_url: Aktif FastAPI ingest URL.
static char g_server_url[SERVER_URL_MAX];

// g_node_id: Aktif dugum kimligi (1..3).
static int g_node_id = NODE_ID;

/*
 * copy_capped
 * src'yi dest'e kopyalar; dest_max-1 ile sinirlar, null ile biter.
 */
static void copy_capped(char *dest, size_t dest_max, const char *src) {
  if (src == NULL) {
    dest[0] = '\0';
    return;
  }
  strncpy(dest, src, dest_max - 1);
  dest[dest_max - 1] = '\0';
}

/*
 * seed_from_compile_defaults
 * NVS bosken secrets.h / config.h makrolarini RAM'e al (ilk kurulum kolayligi).
 */
static void seed_from_compile_defaults(void) {
  // Placeholder SSID ise seed etme; dashboard zorunlu olur.
  if (strcmp(WIFI_SSID, "YOUR_WIFI_SSID") == 0) {
    g_ssid[0] = '\0';
    g_password[0] = '\0';
  } else {
    copy_capped(g_ssid, WIFI_SSID_MAX, WIFI_SSID);
    copy_capped(g_password, WIFI_PASS_MAX, WIFI_PASSWORD);
  }
  copy_capped(g_server_url, SERVER_URL_MAX, SERVER_INGEST_URL);
  g_node_id = NODE_ID;
  if (g_node_id < 1 || g_node_id > 3) {
    g_node_id = 1;
  }
}

/* wifi_config_load: NVS -> RAM; yoksa derleme makrolari. */
void wifi_config_load(void) {
  seed_from_compile_defaults();

  // read-only ac; kayit yoksa false donebilir — o zaman seed kalir.
  if (!g_prefs.begin("occ", true)) {
    Serial.println(F("[cfg] NVS open failed — using compile defaults"));
    return;
  }

  String ssid = g_prefs.getString("ssid", "");
  String pass = g_prefs.getString("pass", "");
  String url = g_prefs.getString("url", "");
  int node = g_prefs.getInt("node", NODE_ID);
  g_prefs.end();

  if (ssid.length() > 0) {
    copy_capped(g_ssid, WIFI_SSID_MAX, ssid.c_str());
    copy_capped(g_password, WIFI_PASS_MAX, pass.c_str());
  }
  if (url.length() > 0) {
    url.trim();
    copy_capped(g_server_url, SERVER_URL_MAX, url.c_str());
  }
  if (node >= 1 && node <= 3) {
    g_node_id = node;
  }

  Serial.print(F("[cfg] loaded ssid="));
  Serial.print(g_ssid[0] ? g_ssid : "(empty)");
  Serial.print(F(" node="));
  Serial.print(g_node_id);
  Serial.print(F(" url="));
  Serial.println(g_server_url);
}

/* wifi_config_save: Form verisini NVS + RAM'e yaz. */
bool wifi_config_save(const char *ssid, const char *password,
                      const char *server_url, int node_id) {
  if (ssid == NULL || ssid[0] == '\0') {
    return false;
  }
  if (node_id < 1 || node_id > 3) {
    node_id = 1;
  }
  if (server_url == NULL || server_url[0] == '\0') {
    server_url = SERVER_INGEST_URL;
  }
  if (password == NULL) {
    password = "";
  }

  if (!g_prefs.begin("occ", false)) {
    Serial.println(F("[cfg] NVS write open failed"));
    return false;
  }

  g_prefs.putString("ssid", ssid);
  g_prefs.putString("pass", password);
  g_prefs.putString("url", server_url);
  g_prefs.putInt("node", node_id);
  g_prefs.end();

  copy_capped(g_ssid, WIFI_SSID_MAX, ssid);
  copy_capped(g_password, WIFI_PASS_MAX, password);
  copy_capped(g_server_url, SERVER_URL_MAX, server_url);
  g_node_id = node_id;

  Serial.println(F("[cfg] saved to NVS"));
  return true;
}

/* wifi_config_clear: SSID/pass sil; URL/node kalabilir veya hepsi silinir. */
void wifi_config_clear(void) {
  if (g_prefs.begin("occ", false)) {
    g_prefs.clear();
    g_prefs.end();
  }
  g_ssid[0] = '\0';
  g_password[0] = '\0';
  Serial.println(F("[cfg] NVS cleared"));
}

bool wifi_config_has_ssid(void) {
  return g_ssid[0] != '\0';
}

const char *wifi_config_ssid(void) {
  return g_ssid;
}

const char *wifi_config_password(void) {
  return g_password;
}

const char *wifi_config_server_url(void) {
  return g_server_url;
}

int wifi_config_node_id(void) {
  return g_node_id;
}
