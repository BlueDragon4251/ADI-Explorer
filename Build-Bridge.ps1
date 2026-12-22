$ErrorActionPreference = 'Stop'
$root = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\WinFsp').InstallDir
$vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$cmd = "call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" && cl /nologo /LD /O2 /MT /I`"$root\inc`" bridge.c /link /out:bridge.dll `"$root\lib\winfsp-x64.lib`""
cmd.exe /c $cmd
if ($LASTEXITCODE) { throw 'WinFsp bridge build failed' }

$cmd = "call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" && cl /nologo /LD /utf-8 /std:c++17 /EHsc /O2 /MT commands.cpp /link /out:commands.dll /export:DllGetClassObject /export:DllCanUnloadNow shlwapi.lib ole32.lib runtimeobject.lib"
cmd.exe /c $cmd
if ($LASTEXITCODE) { throw 'Explorer commands build failed' }
$makeappx = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" | Sort-Object FullName -Descending | Select-Object -First 1
New-Item -ItemType Directory -Force package | Out-Null
Copy-Item AppxManifest.xml package
python -c "from PIL import Image,ImageDraw; im=Image.new('RGB',(150,150),'#245bd7'); d=ImageDraw.Draw(im); d.rounded_rectangle((24,40,126,110),10,fill='white'); d.rectangle((32,78,118,98),fill='#142744'); im.save('package/logo.png'); im.save('adi.ico')"
& $makeappx.FullName pack /d package /p ADIMenu.msix /nv /o
if ($LASTEXITCODE) { throw 'Manifest packaging failed' }
