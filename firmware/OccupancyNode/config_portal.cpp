/*
 * config_portal.cpp
 * -----------------
 * SoftAP konfigurasyon paneli.
 * HTML tek parca gonderilir (chunked sendContent telefonlarda bozuk render eder).
 */

#include "config_portal.h"

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include "config.h"
#include "wifi_config.h"

// AP_SSID: Telefonda gorunen kurulum agi adi.
static const char *AP_SSID = "OccupancyNode-Setup";

// AP_PASS: SoftAP WPA sifresi (en az 8 karakter).
static const char *AP_PASS = "occupancy";

// BOOT_PIN: ESP32 DevKit BOOT dugmesi (GPIO0, active-low).
//static const int BOOT_PIN = 0;

// DNS_PORT: Captive portal icin DNS (her host -> 192.168.4.1).
static const byte DNS_PORT = 53;

// g_server: Yerel HTTP sunucu.
static WebServer g_server(80);

// g_dns: Captive portal DNS (telefon "giris sayfasi" acabilsin).
static DNSServer g_dns;

/*
 * append_escaped
 * HTML attribute icine guvenli ekleme (", <, &, ').
 */
static void append_escaped(String &out, const char *src) {
  if (src == NULL) {
    return;
  }
  while (*src) {
    char c = *src++;
    if (c == '&') {
      out += F("&amp;");
    } else if (c == '"') {
      out += F("&quot;");
    } else if (c == '\'') {
      out += F("&#39;");
    } else if (c == '<') {
      out += F("&lt;");
    } else if (c == '>') {
      out += F("&gt;");
    } else {
      out += c;
    }
  }
}

/*
 * build_setup_page
 * Tam HTML sayfasini tek String olarak kurar (tek HTTP cevabi).
 */
static String build_setup_page(void) {
  String page;
  page.reserve(2200);

  page += F(
      "<!DOCTYPE html><html><head>"
      "<meta charset=\"utf-8\">"
      "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
      "<title>OccupancyNode Setup</title>"
      "<style>"
      "body{font-family:Arial,Helvetica,sans-serif;margin:0;padding:16px;"
      "background:#eef2f6;color:#102030}"
      ".card{max-width:420px;margin:0 auto;background:#fff;padding:18px;"
      "border:1px solid #d5dde8;border-radius:8px}"
      "h1{font-size:22px;margin:0 0 8px}"
      "p{margin:0 0 14px;color:#405060;font-size:14px;line-height:1.4}"
      "label{display:block;margin:12px 0 6px;font-size:13px;font-weight:700}"
      "input,select{width:100%;padding:12px;border:1px solid #b8c4d4;"
      "border-radius:6px;font-size:16px;box-sizing:border-box;background:#fff}"
      "button{margin-top:18px;width:100%;padding:14px;border:0;border-radius:6px;"
      "background:#1565c0;color:#fff;font-size:16px;font-weight:700}"
      ".hint{margin-top:14px;font-size:12px;color:#607080}"
      "</style></head><body><div class=\"card\">"
      "<h1>OccupancyNode Setup</h1>"
      "<p>Enter home Wi-Fi credentials. The node will restart and join that network.</p>"
      "<form method=\"POST\" action=\"/save\" autocomplete=\"on\">");

  page += F("<label for=\"ssid\">Wi-Fi SSID</label>");
  page += F("<input id=\"ssid\" name=\"ssid\" required maxlength=\"32\" value=\"");
  append_escaped(page, wifi_config_ssid());
  page += F("\">");

  page += F("<label for=\"pass\">Wi-Fi Password</label>");
  page += F("<input id=\"pass\" name=\"pass\" type=\"password\" maxlength=\"64\" value=\"");
  append_escaped(page, wifi_config_password());
  page += F("\">");

  page += F("<label for=\"node\">Node ID (1-3)</label><select id=\"node\" name=\"node\">");
  for (int i = 1; i <= 3; i++) {
    page += F("<option value=\"");
    page += String(i);
    page += F("\"");
    if (wifi_config_node_id() == i) {
      page += F(" selected");
    }
    page += F(">");
    page += String(i);
    page += F("</option>");
  }
  page += F("</select>");

  page += F("<label for=\"url\">Server ingest URL</label>");
  page += F("<input id=\"url\" name=\"url\" maxlength=\"120\" value=\"");
  append_escaped(page, wifi_config_server_url());
  page += F("\">");

  page += F(
      "<button type=\"submit\">Save and Restart</button></form>"
      "<p class=\"hint\">Open http://192.168.4.1 if the page does not open alone.<br>"
      "AP: OccupancyNode-Setup / occupancy<br>"
      "Hold BOOT + RESET to open setup again.</p>"
      "</div></body></html>");

  return page;
}

/* handle_root: Ana kurulum formu (tek parca HTML). */
static void handle_root(void) {
  String page = build_setup_page();
  g_server.sendHeader("Cache-Control", "no-cache, no-store, must-revalidate");
  g_server.send(200, "text/html; charset=utf-8", page);
}

/*
 * handle_save
 * POST /save: NVS kaydet, kisa onay, restart.
 */
static void handle_save(void) {
  String ssid = g_server.arg("ssid");
  String pass = g_server.arg("pass");
  String url = g_server.arg("url");
  int node = g_server.arg("node").toInt();

  ssid.trim();
  url.trim();

  bool ok = wifi_config_save(ssid.c_str(), pass.c_str(), url.c_str(), node);
  if (!ok) {
    g_server.send(400, "text/plain; charset=utf-8", "Save failed: SSID required");
    return;
  }

  g_server.send(200, "text/html; charset=utf-8",
                F("<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
                  "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                  "<title>Saved</title></head>"
                  "<body style=\"font-family:Arial,sans-serif;padding:24px\">"
                  "<h2>Saved</h2><p>Restarting node...</p></body></html>"));
  delay(1000);
  ESP.restart();
}

/*
 * handle_captive
 * Android/iOS captive probe URL'leri de ayni formu gormeli (bos/redirect bozar).
 */
static void handle_captive(void) {
  handle_root();
}

/* config_portal_should_start: SSID yok veya BOOT basili ise portal. */
bool config_portal_should_start(void) {
  pinMode(BOOT_PIN, INPUT_PULLUP);

  if (digitalRead(BOOT_PIN) == LOW) {
    delay(50);
    if (digitalRead(BOOT_PIN) == LOW) {
      Serial.println(F("[portal] BOOT held — forcing setup AP"));
      return true;
    }
  }

  if (!wifi_config_has_ssid()) {
    Serial.println(F("[portal] no SSID — starting setup AP"));
    return true;
  }
  return false;
}

/* config_portal_run: SoftAP + DNS + web; Save sonrasi restart. */
void config_portal_run(void) {
  WiFi.persistent(false);
  WiFi.mode(WIFI_AP);

  // Sabit AP IP — telefon her zaman 192.168.4.1 bekler.
  IPAddress ap_ip(192, 168, 4, 1);
  IPAddress gateway(192, 168, 4, 1);
  IPAddress subnet(255, 255, 255, 0);
  WiFi.softAPConfig(ap_ip, gateway, subnet);
  bool ap_ok = WiFi.softAP(AP_SSID, AP_PASS);
  delay(300);

  // Captive DNS: her hostname -> AP IP
  g_dns.start(DNS_PORT, "*", ap_ip);

  Serial.println(F("[portal] =============================="));
  Serial.print(F("[portal] Wi-Fi: "));
  Serial.println(AP_SSID);
  Serial.print(F("[portal] Pass: "));
  Serial.println(AP_PASS);
  Serial.println(F("[portal] Open: http://192.168.4.1"));
  Serial.print(F("[portal] softAP ok="));
  Serial.println(ap_ok ? "yes" : "no");
  Serial.println(F("[portal] =============================="));

  g_server.on("/", HTTP_GET, handle_root);
  g_server.on("/save", HTTP_POST, handle_save);

  // Yaygin captive portal yollari — ayni HTML
  g_server.on("/generate_204", HTTP_GET, handle_captive);
  g_server.on("/gen_204", HTTP_GET, handle_captive);
  g_server.on("/hotspot-detect.html", HTTP_GET, handle_captive);
  g_server.on("/connecttest.txt", HTTP_GET, handle_captive);
  g_server.on("/ncsi.txt", HTTP_GET, handle_captive);
  g_server.on("/fwlink", HTTP_GET, handle_captive);
  g_server.onNotFound(handle_captive);

  g_server.begin();

  while (true) {
    g_dns.processNextRequest();
    g_server.handleClient();
    delay(2);
  }
}
