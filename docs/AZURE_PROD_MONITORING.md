# Azure PROD in der vorhandenen Observability-Plattform

**HDN-400** ergänzt fünf Diagnosealarme zu den fünf lokalen Betriebsregeln.
Die zehn Regeln sind für die isolierte Validierung vorgesehen. Historische
Live-Nachweise unten gelten nur für den damaligen Stand. Maßgeblich ist das
[Rollout-Runbook](../azure/BACKEND_ERROR_ROLLOUT.md).

## Auftrag / Plan 23.11.2026

Jin beauftragt kostenlose PROD-Alarmierung, bevorzugt bestehendes Grafana und
bestätigt Discord plus E-Mail. Neue Azure-Metriken und Regeln ergänzen, vorhandene
Hetzner-/ST-Ziele und Empfänger erhalten. Keine ST-Anwendungs- oder DB-Neustarts.

1. Azure erzeugt minütlich wenige aggregierte Gauges ohne Nutzdaten; bestehendes
   Caddy liefert nur den exakten Metrikpfad, nur GET vom Monitoringhost und mit
   eigenem HTTP-Basic-Auth-Zugang über HTTPS. Kein öffentlicher Exporter-Port.
2. Prometheus liest minütlich; Passwort nur als geschützte password_file im
   gemounteten targets/private-Verzeichnis. Vorhandene Konfiguration sichern,
   Kandidat mit promtool prüfen, bestehenden Datei-Inode erhalten und SIGHUP-
   Reload statt Neustart verwenden. Alle bisherigen Targets müssen erhalten bleiben.
3. Azure-Alertregeln separat provisionieren, keine vorhandenen Regeln verändern.
   Zusätzliche spezifische Routingzweige für Azure an bestehenden Discord und
   neuen E-Mail-Kontakt, ohne globale Default-Policy umzuschreiben.
4. SMTP erst mit von Jin bereitgestelltem Gmail-App-Passwort aktivieren; dafür
   nur Grafana mit gleichem Image/Volume und geprüftem SMTP-Override neu erstellen.
5. Prometheus-Target, alle Regelzustände und Testnachrichten in beiden Kanälen prüfen.

Ein UptimeRobot-Free-Monitor ist außerhalb der Plattform aktiv. API/Auth werden
zusätzlich ergänzt. Healthchecks wird nicht aktiviert. Kleine bestehende Compute-/
Netzlast, kein neues Azure-SKU, Abonnement, SMS oder Trial; Freitraffic/Tarife
unterliegen weiterhin dem bestehenden Vertrag. Keine automatische Tarifumstellung.

## Metriken und Regeln

`job=azure-prod`, `location=azure`, `environment=production`. Feste Labels für
VM, vier Kerncontainer und zwei Dateisysteme; keine Personen-/Token-/IP-Labels.
Backups: letzter Versuch, letzter Erfolg und Deadline am Folgetag 03:30 Berlin
(03:00-Lauf plus 30 Minuten Grace). Collector-/Scrape-Ausfälle müssen eigenständig
alarmieren; unveränderte alte Erfolgsmeldungen dürfen nicht als neue Backups gelten.
Die Deadline ist keine garantierte 24h-RPO-Obergrenze.

Ein fehlender SMTP-Zugang blockiert E-Mail, nicht bereits funktionsfähige Discord-
Zustellung. Gesundheitsalarme verwenden Pending-Zeit gegen kurze Backup-Pausen.
Disk 80/90 %, RAM 90 %, Frische 3 Minuten; Regeln und Dashboard sind versioniert.

Secrets und Laufzeitdaten: `.env`, targets/private und SMTP-Passwortdatei niemals
in Git. Keine Zugangsdaten oder Webhook-URLs in Ausgaben oder Screenshots.

## Aktivierter Stand 23.11.2026

Azure-Target up; neun neue Regeln fehlerfrei ausgewertet, 14 bisherige Regeln
erhalten. Spezifisches Routing an Discord Hanmaum DEV und Azure PROD Mail aktiv.
Ein temporärer Testalarm traf beide Receiver; Grafana registrierte je einen
Versandversuch ohne Benachrichtigungs-Warnungen/-Fehler. Eingang bei Empfängern
noch persönlich bestätigen. Testregel anschließend entfernt.

Eigenes SMTP-App-Passwort nach versehentlicher Sichtbarkeit der ersten Version
ersetzt, STARTTLS-Authentifizierung geprüft, ausschließlich Grafana neu gestartet.
Das alte App-Passwort muss der Kontoinhaber noch bei Google widerrufen. Das
Compose-Overlay liest den geschützten Passwort-Mount beim Start; beim Austausch
des Dateiinhalts ist ein Grafana-Neustart erforderlich.
