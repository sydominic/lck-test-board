# Hydrogen News Dashboard

Google News RSS 기반 수동 수집형 Streamlit 대시보드입니다.

## 구성

- `app.py`: Streamlit 앱 본문
- `requirements.txt`: Streamlit Cloud 설치 모듈
- `.streamlit/config.toml`: Streamlit 실행 설정
- `data/`: 수집 캐시 저장 폴더
- `logs/`: 수집 로그 저장 폴더

## Streamlit Community Cloud 배포

1. GitHub 새 저장소를 생성합니다.
2. 이 폴더 안의 파일을 저장소 루트에 업로드합니다.
3. Streamlit Community Cloud에서 `New app`을 선택합니다.
4. Repository, branch, main file path를 선택합니다.
   - Main file path: `app.py`
5. Deploy를 실행합니다.

## 운영 방식

- 자동 수집은 사용하지 않습니다.
- 사용자가 화면에서 `뉴스 수집` 버튼을 누르면 Google News RSS에서 기사를 수집합니다.
- API 키는 필요 없습니다.
- Streamlit Cloud의 로컬 파일 저장은 영구 DB가 아니므로, 앱 재부팅/재배포 시 `data/news_cache.csv`가 초기화될 수 있습니다. 장기 누적 저장이 필요하면 Supabase 등 외부 DB 연동이 필요합니다.

## 현재 유지 기능

- 이슈 데이터 기본 화면
- 뉴스목록 화면
- 실제 Google News RSS 기사만 표시
- 중요 이슈 / 정책·입찰 이슈 / 기술 이슈 / 계통 리스크 KPI 카드 클릭 필터
- 분야별 카드 버튼 필터
- 15건 단위 뉴스목록 페이지 처리
- CSV 다운로드
- 기사 링크 열기
