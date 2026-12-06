/*
 * wifi_sniffer.cpp
 * ----------------
 * Probe request filtreleme ve kanal hopping.
 *
 * Not: Telefon Wi-Fi'ye bagliyken probe seyrek gider; BLE dolu / Wi-Fi bos olabilir.
 * Bu yuzden sniff sonunda callback istatistikleri basilir:
 *  cb_total / cb_mgmt / cb_probe — radyo calisiyor mu ayirt etmek icin.
 */

#include "wifi_sniffer.h"

#include <Arduino.h>
#include <WiFi.h>
#include "esp_wifi.h"

// g_wifi_ring: Callback'in gozlem yazacagi global halka (tek uretici).
static WifiRing *g_wifi_ring = NULL;

// g_current_channel: Aktif hop kanali (rx_ctrl.channel guvenilmezse yedek).
static volatile uint8_t g_current_channel = 1;

// g_cb_total: Promiscuous callback cagri sayisi (tum tipler).
static volatile uint32_t g_cb_total = 0;

// g_cb_mgmt: Management frame sayisi.
static volatile uint32_t g_cb_mgmt = 0;

// g_cb_probe: Probe request olarak kabul edilen frame sayisi.
static volatile uint32_t g_cb_probe = 0;

/*
 * mac_to_str
 * 6 bayt MAC dizisini "AA:BB:CC:DD:EE:FF" metnine cevirir.
 */
static void mac_to_str(const uint8_t *mac, char *out) {
  sprintf(out, "%02X:%02X:%02X:%02X:%02X:%02X",
          mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

/*
 * wifi_sniffer_callback
 * IRAM_ATTR: Callback hizli yol uzerinde; flash'tan okuma riskini azaltir.
 *
 * Adimlar:
 *  1) Istatistik sayaclarini artir
 *  2) MANAGEMENT + Probe Request (subtype 4) filtrele
 *  3) addr2 (kaynak MAC) + RSSI + kanal halkaya yaz
 */
static void IRAM_ATTR wifi_sniffer_callback(void *buf, wifi_promiscuous_pkt_type_t type) {
  g_cb_total++;

  // Sadece management (probe request burada).
  if (type != WIFI_PKT_MGMT) {
    return;
  }
  g_cb_mgmt++;

  if (g_wifi_ring == NULL || buf == NULL) {
    return;
  }

  const wifi_promiscuous_pkt_t *pkt = (const wifi_promiscuous_pkt_t *)buf;

  // Cok kisa paketleri at (en az FC+DUR+3*MAC).
  if (pkt->rx_ctrl.sig_len < 24) {
    return;
  }

  const uint8_t *payload = pkt->payload;

  // 802.11 Frame Control (ilk bayt): type[3:2], subtype[7:4]
  // Probe Request = type 0 (mgmt), subtype 4 -> ilk bayt genelde 0x40
  uint8_t frame_control = payload[0];
  uint8_t frame_type = (uint8_t)((frame_control & 0x0C) >> 2);
  uint8_t frame_subtype = (uint8_t)((frame_control & 0xF0) >> 4);

  if (frame_type != 0 || frame_subtype != 4) {
    return;
  }
  g_cb_probe++;

  // addr2 = kaynak istasyon MAC (offset 10)
  const uint8_t *src_mac = payload + 10;

  WifiSighting sighting;
  mac_to_str(src_mac, sighting.mac);
  sighting.rssi = pkt->rx_ctrl.rssi;

  // Kanal: once hop kanali (biz ayarliyoruz); rx_ctrl yedek.
  uint8_t ch = g_current_channel;
  if (pkt->rx_ctrl.channel >= WIFI_CHANNEL_MIN &&
      pkt->rx_ctrl.channel <= WIFI_CHANNEL_MAX) {
    ch = pkt->rx_ctrl.channel;
  }
  sighting.channel = ch;
  sighting.seen_at_ms = millis();

  wifi_ring_push(g_wifi_ring, &sighting);
}

/* wifi_radio_off: Promiscuous/STA kapansin. eraseap=false: NVS'teki ag silinmesin. */
void wifi_radio_off(void) {
  // Once surucuyu ac; kapali radyoda promiscuous cagrisi ilk turda coker.
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  esp_wifi_set_promiscuous(false);
  esp_wifi_set_promiscuous_rx_cb(NULL);
  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_OFF);
  delay(200);
}

/* wifi_sniffer_begin: BLE sonrasi radyo kirli olabilir — Wi-Fi'yi temiz baslat. */
void wifi_sniffer_begin(WifiRing *ring) {
  g_wifi_ring = ring;
  g_cb_total = 0;
  g_cb_mgmt = 0;
  g_cb_probe = 0;
  g_current_channel = WIFI_CHANNEL_MIN;

  // Adim 1: Radyoyu kapat (ag sifresini silmeden).
  wifi_radio_off();

  // Adim 2: STA modunda tekrar ac (promiscuous icin surucu ayakta olmali).
  WiFi.mode(WIFI_STA);
  delay(100);

  // Adim 3: Callback + filtre (MGMT) + promiscuous ON.
  esp_wifi_set_promiscuous_rx_cb(&wifi_sniffer_callback);

  wifi_promiscuous_filter_t filter = {};
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT;
  esp_wifi_set_promiscuous_filter(&filter);

  esp_wifi_set_promiscuous(true);
  esp_wifi_set_channel(WIFI_CHANNEL_MIN, WIFI_SECOND_CHAN_NONE);

  Serial.println(F("[wifi] promiscuous sniff started"));
}

/*
 * wifi_sniffer_run
 * Kanallari gez; bitince sayaclari yaz (0 probe ama mgmt>0 => radyo OK, probe yok).
 */
void wifi_sniffer_run(void) {
  uint32_t started = millis();
  uint8_t channel = WIFI_CHANNEL_MIN;

  while ((millis() - started) < WIFI_SNIFF_DURATION_MS) {
    g_current_channel = channel;
    esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    delay(CHANNEL_DWELL_MS);

    channel++;
    if (channel > WIFI_CHANNEL_MAX) {
      channel = WIFI_CHANNEL_MIN;
    }
  }

  Serial.print(F("[wifi] sniff done, buffered="));
  Serial.print(g_wifi_ring != NULL ? g_wifi_ring->count : 0);
  Serial.print(F("  cb_total="));
  Serial.print((unsigned long)g_cb_total);
  Serial.print(F("  cb_mgmt="));
  Serial.print((unsigned long)g_cb_mgmt);
  Serial.print(F("  cb_probe="));
  Serial.println((unsigned long)g_cb_probe);

  // Ogrenci dostu yorum: sayaclara gore ne anlama geliyor.
  if (g_cb_total == 0) {
    Serial.println(F("[wifi] HINT: no frames at all — radio/init issue"));
  } else if (g_cb_mgmt > 0 && g_cb_probe == 0) {
    Serial.println(F("[wifi] HINT: hearing Wi-Fi, but no probe reqs (toggle phone Wi-Fi)"));
  }
}

/* wifi_sniffer_end: Promiscuous kapat; BLE fazina radyo birak. */
void wifi_sniffer_end(void) {
  wifi_radio_off();
  Serial.println(F("[wifi] promiscuous sniff stopped"));
}
