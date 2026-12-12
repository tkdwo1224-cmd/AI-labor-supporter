param(
    [string]$Directory,
    [string]$ProtectedKey,
    [string]$Notes = 'Windows x64 정식 배포'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (!$Directory) { $Directory = Join-Path $repo 'dist' }
if (!$ProtectedKey) { $ProtectedKey = Join-Path $env:LOCALAPPDATA 'AI Labor Supporter/maintainer/release-signing.dpapi' }
$Directory = (Resolve-Path -LiteralPath $Directory).Path
$version = (Get-Content -Raw -LiteralPath (Join-Path $repo 'VERSION')).Trim()
$displayVersion = (Get-Content -Raw -LiteralPath (Join-Path $repo 'DISPLAY_VERSION')).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid release version.' }
if ($displayVersion -cnotmatch '^v\d+$') { throw 'Invalid display version.' }
$tag = 'v' + $version
$name = '하루 비서 ' + $displayVersion
$remote = 'tkdwo1224-cmd/AI-labor-supporter'
$api = 'https://api.github.com/repos/' + $remote
$head = (git -C $repo rev-parse HEAD).Trim()
$publishedHead = (git -C $repo ls-remote origin refs/heads/main) -split '\s+'
if ($head -ne $publishedHead[0] -or (git -C $repo status --porcelain --untracked-files=normal)) {
    throw 'Publish from the clean main revision stored on GitHub.'
}
$installer = 'AI-Labor-Supporter-Setup.exe'
$distribution = 'AI-Labor-Supporter-Windows-x64.zip'
$manifest = Get-Content -Raw -LiteralPath (Join-Path $Directory 'release.json') | ConvertFrom-Json
$hash = (Get-FileHash -LiteralPath (Join-Path $Directory $installer)).Hash
if ($manifest.version -ne $version -or $manifest.file -ne $installer -or $manifest.sha256 -ne $hash) {
    throw 'Installer and release manifest do not match this version.'
}
if ($manifest.feedbackConfigured -ne $true) {
    throw '관리자 VOC 접수처가 연결된 정식 설치 파일을 빌드해 주세요.'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead((Join-Path $Directory $distribution))
try {
    $entry = $zip.GetEntry($installer)
    if (!$entry -or !$zip.GetEntry('START-HERE.txt') -or $zip.Entries.Count -ne 2) {
        throw 'Distribution ZIP must contain the installer and START-HERE.txt.'
    }
    $stream = $entry.Open()
    try {
        if ((Get-FileHash -InputStream $stream).Hash -ne $hash) {
            throw 'Distribution ZIP and signed installer do not match.'
        }
    } finally { $stream.Dispose() }
} finally { $zip.Dispose() }
& (Join-Path $PSScriptRoot 'sign.ps1') -Directory $Directory -ProtectedKey $ProtectedKey

# Use the existing git credential helper for the same repository host.
$lookup = "protocol=https" + [char]10 + "host=github.com" + [char]10 + [char]10
$credential = $lookup | git credential fill
$line = $credential | Where-Object { $_ -like 'password=*' } | Select-Object -First 1
if (!$line) { throw 'GitHub release access is required.' }
$headers = @{ Authorization=('Bearer '+$line.Substring(9)); 'User-Agent'='AI-Labor-Supporter-Publisher'; Accept='application/vnd.github+json' }
$credential = $null
$line = $null
$releases = Invoke-RestMethod ($api+'/releases?per_page=100') -Headers $headers
$release = $releases | Where-Object { $_.tag_name -eq $tag } | Select-Object -First 1
if ($release -and !$release.draft) { throw "$tag already exists. Published releases are immutable for this publisher." }
if (!$release) {
    $body = @{tag_name=$tag;target_commitish=$head;name=$name;body=$Notes;draft=$true} | ConvertTo-Json
    $release = Invoke-RestMethod ($api+'/releases') -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
}
if ($release.target_commitish -ne $head) { throw 'The existing draft belongs to another revision.' }
$uploadBase = $release.upload_url.Split('{')[0]
foreach ($name in @($installer,$distribution,'release.json','release.sig')) {
    $file = Join-Path $Directory $name
    $digest = 'sha256:' + (Get-FileHash -LiteralPath $file).Hash.ToLowerInvariant()
    $existing = $release.assets | Where-Object { $_.name -eq $name } | Select-Object -First 1
    if ($existing) {
        if ($existing.digest -ne $digest) { throw "Existing draft asset differs: $name" }
        continue
    }
    $uploaded = Invoke-RestMethod ($uploadBase+'?name='+[Uri]::EscapeDataString($name)) -Method Post -Headers $headers -InFile $file -ContentType 'application/octet-stream'
    if ($uploaded.state -ne 'uploaded' -or $uploaded.digest -ne $digest) { throw "Upload verification failed: $name" }
}
$published = Invoke-RestMethod ($api+'/releases/'+$release.id) -Method Patch -Headers $headers -ContentType 'application/json' -Body '{"draft":false,"make_latest":"true"}'
Write-Output $published.html_url
