# Privacy-Preserving Indoor Occupancy Estimation

## What we did

### Sensing nodes (firmware)

1. Wrote the firmware for three ESP32-WROOM-32D boards. Each board time-slices its single radio: about 12 s of Wi-Fi probe-request sniffing while hopping channels 1 to 13 (0.5 s per channel), then a 5 s passive BLE scan, then an upload.
2. Filtered raw 802.11 frames down to probe requests and recorded the sender address, signal strength (RSSI, dBm), channel, and time.
3. Stored observations in fixed-size static ring buffers (64 Wi-Fi and 64 BLE entries) with no heap allocation. A repeated address keeps one slot and only its strongest reading.
4. Sent each cycle as one JSON batch over HTTPS. If an upload fails, the buffers are kept for the next attempt. After three consecutive failures, the board restarts itself.
5. Added a setup portal. A board without saved network settings, or one booted with the BOOT button held, opens its own access point (`OccupancyNode-Setup`, page at 192.168.4.1). From a phone you enter the Wi-Fi credentials, node number (1 to 3), and server address; the board saves them in flash. No reprogramming.

### Counting server (backend)

1. Built an API that receives batches, computes the estimate, and pushes it live to open dashboards over WebSocket.
2. Hashed every address on arrival (SHA-256, first 16 hex characters). Raw addresses never reach stored keys, database rows, API responses, or server logs.
3. Deduplicated with a 90-second expiring window in Redis, one per radio, keeping the strongest reading from each node.
4. Decided room membership by spatial consensus. A device counts as inside only if at least two of the three nodes heard it and the strongest reading is at or above −70 dBm. A passer-by in the corridor, heard by one node only, is rejected.
5. Added hysteresis. A device already inside stays inside while two nodes still hear it and its strongest reading stays at or above −82 dBm. Pocketing a phone doesn't drop it.
6. Took the larger of the Wi-Fi and BLE counts, not their sum, so one phone on both radios counts once.
7. Smoothed the published device count: the 60th percentile of the last 18 twenty-second peaks (about 6 minutes). A lasting rise shows up in about 3 minutes; a lasting drop takes about 4. One noisy cycle moves nothing.
8. Learned the empty-room offset (printers, access points) from the 10th percentile of the last five minutes of settled counts. That floor is held: it drops as soon as the room is quieter, and rises by at most one device per hour. Until five minutes of counts exist, the default is 1.6 devices. The held value is stored in Postgres, so a restart does not relearn a busy room.
9. Mapped devices to people: headcount = round(slope × (devices − offset) + intercept), never below 0. When the operator types a positive headcount, the line closes half the gap in one step. Saving 0 sets the background to the radios heard at that moment. A background typed by hand stays at that number until Automatic is chosen. A reset restores the defaults (slope 0.68, intercept 0.2) and leaves the background in place.
10. Stored one history point every 20 seconds, kept for 48 hours, for the chart.
11. Drew a coarse 10×10 heatmap of where the room is busier. Each device sits at the signal-weighted centre of three node positions on a virtual triangle. No floor-plan survey.

### Dashboard (frontend)

1. Built a single-page dashboard. It shows the live headcount, the formula with its current values, active and rejected devices, online nodes, a history chart (1 hour to 1 month and custom dates), node cards, the heatmap, and the teaching form.
2. Added a demo mode with a simulated room, so the page can be shown without hardware.

## Technologies and frameworks

| Area | Technology | Used for |
|---|---|---|
| Hardware | 3 × ESP32-WROOM-32D, 2.4 GHz access point | Radio sensing nodes |
| Firmware | C/C++, Arduino core for ESP32 | Probe-request sniffing with channel hopping |
| | NimBLE-Arduino 2.x | Passive BLE advertisement scanning |
| | HTTPClient, WiFiClientSecure | HTTPS upload of JSON batches |
| | WebServer, DNSServer, Preferences (NVS) | Setup portal and settings kept in flash |
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 | REST API, request validation, WebSocket live push |
| Window store | Redis (fakeredis fallback) | 90 s expiring deduplication window, node status, offset samples |
| Database | SQLite (local), PostgreSQL via psycopg 3 (cloud) | History points, teaching labels, the saved line |
| Teaching | One saved lesson at a time | Moves slope and intercept halfway toward the counted people |
| Frontend | HTML, CSS, JavaScript (ES modules), SVG, WebSocket API | Dashboard, history chart, heatmap, teaching form |
| Deployment | Docker, Docker Compose, Fly.io | Container image, local Redis, public hosting |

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

Phone A is heard by all three nodes and counts. Phone B, in the corridor, is heard by node 2 only and gets rejected. Node agreement does the job a floor plan would.

### Device states

![Device states](docs/diagrams/05-device-states.svg)

States of one hashed device identity. The lower leave threshold keeps a phone counted when its signal dips.
