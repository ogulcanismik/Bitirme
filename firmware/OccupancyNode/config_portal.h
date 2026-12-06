/*
 * config_portal.h
 * ---------------
 * Yerel SoftAP + basit HTML dashboard.
 *
 * Kullanim:
 *  1) Telefondan "OccupancyNode-Setup" agina baglan
 *  2) Tarayicide http://192.168.4.1 ac
 *  3) SSID / sifre / node_id / server URL kaydet
 *  4) Kart yeniden baslar ve normal sniff/upload'a gecer
 *
 * BOOT (GPIO0) basili tutularak da zorla acilir.
 */

#ifndef OCCUPANCY_CONFIG_PORTAL_H
#define OCCUPANCY_CONFIG_PORTAL_H

/*
 * config_portal_should_start
 * true = portal acilmali (NVS'de SSID yok VEYA BOOT basili).
 */
bool config_portal_should_start(void);

/*
 * config_portal_run
 * SoftAP + web sunucu dongusu. Kayit sonrasi ESP.restart() ile cikar.
 * Bu fonksiyon normal sniff loop'una donmez (blocking).
 */
void config_portal_run(void);

#endif /* OCCUPANCY_CONFIG_PORTAL_H */
