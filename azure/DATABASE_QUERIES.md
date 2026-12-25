# HDT-101: PROD-Datenbank in Azure-Grafana abfragen

Status: vorbereitet, noch nicht auf PROD aktiviert. Vor der Aktivierung gibt Jin
die Spaltenliste, das Zugriffsmodell und die Verbindung ohne TLS frei.
Ticket: https://hanmaum.atlassian.net/browse/HDT-101

## Aufbau

Die Datenquelle „DN PROD Datenbank (nur lesen)“ verbindet sich über das private
Docker-Netz `ecosystem-postgres_default` mit `hanmaum_dn`. Kein veröffentlichter Port.
Der Login `grafana_reader` ist von Anwendung, Superuser und `jin_readonly` getrennt.
Rolle, Rechte und HBA verwaltet `scripts/setup-grafana-reader.py` in `hanmaum-azure-infra`.

| Grenze | Wert |
|---|---|
| Rechte | `SELECT` nur auf einzeln freigegebene Spalten, sonst nichts |
| Andere Datenbanken | per HBA gesperrt, auch Keycloak |
| Verbindungen | 2 in Grafana, höchstens 3 in PostgreSQL |
| Zeitgrenzen | Abfrage 30 s, Sperre 2 s, Leerlauf 5 min |
| Ergebnis | höchstens 5.000 Zeilen |

Schreiben, DDL und fremde Spalten verhindern die PostgreSQL-Rechte. Die Zeitgrenzen
sind Voreinstellungen: Wer SQL senden darf, kann sie dauerhaft ändern, auch für neue
Sitzungen, und ebenso das Passwort der Rolle. Danach meldet sich Grafana womöglich nicht mehr an.

Zurücksetzen auf der VM als root, nicht während des Nachtbackups. Ein erneutes `apply` allein
reicht nicht, es setzt bei vorhandener Rolle nur die Rechte:

```bash
python3 setup-grafana-reader.py remove
python3 setup-grafana-reader.py apply
docker restart ecosystem-grafana-prod
```

## Was lesbar ist

Maßgeblich ist `SCOPE` in `setup-grafana-reader.py`. Enthalten sind Status-, Datums- und
Zählwerte, zum Beispiel aus `attendance_logs`, `members`, `notifications`, `user_training`,
`guide_worship_reports` und `flyway_schema_history`.

Nicht enthalten sind Mitglieds- und Konto-IDs, Namen, Kontaktdaten, Freitexte, Tokens und
alle Neuankömmlings-, Familien-, Einwilligungs- und Fehlzeitentabellen. Eine Zeile lässt
sich damit keiner Person direkt zuordnen. Kleine Gruppen können trotzdem Rückschlüsse
erlauben, deshalb Ergebnisse nicht weitergeben.

- `SELECT *` schlägt mit `permission denied` fehl. Spalten einzeln nennen.
- Neue Tabellen und Spalten sind unsichtbar, bis `SCOPE` ergänzt und `apply` erneut
  ausgeführt wurde.
- Personenfelder sind verschlüsselt und hier weder lesbar noch durchsuchbar. In Grafana
  liegt kein Schlüssel dafür.

Alle lesbaren Spalten anzeigen:

```sql
SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position
LIMIT 500;
```

## Beispiele

Explore öffnen, „DN PROD Datenbank (nur lesen)“ wählen, auf „Code“ und Format „Table“ stellen.

Check-ins pro Tag und Termin:

```sql
SELECT l.attendance_date, d.title, count(*) AS check_ins
FROM attendance_logs l
JOIN attendance_definitions d ON d.id = l.definition_id
WHERE l.attended AND l.deleted_at IS NULL
  AND l.attendance_date >= current_date - 60
GROUP BY l.attendance_date, d.title
ORDER BY l.attendance_date DESC, d.title
LIMIT 100;
```

Hängende oder abgebrochene Kursanmeldungen:

```sql
SELECT t.name, a.external_course_id, a.status, a.created_at, a.updated_at
FROM course_application_attempts a
JOIN training t ON t.id = a.training_id
WHERE a.status <> 'CREATED' AND a.deleted_at IS NULL
ORDER BY a.created_at DESC
LIMIT 100;
```

Zuletzt ausgeführte Migrationen:

```sql
SELECT version, description, installed_on, execution_time, success
FROM flyway_schema_history
ORDER BY installed_rank DESC
LIMIT 20;
```

Keine Treffer zeigt Grafana als leeres Ergebnis. SQL-Fehler, `statement timeout` und
Verbindungsfehler erscheinen als rote Meldung.

## Wer Zugriff hat

Grafana OSS kennt keine Rechte pro Datenquelle. **Jedes angemeldete Konto der Organisation,
auch ein Viewer, kann über die Query-API SQL senden.** Ordner- und Dashboardrechte ändern
daran nichts. Deshalb gilt:

- In der Organisation gibt es nur Konten, die diese Daten sehen dürfen. Vor der Aktivierung
  unter Administration → Users prüfen, fremde Konten blockieren die Aktivierung.
- Wird später ein Konto ohne DB-Zugriff gebraucht, bekommt es eine eigene Organisation.
- Anonymer Zugriff, Snapshots und öffentliche Dashboards sind abgeschaltet.
- Query-Historie und gespeicherte Abfragen liegen in Grafanas eigener Datenbank. Keine
  Personendaten in SQL schreiben. Keine Alarme auf diese Datenquelle legen, weil Alarme
  Werte per E-Mail und Discord verschicken können.

## Nachtbackup

Das Backup um 03:00 Uhr bricht ab, wenn im DB-Netz ein unbekannter Container läuft oder
eine fremde Sitzung offen ist. Grafana trägt deshalb das Label
`com.hanmaum.backup.writer=true`: Das Backup hält es zusammen mit Backend und Keycloak an
und startet es danach wieder.

- Grafana und die lokalen Alarme fehlen während dieser Pause.
- Das Backup wartet höchstens 60 Sekunden, bis alle drei wieder gesund sind. Startet Grafana
  nicht rechtzeitig, gilt der Lauf als fehlgeschlagen und der Upload entfällt.
- **Bleibt Grafana ungesund, entfällt auch jedes weitere Backup.** Jeder neue Lauf wartet zuerst
  auf die gespeicherten Container und bricht vor dem Dump ab.
- Die externe Regel „Kerncontainer nicht bereit“ ignoriert Grafana nur während der Pause.

Wiederanlauf, wenn `/etc/hanmaum-backup/paused-writers.json` nach dem Lauf noch existiert:

1. Ursache beheben, bis Backend, Keycloak und Grafana `healthy` sind. Grafana dabei möglichst nicht
   neu erstellen: Die Datei enthält Container-IDs, und eine neue ID kennt das Backup nicht.
2. Wurde Grafana doch neu erstellt, die Datei nicht löschen. Darin nur die ID, die `docker inspect`
   nicht mehr findet, durch die neue ersetzen:
   `docker inspect -f '{{.Id}}' ecosystem-grafana-prod`.
3. `python3 /opt/hanmaum-backup/daily-postgres-backup.py --resume-only` ausführen. Die Datei muss
   danach weg sein. Den ausgefallenen Lauf holt erst das nächste Nachtbackup nach.

## Aktivierung

Nicht zwischen 02:30 und 04:00 Uhr. Keine anderen Container neu starten.

1. Grafana-Konten prüfen. Im externen Prometheus muss
   `hanmaum_prod_backup_pause_pending{job="azure-prod"}` einen Wert liefern. Am 24.12.2026 fehlte die
   Metrik live noch. Ohne sie greift die Ausnahme für die Backup-Pause nicht, dann zuerst den
   Collector ausrollen. Danach die geänderte externe Alarmregel über „Deploy Observability“ ausrollen.
2. Rolle anlegen, auf der VM als root: `python3 setup-grafana-reader.py apply`.
   Das Passwort entsteht dort in `/etc/hanmaum-observability-azure/db-reader` und wird nie
   angezeigt. `not_in_this_schema` nennt Spalten, die PROD noch fehlen.
3. Bisherige `azure/compose.yml` und das Verzeichnis `provisioning` sichern. Die Live-Dateien
   entsprechen keinem Git-Stand (geprüft am 24.12.2026), deshalb **nicht überschreiben**, sondern nur
   ergänzen:

   - `azure/compose.yml`, Dienst `grafana`: Label `com.hanmaum.backup.writer`, die Variablen
     `GF_DATAPROXY_ROW_LIMIT`, `GF_SNAPSHOTS_ENABLED` und `GF_PUBLIC_DASHBOARDS_ENABLED`, der Mount
     `db-reader` und das Netz `database`
   - `azure/compose.yml`, oberster Abschnitt `networks`: das externe Netz `database`
   - `azure/grafana/provisioning/datasources/dn-prod-postgres.yml` als neue Datei

   Der Mount `loki-datasource.json` gehört zu HDN-400 und nicht hierher. Fehlt seine Datei auf der VM,
   lässt sich Grafana nicht erstellen. Dann:

   ```bash
   cd /opt/hanmaum-observability-azure
   docker compose -f azure/compose.yml config --quiet
   docker compose -f azure/compose.yml up -d --no-deps grafana
   ```

4. „Save & test“ der Datenquelle und die Beispiele oben ausführen. `SELECT email FROM members`
   muss `permission denied` liefern.
5. Backup prüfen, bevor die Nacht kommt. Die Ausgabe muss `3` sein, es wird nichts angehalten:

   ```bash
   cd /opt/hanmaum-backup && python3 -c "
   import importlib.util as u
   s = u.spec_from_file_location('b', 'daily-postgres-backup.py'); b = u.module_from_spec(s)
   s.loader.exec_module(b); print(len(b.writers()))"
   ```

6. Messen, wie lange Grafana bis `healthy` braucht. Das startet nur Grafana neu:

   ```bash
   docker restart ecosystem-grafana-prod
   timeout 120 sh -c 'n=0; until [ "$(docker inspect -f "{{.State.Health.Status}}" ecosystem-grafana-prod)" = healthy ]; do sleep 1; n=$((n+1)); done; echo "$n Sekunden"'
   ```

   Es müssen deutlich unter 60 Sekunden sein, weil nachts Backend und Keycloak gleichzeitig starten.
   Sonst den Rückweg gehen, bevor die Nacht kommt.
7. Am nächsten Morgen den Backupstatus und Grafana prüfen.

## Rückweg

Nur wenn `/etc/hanmaum-backup/paused-writers.json` nicht existiert, sonst zuerst den Wiederanlauf
unter „Nachtbackup“ abschließen.

1. Gesicherte `compose.yml` und `provisioning` zurückspielen, danach nur Grafana neu erstellen.
   Ohne die Datei `dn-prod-postgres.yml` bleibt der Eintrag in Grafana stehen: einmal unter
   Connections löschen oder per `deleteDatasources` entfernen.
2. Auf der VM: `python3 setup-grafana-reader.py remove`. Das beendet offene Sitzungen und
   entfernt Rolle, Rechte, HBA-Block und Passwortdatei. Daten bleiben unverändert.

Sofort sperren, ohne etwas umzubauen: `ALTER ROLE grafana_reader NOLOGIN;` und die offenen
Sitzungen beenden.

Bestehen bleibt nur der Entzug von `lo_creat`, `lo_create` und `lo_from_bytea` für `PUBLIC`.
Die Anwendung nutzt keine Large Objects.

## Offene Entscheidung: TLS

Die Verbindung ist wie auf ST unverschlüsselt (`sslmode: disable`), weil beide Container auf
derselben VM im privaten Docker-Netz laufen. Das Passwort ist per SCRAM geschützt. Sobald
Grafana und Datenbank auf verschiedenen Hosts laufen, ist TLS Pflicht.
