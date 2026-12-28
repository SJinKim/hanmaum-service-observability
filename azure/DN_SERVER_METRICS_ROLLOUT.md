# HDT-274: Endpunkte des dn-servers in Azure-Grafana

Status: vorbereitet, noch nicht live.

## Was sich ändert

- Prometheus fragt alle 30 Sekunden `ecosystem-dn-backend-prod:8080/actuator/prometheus` ab.
- Dafür hängt Prometheus zusätzlich im Netz `hanmaum-azure-prod-edge`. Bisher war dort nur Grafana.
  Kein Host-Port und keine Caddy-Route. Andere Container in diesem Netz können Prometheus auf
  Port 9090 ohne Anmeldung lesen. Es enthält nur technische Messwerte, keine Personendaten.
- Dashboard „DN Server – Endpunkte“. Dieselbe Datei liegt für ST in graceops-edge unter
  `migration/st/dashboards`. Änderungen immer in beiden Repos nachziehen.
- Zwei Alarme über den vorhandenen Kontaktpunkt „Azure PROD“ (E-Mail und Discord):
  Backend seit drei Minuten nicht erreichbar; mindestens fünf 5xx in fünf Minuten bei mehr als
  fünf Prozent Fehleranteil.

## Vor dem Ausrollen

- Die Live-Dateien unter `/opt/hanmaum-observability-azure` entsprechen keinem Git-Stand
  (geprüft am 24.12.2026). Deshalb nicht überschreiben, sondern nur die folgenden Ergänzungen
  einspielen. Die Loki-Teile aus HDN-400 gehören nicht zu diesem Rollout.
- `hanmaum_prod_backup_pause_pending` fehlt live noch (geprüft am 24.12.2026). Bis der Collector
  diese Metrik liefert, meldet der Ausfallalarm auch die Pause während des Nachtbackups, falls
  das Backend dabei länger als drei Minuten steht.

## Reihenfolge

1. Unter `/opt/hanmaum-observability-azure/azure` `compose.yml` und `prometheus/prometheus.yml` sichern.
2. In `prometheus.yml` den Job `spring-services` ergänzen, in `compose.yml` beim Dienst
   `prometheus` das Netz `edge`. Mit `docker compose config -q` und `promtool check config` prüfen.
3. `docker compose up -d --no-deps prometheus`. Das Volume mit den Messwerten bleibt erhalten.
4. `up{job="spring-services"}` muss 1 sein und `up{job="azure-prod"}` weiterhin 1.
5. `dn-server-endpoints.json` und `alerting/dn-server.yml` ablegen, dann
   `docker compose restart grafana`. Zwei neue Regeln müssen den Zustand „Normal“ haben.
6. Von außen prüfen: `https://dn-api.prod.hanmaum.de/actuator/prometheus` darf nicht 200 liefern.

## Rückweg

Gesicherte Dateien zurückspielen und Prometheus neu erstellen. Für die Regeln eine
Provisionierungsdatei mit `deleteRules` für `azure-prod-dn-server-down` und
`azure-prod-dn-server-5xx` ablegen und Grafana neu starten. Das Backend wird nie neu gestartet.

Sobald der Fehlerversand aus HDT-49 läuft, melden „Azure PROD HTTP-5xx gehäuft“ und der neue
5xx-Alarm denselben Vorfall. Dann entscheiden, welcher bleibt.
