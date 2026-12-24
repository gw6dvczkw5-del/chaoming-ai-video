[CmdletBinding(DefaultParameterSetName = 'Launch')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Launch')][switch]$Launcher,
    [Parameter(Mandatory, ParameterSetName = 'Setup')][switch]$Installer,
    [Parameter(Mandatory, ParameterSetName = 'Setup')][string]$Payload,
    [Parameter(Mandatory)][string]$OutFile,
    [ValidatePattern('^\d{1,4}\.\d{1,4}\.\d{1,4}(\.\d{1,4})?$')]
    [string]$Version = '1.1.0',
    [string]$Icon
)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) { throw 'Required: 64-bit .NET Framework 4.8.' }
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutFile)
if ([IO.Path]::GetExtension($target) -ne '.exe' -or (Test-Path -LiteralPath $target)) {
    throw 'Choose an unused .exe output path.'
}
$digest = ''
$options = @('/nologo','/optimize+','/debug-','/codepage:65001','/target:winexe','/platform:x64',
    '/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll')
if ($Icon) {
    $iconPath = (Get-Item -LiteralPath $Icon).FullName
    $options += "/win32icon:$iconPath"
}
if ($Installer) {
    $source = Join-Path $PSScriptRoot 'Installer.cs'
    $archive = (Get-Item -LiteralPath $Payload).FullName
    if ($archive.Contains(',')) { throw 'Use a payload path without commas.' }
    $digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
    $options += @('/reference:System.IO.Compression.dll','/reference:Microsoft.CSharp.dll',
        "/resource:$archive,payload.zip")
} else {
    $source = Join-Path $PSScriptRoot 'Launcher.cs'
}
$versionInfo = @"
using System.Reflection;
[assembly: AssemblyVersion("$Version")]
[assembly: AssemblyFileVersion("$Version")]
internal static class Build {
    public const string Version = "$Version";
    public const string Digest = "$digest";
}
"@
$parent = [IO.Path]::GetDirectoryName($target)
[void][IO.Directory]::CreateDirectory($parent)
$scratch = Join-Path $parent ('.build-' + [Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($scratch)
$generated = Join-Path $scratch 'Build.cs'
$binary = Join-Path $scratch ([IO.Path]::GetFileName($target))
try {
    [IO.File]::WriteAllText($generated, $versionInfo)
    & $compiler @options "/out:$binary" $generated $source
    if ($LASTEXITCODE -ne 0) { throw "csc.exe exited with code $LASTEXITCODE" }
    [IO.File]::Move($binary, $target)
    Get-FileHash -Algorithm SHA256 -LiteralPath $target
} finally {
    if (Test-Path -LiteralPath $generated) { Remove-Item -LiteralPath $generated }
    if (Test-Path -LiteralPath $binary) { Remove-Item -LiteralPath $binary }
    [IO.Directory]::Delete($scratch, $false)
}
