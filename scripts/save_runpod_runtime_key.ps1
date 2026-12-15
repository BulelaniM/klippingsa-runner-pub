$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root 'config\runpod_runtime_credential.local.clixml'
# Type/paste the existing key only into this local secure prompt, never chat.
# Windows DPAPI binds the encrypted file to this Windows user on this computer.
$value = Read-Host 'Existing Runpod API key (input hidden)' -AsSecureString
if ($value.Length -lt 16) { throw 'No usable key entered; nothing saved' }
$credential = New-Object System.Management.Automation.PSCredential('runpod', $value)
$credential | Export-Clixml -LiteralPath $target
Write-Host 'Encrypted runtime credential saved locally. No resource started.'
