# Azure-Grafana: aktive Alarme und externe Ausfallsicherung

**HDN-400** ergänzt fünf Diagnosealarme zu den fünf lokalen Betriebsregeln.
Die zehn Regeln sind für die isolierte Validierung vorgesehen. Historische
Live-Nachweise unten gelten nur für den damaligen Stand. Maßgeblich ist das
[Rollout-Runbook](../azure/BACKEND_ERROR_ROLLOUT.md).

## Rollout der Backup-Alarme

Zuerst den Collector aus Azure #5 ausrollen und die Pausenmetrik prüfen.
Danach die elf externen Regeln provisionieren, bevor der Cutover die fünf
lokal übernommenen Regeln umschaltet. Sechs externe Regeln bleiben aktiv.
Bei einem Rollback den neuen Regelsatz mit allen elf Regeln verwenden.

Ein fehlgeschlagener Versuch oder ungültiger Status alarmiert bei der
nächsten Auswertung. Für die Frist um 03:30 Uhr Berlin gelten zehn Minuten
Karenz. Diese Zeiten gelten lokal und in den externen Ersatzregeln.
Nur bei gesetztem Pausensignal für dieselbe Instanz entfallen Alarme
für dn_backend, keycloak und grafana. PostgreSQL und alle anderen bleiben überwacht.
Die externe Instanz alarmiert nach zehn Minuten Pause oder nach zwei
Minuten ohne Pausensignal bei erfolgreichem Scrape. Bei Scrape-Ausfall
greift der bestehende Zielalarm. Testzustellung und Widerruf des bisherigen
App-Passworts vor Betriebsfreigabe bestätigen.

## Historischer Auftrag / 24.11.2026

Jin beauftragt erreichbares, fertig vorbereitetes Azure-Grafana einschließlich
wichtiger Alarme. Der vorherige reine Dashboard-Betrieb wird damit erweitert.
Domain: `https://grafana.prod.ldn-hanmaum.de`. Anmeldung, TLS und Datenquelle
funktionieren; das PROD-Dashboard ist als Organisations-Startseite eingestellt.

## Fünf Regeln auf Azure

| Alarm | Bedingung | Stabilität vor Auslösung |
|---|---|---|
| Dateisystem-Warnung | OS- oder DB-Dateisystem über 80 % | 2 Minuten |
| Dateisystem kritisch | über 90 % | 2 Minuten |
| RAM hoch | über 90 % genutzt, aus MemAvailable | 2 Minuten |
| Backup fehlgeschlagen | letzter Backupversuch erfolglos | 2 Minuten |
| Nachtbackup überfällig | Deadline am Folgetag des letzten Erfolgs, 03:30 Europe/Berlin, überschritten | 2 Minuten |

Auswertung minütlich; Erholungszeit zwei Minuten. Backup-Deadline berücksichtigt
Sommer-/Winterzeit. Fehlende Daten und Abfragefehler werden als NoData/Error
behandelt, nicht als erfolgreicher Normalzustand. Keine automatischen Neustarts,
Datenlöschungen oder Kapazitätserweiterungen durch Alarme.

Alle fünf Regeln sind provisioniert, aktiv, fehlerfrei ausgewertet und in der
Gruppe Azure PROD im Ordner Azure PROD Alerts sichtbar. Der gemeinsame Kontakt
Azure PROD hat E-Mail an hanmaum.dev@gmail.com und den bereits freigegebenen
Discord-Kanal. Jede Integration wurde über den Grafana-13-Test-Endpunkt geprüft;
beide Antworten hatten status=success. Das belegt erfolgreichen Versand durch die
Integration, nicht den manuellen Eingang im jeweiligen Mail-/Discord-Client.

Gruppierung nach Ordner, Alarm, Instanz und Dateisystem; erste Nachricht nach
30 Sekunden, Gruppenintervall fünf Minuten, Wiederholung zwölf Stunden. Eine
gleichzeitig überschrittene 80-/90-%-Grenze erzeugt unterschiedliche Schweregrade.

## Vier Regeln bleiben außerhalb von Azure

Die externe Installation prüft weiterhin Scrape-Ausfall, Collector-Fehler,
veraltete Metriken und Containerbereitschaft. Sie überwacht nun sieben feste
Containerlabels: DN, Keycloak, PostgreSQL, Edge, Grafana, Prometheus und Exporter.
Damit kann sie auch einen Ausfall der Azure-Überwachung melden. Alle sieben
externen Container-Gauges wurden live mit Wert 1 nachgewiesen.

Erst nach den erfolgreichen lokalen Zustellungstests wurden die fünf verlagerten
Regeln auf Hetzner pausiert, nicht gelöscht. Vier externe Azure-Regeln und alle
14 anderen bestehenden Regeln bleiben erhalten. Keine ST-Anwendung, Datenbank
oder andere Monitoring-Container neu gestartet. Auf Azure wurde ausschließlich
Grafana neu erstellt; sein persistentes Volume und alle 22 anderen Container
blieben erhalten. Kein neues Azure-SKU, kein kostenpflichtiger Monitoring-Tarif.

## Geheimnisse und Provisionierung

SMTP-Passwort und Kontaktpunkt mit Discord-Webhook liegen ausschließlich in
geschützten Dateien unter /etc/hanmaum-observability-azure (UID 472, Mode 0400).
Transport zur VM über RSA-OAEP-verschlüsselte Blöcke, kein Klartext in Azure-
Run-Command-Aufrufen, Git oder Logs. Das bereits erneuerte Gmail-App-Passwort
wurde für denselben freigegebenen Monitoring-Zweck übernommen. STARTTLS und
Zertifikatsprüfung bleiben aktiv.

Die versionierte contacts.runtime.yaml enthält ausschließlich einen leeren
Mountpoint. Docker legt die geschützte Kontaktdatei darüber; der echte Webhook
wird niemals in diesen getrackten Dateipfad geschrieben. Die Platzhalterdatei
ist nötig, damit Docker keinen neuen Mountpoint im read-only Elternmount anlegen
muss. Geheimnisse nicht in Provisionierungs-Exporte oder Screenshots übernehmen.

## Validierung und Rückweg

Die damaligen lokalen Tests und ein isolierter Grafana-Test prüfen
Ressourcen-/Netzgrenzen, fünf aktive Regeln, Empfänger und Routing. Der funktionale
Validator hat kein Netz; er kann keine Testnachrichten nach außen schicken.
Live: Anmeldung im Browser, fünf Regeln sichtbar, beide Integrationstests
erfolgreich. Bereits vorhandene 80-%-Speicherwarnung ist firing; die anderen
vier lokalen Regeln sind normal. Das ist ein echter Betriebsbefund, kein Test.

Bei Ausfall der lokalen Alarmierung zuerst die fünf externen Regeln wieder
aktivieren; die sechs externen Sicherheitsregeln laufen weiter. Gesicherte
Vorstände liegen geschützt auf beiden Hosts. API-Helfer und Quelldateien ändern
keine DNS-, NSG-, RBAC- oder Keycloak-Einstellungen. Persönliche Grafana-
Benutzer/Änderungen bleiben ohne eigene Offsite-Sicherung; die DN-/Keycloak-
Backups enthalten Grafanas SQLite-DB nicht. Die Alarmdefinitionen selbst sind
reproduzierbar versioniert.
