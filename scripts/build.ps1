param(
  [string]$RuntimeZip,
  [string]$OutputDirectory,
  [switch]$Pilot,
  [string]$CodeSigningThumbprint,
  [string]$TimestampServer,
  [string]$FeedbackReceiverUrl = $env:SUPPORTER_FEEDBACK_URL
)
$ErrorActionPreference='Stop'
$repo=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$version=(Get-Content -Raw -LiteralPath (Join-Path $repo 'VERSION')).Trim()
$displayVersion=(Get-Content -Raw -LiteralPath (Join-Path $repo 'DISPLAY_VERSION')).Trim()
if($version -notmatch '^\d+\.\d+\.\d+$'){throw 'Invalid version'}
if($displayVersion -cnotmatch '^v\d+$'){throw 'Invalid display version'}
if(!$FeedbackReceiverUrl -and $env:LOCALAPPDATA){
  $registeredReceiver=Join-Path $env:LOCALAPPDATA 'AI Labor Supporter/maintainer/feedback-receiver.url'
  if(Test-Path -LiteralPath $registeredReceiver -PathType Leaf){
    $FeedbackReceiverUrl=[IO.File]::ReadAllText($registeredReceiver)
  }
}
if(!$OutputDirectory){$OutputDirectory=Join-Path $repo 'dist'}
$null=New-Item -ItemType Directory -Path $OutputDirectory -Force
$OutputDirectory=(Resolve-Path -LiteralPath $OutputDirectory).Path
$cache=Join-Path $repo 'build'
$null=New-Item -ItemType Directory -Path $cache -Force
if(!$RuntimeZip){$RuntimeZip=Join-Path $cache 'python-3.14.10-embed-amd64.zip'}
if(!(Test-Path -LiteralPath $RuntimeZip)){Invoke-WebRequest 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip' -UseBasicParsing -OutFile $RuntimeZip}
if((Get-FileHash -LiteralPath $RuntimeZip).Hash -ne '90905E64A840557D8C1BC4F5B74DB3D7EE85E3FFB217611CAC1C7813ACEA4159'){throw 'CPython archive digest mismatch'}
$pdfWheel=Join-Path $cache 'pypdf-6.13.3-py3-none-any.whl'
if(!(Test-Path -LiteralPath $pdfWheel)){
  Invoke-WebRequest 'https://files.pythonhosted.org/packages/94/56/2967e621598987905fb8cdfadd8f8de6b5c68c9351f0523c4df8409f28f1/pypdf-6.13.3-py3-none-any.whl' -UseBasicParsing -OutFile $pdfWheel
}
if((Get-FileHash -LiteralPath $pdfWheel).Hash -ne 'C6E3F86AFB625791510B02AD5480E94B63970BB957DF75D44657C282ECC52224'){throw 'pypdf wheel digest mismatch'}
$tmp=Join-Path $cache ('stage-'+[guid]::NewGuid().ToString('N'))
$runtime=Join-Path $tmp 'payload/runtime'
$target=Join-Path $tmp 'payload/app'
$null=New-Item -ItemType Directory -Path $runtime,$target -Force
Add-Type -AssemblyName System.IO.Compression.FileSystem
try {
  [IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path -LiteralPath $RuntimeZip).Path,$runtime)
  $utf8=New-Object Text.UTF8Encoding($false)
  [IO.File]::WriteAllText((Join-Path $runtime 'python314._pth'),"python314.zip"+[Environment]::NewLine+"."+[Environment]::NewLine+"../app"+[Environment]::NewLine,$utf8)
  Get-ChildItem -LiteralPath (Join-Path $repo 'app') -File -Filter '*.py' | Copy-Item -Destination $target
  [IO.Compression.ZipFile]::ExtractToDirectory($pdfWheel,$target)
  Copy-Item -LiteralPath (Join-Path $repo 'app/web') -Destination $target -Recurse
  Copy-Item -LiteralPath (Join-Path $repo 'VERSION'),(Join-Path $repo 'DISPLAY_VERSION'),(Join-Path $repo 'release-public.json') -Destination $target
  if($FeedbackReceiverUrl){
    $FeedbackReceiverUrl=$FeedbackReceiverUrl.Trim()
    if($FeedbackReceiverUrl -cnotmatch '^https://script\.google\.com/macros/s/[A-Za-z0-9_-]{10,250}/exec$'){
      throw 'VOC 접수처에는 배포된 Google Apps Script /exec 주소를 사용하세요.'
    }
    $receiver=@{url=$FeedbackReceiverUrl} | ConvertTo-Json -Compress
    [IO.File]::WriteAllText((Join-Path $target 'feedback-receiver.json'),$receiver,$utf8)
  }
  $zip=Join-Path $tmp 'bundle.zip'
  [IO.Compression.ZipFile]::CreateFromDirectory((Join-Path $tmp 'payload'),$zip,[IO.Compression.CompressionLevel]::Optimal,$false)
  $csc=Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
  $exe=Join-Path $OutputDirectory 'AI-Labor-Supporter-Setup.exe'
  $asm=Join-Path $tmp 'Version.cs'
  [IO.File]::WriteAllText($asm,("[assembly:System.Reflection.AssemblyVersion("+[char]34+$version+".0"+[char]34+")]"),$utf8)
  $refs=@('System.dll','System.Core.dll','System.Drawing.dll','System.Windows.Forms.dll','System.Web.Extensions.dll','System.IO.Compression.dll','System.IO.Compression.FileSystem.dll','Microsoft.CSharp.dll')
  $opts=@('/nologo','/target:winexe','/platform:x64','/optimize+','/utf8output','/codepage:65001',('/out:'+$exe),('/resource:'+$zip+',bundle.zip'),('/resource:'+(Join-Path $repo 'VERSION')+',version'))
  $opts+=@($refs | ForEach-Object {'/r:'+$_})
  $opts+=@(Get-ChildItem -LiteralPath (Join-Path $repo 'desktop') -Filter '*.cs' | ForEach-Object {$_.FullName})
  $opts+=('/win32icon:'+(Join-Path $repo 'desktop/haru.ico'))
  if($Pilot){$opts+='/define:PILOT'}
  $opts+=$asm
  & $csc @opts
  if($LASTEXITCODE){throw 'Windows launcher build failed'}
  if($CodeSigningThumbprint){
    $cert=Get-ChildItem -Path Cert:\CurrentUser\My -CodeSigningCert |
      Where-Object { $_.Thumbprint -eq $CodeSigningThumbprint -and $_.HasPrivateKey } |
      Select-Object -First 1
    if(!$cert){throw 'Code signing certificate was not found in the current user certificate store.'}
    $options=@{LiteralPath=$exe;Certificate=$cert;HashAlgorithm='SHA256'}
    if($TimestampServer){$options.TimestampServer=$TimestampServer}
    $signature=Set-AuthenticodeSignature @options
    if($signature.Status -ne 'Valid'){throw ('Windows installer signature check failed: '+$signature.Status)}
  }
  $manifest=[ordered]@{version=$version;file='AI-Labor-Supporter-Setup.exe';sha256=(Get-FileHash -LiteralPath $exe).Hash.ToLowerInvariant();feedbackConfigured=[bool]$FeedbackReceiverUrl}
  [IO.File]::WriteAllText((Join-Path $OutputDirectory 'release.json'),($manifest | ConvertTo-Json -Compress),$utf8)
  $distribution=Join-Path $OutputDirectory 'AI-Labor-Supporter-Windows-x64.zip'
  $archivePath=Join-Path $OutputDirectory ('.'+[guid]::NewGuid().ToString('N')+'.zip')
  try {
    $archive=[IO.Compression.ZipFile]::Open($archivePath,[IO.Compression.ZipArchiveMode]::Create)
    try {
      $null=[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$exe,'AI-Labor-Supporter-Setup.exe',[IO.Compression.CompressionLevel]::NoCompression)
      $guide=Join-Path $tmp 'START-HERE.txt'
      $intro="하루 비서 $displayVersion · 업데이트 빌드 $version"+[Environment]::NewLine+[Environment]::NewLine
      $updateGuide="다시 열려면 시작 메뉴에서 '하루 비서'를 검색하세요."+[Environment]::NewLine+
        '설정에서 업데이트를 확인할 수 있습니다. 새 정식 버전은 GitHub 릴리스에서 자동으로 받아 적용합니다.'
      if($Pilot){
        $intro="하루 비서 $displayVersion 시범판 · 업데이트 빌드 $version"+[Environment]::NewLine+
          "정식판이나 기존 시범판이 실행 중이면 펫을 우클릭해 '끝내기'를 선택한 뒤 설치 파일을 실행하세요."+[Environment]::NewLine+
          "시범판 데이터는 %LOCALAPPDATA%\AI Labor Supporter Pilot 폴더에 보관합니다."+[Environment]::NewLine+[Environment]::NewLine
        $updateGuide="다시 열려면 시작 메뉴에서 '하루 비서 시범판'을 검색하세요."+[Environment]::NewLine+
          '시범판을 갱신하려면 새 시범판 ZIP의 설치 파일을 실행하세요.'
      }
      $body=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'START-HERE.txt')).TrimEnd()
      [IO.File]::WriteAllText($guide,$intro+$body+[Environment]::NewLine+[Environment]::NewLine+$updateGuide+[Environment]::NewLine,$utf8)
      $null=[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$guide,'START-HERE.txt')
    } finally { $archive.Dispose() }
    Move-Item -LiteralPath $archivePath -Destination $distribution -Force
  } finally {
    if(Test-Path -LiteralPath $archivePath){Remove-Item -LiteralPath $archivePath}
  }
  Write-Output $exe
  Write-Output $distribution
} finally {
  $resolved=[IO.Path]::GetFullPath($tmp)
  if($resolved.StartsWith(([IO.Path]::GetFullPath($cache)+[IO.Path]::DirectorySeparatorChar),[StringComparison]::OrdinalIgnoreCase)){
    Remove-Item -LiteralPath $resolved -Recurse -Force
  }
}
