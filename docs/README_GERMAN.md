![Das unname-Logo neben einem Dokument mit geschwärzten persönlichen Angaben](unname-banner.svg)

# unname – PDFs schwärzen und Dokumente offline anonymisieren

**Entfernen Sie personenbezogene Daten aus PDFs, Word-Dokumenten, Excel-Tabellen und Texten, ohne Ihre Dateien hochzuladen.** unname ist eine Open-Source-App für macOS und Windows. Sie unterstützt Deutsch und Englisch und funktioniert nach der Einrichtung offline.

Sie entscheiden, was Sie verbergen möchten. Aus `Bitte senden Sie die Rechnung an Sabine Hofer.` wird zum Beispiel `Bitte senden Sie die Rechnung an [Name].` Möchten Sie den Namen in einer KI-Antwort wieder einsetzen, wählen Sie stattdessen einen Code.

[unname herunterladen](https://github.com/require-gio/unname/releases/latest) | [English – Offline PII detection and document redaction](../README.md)

![Ein Dokument in unname prüfen und eine maskierte Kopie speichern](unname-de.gif)

Wenn Ihnen unname hilft, [geben Sie dem Projekt einen Stern auf GitHub](https://github.com/require-gio/unname). So finden es auch andere leichter.

## Unterstützte Dateiformate

Sie können einzelne Dateien oder einen ganzen Ordner öffnen. Jede Datei darf bis zu 50 MB groß sein.

- **Dokumente und Tabellen** – PDF, Word (.docx), Excel (.xlsx) und CSV.
- **Scans und Fotos** – Die lokale Texterkennung (OCR) liest Text aus gescannten PDFs, JPEG- und PNG-Bildern.
- **Text** – Öffnen Sie eine Text- oder Markdown-Datei. E-Mails und KI-Prompts können Sie direkt einfügen.

## Welche personenbezogenen Daten erkennt unname?

unname sucht in deutschen und englischen Dokumenten nach Namen, Anschriften, E-Mail-Adressen, Telefonnummern, Steuernummern und Bankdaten wie IBANs. Sie können eigene Namenslisten und Suchmuster ergänzen.

Unter **Einstellungen → Dokumentsprachen → Länder für Nummern und Ausweise** können Sie die Erkennung für Deutschland, Österreich und die USA aktivieren. Wählen Sie zum Beispiel **USA**, damit unname auch auf einer deutschen Rechnung US-Bankverbindungen erkennt. Bei Neuinstallationen sind die USA bereits ausgewählt. Bei Updates bleibt Ihre Länderauswahl erhalten.

## unname unter macOS oder Windows installieren

Die aktuelle Version finden Sie auf [unname.giolom.com](https://unname.giolom.com) oder unter [GitHub Releases](https://github.com/require-gio/unname/releases/latest).

- **macOS ab Version 14 auf einem Mac mit Apple-Chip** – Öffnen Sie die Datei mit der Endung `.dmg` und ziehen Sie unname in den Ordner „Programme“.
- **Windows 10 oder 11 (x64)** – Öffnen Sie die Installationsdatei mit der Endung `setup.exe` und folgen Sie den Anweisungen.

Beim ersten Start wählen Sie Ihre Sprachen aus und laden die Modelle für die Erkennung personenbezogener Daten herunter. Sie können auch ein vorhandenes Modellpaket von Ihrem Computer installieren.

## So schwärzen Sie ein PDF oder ein anderes Dokument

1. **Dateien hinzufügen.** Ziehen Sie ein Dokument oder einen Ordner in unname.
2. **Maskierung wählen.** Bei der **Anonymisierung** können Sie ausgewählte Angaben dauerhaft durch Platzhalter oder Punkte ersetzen oder ganz entfernen. Bei der **Pseudonymisierung** ersetzt unname die Angaben durch Codes oder erfundene Namen. Damit können Sie die ursprünglichen Angaben später wiederherstellen.
3. **Treffer prüfen.** In der Ansicht **Prüfen** entscheiden Sie, was unname maskieren oder behalten soll. Übersehene Stellen können Sie selbst markieren. Um eine Unterschrift oder ein Foto in einem PDF zu entfernen, wählen Sie **Bereich schwärzen** und ziehen ein Rechteck darum. Der Inhalt dieses Bereichs wird dauerhaft aus der Kopie entfernt.
4. **Kopie speichern.** Lassen Sie eine Frage offen, maskiert unname die betreffende Stelle beim Speichern. Ihr Original bleibt unverändert. Mit **Ordner öffnen** gelangen Sie zu den gerade gespeicherten Dateien.

Bei jedem Speichern legt unname einen eigenen Ordner an, zum Beispiel `Exports/unname 2026-03-09/16-23-40`. Wenn Sie **In anderen Ordner speichern …** wählen, erstellt unname dort einen neuen Unterordner mit Datum und Uhrzeit.

**Prüfen Sie die fertige Kopie, bevor Sie sie weitergeben.** Die automatische Erkennung kann Angaben übersehen, besonders bei Scans. Auch ohne Namen lässt sich eine Person manchmal an der Kombination aus einem seltenen Beruf und einem kleinen Wohnort erkennen.

## So maskieren Sie personenbezogene Daten in KI-Prompts

1. Wechseln Sie zu **Text**. Wählen Sie zuerst **Pseudonymisierung**, dann **Codes**.
2. Fügen Sie Ihren Prompt ein und prüfen Sie die Vorschau. Aus `Schreibe eine Zahlungserinnerung an Sabine Hofer.` wird zum Beispiel `Schreibe eine Zahlungserinnerung an <<PERSON_ba903855>>.`
3. Wählen Sie **Kopieren** und fügen Sie den maskierten Prompt in Ihren KI-Chat ein.
4. Wählen Sie in unname **Antwort zurückübersetzen** und fügen Sie die KI-Antwort ein. Solange die Zuordnung in Ihrer lokalen Übersetzungstabelle steht, ersetzt unname den Code wieder durch `Sabine Hofer`.

## Lokale Verarbeitung und Datenschutz

unname erkennt und maskiert personenbezogene Daten direkt auf Ihrem Computer. Auch die Texterkennung (OCR) für Scans und Fotos läuft lokal.

Damit Sie später weiterarbeiten können, speichert unname verschlüsselte Kopien der eingelesenen Dateien und der kopierten Texte im **Verlauf**. Die Aufbewahrungsfrist ändern Sie in den **Einstellungen**. Wenn Sie einen Eintrag löschen, bleiben die exportierten Dateien und die separate verschlüsselte Übersetzungstabelle erhalten.

Wenn Sie eine Kopie in einem synchronisierten Ordner speichern, kann Ihr Cloud-Dienst sie hochladen. Sie entscheiden selbst, was Sie an andere Personen oder an einen KI-Dienst weitergeben.

## unname aktualisieren

Wählen Sie **Nach Updates suchen**. Auf dem Mac finden Sie die Schaltfläche in der Titelleiste, unter Windows in der Seitenleiste über **Einstellungen**. Ist eine neue Version verfügbar, laden Sie das Update. Speichern Sie offene Texte und wählen Sie **Installieren und neu starten**.

Unter **Einstellungen → Allgemein → App-Updates** können Sie **Beim Start nach Updates suchen** einschalten. Die Suche bei GitHub Releases ist standardmäßig ausgeschaltet. Sie entscheiden, wann Sie ein Update laden und installieren.

## Für Entwicklerinnen und Entwickler

Der [Schnellstart für die Entwicklung](developer-quick-start.md) erklärt, wie Sie unname aus dem Quellcode starten. Die [Dokumentation zur Erkennung personenbezogener Daten (PII)](detection.md) beschreibt, wie unname Microsoft Presidio, lokale Sprachmodelle und eigene Regeln kombiniert. Beide Anleitungen sind auf Englisch.

Beiträge sind willkommen, auf Deutsch oder Englisch. In [CONTRIBUTING.md](../CONTRIBUTING.md) steht, wie Sie ein Problem melden oder eine Änderung einreichen. Für den Einstieg eignen sich die [Aufgaben für Neulinge](https://github.com/require-gio/unname/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22).

## Entwickelt von Giorgi Lomidze

Ich bin KI-Berater und Software Engineer in Wien. Ich berate Kanzleien und kleine Unternehmen zu lokaler KI und zum Einsatz von KI mit vertraulichen Dokumenten. Wenn Sie dabei Unterstützung möchten, schreiben Sie mir über [giolom.de](https://giolom.de).

## Lizenz

Copyright © 2026 unname contributors.

Sie dürfen unname unter der [GNU Affero General Public License, ausschließlich Version 3](../LICENSE) (`AGPL-3.0-only`), weitergeben und verändern. Für unname wird keine Gewähr übernommen.

Zu jeder [Veröffentlichung](https://github.com/require-gio/unname/releases) finden Sie den passenden Quellcode und eine [Anleitung zum Erstellen der App](releasing.md#the-version-in-the-files). Für Komponenten von Drittanbietern und separat bereitgestellte Modelle gelten [eigene Lizenzen](../THIRD_PARTY_NOTICES/).
