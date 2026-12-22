#Requires -RunAsAdministrator
[CmdletBinding()]
param([switch]$VerifyAndDetach)
$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:LOCALAPPDATA ('ADI-Test-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $folder
$file = Join-Path $folder 'Test.vhdx'
$scriptFile = Join-Path $folder 'create.txt'
Write-Host "VHDX: $file"
if ($file -match '[^\x20-\x7E]') { throw 'DiskPart requires an ASCII path for this script.' }
'create vdisk file="{0}" maximum=256 type=expandable' -f $file |
    Set-Content -LiteralPath $scriptFile -Encoding ASCII
& "$env:SystemRoot\System32\diskpart.exe" /s $scriptFile
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $file)) { throw "VHDX creation failed (DiskPart exit $LASTEXITCODE)" }
$null = Mount-DiskImage -ImagePath $file -Access ReadWrite
try {
    $disk = @(Get-DiskImage -ImagePath $file | Get-Disk)
    if ($disk.Count -ne 1 -or $disk[0].Size -ne 256MB -or
        $disk[0].PartitionStyle -ne 'RAW' -or $disk[0].IsBoot -or $disk[0].IsSystem) {
        throw 'Unexpected disk. Aborting.'
    }
    $part = $disk[0] | Initialize-Disk -PartitionStyle GPT -PassThru |
        New-Partition -UseMaximumSize -AssignDriveLetter
    $vol = $part | Format-Volume -FileSystem NTFS -NewFileSystemLabel ADI_TEST -Confirm:$false
    if (!$vol.DriveLetter) { throw 'No drive letter assigned' }
    $root = "$($vol.DriveLetter):\"
    $null = New-Item -ItemType Directory -Path ($root + 'Test\Unterordner')
    Set-Content -LiteralPath ($root + 'Hallo.txt') -Value 'ADI Explorer Test' -Encoding UTF8
    $data = [byte[]]::new(1MB)
    [Random]::new(4251).NextBytes($data)
    [IO.File]::WriteAllBytes(($root + 'Test\Unterordner\Zufall.bin'), $data)
    [IO.File]::WriteAllBytes(($root + 'Test\Nullen.bin'), [byte[]]::new(2MB))
    $samples = 'Hallo.txt','Test\Nullen.bin','Test\Unterordner\Zufall.bin'
    $samples | ForEach-Object { Get-FileHash -LiteralPath ($root + $_) -Algorithm SHA256 } |
        ForEach-Object { $_.Hash + '  ' + $_.Path.Substring(3) } |
        Set-Content -LiteralPath ($root + 'SHA256.txt') -Encoding ASCII
    Copy-Item -LiteralPath ($root + 'SHA256.txt') -Destination $folder
    Write-Host "Ready: $root ADI_TEST   Disk $($disk[0].Number)"
    Write-Host "Checksums: $folder\SHA256.txt"
    if ($VerifyAndDetach) {
        if ($vol.FileSystem -ne 'NTFS' -or $vol.FileSystemLabel -ne 'ADI_TEST') { throw 'Unexpected volume' }
        $lines = @(Get-Content -LiteralPath ($root + 'SHA256.txt'))
        if ($lines.Count -ne 3) { throw 'Missing hashes' }
        foreach ($sample in $samples) {
            $hash = (Get-FileHash -LiteralPath ($root + $sample)).Hash
            if ($lines -notcontains ($hash + '  ' + $sample)) { throw "Bad checksum for $sample" }
        }
        Dismount-DiskImage -ImagePath $file
        Write-Host 'NTFS and checksums verified, test disk detached.'
        return
    }
    Write-Host "Detach after backup: Dismount-DiskImage -ImagePath '$($file.Replace("'","''"))'"
} catch {
    Dismount-DiskImage -ImagePath $file -ErrorAction SilentlyContinue
    throw
}
