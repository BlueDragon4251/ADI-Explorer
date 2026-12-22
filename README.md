# ADI Explorer · Windows x64

Experimenteller, schreibgeschützter Dateibrowser für einzelne, unverschlüsselte AOMEI-NTFS-Vollbackups. Kein AOMEI-Produkt. Nur vertrauenswürdige Images verwenden. Die Kompatibilität mit aktuellen realen Backups ist noch nicht bestätigt.

## Start

Unter [Actions](https://github.com/BlueDragon4251/ADI-Explorer/actions/workflows/windows.yml) einen erfolgreichen Lauf öffnen, das Artefakt ADI-Explorer-Windows-x64 entpacken und ADI-Explorer.exe starten. Die EXE ist unsigniert. Alternativ eine ADI-Datei auf die EXE ziehen. Partition und Ordner per Doppelklick öffnen. Eine Datei per Doppelklick unter neuem Namen exportieren. Rücktaste wechselt nach oben.

Der Reader indiziert Blöcke und lädt benötigte Daten mit CRC-Prüfung in einen Cache. Er erstellt kein RAW-Abbild. Lücken werden als Nullen gelesen. Nur vollständige Einzeldateien verwenden. Fehlende Teile oder inkrementelle Backups können zu falschen Daten führen. Exporte vor Verwendung mit bekannten Prüfsummen vergleichen. Keine Wiederherstellung auf Datenträger, kein Explorer-Laufwerk, keine Verschlüsselung, keine Backup-Ketten, keine alternativen Datenströme oder rekursive Ordnerkopie.

## Entwicklung

Python 3.12 mit Tk und Git installieren. In einer virtuellen Umgebung ausführen.

    python -m pip install -r requirements.txt
    python -m unittest -v
    python explorer.py

Jeder Push baut eine EXE mit PyInstaller und prüft den Programmstart. Keine privaten Backups in Git oder Actions hochladen.

AGPL-3.0-or-later. Verwendet [adi2raw](https://github.com/tdestro/adi2raw) (MIT) und [dissect.ntfs](https://github.com/fox-it/dissect.ntfs) (AGPL). Quellcode der jeweiligen Version im zugehörigen Commit nachlesen.

## Testplatte

In einer administrativen Windows PowerShell das Skript New-TestDisk.ps1 starten. Es erstellt eine neue dynamische 256-MiB-VHDX in einem eindeutigen Unterordner von LOCALAPPDATA, mountet diese und formatiert nur die neue Partition. In AOMEI die Partition ADI_TEST als Vollbackup außerhalb des Testlaufwerks sichern, Standardkompression ohne Passwort. Anschließend den vom Skript ausgegebenen Dismount-Befehl verwenden. Die VHDX bleibt erhalten.

Die Python-Module unter adi2raw/ stammen aus [tdestro/adi2raw, Stand 15ad6b3](https://github.com/tdestro/adi2raw/tree/15ad6b3541edcf807f796aeaabde1865f341d97a/src/adi2raw). Lizenz siehe adi2raw/LICENSE.
