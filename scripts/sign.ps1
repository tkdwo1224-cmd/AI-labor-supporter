param([Parameter(Mandatory=$true)][string]$Directory,[string]$ProtectedKey)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$path=(Resolve-Path -LiteralPath $Directory).Path
$utf8=New-Object Text.UTF8Encoding($false)
$key=$env:RELEASE_SIGNING_KEY
if($ProtectedKey){$bytes=[IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $ProtectedKey).Path);$key=$utf8.GetString([Security.Cryptography.ProtectedData]::Unprotect($bytes,$null,'CurrentUser'))}
if(!$key){throw 'A release signing key is required'}
$csp=New-Object Security.Cryptography.CspParameters(24)
$rsa=New-Object Security.Cryptography.RSACryptoServiceProvider(3072,$csp)
$rsa.PersistKeyInCsp=$false
try{
 $rsa.FromXmlString($key)
 $public=(Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../release-public.json') | ConvertFrom-Json)
 if([Convert]::ToBase64String($rsa.ExportParameters($false).Modulus) -ne $public.n){throw 'Signing key does not match the pinned public key'}
 $data=[IO.File]::ReadAllBytes((Join-Path $path 'release.json'))
 $sig=$rsa.SignData($data,[Security.Cryptography.CryptoConfig]::MapNameToOID('SHA256'))
 [IO.File]::WriteAllText((Join-Path $path 'release.sig'),[Convert]::ToBase64String($sig),$utf8)
} finally {$rsa.Dispose()}
