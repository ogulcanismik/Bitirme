# Privacy-Preserving Indoor Occupancy Estimation

## What we did

### Sensing nodes (firmware)

1. Wrote the firmware for three ESP32-WROOM-32D boards. Each board time-slices its single radio: about 12 s of Wi-Fi probe-request sniffing while hopping channels 1 to 13 (0.5 s per channel), then a 5 s passive BLE scan, then an upload.
2. Filtered raw 802.11 frames down to probe requests and recorded the sender address, signal strength (RSSI, dBm), channel, and time.
3. Stored observations in fixed-size static ring buffers (64 Wi-Fi and 64 BLE entries) with no heap allocation. A repeated address keeps one slot and only its strongest reading.
4. Sent each cycle as one JSON batch over HTTPS. If an upload fails, the buffers are kept for the next attempt. After three consecutive failures, the board restarts itself.
5. Added a setup portal. A board without saved network settings, or one booted with the BOOT button held, opens its own access point. Wi-Fi credentials, node number (1 to 3), and the server address can then be entered from a phone and are saved in flash, with no reprogramming.

### Counting server (backend)

1. Built an API that receives batches, computes the estimate, and pushes it live to open dashboards over WebSocket.
2. **Privacy:** every address is replaced by a truncated SHA-256 hash before it is stored. Raw addresses do not appear in stored keys, database rows, API responses, or server logs.
3. **Sliding-window deduplication:** each device is kept in a 90-second expiring window, separately for Wi-Fi and BLE, with the strongest reading from each node.
4. **Spatial consensus (2 of 3 nodes):** a device counts as inside only if at least two nodes heard it and the strongest reading is at or above −70 dBm. A device heard by one node only (a passer-by in the corridor) is rejected.
5. **Hysteresis:** a device already inside stays inside down to −82 dBm, so a phone put in a pocket is not dropped.
6. **No double counting:** the device count is the larger of the Wi-Fi and BLE counts, not their sum.
7. **Smoothing:** the published device count is the 75th percentile of the last 30 twenty-second peaks (about 10 minutes), so one noisy cycle does not move the number.
8. **Automatic zero-point offset:** the empty-room device count (printers, access points, and so on) is learned as the 10th percentile of recent counts and subtracted automatically.
9. **Headcount mapping and teaching:** headcount = round(slope × (devices − offset) + intercept). The operator types the real number of people, and the line moves toward it at once. It can be reset to the defaults.
10. **History:** one point every 20 seconds is stored in a database, kept for 48 hours, and served for the chart.
11. **Room heatmap:** a coarse 10×10 map of which part of the room is busier. Each device is placed at the signal-weighted centre of the three node positions on a virtual triangle, so no floor-plan survey is needed.

### Dashboard (frontend)

1. Built a single-page dashboard. It shows the live headcount, the formula with its current values, active and rejected devices, online nodes, a history chart (1 hour to 1 month and custom dates), node cards, the heatmap, and the teaching form.
2. Added a demo mode with a simulated room, so the page can be shown without hardware.

## Technologies and frameworks

| Area | Technology | Used for |
|---|---|---|
| Hardware | 3 × ESP32-WROOM-32D, 2.4 GHz access point | Radio sensing nodes and their upload link |
| Firmware | C/C++, Arduino core for ESP32, ESP-IDF Wi-Fi promiscuous API | Probe-request sniffing with channel hopping |
| | NimBLE-Arduino 2.x | Passive BLE advertisement scanning |
| | HTTPClient, WiFiClientSecure | HTTPS upload of JSON batches |
| | WebServer, DNSServer, Preferences (NVS) | Setup portal and settings kept in flash |
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 | REST API, request validation, WebSocket live push |
| Window store | Redis (fakeredis fallback) | 90 s expiring deduplication window, node status, offset samples |
| Database | SQLite (local), PostgreSQL via psycopg 3 (cloud) | History points, teaching labels, the saved line |
| Analytics | NumPy, scikit-learn | Numeric support; least-squares line fit is implemented and tested |
| Frontend | HTML, CSS, JavaScript (ES modules), SVG, WebSocket API | Dashboard, history chart, heatmap, teaching form |
| Deployment | Docker, Docker Compose, Fly.io | Container image, local Redis, public hosting |
| Testing | pytest, FastAPI TestClient, custom node simulator | Automated tests and hardware-free runs |
| Documentation | LaTeX (Overleaf), Yeditepe report template | Final project report |

## Diagrams

### System architecture

![System architecture](docs/diagrams/01-architecture.svg)

Raw addresses travel only from the node to the server. Everything stored or shown uses hashes or counts.

### Node cycle

![Node cycle](docs/diagrams/02-node-cycle.svg)

One radio is time-sliced between Wi-Fi sniffing, BLE scanning, and the upload.

### Server pipeline

![Server pipeline](docs/diagrams/03-server-pipeline.svg)

Run on every batch and every dashboard request.

### Spatial consensus

![Spatial consensus](docs/diagrams/04-spatial-consensus.svg)

Agreement between nodes replaces wall geometry, so no floor plan is needed.

### Device states

![Device states](docs/diagrams/05-device-states.svg)

States of one hashed device identity. The lower leave threshold keeps a phone counted when its signal dips.
