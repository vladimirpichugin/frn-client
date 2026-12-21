param([string]$Python = ".\.venv\Scripts\python.exe")

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $PSScriptRoot 'build\cache'
    New-Item -ItemType Directory -Force -Path 'build\release','dist' | Out-Null
    $version = & $Python -c "import sys; assert sys.version_info[:3]==(3,15,3); from frnclient import __version__; print(__version__)"
    if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Use Python 3.15.3.' }
    & $Python -c "from frnclient.style import icon_image; icon_image(128).save('build/frn.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128)])"
    if ($LASTEXITCODE) { throw 'Could not create icon.' }
    $numbers = $version.Replace('.', ', ') + ', 0'
    $icon = Join-Path $PSScriptRoot 'build\frn.ico'
    $manifest = Join-Path $PSScriptRoot 'frn.manifest'

    function Build-FrnProgram([string]$Name,[string]$Product,[string]$Entry) {
        $resource = Join-Path $PSScriptRoot "build\$Name-version.txt"
        @"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=($numbers), prodvers=($numbers)),
    kids=[
        StringFileInfo([StringTable('041904B0', [
            StringStruct('FileDescription', '$Product'),
            StringStruct('FileVersion', '$version'),
            StringStruct('ProductName', '$Product'),
            StringStruct('ProductVersion', '$version')
        ])]),
        VarFileInfo([VarStruct('Translation', [1049, 1200])])
    ]
)
"@ | Set-Content -LiteralPath $resource -Encoding UTF8
        & $Python -m PyInstaller --noconfirm --onefile --noupx --name $Name --log-level WARN --windowed --manifest $manifest `
            --icon $icon --version-file $resource --specpath build --workpath build\work --distpath build\release $Entry
        if ($LASTEXITCODE) { throw "PyInstaller failed: $Name" }
        $exe = Get-Item -LiteralPath "build\release\$Name.exe"
        if ($exe.VersionInfo.ProductVersion -ne $version) { throw "Wrong version: $Name" }
        $test = Start-Process -FilePath $exe.FullName -ArgumentList '--self-test' -WindowStyle Hidden -PassThru
        if (-not $test.WaitForExit(60000)) { $test.Kill(); throw "Self-test timed out: $Name" }
        if ($test.ExitCode -ne 0) { throw "Self-test failed: $Name, code $($test.ExitCode)" }
        Copy-Item -LiteralPath $exe.FullName -Destination 'dist' -Force
        $exe | Select-Object Name, Length
    }

    Build-FrnProgram 'FRNClient' 'FRN Client' 'client.py'
} finally {
    Pop-Location
}
