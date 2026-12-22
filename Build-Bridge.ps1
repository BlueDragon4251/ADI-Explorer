$ErrorActionPreference = 'Stop'
$root = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\WinFsp').InstallDir
$vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$cmd = "call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" && cl /nologo /LD /O2 /MT /I`"$root\inc`" bridge.c /link /out:bridge.dll `"$root\lib\winfsp-x64.lib`""
cmd.exe /c $cmd
if ($LASTEXITCODE) { throw 'WinFsp bridge build failed' }
