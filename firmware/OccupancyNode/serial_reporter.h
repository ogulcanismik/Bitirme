/*
 * serial_reporter.h
 * -----------------
 * Sunucu yokken gelistirme / demo ciktisi: halka tamponu Serial Monitor'a yazar.
 * Backend gelince config.h icinde USE_SERIAL_OUTPUT=0 yapip HTTP uploader'a gecilir.
 */

#ifndef OCCUPANCY_SERIAL_REPORTER_H
#define OCCUPANCY_SERIAL_REPORTER_H

#include "ring_buffer.h"

/*
 * serial_report_batch
 * Wi-Fi ve BLE gozlemlerini okunabilir ozet + JSON benzeri blok olarak basar,
 * sonra halkalari temizler (Serial her zaman "basarili" kabul edilir).
 */
void serial_report_batch(WifiRing *wifi_ring, BleRing *ble_ring);

#endif /* OCCUPANCY_SERIAL_REPORTER_H */
