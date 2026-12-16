param([string]$OutputPath = (Join-Path $PSScriptRoot '离线翻译.exe'), [switch]$Beta, [string]$ReleaseIntegrityManifest)

$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319'
$metadata = Join-Path $env:windir 'System32\WinMetadata'
$references = @(
    "$framework\System.Drawing.dll"
    "$framework\System.IO.Compression.dll"
    "$framework\System.Management.dll"
    "$framework\System.Windows.Forms.dll"
    "$framework\System.Web.Extensions.dll"
    "$framework\System.Runtime.dll"
    "$framework\System.Runtime.WindowsRuntime.dll"
    "$framework\System.Runtime.InteropServices.WindowsRuntime.dll"
    "$metadata\Windows.Foundation.winmd"
    "$metadata\Windows.Globalization.winmd"
    "$metadata\Windows.Graphics.winmd"
    "$metadata\Windows.Media.winmd"
    "$metadata\Windows.Storage.winmd"
) | ForEach-Object { "/r:$_" }
$defines = @()
if ($Beta) { $defines += '/define:BETA_PACKAGED' }
if ($ReleaseIntegrityManifest) {
    if ($Beta) { throw 'Select one package configuration.' }
    $manifestPath = (Resolve-Path -LiteralPath $ReleaseIntegrityManifest).ProviderPath
    $defines += '/define:RELEASE_PACKAGED'
    $defines += "/resource:$manifestPath,ChenTranslate.critical.sha256"
    $defines += "$PSScriptRoot\ReleaseIntegrity.cs"
}

& "$framework\csc.exe" /nologo /target:winexe /platform:x64 /langversion:5 /codepage:65001 /optimize+ `
    "/out:$OutputPath" "/win32manifest:$PSScriptRoot\app.manifest" `
    @defines @references "$PSScriptRoot\ScreenText.cs" "$PSScriptRoot\TranslationWindow.cs" `
    "$PSScriptRoot\TranslationSurface.cs" "$PSScriptRoot\SubtitleWindow.cs" "$PSScriptRoot\LiveWindowCapture.cs" `
    "$PSScriptRoot\WindowSelectionCapture.cs" "$PSScriptRoot\MinecraftSelectionFallback.cs" `
    "$PSScriptRoot\DockSettingsMenu.cs" "$PSScriptRoot\LayeredWindow.cs" "$PSScriptRoot\OverlayMove.cs" "$PSScriptRoot\SelectionHotkey.cs" `
    "$PSScriptRoot\QualityModelComponent.cs" "$PSScriptRoot\LiveInlineTracking.cs" `
    "$PSScriptRoot\LiveInlineSurface.cs" "$PSScriptRoot\LiveInlinePresentation.cs" "$PSScriptRoot\GlassOptics.cs" `
    "$PSScriptRoot\BetaTestRecorder.cs"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
