# HDN-400: Backendfehler in Azure-Grafana

Status: lokal vorbereitet, noch nicht live aktiviert. Story:
https://github.com/SJinKim/hanmaum-dn-server/issues/400.

## Ziel und Sicherheitsgrenze

Das Dashboard `azure-prod-backend-errors` zeigt bereinigte Backendfehler,
Request-IDs, technische Exception-Typen und Codepositionen. Rohmeldungen,
Querystrings, Bodies, Header, SQL-Inhalte und freie Exception-Texte werden vom
Azure-Shipper HDN-398 verworfen. Keine Personen-/Request-ID als Loki-Label.
Die vorhandene Hetzner-Loki-Instanz speichert PROD getrennt im Tenant `azure-prod`
für sieben Tage. Bestehende Logs bleiben im bisherigen Tenant `fake` mit
30 Tagen Aufbewahrung. Kein zusätzliches Azure-Produkt oder VM; vorhandene
Netzwerk- und Speichernutzung bleiben verbrauchsabhängig.

Loki-Tenants ersetzen keine Authentifizierung: Nur Edge darf den eingeschränkten
Gateway HDN-399 bereitstellen. Er erzwingt Tenant und getrennte Rollen. Loki hat
keine veröffentlichten Ports und hängt nicht im Anwendungsnetz `caddy-proxy`.
Das interne Netz `hanmaum-loki-gateway` enthält ausschließlich Loki und den
von Edge kontrollierten Proxy; die Quelle wird zusätzlich auf Azure-Egress
begrenzt. Interne Loki-Administratoren bleiben technisch vertrauenswürdig.

## Vorbedingungen

- Unabhängiges Security-Review für Redaktions-/Retention-/Gatewayänderung und
  Jins Merge. Keine eigenständige Abnahme durch den Autor.
- Bestehende Loki-/Alloy-/Grafana-Clients vollständig inventarisiert. Unbekannte
  Clients blockieren die Tenant-Umstellung. Datenvolume und alte Konfiguration
  nachweislich vorhanden; freier Speicher vor dem Start prüfen.
- Isolierte Persistenz-/Tenant- und Gatewaytests bestanden. Nur synthetische
  Logs verwenden. Backend PR #401 benötigt seinen eigenen Review-/ST-/PROD-Weg;
  ohne ihn fehlen Request-Korrelation und vollständige HTTP-5xx-Zähler.

## Reihenfolge der Betriebsänderungen

1. **Alte Clients vorbereiten.** Bestehendes Alloy erhält explizit `tenant_id =
   "fake"`; bestehende Grafana-Loki-Datenquelle erhält X-Scope-OrgID `fake`.
   Solange Loki auth_enabled=false hat, ist das kompatibel. Vorherige Dateien
   und Laufzeit-/Volume-IDs geschützt sichern; Alloy/Grafana prüfen.
2. **Nur Loki umstellen.** Geprüfte overrides.yml einbinden, auth_enabled=true
   und zusätzliches internes Gatewaynetz mit demselben Datenvolume übernehmen.
   Nur Loki kontrolliert neu erstellen, keine Apps/DB/Caddy anfassen. Bereitschaft,
   alte fake-Queries und 401 für anonyme Queries prüfen. Danach prod/fake mit
   synthetischen Markern gegenseitig negativ prüfen. Beobachtbare Unterbrechung
   und bestehende Alloy-Puffer beachten; keine garantierte verlustfreie Migration.
3. **Edge und Shipper aktivieren.** Edge führt ausschließlich sein eigenes
   freigegebenes Runbook aus. HDN-398 installiert zunächst deaktivierte Metriken;
   mindestens zwei Scrapes abwarten. Danach dediziertes Writer-Secret aktivieren,
   TLS-/Ready-/Versandprüfung und Queue-/Verlustzähler lesen.
4. **Azure-Grafana ergänzen.** Mit `scripts/render_loki_datasource.py:render`
   aus dem separaten Reader-Passwort die private Runtime-Datei erzeugen:
   `/etc/hanmaum-observability-azure/loki-datasource.json`. Rootgeschützter
   Secret-Transport, kein Klartext im Chat/Terminal/Git. Datei für den tatsächlichen
   Grafana-UID lesbar, andere Benutzer ausgeschlossen. Datei-Bindmount muss vor
   dem Start existieren; kein versehentliches Verzeichnis durch Compose erzeugen.
   Nur Grafana mit unverändertem Volume und den bisherigen Ressourcenlimits neu
   erstellen, damit der neue private Mount greift. Loki-Datenquellenhealth,
   bestehende Übersicht und neue Fehleransicht prüfen.
5. **Alarme prüfen.** Zehn lokale Regeln müssen provisioniert sein: fünf bisherige
   Betriebsregeln plus die fünf unten. Keine doppelten externen Regeln aktivieren.
   E-Mail und Discord über vorhandenen Kontaktpunkt testen. Einen harmlosen
   Pipeline-Canary verwenden, keine echte App-Exception provozieren. Bestehende
   Backend-/Login-/DB-/Backupfunktion anschließend prüfen und Ergebnis in #400
   dokumentieren; erst dann Story zur Abnahme übergeben.

Dieses Repository konfiguriert oder lädt Caddy nicht neu. Keine automatische
Deployment-Pipeline wird ergänzt.

## Alarme und Bedienung

| Regel | Auslösung | Verzögerung |
|---|---|---|
| HTTP-5xx gehäuft | mindestens 5 in 5 Minuten | 1 Minute |
| Fehler ohne HTTP-Zuordnung | mindestens 5 in 5 Minuten | 1 Minute |
| Übertragung gestört | aktiviert, aber letzter Versuch fehlerhaft | 2 Minuten |
| Übertragung veraltet | seit über 5 Minuten keine Bestätigung | 2 Minuten |
| Diagnose unvollständig | Puffer-/Leselimit in 10 Minuten erreicht | nächste Auswertung |

Auswertung minütlich, Collector ebenfalls minütlich; Zustellung ist kein
Echtzeitdienst. Einzelne Fehler bleiben im Dashboard auffindbar und lösen keinen
Häufigkeitsalarm aus. HTTP-Exception und ihr 5xx-Abschluss sollen nicht doppelt
pagen. Bei stiller Anwendung prüft der Shipper trotzdem das Ziel. Fehlende
Pipeline-Telemetrie alarmiert unabhängig von fehlenden Fehlerereignissen.

In Grafana: Dashboards → „Azure PROD — Backend-Fehler“, Zeitraum auswählen,
optional die Request-ID aus dem HTTP-Antwortheader einfügen. Request-ID wird als
JSON-String escaped. Logdetails enthalten ausschließlich bereinigte Felder.
Leere Treffer bei gesunder Pipeline können bedeuten, dass kein ERROR auftrat;
eine rote Pipelineanzeige muss zuerst behoben werden. Warnungen und nicht als
ERROR protokollierte Fehler werden nicht automatisch erfasst. Keine vollständige
Stacktrace-/User-Session-Rekonstruktion versprechen.

## Rückweg und Budgetgrenze

Neue Versandregeln zuerst pausieren, anschließend Shipper nach HDN-398 stoppen
und private Edge-Route nach HDN-399 zurücknehmen. Bestehende fünf Betriebsregeln
und deren Kontakte erhalten. Azure-Grafana kann mit vorherigem Compose und
demselben Volume zurückkehren. Keine Datenvolumes löschen.

Loki darf nach ersten azure-prod-Schreibvorgängen nicht blind auf auth=false
zurückgestellt werden: neue Tenant-Daten wären dann nicht sichtbar. Bevorzugt
auth=true mit vorbereiteten fake-Clients erhalten und nur neue Integration
entfernen. Ein früher Rückweg vor dem ersten PROD-Schreibvorgang stellt gesicherte
Loki-/Client-Konfigurationen zusammen wieder her. Retentionsverkürzung für
azure-prod ist absichtlich; nach Ablauf gelöschte Logs sind kein Backup.

Vorhandene Plattenwarnungen bleiben wirksam. Keine Speichervergrößerung oder
Bereinigung wird durch diesen Auftrag freigegeben. Nach drei Monaten echten
Verbrauch und Alarmhäufigkeit prüfen; kein neuer bezahlter Dienst vorgesehen.

## Reproduzierbare Validierung

`LOKI_MIGRATION_TESTS=1 python3 -m unittest discover -s tests` prüft u. a.
synthetische Logs vor/nach auth-Umstellung auf demselben Docker-Volume.
`python3 scripts/validate-azure-grafana-alerting.py` lädt alle zwölf Regeln und
beide Kontaktintegrationen in isoliertem Grafana ohne externen Versand.
Loki-verify, Alloy-fmt/validate, Promtool und Compose müssen ebenfalls bestehen.

## Verbindliche Vorprüfungen für HDN-400

- Den zentralen Azure-Scrape aus der versionierten prometheus/prometheus.yml verwenden.
  Vor dem Reload die geschützte Passwortdatei provisionieren und den Inhalt des
  Dateimounts mit dem freigegebenen Stand vergleichen. Bei abweichendem Inode
  den Reload abbrechen und die Mount-Aktualisierung separat planen.
- Die Grafana-Hilfsprogramme zusammen mit operator_guard.py installieren.
  Pro Entschlüsselung einen eigenen temporären Schlüssel unter
  /run/hanmaum-monitoring/grafana-transport.key bereitstellen (root, 0600,
  Verzeichnis 0700, tmpfs). Der Helfer verbraucht ihn auch bei Entschlüsselungsfehlern.
  Nach Abbruch vor der Entschlüsselung oder Prozessabbruch den Schlüssel im
  Operator-Cleanup entfernen. Frühere persistente Transportkeys nach Inventur
  widerrufen und entfernen. Reader-Datei vorab als UID 472, Modus 0400 bereitstellen.
- Vor der Umstellung die laufenden Regeln sichern. Erst nach beiden bestätigten
  Zustelltests den geprüften Regelstand ausrollen und die Neuladung verifizieren.
  Bei Abweichung den gesicherten Stand wieder bereitstellen und erneut laden.
  Kein Hilfsskript darf die zentrale versionierte Regeldatei überschreiben.
- Bei jedem Rückbau vor einer Änderung des Tenantmodus den gestoppten Shipper
  und die gesperrte Writer-Route nachweisen. Ein Restore mit deaktivierter
  Authentifizierung würde weitere PROD-Schreibvorgänge dem Legacy-Tenant mit
  30 Tagen Aufbewahrung zuordnen. Nach PROD-Writes den Tenantmodus beibehalten.
- Der Single-Node-Ring verwendet Loopback. Nach Neustart Ring und Readiness prüfen.
  Loki bei Wartung mindestens 60 Sekunden zum Herunterfahren lassen.
- Formatfehler und fehlende erwartete Reihen laufen über den Versandfehleralarm.
  Lücken, verworfene und gekürzte Einträge lösen einzeln den Verlustalarm aus.
  Die Queue-Tiefe dient der Diagnose. Ein kurzfristiger Puffer ist erwartbar,
  dauerhafter Versandstillstand wird über die Bestätigungsfrist überwacht.
- Die isolierten Tests prüfen PromQL und Schwellen aus den provisionierten
  Grafana-Regeln mit promtool. Grafana-Zustandswechsel, Kontaktzustellung und
  echte Gateway-Isolation zusätzlich mit dem synthetischen Ende-zu-Ende-Test abnehmen.

## Dateiübergabe und gesicherter Regelwechsel

1. Vor dem Grafana-Start die geprüften Dashboards, Dashboard-Provider und
   Datenquellen einschließlich der leeren loki.runtime.yaml aus azure/grafana
   bereitstellen. Dateien mit dem freigegebenen Commit vergleichen. Der
   Aktivierungshelfer aktualisiert diese Dateien nicht. Vor jedem Aufruf von deploy-azure-grafana.py
   prüfen, dass smtp-password und alerting-contacts.json als nicht leere
   private Dateien (UID 472, 0400) vorhanden sind.
2. Nach dem Start die Dashboard-UID azure-prod-backend-errors und loki-prod
   per Grafana-API prüfen. Verfügbarkeit von gap_total, state_error und beiden
   Fehlerzählern vor Alarmaktivierung bestätigen. Ein Anstieg der Zähler wird
   mit Prometheus increase geschätzt und kann an Fenstergrenzen extrapolieren.
3. Zuerst Azure #5 mit Pausenmetrik prüfen. Auf Hetzner elf Azure-Regeln
   bereitstellen. Nach dem Wechsel bleiben sechs externe Sicherheitsregeln
   aktiv, die fünf lokal übernommenen Regeln sind extern pausiert.
   Der nachfolgende Wechsel betrifft nur die erstmalige Verlagerung der fünf
   aktiven externen Betriebsalarme. Bei bereits erfolgtem Cutover den Iststand
   prüfen und diese Schritte überspringen. Während des Wechsels andere
   Provisionierung, automatische Reloads und Neustarts ausschließen.
4. Vor Auslieferung der pausierten Regeln complete-azure-alert-cutover.py mit
   action=prepare und rollback_sha256 des separat geprüften aktiven Ausgangsstands
   über JSON auf stdin ausführen. Die Datei unter STATE/<Hash>.before.yml
   und ihren Hash prüfen. Nach erfolgreicher lokaler Testzustellung die
   freigegebene neue Datei bereitstellen. Mit action=activate, demselben
   rollback_sha256, candidate (exakter neuer Dateiinhalt), email_test_success
   und discord_test_success (beide true) neu laden und den Beleg kontrollieren.
5. Bei fehlgeschlagenem Reload zuerst den aktiven Stand prüfen. Zum Rückweg
   die gesicherte Version über den regulären Deploymentweg wieder bereitstellen,
   dann action=restore mit demselben rollback_sha256 ausführen. Alle elf
   externen Regeln müssen aktiv sein. Die fünf lokalen Duplikate anschließend
   in der lokalen Provisionierung mit isPaused=true bereitstellen und über
   POST /api/admin/provisioning/alerting/reload in Azure-Grafana neu laden.
   Über GET /api/v1/provisioning/alert-rules auf beiden Instanzen für jede
   der fünf UIDs genau eine aktive Regel nachweisen. Währenddessen Zustellung
   überwachen. Nur der letzte erfolgreiche activate-Lauf schreibt receipt.json.
   Jeder neue Aufruf entfernt den alten Beleg vor der Prüfung.
