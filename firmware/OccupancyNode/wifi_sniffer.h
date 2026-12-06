/*
 * wifi_sniffer.h
 * --------------
 * 802.11 promiscuous modda probe request yakalama + kanal gezintisi (channel hopping).
 *
 * ESP32-WROOM-32D tek radyo kullanir: bu fazda BLE kapali olmalidir.
 * Amac: Odadaki (veya yakindaki) cihazlarin probe request'lerinden MAC+RSSI toplamak.
 */

#ifndef OCCUPANCY_WIFI_SNIFFER_H
#define OCCUPANCY_WIFI_SNIFFER_H

#include "ring_buffer.h"

/* wifi_sniffer_begin: Promiscuous Wi-Fi'yi baslatir ve hedef halka tamponunu baglar. */
void wifi_sniffer_begin(WifiRing *ring);

/* wifi_sniffer_run: CHANNEL_DWELL_MS ile kanallari gezip WIFI_SNIFF_DURATION_MS dinler. */
void wifi_sniffer_run(void);

/* wifi_sniffer_end: Promiscuous modu kapatir; sonra BLE veya STA fazina gecilebilir. */
void wifi_sniffer_end(void);

/* wifi_radio_off: Radyoyu kapatir ama kayitli agi silmez. eraseap her turda ESP'yi kilitliyor. */
void wifi_radio_off(void);

#endif /* OCCUPANCY_WIFI_SNIFFER_H */
