param([string]$Cache, [switch]$Offline)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtimePath = Join-Path $root 'App/runtime'
if (Test-Path -LiteralPath $runtimePath) {
    Write-Host 'Verifying the existing runtime...'
    $app = [IO.Path]::GetFullPath((Join-Path $root 'App'))
    foreach ($line in [IO.File]::ReadLines((Join-Path $root 'tools/critical.sha256'))) {
        if ($line -notmatch '^([a-f0-9]{64})  (.+)$') { throw 'Malformed critical file list.' }
        $expected = $Matches[1]
        $path = [IO.Path]::GetFullPath((Join-Path $app $Matches[2]))
        if (-not $path.StartsWith($app + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
            -not (Test-Path -LiteralPath $path -PathType Leaf) -or
            (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) {
            throw 'An installed file is missing or changed. Extract the preview into a new folder and run setup again.'
        }
    }
    Write-Host 'Existing runtime verified. Start App/ChenTranslate.exe.'
    return
}
$lock = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'tools/runtime-lock.json') | ConvertFrom-Json
$scratchName = '.chen-prepare-' + [Guid]::NewGuid().ToString('N')
$scratch = [IO.Path]::GetFullPath((Join-Path $root $scratchName))
New-Item -ItemType Directory -Path $scratch -ErrorAction Stop | Out-Null
try {
    if (-not $Cache) {
        if ($Offline) { throw 'Offline setup requires -Cache pointing to the saved Python ZIP and wheels.' }
        $Cache = Join-Path $scratch 'cache'
    }
    if (-not (Test-Path -LiteralPath $Cache -PathType Container)) {
        if ($Offline) { throw 'The offline cache directory does not exist.' }
        New-Item -ItemType Directory -Path $Cache | Out-Null
    }
    $cachePath = (Resolve-Path -LiteralPath $Cache).ProviderPath
    $embed = $lock.python
    $archive = Join-Path $cachePath $embed.file
    if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
        if ($Offline) { throw "Offline cache is missing $($embed.file)" }
        Write-Host "Downloading $($embed.file)"
        $download = Join-Path $scratch 'embed.download'
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri $embed.url -OutFile $download
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $embed.sha256) { throw 'Python download SHA-256 mismatch.' }
        [IO.File]::Copy($download, $archive, $false)
    }
    if ((Get-Item -LiteralPath $archive).Length -ne $embed.bytes -or
        (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $embed.sha256) {
        throw "Incorrect cached file: $($embed.file). Remove just this file and retry."
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $stage = Join-Path $scratch 'runtime'
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $stage)
    $opts = @('--runtime', $stage, '--cache', $cachePath)
    if ($Offline) { $opts += '--offline' }
    & (Join-Path $stage 'python.exe') -I -B -X utf8 (Join-Path $root 'tools/install_wheels.py') @opts
    if ($LASTEXITCODE) { throw 'Runtime setup failed. See the message above.' }
    [IO.Directory]::Move($stage, $runtimePath)
    Write-Host 'Ready. Start App/ChenTranslate.exe. You can now copy this complete folder to an offline PC.'
} finally {
    if ([IO.Path]::GetDirectoryName($scratch) -eq [IO.Path]::GetFullPath($root) -and
        [IO.Path]::GetFileName($scratch) -eq $scratchName -and (Test-Path -LiteralPath $scratch -PathType Container)) {
        Remove-Item -LiteralPath $scratch -Recurse -Force
    }
}
