/*
 * wifi_config.h
 * -------------
 * NVS (Preferences) uzerinde saklanan calisma zamani ayarlari.
 * SoftAP dashboard bu degerleri yazar; HTTP upload / JSON bunlari okur.
 *
 * Boylece her karta secrets.h yazmadan telefondan SSID/sifre verilebilir.
 */

#ifndef OCCUPANCY_WIFI_CONFIG_H
#define OCCUPANCY_WIFI_CONFIG_H

#include <stdint.h>

// WIFI_SSID_MAX: 802.11 SSID max 32 karakter + null.
#define WIFI_SSID_MAX 33

// WIFI_PASS_MAX: WPA sifre icin yeterli sabit tampon (byte).
#define WIFI_PASS_MAX 65

// SERVER_URL_MAX: FastAPI ingest URL tamponu (byte).
#define SERVER_URL_MAX 128

/*
 * wifi_config_load
 * Boot'ta NVS'den oku. Bos ise config.h / secrets.h makrolarini RAM'e doldur.
 */
void wifi_config_load(void);

/*
 * wifi_config_save
 * Dashboard formundan gelen degerleri NVS'e yazar (kalici flash).
 * Donus: true = basari.
 */
bool wifi_config_save(const char *ssid, const char *password,
                      const char *server_url, int node_id);

/* wifi_config_clear: Kayitli Wi-Fi ayarlarini sil (yeniden portal icin). */
void wifi_config_clear(void);

/* wifi_config_has_ssid: NVS/RAM'de kullanilabilir SSID var mi? */
bool wifi_config_has_ssid(void);

/* Getter'lar: HTTP / JSON / Serial rapor icin (birimler yok; duz string/int). */
const char *wifi_config_ssid(void);
const char *wifi_config_password(void);
const char *wifi_config_server_url(void);
int wifi_config_node_id(void);

#endif /* OCCUPANCY_WIFI_CONFIG_H */
