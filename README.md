# ADI Explorer · Windows x64

Experimenteller, schreibgeschützter Dateibrowser für einzelne, unverschlüsselte AOMEI-NTFS-Vollbackups. Kein AOMEI-Produkt. Nur vertrauenswürdige Images verwenden. Mit einer realen Testpartition wurden die drei Testdateien anhand ihrer Prüfsummen verifiziert. Andere ADI-Varianten können abweichen.

## Installation unter Windows 10 und 11 (x64)

Im [Windows-Build](https://github.com/BlueDragon4251/ADI-Explorer/actions/workflows/windows.yml) das Artefakt **ADI-Explorer-Setup-x64** entpacken und die Setup-EXE ausführen. Für die Installation sind Administratorrechte erforderlich. Das unsignierte Setup enthält den offiziellen [WinFsp 2.1 Installer](https://github.com/winfsp/winfsp/releases/tag/v2.1) und prüft vor der Installation, ob die 64-Bit-Laufzeit bereits vorhanden ist. Bei der Deinstallation bleibt der gemeinsam genutzte Treiber erhalten. [WinFsp-Quellen und Lizenz](https://github.com/winfsp/winfsp/tree/v2.1).

Die portable Version im separaten Artefakt enthält keinen Installer. Sie benötigt für den Laufwerksmodus eine separate WinFsp-Installation.

## Öffnen

- **Rechtsklick auf eine .adi → ADI Explorer** öffnet die Auswahl direkt im klassischen Menü. Unter Windows 11 erscheint es unter „Weitere Optionen anzeigen“. Für das neue Menü gibt es eine optionale, experimentelle MSIX-Erweiterung. Diese ist unsigniert und kann durch Windows oder Richtlinien abgelehnt werden. Nach Installation kann ein Ab- und Anmelden nötig sein.
- **Doppelklick** zeigt nach optionaler Verknüpfung genau eine Auswahl. Falls bereits ein anderes Programm zugeordnet ist, die Standard-App für .adi in den Windows-Einstellungen ausdrücklich ändern. Ohne Zuordnung die EXE starten oder eine .adi darauf ziehen.
- **Als Laufwerk einbinden** öffnet den Explorer ohne Dateibrowser. Bei mehreren Partitionen zuerst die NTFS-Partition auswählen. Zum Trennen das blaue Laufwerkssymbol im Infobereich der Taskleiste rechts anklicken. Ein Laufwerk pro Prozess.
- **Im Dateibrowser öffnen** zeigt nur den internen Browser. Doppelklick zum Öffnen oder Exportieren, Rücktaste für den übergeordneten Ordner. Der Browser bindet kein Laufwerk ein.

Die Startparameter sind `--mount`, `--gui` und `--ask`, jeweils gefolgt vom Pfad der Sicherung in Anführungszeichen. Ohne Argumente erscheint die Auswahl.

Der Reader indiziert Blöcke und lädt benötigte Daten mit CRC-Prüfung in einen Cache. Er erstellt kein RAW-Abbild. Lücken werden als Nullen gelesen. Nur vollständige Einzeldateien verwenden. Fehlende Teile oder inkrementelle Backups können zu falschen Daten führen. Exporte vor Verwendung mit bekannten Prüfsummen vergleichen. Keine Wiederherstellung auf Datenträger, keine Verschlüsselung, keine Backup-Ketten, keine alternativen Datenströme oder Verfolgung von Reparse Points.

Die virtuelle Ansicht filtert NTFS-Metadaten, Papierkorb und System Volume Information. Im internen Browser lassen sich diese einblenden. Die Quelle bleibt unverändert. Ohne WinFsp funktioniert der interne Browser weiterhin. Keine Datei aus unbekannten Backups ausführen.

## Entwicklung

Python 3.12 mit Tk, WinFsp inklusive Entwicklerdateien und MSVC x64 installieren. In einer virtuellen Umgebung ausführen.

    python -m pip install -r requirements.txt
    python -m unittest -v
    .\Build-Bridge.ps1
    python test_drive.py
    python explorer.py

Jeder Push baut eine EXE mit PyInstaller und prüft den Programmstart. Keine privaten Backups in Git oder Actions hochladen.

AGPL-3.0-or-later. Verwendet [adi2raw](https://github.com/tdestro/adi2raw) (MIT) und [dissect.ntfs](https://github.com/fox-it/dissect.ntfs) (AGPL). Quellcode der jeweiligen Version im zugehörigen Commit nachlesen.

## Testplatte

In einer administrativen Windows PowerShell das Skript New-TestDisk.ps1 starten. Es erstellt eine neue dynamische 256-MiB-VHDX in einem eindeutigen Unterordner von LOCALAPPDATA, mountet diese und formatiert nur die neue Partition. In AOMEI die Partition ADI_TEST als Vollbackup außerhalb des Testlaufwerks sichern, Standardkompression ohne Passwort. Anschließend den vom Skript ausgegebenen Dismount-Befehl verwenden. Die VHDX bleibt erhalten.

Die Python-Module unter adi2raw/ stammen aus [tdestro/adi2raw, Stand 15ad6b3](https://github.com/tdestro/adi2raw/tree/15ad6b3541edcf807f796aeaabde1865f341d97a/src/adi2raw). Lizenz siehe adi2raw/LICENSE.
