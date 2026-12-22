[Setup]
AppId=BlueDragon4251.ADIExplorer
AppName=ADI Explorer
AppVersion=1.0.0
AppPublisher=BlueDragon4251
AppSupportURL=https://github.com/BlueDragon4251/ADI-Explorer
DefaultDirName={autopf}\ADI Explorer
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0
WizardStyle=modern
ChangesAssociations=yes
SetupIconFile=adi.ico
UninstallDisplayIcon={app}\ADI-Explorer.exe
OutputDir=out
OutputBaseFilename=ADI-Explorer-Setup-x64
Compression=lzma2
SolidCompression=yes
UsePreviousTasks=no
[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
[Tasks]
Name: "menu"; Description: "ADI Explorer im Rechtsklick-Menü mit beiden Startarten"; GroupDescription: "Explorer-Integration"
Name: "menu\modern"; Description: "Zusätzlich im neuen Windows-11-Menü (experimentelles, unsigniertes MSIX)"; Flags: unchecked; MinVersion: 10.0.22000
Name: "associate"; Description: ".adi mit ADI Explorer verknüpfen (Windows kann eine Bestätigung verlangen)"; GroupDescription: "Doppelklick"; Flags: unchecked
Name: "desktop"; Description: "Desktopverknüpfung erstellen"; GroupDescription: "Verknüpfungen"; Flags: unchecked
[Files]
Source: "driver.msi"; Flags: dontcopy
Source: "dist\ADI-Explorer.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\LICENSE"; DestDir: "{app}"
Source: "dist\adi2raw-LICENSE.txt"; DestDir: "{app}"
Source: "README.md"; DestDir: "{app}"
Source: "commands.dll"; DestDir: "{app}"; Tasks: menu\modern; Flags: ignoreversion restartreplace uninsrestartdelete
Source: "ADIMenu.msix"; DestDir: "{app}"; Tasks: menu\modern
[Icons]
Name: "{autoprograms}\ADI Explorer"; Filename: "{app}\ADI-Explorer.exe"
Name: "{autodesktop}\ADI Explorer"; Filename: "{app}\ADI-Explorer.exe"; Tasks: desktop
[Registry]
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer"; ValueType: string; ValueName: "MUIVerb"; ValueData: "ADI Explorer"; Tasks: menu; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\ADI-Explorer.exe"; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer"; ValueType: string; ValueName: "SubCommands"; ValueData: ""; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer\shell\01Mount"; ValueType: string; ValueData: "Als Laufwerk einbinden"; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer\shell\01Mount\command"; ValueType: string; ValueData: """{app}\ADI-Explorer.exe"" --mount ""%1"""; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer\shell\02Browse"; ValueType: string; ValueData: "Im Dateibrowser öffnen"; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer\shell\02Browse\command"; ValueType: string; ValueData: """{app}\ADI-Explorer.exe"" --gui ""%1"""; Tasks: menu
Root: HKLM; Subkey: "Software\Classes\ADIExplorer.Image"; ValueType: string; ValueData: "ADI-Sicherung"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\ADIExplorer.Image\DefaultIcon"; ValueType: string; ValueData: "{app}\ADI-Explorer.exe,0"
Root: HKLM; Subkey: "Software\Classes\ADIExplorer.Image\shell\open\command"; ValueType: string; ValueData: """{app}\ADI-Explorer.exe"" --ask ""%1"""
Root: HKLM; Subkey: "Software\Classes\.adi\OpenWithProgids"; ValueType: string; ValueName: "ADIExplorer.Image"; ValueData: ""; Flags: uninsdeletevalue; Tasks: associate
Root: HKLM; Subkey: "Software\ADIExplorer\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "ADI-Sicherungen schreibgeschützt öffnen"; Flags: uninsdeletekey; Tasks: associate
Root: HKLM; Subkey: "Software\ADIExplorer\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "ADI Explorer"; Tasks: associate
Root: HKLM; Subkey: "Software\ADIExplorer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".adi"; ValueData: "ADIExplorer.Image"; Tasks: associate
Root: HKLM; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "ADI Explorer"; ValueData: "Software\ADIExplorer\Capabilities"; Flags: uninsdeletevalue; Tasks: associate
[Run]
Filename: "ms-settings:defaultapps"; Description: "Standard-Apps öffnen und .adi bestätigen"; Flags: postinstall shellexec skipifsilent nowait; Tasks: associate
[Code]
const
  ExtKey = 'Software\Classes\.adi';
  MenuKey = 'Software\Classes\SystemFileAssociations\.adi\shell\ADIExplorer';
  PS = '{sys}\WindowsPowerShell\v1.0\powershell.exe';

function HasDriver: Boolean;
var Dir: String;
begin
  Result := RegQueryStringValue(HKLM32,'SOFTWARE\WinFsp','InstallDir',Dir) and FileExists(AddBackslash(Dir)+'bin\winfsp-x64.dll');
end;

procedure InitializeWizard;
begin
  if not HasDriver then
    WizardForm.SelectTasksLabel.Caption := 'Der enthaltene WinFsp-Treiber wird automatisch installiert. Weitere Optionen:';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var ExitCode: Integer;
begin
  Result := '';
  if HasDriver then exit;
  ExtractTemporaryFile('driver.msi');
  if not Exec(ExpandConstant('{sys}\msiexec.exe'), '/i "'+ExpandConstant('{tmp}\driver.msi')+'" /qn /norestart', '',SW_HIDE,ewWaitUntilTerminated,ExitCode) then
    Result := 'WinFsp-Setup konnte nicht gestartet werden.'
  else if ExitCode=3010 then NeedsRestart := True
  else if (ExitCode<>0) or not HasDriver then
    Result := 'WinFsp-Installation fehlgeschlagen. MSI-Code '+IntToStr(ExitCode);
end;

procedure ClearAssociation;
var Old: String;
begin
  if RegQueryStringValue(HKLM,ExtKey,'',Old) and (Old='ADIExplorer.Image') then
    RegDeleteValue(HKLM,ExtKey,'');
end;

procedure RemoveModern;
var Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\ADIMenu.msix')) then
    Exec(ExpandConstant(PS), '-NoProfile -NonInteractive -Command "Get-AppxPackage -Name BlueDragon4251.ADIExplorer | Remove-AppxPackage"', '',SW_HIDE,ewWaitUntilTerminated,Code);
end;

procedure CurStepChanged(Step: TSetupStep);
var Code: Integer; Old: String;
begin
  if Step=ssInstall then begin
    RemoveModern;
    RegDeleteKeyIncludingSubkeys(HKLM,MenuKey);
    ClearAssociation;
    RegDeleteValue(HKLM,ExtKey+'\OpenWithProgids','ADIExplorer.Image');
    RegDeleteValue(HKLM,'Software\RegisteredApplications','ADI Explorer');
  end;
  if Step=ssPostInstall then begin
    if WizardIsTaskSelected('associate') and
       ((not RegQueryStringValue(HKLM,ExtKey,'',Old)) or (Old='')) then
      RegWriteStringValue(HKLM,ExtKey,'','ADIExplorer.Image');
    if WizardIsTaskSelected('menu\modern') then begin
      if not Exec(ExpandConstant(PS), '-NoProfile -NonInteractive -Command "Add-AppxPackage -Path (Join-Path $pwd ''ADIMenu.msix'') -ExternalLocation $pwd.Path -AllowUnsigned -ErrorAction Stop"', ExpandConstant('{app}'), SW_HIDE,ewWaitUntilTerminated,Code) or (Code<>0) then
        SuppressibleMsgBox('Windows hat das neue Menü nicht registriert. Die Befehle sind unter Weitere Optionen anzeigen verfügbar.',mbInformation,MB_OK,IDOK);
    end;
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step=usUninstall then begin
    RemoveModern;
    ClearAssociation;
  end;
end;
