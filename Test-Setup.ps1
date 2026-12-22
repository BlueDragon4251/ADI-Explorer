param([string]$Setup)
$ErrorActionPreference='Stop'
$root = Join-Path $env:ProgramFiles "ADI Explorer"
$menu = 'HKLM:\SOFTWARE\Classes\SystemFileAssociations\.adi\shell\ADIExplorer\shell'
$driver = 'HKLM:\SOFTWARE\WOW6432Node\WinFsp'
$prior = (Get-Item 'HKLM:\Software\Classes\.adi' -ErrorAction SilentlyContinue)
function Invoke-Installer($Path,$Arguments) {
  $p = Start-Process $Path -ArgumentList $Arguments -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "Setup exit $($p.ExitCode)" }
}
Invoke-Installer $Setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS="menu,associate" /LOG=install.log'
$base=(Get-ItemProperty $driver).InstallDir
if (!(Test-Path "$base\bin\winfsp-x64.dll")) { throw "WinFsp missing" }
foreach ($key in '01Mount','02Browse') {
  $command=(Get-Item "$menu\$key\command").GetValue('')
  Write-Host $command
  if (!$command.Contains('"%1"')) { throw 'Invalid verb' }
}
if (!(Get-ItemProperty 'HKLM:\Software\RegisteredApplications').'ADI Explorer') { throw 'No registration' }
Invoke-Installer "$root\ADI-Explorer.exe" '--drive-test'
Invoke-Installer "$root\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
if ((Test-Path $menu) -or !(Test-Path "$base\bin\winfsp-x64.dll")) { throw 'Cleanup failed' }
