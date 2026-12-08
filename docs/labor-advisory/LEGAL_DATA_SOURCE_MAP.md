# 법률정보 자료원 맵

| 법제처 대상 | 조회 내용 | 판단 시 확인할 항목 |
|---|---|---|
| `law`, `lsHistory` | 현행·연혁 법령 목록과 조문·부칙 | 사안일 법령 버전, 시행일, 경과규정 |
| `prec` | 판례 목록, 사건번호 조회, 전문·판결요지 | 사건번호, 법원, 선고일과 유사 사실 |
| `moelCgmExpc` | 고용노동부 법령해석 목록과 본문 | 문서번호, 회시 시점과 후속 해석 |
| `nlrc` | 노동위원회 결정문 목록과 본문 | 위원회, 판정일·사건번호, 이후 절차 |
| `admrul` | 행정규칙 및 고시 목록과 본문 | 발령번호, 시행일과 법령상 근거 |

법제처 HTTPS 목록·본문 API는 PC별 승인 OC를 사용한다. 이 PC에서 문서 예시의 `OC=test`로 조회한 결과 사용자 검증 오류를 받았다. 승인된 OC와 실제 사용망의 확인이 운영 점검에 남아 있다. 목록에 없거나 본문을 받을 수 없으면 공식 페이지나 다른 제공기관의 원문을 확인한다. API 결과의 누락은 해당 자료가 없다는 근거로 사용하지 않는다. [법제처 활용가이드](https://open.law.go.kr/LSO/openApi/guideResult.do) · [판례](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=precListGuide) · [고용노동부 법령해석](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=cgmExpcMoelListGuide) · [노동위원회 결정문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=nlrcListGuide)

보완 검색은 고용노동부 노동포털 및 대법원 종합법률정보에서 직접 수행한다. 기존 자문은 내부 문체와 검토 순서를 검색하는 데 사용한다. 고객사나 개인을 식별할 수 있는 정보를 제거한 사례만 등록한다. [노동포털](https://labor.moel.go.kr/) · [대법원 종합법률정보](https://glaw.scourt.go.kr/)
