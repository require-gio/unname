# unname

[English](../README.md)

**Verbergen Sie persönliche Daten, bevor Sie ein Dokument weitergeben oder Text in einen KI-Chat einfügen.** unname erkennt Namen, Anschriften, Bankdaten und weitere sensible Angaben direkt auf Ihrem Computer. Sie können jede Änderung prüfen, bevor Sie eine Kopie speichern. Ihr Original bleibt unverändert.

Aus `Bitte senden Sie die Rechnung an Sabine Hofer.` wird zum Beispiel `Bitte senden Sie die Rechnung an [Name].` Möchten Sie den Namen in einer Antwort wieder einsetzen, wählen Sie stattdessen einen Code.

<!-- ![Ein Dokument in unname prüfen und eine maskierte Kopie speichern](unname-de.gif) -->

## unname installieren

Die aktuelle Version finden Sie auf [unname.giolom.com](https://unname.giolom.com) oder unter [GitHub Releases](https://github.com/require-gio/unname/releases/latest).

- **macOS ab Version 14 auf einem Mac mit Apple-Chip** — Öffnen Sie die Datei mit der Endung `.dmg` und ziehen Sie unname in den Ordner „Programme“.
- **Windows 10 oder 11 (x64)** — Öffnen Sie die Installationsdatei mit der Endung `setup.exe` und folgen Sie den Anweisungen.

Beim ersten Start wählen Sie Ihre Sprachen aus und laden die Dateien für die Erkennung persönlicher Daten herunter. Sie können auch ein vorhandenes Modellpaket von Ihrem Computer installieren. Nach der Einrichtung funktioniert unname offline.

## unname aktualisieren

Wählen Sie **Nach Updates suchen**. Auf dem Mac finden Sie die Schaltfläche in der Titelleiste, unter Windows in der Seitenleiste über **Einstellungen**. Ist eine neue Version verfügbar, laden Sie das Update. Speichern Sie offene Texte und wählen Sie **Installieren und neu starten**.

Unter **Einstellungen → Allgemein → App-Updates** können Sie **Beim Start nach Updates suchen** einschalten. Die Suche bei GitHub Releases ist standardmäßig ausgeschaltet. Sie entscheiden, wann Sie ein Update laden und installieren.

## So funktioniert es

1. **Dokument hinzufügen oder Text einfügen.** Ziehen Sie Dateien oder einen ganzen Ordner in unname. Für eine kurze Nachricht wechseln Sie zu **Text**. Dort sehen Sie schon beim Schreiben, wie das Ergebnis aussieht.
2. **Maskierung wählen.** Bei der **Pseudonymisierung** ersetzt unname Angaben durch Codes oder erfundene Namen. Damit können Sie die ursprünglichen Angaben später wiederherstellen. Bei der **Anonymisierung** können Sie Angaben dauerhaft durch Platzhalter oder Punkte ersetzen oder ganz entfernen.
3. **Ergebnis prüfen.** Sobald die Erkennung abgeschlossen ist, öffnet sich die Ansicht **Prüfen** automatisch. Entscheiden Sie, was unname maskieren oder behalten soll. Übersehene Stellen können Sie selbst markieren. Lassen Sie eine Frage offen, maskiert unname die betreffende Stelle beim Speichern.
4. **Kopie speichern oder Text kopieren.** Mit **Ordner öffnen** sehen Sie nur die Dateien, die Sie zusammen gespeichert haben. Jede Speicherung erhält einen eigenen Ordner, zum Beispiel `Exports/unname 2026-03-09/16-23-40`. Wenn Sie **In anderen Ordner speichern …** wählen, legt unname dort einen neuen Unterordner mit Datum und Uhrzeit an.

Haben Sie Codes verwendet? Fügen Sie die Antwort in unname ein, um die ursprünglichen Angaben wieder einzusetzen. Das funktioniert, solange die Zuordnungen in der lokalen Übersetzungstabelle vorhanden sind.

## Welche Dokumente eignen sich?

- Deutsche und englische Dokumente, auch mit Nummern und Kennungen aus Deutschland, Österreich und den USA.
- PDF, Word (.docx), Excel (.xlsx), CSV, einfacher Text und Markdown.
- Gescannte PDFs und Fotos (.jpg oder .png). Jede Datei darf bis zu 50 MB groß sein.

Aktivieren Sie für US-Rechnungen unter **Einstellungen → Dokumentsprachen → Länder für Nummern und Ausweise** die **USA**. Damit prüft unname US-Telefonnummern, Postanschriften, Steuernummern und Bankverbindungen. Bei Neuinstallationen sind die USA bereits ausgewählt. Ihre bisherige Länderauswahl bleibt erhalten.

## Was bleibt auf meinem Computer?

unname verarbeitet Ihre Dokumente lokal. Damit Sie später weiterarbeiten können, speichert unname verschlüsselte Kopien der eingelesenen Dateien im **Verlauf**. Die Aufbewahrungsfrist ändern Sie in den **Einstellungen**. Wenn Sie einen Eintrag löschen, bleiben die exportierten Dateien und die separate Übersetzungstabelle erhalten.

Wenn Sie einen synchronisierten Ordner wählen, kann Ihr Cloud-Dienst die Kopie hochladen. Sie entscheiden selbst, was Sie an andere Personen oder an einen KI-Dienst weitergeben.

## Für Entwicklerinnen und Entwickler

Der [Schnellstart für die Entwicklung](developer-quick-start.md) erklärt auf Englisch, wie Sie unname aus dem Quellcode starten.

## Lizenz

unname steht unter der [MIT-Lizenz](../LICENSE) und nutzt Presidio sowie weitere Open-Source-Software. Die [Hinweise zu Drittanbietern](../THIRD_PARTY_NOTICES/) enthalten weitere Informationen.

## Haftungsausschluss

Die automatische Erkennung kann Angaben übersehen, besonders bei Scans. Auch der Zusammenhang kann Rückschlüsse auf eine Person zulassen. Prüfen Sie die fertige Kopie, bevor Sie sie weitergeben. unname wird ohne Gewähr bereitgestellt.
