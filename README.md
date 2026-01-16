# Genspark UI 자동화 (시트 프롬프트 → 생성 → 결과 클릭 → 다운로드 → Drive 업로드 → 시트 기록) v4

요구사항 반영
- ✅ Google Sheet에서 ID별 Image_Prompt1~5를 읽음
- ✅ Image1~5 중 **비어있는 칸만** 처리(중간에 죽어도 다음 실행에서 이어서)
- ✅ Genspark에서 프롬프트 자동 입력/전송
- ✅ 생성된 결과를 **새로 추가된 결과(카드/썸네일)로 판정** (최근 카드들의 이미지 src 기준, count는 fallback)
- ✅ 결과를 **클릭해서 뷰어 열고 다운로드 버튼 클릭**(캡처 흐름 반영)
- ✅ 다운로드 파일을 `{ID}_{k}.jpg`로 정리 후 Drive의 `{ID}` 폴더로 업로드(덮어쓰기 방지)
- ✅ 업로드 후 webViewLink를 받아 Sheet의 Image{k}에 기록

---

## 설치
```bash
pip install -r requirements.txt
playwright install
```

## 설정(중요)
1) `config.example.yaml` → `config.yaml`로 복사해서 값 채우기
2) **권장: OAuth 모드**(개인 Drive 업로드 안정)
   - `config.yaml > google.auth_mode: "oauth"`
   - `secrets/oauth_client.json` 준비(Desktop App OAuth 클라이언트)
   - 1회 실행: `python -m src.oauth_login` → `secrets/oauth_token.json` 생성
3) 서비스계정 모드(선택)
   - `google.auth_mode: "service_account"`
   - `secrets/service_account.json` 넣기
   - 시트/드라이브 상위 폴더를 **서비스 계정 이메일**에 공유(편집 권한)
     - 참고: 일부 환경에서는 서비스계정으로 Drive 업로드 시 `storageQuotaExceeded`(서비스계정 스토리지 없음)로 막힙니다. 이 경우 OAuth로 전환하세요.

### `service_account.json` 다운로드 방법
Google Cloud Console에서:
1) **IAM & Admin → Service Accounts**
2) 서비스 계정 선택(또는 생성)
3) **Keys(키)** 탭 → **Add key → Create new key → JSON**
4) 다운로드된 JSON을 프로젝트의 `secrets/service_account.json` 로 저장

## 1회: Genspark 로그인 세션 저장
```bash
python -m src.login_genspark
```
- 브라우저가 뜨면 직접 로그인
- 콘솔에서 Enter 누르면 종료(프로필 폴더에 세션 저장)

## 실행
```bash
python -m src.main
```

---

## (중요) Drive 업로드 403 storageQuotaExceeded
로그에 아래처럼 뜨면 서비스계정 방식으로는 해결이 안됩니다.

- `Service Accounts do not have storage quota` / `storageQuotaExceeded`

해결:
1) `config.yaml`에서 `google.auth_mode: "oauth"`
2) `python -m src.oauth_login`
3) 다시 `python -m src.main`

---

## 셀렉터 튜닝(사이트 변경 대비)
`config.yaml > genspark.selectors`만 수정하면 됩니다.

기본값은 다음 가정입니다:
- 입력창: textarea[name="query"]
- 전송 버튼: div.enter-icon-wrapper
- 결과 목록: div.generated-images div.main-image-item
- 결과 이미지: (결과 항목 내부의) img
- 뷰어 다운로드 버튼: button.download-button (title이 "이미지 다운로드" 등인 경우가 많음)

만약 다운로드 버튼이 label이 없고 아이콘만 있는 구조면,
- `viewer_download_button`를 수정하거나
- 최후 수단으로 코드가 이미지 하단 우측 좌표를 클릭하는 fallback을 사용합니다(이미 포함).

---

## 안전장치(밀림 방지)
- 작업 단위 = (row_index, ID, k)
- 성공할 때마다 즉시 Sheet의 Image{k}에 링크 기록
- 재시작 시 Image{k}가 채워져 있으면 스킵

## "더 이상 할 작업이 없으면 중단" 옵션
시트를 위에서 아래로 순서대로 채우는 형태라면, 일정 지점 이후는 Image_Prompt1~N이 비어있고 앞으로도 비어있을 수 있습니다.
그 경우 아래 옵션을 켜면 **첫 빈 프롬프트 행에서 스캔을 멈추고 종료**합니다.

```yaml
processing:
  stop_when_prompt1_empty: true
  stop_when_all_prompts_empty: true
```

- `stop_when_prompt1_empty=true`: 해당 행의 `Image_Prompt1`이 비어있으면 종료 후보
- `stop_when_all_prompts_empty=true`: `Image_Prompt1~N`이 **전부 비어있을 때만** 종료(권장)

## 폴더 ID는 어디까지 필요?
- `drive_parent_folder_id`(상위 폴더)만 있으면 됩니다.
- 업로드 대상은 자동으로 `{상위}/{ID}/` 폴더로 들어가며,
  - 이미 `{ID}` 폴더(예: 1,2,3...)가 만들어져 있으면 **찾아서 사용**
  - 없으면 권한이 있을 때 **자동 생성**합니다.


## 로그인 유예(20초)
- `config.yaml > genspark.login_grace_seconds` (기본 20)
- 세션 만료/2FA 등으로 수동 로그인 시간이 필요할 때 사용
- 이미 로그인 세션이 살아있으면 0으로 두면 즉시 진행

- `genspark.login_grace_seconds`: 브라우저 오픈 후 수동 로그인 유예(초)
