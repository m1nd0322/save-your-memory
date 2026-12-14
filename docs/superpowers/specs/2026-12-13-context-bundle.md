# Context Bundle v1

기존 v5 DB는 읽기 전용으로 조회한다. 명시적으로 선택한 추출 본문만 교환한다. JSON envelope와 SHA-256을 기준으로 Markdown 및 ZIP을 검증한다. Markdown은 base64 envelope를 포함한다. Import는 새 JSON 파일만 생성하며 기존 카탈로그와 경로 충돌 시 거부한다. 검색은 별도 메모리 FTS5를 재구축한다. 하드링크를 지원하지 않는 파일시스템에서는 저장을 거부한다. 절대 경로 검사는 휴리스틱이며 서명이나 DLP를 대체하지 않는다. 가져온 지침은 실행하지 않는다.
