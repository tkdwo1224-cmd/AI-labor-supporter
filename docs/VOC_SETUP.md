# 관리자 VOC 접수함 설정

앱에서 제출한 VOC는 관리자가 보유한 비공개 스프레드시트에 저장됩니다. 사용자는 **채팅 또는 설정 → VOC 입력 → 접수 내용 확인 → 제출**에서 접수번호를 확인합니다. 제목, 본문, 기대 동작, 앱 버전, 브라우저 종류만 전송합니다.

## 관리자 최초 설정

1. 관리자 Google 계정으로 새 스프레드시트를 만들고 공유 범위를 **제한됨**으로 유지합니다.
2. 그 스프레드시트의 **확장 프로그램 → Apps Script**에서 [접수 코드](../scripts/voc-receiver.gs)를 `Code.gs`에 붙여넣습니다. 프로젝트 설정에서 매니페스트 표시를 켜고 [매니페스트](../scripts/voc-receiver-manifest.json)를 `appsscript.json`에 붙여넣습니다.
3. 편집기에서 `setupHaruVoc`를 한 번 실행해 관리자 계정으로 권한을 승인합니다. 스프레드시트에 **VOC 접수함** 시트가 생깁니다.
4. **배포 → 새 배포 → 웹 앱**에서 **나로 실행**, 액세스 권한 **모든 사용자**를 선택합니다. 익명 제출에는 계정 로그인 없이 접근하는 옵션이 필요합니다. 배포 후 `https://script.google.com/macros/s/…/exec` 주소를 복사합니다. 시트 공유 설정은 **제한됨**을 유지합니다.
5. 로그인하지 않은 브라우저에서 `/exec` 주소를 열어 `{"service":"haru-voc","ok":true}`가 반환되는지 확인합니다. 이 응답에는 작성한 VOC가 포함되지 않습니다. [Apps Script 웹 앱 배포 안내](https://developers.google.com/apps-script/guides/web)

## 설치 파일 만들기

관리자 접수처 주소를 설치 파일에 포함하면 다른 PC에서 같은 장소로 제출합니다.

```powershell
./scripts/build.ps1 -FeedbackReceiverUrl 'https://script.google.com/macros/s/DEPLOYMENT_ID/exec'
```

배포 PC에서는 `%LOCALAPPDATA%\AI Labor Supporter\maintainer\feedback-receiver.url`에 주소를 한 줄로 저장하면 이후 빌드에서 재사용합니다. 빌드 환경 변수 `SUPPORTER_FEEDBACK_URL`이나 같은 이름의 GitHub Actions 저장소 변수도 사용할 수 있습니다. 정식판 배포 전에 예제 VOC를 제출해 접수번호와 시트의 행을 대조합니다. 접수처 주소를 그대로 유지하려면 Apps Script의 기존 웹 앱 배포를 편집하여 새 스크립트 버전을 적용합니다.

응답을 잃은 경우 같은 초안으로 재시도하면 기존 접수번호가 반환됩니다. 관리자는 접수 시트를 비공개로 관리하고, 서비스를 중지하려면 Apps Script의 배포를 보관 처리합니다.
