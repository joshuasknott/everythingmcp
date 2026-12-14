param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{40}$')][string]$Thumbprint,
    [Parameter(Mandatory)][ValidatePattern('^https://')][string]$TimestampUrl,
    [Parameter(Mandatory)][string]$SignTool
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath "Cert:\CurrentUser\My\$Thumbprint")) { throw 'Signing certificate missing' }
function Invoke-VerifiedSignature([string]$Path) {
    & $SignTool sign /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $Path
    if ($LASTEXITCODE -ne 0) { throw 'Signing failed' }
    & $SignTool verify /pa /all /v $Path
    if ($LASTEXITCODE -ne 0) { throw 'Signature verification failed' }
}
python setup.py build
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed' }
foreach ($name in 'Hitch.exe', 'HitchBridge.exe', 'HitchCLI.exe', 'EverythingMCP.exe') {
    $binary = @(Get-Item "build/exe.*/$name")
    if ($binary.Count -ne 1) { throw 'Build from a clean desktop directory' }
    Invoke-VerifiedSignature $binary[0].FullName
}
python setup.py bdist_msi --skip-build
if ($LASTEXITCODE -ne 0) { throw 'MSI build failed' }
$packages = @(Get-Item 'dist/*.msi')
if ($packages.Count -ne 1) { throw 'Expected one MSI in dist' }
Invoke-VerifiedSignature $packages[0].FullName
