[CmdletBinding()]
param([string]$Output)

$ErrorActionPreference = 'Stop'
if (-not $Output) {
    $Output = Join-Path $PSScriptRoot '..\runtime\qq'
}
$version = '24.16.0'
$archiveName = "node-v$version-win-x64.zip"
$expectedHash = 'edaca9bd58ec8e92037dac4e877d52f6b8f430b81c18b57e264b4e2fb111cd56'
$temporary = Join-Path ([IO.Path]::GetTempPath()) ("qqwx-qq-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $temporary | Out-Null
try {
    $archive = Join-Path $temporary $archiveName
    Invoke-WebRequest -UseBasicParsing -Uri "https://nodejs.org/dist/v$version/$archiveName" -OutFile $archive
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'Node.js archive checksum mismatch'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $temporary
    $nodeHome = Join-Path $temporary "node-v$version-win-x64"
    New-Item -ItemType Directory -Path $Output -Force | Out-Null
    $destination = (Resolve-Path -LiteralPath $Output).Path
    Copy-Item -LiteralPath (Join-Path $nodeHome 'node.exe') -Destination $destination -Force
    Copy-Item -LiteralPath (Join-Path $nodeHome 'LICENSE') -Destination (Join-Path $destination 'LICENSE.node') -Force
    foreach ($file in 'worker.cjs', 'host.cjs', 'package.json', 'package-lock.json') {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $destination -Force
    }
    & (Join-Path $destination 'node.exe') (Join-Path $nodeHome 'node_modules\npm\bin\npm-cli.js') ci --prefix $destination --omit=dev --ignore-scripts --registry=https://registry.npmjs.org --fetch-retries=1 --fetch-timeout=120000 --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'QQ worker dependency installation failed' }
    Write-Output "QQ runtime: $destination"
} finally {
    Remove-Item -LiteralPath $temporary -Recurse -Force
}
