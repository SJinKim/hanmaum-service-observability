# Eigener Azure-PROD-Zugang

**HDN-400** ergänzt fünf Diagnosealarme zu den fünf lokalen Betriebsregeln.
Die zehn Regeln sind für die isolierte Validierung vorgesehen. Historische
Live-Nachweise unten gelten nur für den damaligen Stand. Maßgeblich ist das
[Rollout-Runbook](../azure/BACKEND_ERROR_ROLLOUT.md).

Aktuelle Fortschreibung 24.11.2026: Jin beauftragt nun auch Alarme direkt auf
Azure. Fünf Regeln und beide Benachrichtigungskanäle sind aktiviert, vier externe
Sicherheitsregeln bleiben auf Hetzner. Siehe [aktueller Alarmbetrieb](AZURE_PROD_ALERTING.md).
Die nachfolgenden Angaben zum abgeschalteten Alert-Engine und fehlendem lokalen
SMTP beschreiben ausschließlich den vorherigen Dashboard-Erstaufbau.

**HDT-101** bereitet einen lesenden SQL-Zugang zu `hanmaum_dn` vor. Damit gilt die unten
beschriebene Trennung vom DB-Netz für Grafana nicht mehr, für Prometheus und Exporter schon.
Siehe [Datenbankabfragen](../azure/DATABASE_QUERIES.md).

## Auftrag und Grenzen

Jin beauftragt eine eigene Grafana-Instanz auf Azure und nennt
`grafana.prod.ldn-hanmaum.de`. Vorhandene PROD-VM weiterverwenden, keine neue
Azure-Ressource, kein Resize, kein kostenpflichtiges Monitoring-Abonnement.
Technische Architekturfortschreibungen bleiben Proposed, soweit nicht explizit
von Jin entschieden. Keine Änderung von ST-Apps, DBs, RBAC oder SSH-Regeln.

## Kleiner Betriebsumfang

`azure/compose.yml` enthält ausschließlich Grafana, Prometheus und einen
Textfile-Exporter. Der Exporter liest nur bereits erzeugte aggregierte Gauges;
kein Docker-Socket, Host-PID, Root-Dateisystem oder direkter DB-Zugriff. Ein
internes Netz für Metriken, nur Grafana zusätzlich im vorhandenen Edge-Netz (mit HDT-274 auch Prometheus, siehe
[Rollout](../azure/DN_SERVER_METRICS_ROLLOUT.md)).
Keine veröffentlichten Hostports, öffentliche Zugriffe ausschließlich über
Caddy/TLS und Grafana-Anmeldung. Keine anonyme Ansicht/Selbstregistrierung.

Die vorhandene externe Grafana-/Prometheus-Installation alarmiert weiterhin
bei Azure-Ausfällen. Die neue lokale Instanz ist vorerst für PROD-Dashboards;
ihr Alert-Engine ist abgeschaltet, damit keine doppelten Alarme entstehen.
Bei VM-Ausfall ist auch das lokale Dashboard nicht verfügbar. Externe
Überwachung bleibt deshalb erforderlich. Hetzner-ST-Konfiguration bleibt erhalten.

## Kapazität und Abwägung

Aktuelle Ressourcen vor jedem Rollout erneut prüfen.
RAM-Limits: Grafana 384 MiB, Prometheus 256 MiB, Exporter 64 MiB, zusammen
704 MiB. CPU-Limits zusammen 0,85 Kerne, keine reservierten Kerne. Limits
schützen andere Dienste, können bei komplexen Abfragen aber Grafana verlangsamen
oder Container bei Speichermangel neu starten. Für wenige Gauges und Entwickler
dimensioniert, keine Zusage für große Dashboards oder Logsammlung.

Prometheus hält sieben Tage oder 512 MB persistierte Blöcke; WAL/Head und
Dateisystem-Metadaten kommen hinzu. Keine harte 512-MB-Diskquote. Logrotation
je Container auf zweimal 5 MB begrenzt. Images und Volumes brauchen zusätzlich
Platz. Deployment verlangt vor Pull mindestens 8 GiB frei, danach mindestens
6 GiB frei und unter 90 % Belegung. Bestehende Speicherwarnung bleibt aktiv.
Kein bezahltes SKU neu; bestehende VM und Datenträger werden zusätzlich genutzt.

## Zugang, Daten und Wiederherstellung

Eigener zufälliger Bootstrap-Administrator, Passwort und dauerhafter
Grafana-Secret-Key nur in geschützten Dateien. Auf die VM ausschließlich als
RSA-OAEP-verschlüsselter Transport; keine Klartextsecrets in Run-Command-Aufrufen,
Compose-Umgebung, Git oder Ausgaben. Kein Kopieren des Gmail-App-Passworts.

Grafana nutzt für die kleine Einzelinstanz SQLite im persistenten Docker-Volume.
Das vereinfacht den Betrieb; es ist keine hochverfügbare Installation. Dashboards
und Datenquelle sind reproduzierbar provisioniert. Persönliche Änderungen und
lokale Grafana-Benutzer sind dadurch nicht automatisch offsite gesichert; die
gepaarten DN-/Keycloak-Backups enthalten diese neue Grafana-DB **nicht**.
Prometheus-Historie ist lokale, entbehrliche Sieben-Tage-Historie.
Vor erweiterten persönlichen Dashboards/Benutzern eine eigene Grafana-Sicherung
und später bei Bedarf Keycloak-SSO einrichten. Kein Eingriff in DN-/Keycloak-DBs.

## Prüfung und Rückweg

Compose rendern, Prometheus mit promtool prüfen, Isolationstests und vollständige
Caddy-Validierung ausführen. Live alle 20 bisherigen Container mit unverändertem
Startzeitpunkt nachweisen; lokale Metrikabfrage und provisioniertes Dashboard
prüfen. Neue Route unter gemeinsamem Caddy-Lock aktivieren, Originaldatei sichern,
bei Reload-Fehler zurückschreiben. Keine Anwendung neu starten.
Zum Abschalten später ausschließlich diesen Compose-Stack stoppen, Volumes
behalten und die neue Caddy-Importzeile zurücknehmen; bestehende externe
Alarmierung bleibt dabei aktiv. Keine automatische Löschroutine.

## Live-Zwischenstand 23.11.2026

Drei neue Container gestartet, Grafana und Prometheus healthy, Textfile-Metriken
lesbar, lokales Scrape-Target up, provisioniertes Dashboard per authentifizierter
API nachgewiesen. Alle 20 vorherigen Container mit unverändertem Startzeitpunkt
weiter aktiv. Keine Disks vergrößert,
VMs oder Azure-SKUs angelegt. Lokale Isolationstests (fünf neue plus vier bestehende)
bestanden; Compose und promtool erfolgreich geprüft.

Nach Jins Anmeldung und konkreter Speicherfreigabe ist der A-Eintrag mit TTL 300
bei Netcup gespeichert; alle fünf autoritativen Nameserver und Cloudflare liefern
die bestätigte PROD-IP. Caddy-Konfiguration vollständig validiert und ohne
Containerneustart neu geladen. Zertifikatsprüfung per HTTPS gegen die bestätigte
IP bestanden; `/login` HTTP 200, `/api/search` ohne Anmeldung 401, `/metrics` und
`/debug/pprof/` 404. Authentifizierte Prometheus-Datenquellenprüfung liefert OK.
Kein TLS-Bypass; `curl --resolve` wurde ausschließlich benutzt, um den noch
negativen lokalen DNS-Cache zu umgehen. Lokaler Cache-Flush durch Jin angefragt,
weil nichtinteraktives sudo nicht verfügbar ist; keine DNS-/VPN-Umstellung.
Bootstrap-Zugang ausschließlich im privaten Zugangsspeicher aufbewahren.
