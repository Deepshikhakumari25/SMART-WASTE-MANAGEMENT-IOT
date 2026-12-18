# Mosquitto MQTT Broker (local development)

The project uses Eclipse Mosquitto 2 (`eclipse-mosquitto:2`) as the MQTT broker
between telemetry publishers (the simulator and the ESP32 node) and the FastAPI
backend. It is defined in the root `docker-compose.yml` as the
`smartwaste-mosquitto` service and configured by `mosquitto.conf` in this
folder.

## Broker profiles

Two configurations are shipped in this folder:

| Profile | File | Behaviour |
| --- | --- | --- |
| Local development (default) | `mosquitto.conf` | Anonymous access, loopback-only publication, used by the local stack and most tests. |
| Authenticated | `mosquitto.secure.conf` | `allow_anonymous false`, password file, topic ACL from `acl`. |

`docker-compose.yml` mounts this whole directory read-only and selects the
profile with `MOSQUITTO_CONF` (default `mosquitto.conf`):

```yaml
command: mosquitto -c /mosquitto/config/${MOSQUITTO_CONF:-mosquitto.conf}
```

- The container listens on port `1883`, but `docker-compose.yml` publishes it
  only on the host loopback interface: `127.0.0.1:${MQTT_PORT:-1883}:1883`.
- **Anonymous access is only acceptable for local development and automated
  tests.** There is no TLS in either profile, so credentials and telemetry are
  plaintext.
- Persistence is stored in the named Docker volume `smartwaste_mosquitto_data`.
- The healthcheck is a TCP check (`nc -z 127.0.0.1 1883`) so it works with both
  profiles.

> Never expose this broker beyond a trusted network with `allow_anonymous true`,
> and prefer TLS before sending credentials over any shared network.

## Starting and checking the broker

From the repository root:

```powershell
docker compose up -d mosquitto
docker compose ps mosquitto
docker exec smartwaste-mosquitto mosquitto_sub -h 127.0.0.1 -p 1883 -t '$SYS/broker/version' -C 1 -W 5
```

The backend reports the broker connection in `GET /api/health`:

```json
"mqtt": {
  "enabled": true,
  "connected": true,
  "broker": "localhost",
  "port": 1883,
  "client_id": "smartwaste-backend",
  "topics": ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"]
}
```

## Topics

| Topic | Publisher | Purpose |
| --- | --- | --- |
| `smartwaste/bin/{bin_id}/data` | simulator / ESP32 firmware | Telemetry payload (`TelemetryPayload` schema). |
| `smartwaste/bin/{bin_id}/alert` | simulator / ESP32 firmware | Advisory device alert (`AlertPayload` schema). The backend reconciles it against server-owned state; OFFLINE alerts from devices are always ignored. |

The backend subscribes to the wildcards `smartwaste/bin/+/data` and
`smartwaste/bin/+/alert` (`MQTT_DATA_TOPIC` / `MQTT_ALERT_TOPIC`). Any other
topic is ignored. See `docs/api/api_reference.md` for the payload schemas.

## Switching to the authenticated profile

The ACL (`acl`) grants:

| Account | Access |
| --- | --- |
| `smartwaste-backend` | read/write `smartwaste/bin/+/data` and `/alert` (the backend subscribes; live tests publish). |
| `smartwaste-simulator` | write-only on the same topics. |
| `<BIN_ID>` (one per device) | write-only on `smartwaste/bin/<BIN_ID>/data` and `/alert` via the `%u` pattern. |

Procedure (PowerShell, repository root):

```powershell
# 1. Passwords live only in your shell environment / .env - never in this repo.
$env:MQTT_BACKEND_PASSWORD   = '<strong password>'
$env:MQTT_SIMULATOR_PASSWORD = '<strong password>'

# 2. Generate the gitignored password file (passwords are piped over stdin and
#    are never printed or placed on a command line).
powershell -NoProfile -ExecutionPolicy Bypass -File infrastructure/mosquitto/setup_auth.ps1

# 3. In the root .env (never commit it):
#    MOSQUITTO_CONF=mosquitto.secure.conf
#    MQTT_USERNAME=smartwaste-backend
#    MQTT_PASSWORD=<same as MQTT_BACKEND_PASSWORD>
#    (the simulator uses MQTT_USERNAME=smartwaste-simulator + its password)

# 4. Recreate the broker and restart the backend/simulator.
docker compose up -d mosquitto
```

Additional device accounts use the bin id as the username, for example:

```powershell
"<device-password>`n<device-password>`n" | docker exec -i smartwaste-mosquitto mosquitto_passwd -c /tmp/passwd BIN101
docker cp smartwaste-mosquitto:/tmp/passwd infrastructure/mosquitto/passwd
docker run --rm --mount "type=bind,source=$PWD/infrastructure/mosquitto,target=/work" --entrypoint chmod eclipse-mosquitto:2 644 /work/passwd
```

`passwd` is gitignored. The authenticated profile is verified by
`backend/tests/integration/test_mqtt_security.py` (isolated container:
anonymous and wrong-password access refused, allowed topics delivered, denied
topics rejected by ACL).

For a LAN-facing deployment also enable TLS (`listener 8883`, `cafile`,
`certfile`, `keyfile`), open only that port and configure the ESP32 firmware for
the authenticated/TLS endpoint. The firmware ships with a plain `WiFiClient`;
adding `WiFiClientSecure` is required for TLS. This was not tested as part of
this repository (no hardware was available).

## Smoke testing with mosquitto clients

```powershell
# Subscribe to all telemetry
docker exec smartwaste-mosquitto mosquitto_sub -h 127.0.0.1 -p 1883 -t 'smartwaste/bin/+/data' -v

# Publish a single valid reading for an already-registered BIN001 (depth 40 cm)
docker exec smartwaste-mosquitto mosquitto_pub -h 127.0.0.1 -p 1883 `
  -t 'smartwaste/bin/BIN001/data' `
  -m '{"bin_id":"BIN001","distance_cm":14.0,"fill_percentage":66.0,"status":"MONITOR","sensor_status":"OK","timestamp":"2026-12-18T11:05:00Z","message_id":"manual-001"}'
```

The timestamp must be within `MAX_CLOCK_SKEW_SECONDS` (default 300 s) of the
server clock; a future timestamp is rejected as `rejected_future`. Replace the
timestamp with the current UTC time when repeating this manually.

## Restart behavior

- The backend's MQTT client reconnects automatically; while disconnected,
  health reports `mqtt.connected: false` and telemetry is not ingested.
- During a broker restart, publishers reconnect and continue publishing.
  Messages published while a client is disconnected are dropped (the simulator
  counts them as `dropped_disconnected`); MQTT QoS 0 / clean sessions are used.
- After a broker restart the backend re-subscribes to both wildcard topics.
