# save-your-memory

<p align="center">
  <img src="docs/assets/openclaw-brain-overdrive.png" alt="두뇌를 풀가동하는 OpenClaw풍 가재 밈" width="960">
</p>

로컬 하드디스크에 흩어진 문서를 검색 가능한 Markdown 위키로 컴파일하고, GitHub Copilot 또는 Codex가 근거 링크와 함께 답변하도록 만드는 로컬 우선 지식 관리 플러그인입니다.

- 원본 파일은 읽기 전용으로 유지
- Windows 폴더 전체를 증분 인덱싱
- SQLite FTS5 external-content 청크 검색과 파일별 Markdown 위키 생성
- VS Code GitHub Copilot Agent Plugin 지원
- Codex skills-only plugin 지원
- 외부 LLM API 키 없이 Copilot/Codex를 답변 생성 계층으로 사용

## 개발 철학: Local-first Interoperable Context

> AI 모델은 교체할 수 있지만, 조직의 컨텍스트는 지속적으로 축적되어야 한다.
>
> Store once. Share across agents. Run offline.

지식, 지침, 스킬, 승인된 산출물을 특정 모델이나 Agent에 종속되지 않는 조직 자산으로 관리합니다.

- 원본 자료는 읽기 전용 SSOT로 유지하고, Markdown 위키와 청크 카탈로그는 출처를 보존하는 생성 데이터로 관리합니다. FTS5 검색 인덱스는 재구축 가능한 파생 데이터입니다.
- AGENTS.md와 Agent Skills 공개 규격을 우선 사용하고, Copilot/Codex 등 호스트별 차이는 어댑터에서 처리합니다.
- 핵심 기능은 외부 네트워크, OAuth, MCP 및 추가 런타임 의존성 없이 동작하도록 유지합니다. AI 답변 계층의 연결 요구사항은 별개입니다.
- 컨텍스트 이동은 명시적 승인, 최소 공개, 무결성 및 출처 검증을 전제로 합니다. 대화 기록, 자격증명, 개인 메모리와 로컬 절대 경로는 기본 교환 대상에서 제외합니다.

### 발전 로드맵 (미구현 제안)

1. Context Bundle: 버전이 있는 Markdown/JSON/ZIP 교환 포맷, 검증, dry-run, 충돌 검출 및 안전한 인덱스 재구축.
2. Context Adapter: 공통 지식과 스킬을 Copilot, Codex 및 로컬 Agent에서 재사용하고 상호운용성 평가.
3. Context Governance: 반출 승인, 권한, 서명, 감사 로그 및 변경 이력.

[Interoperable Context 공동 선언](https://interoperable-context.org/letter)의 방향을 참고하되, 자체 교환 포맷을 공식 표준으로 주장하지 않습니다. 확정된 신규 규격이 공개되면 독립적인 변환 어댑터로 대응합니다.

## 왜 만들었나

자료를 폴더와 파일로 오래 보관하다 보면 다음 문제가 반복됩니다.

- 어떤 정보가 어느 파일에 있는지 기억하기 어렵습니다.
- 파일을 찾더라도 문서가 크면 필요한 내용을 다시 탐색해야 합니다.
- 같은 주제를 여러 폴더와 형식에서 반복 검색하게 됩니다.
- 답변을 찾은 뒤에도 그 근거가 어느 원본인지 확인하기 어렵습니다.

`save-your-memory`는 원본을 변경하지 않고, 파일 경로·메타데이터·읽을 수 있는 내용을 별도 위키와 검색 인덱스로 컴파일합니다.

## 동작 구조

```text
SAVE_YOUR_MEMORY_ROOT              원본 자료, 읽기 전용
          │
          ├─ 안전한 재귀 스캔
          ├─ size/mtime·인덱싱 설정 기반 증분 변경 감지
          ├─ 텍스트·Office·PDF 내용 추출
          ▼
SAVE_YOUR_MEMORY_HOME              생성 데이터
          ├─ index.sqlite3         SQLite FTS5 카탈로그
          ├─ AGENTS.md             위키 운영 계약
          └─ wiki/
              ├─ index.md          탐색 시작점
              ├─ overview.md       상태 요약
              ├─ log.md            ingest/query 이력
              └─ sources/*.md      파일별 내용과 provenance
```

질문 흐름은 다음과 같습니다.

```text
사용자 질문 → FTS5 검색 → 관련 wiki 페이지 → Copilot/Codex 답변
                                           └→ 원본 파일 링크
```

## 주요 기능

### 안전한 인덱싱

- 원본을 수정·이동·삭제하지 않습니다.
- symlink, junction, Windows reparse point를 따라가지 않으며 원본 루트 자체도 허용하지 않습니다.
- 생성 위키가 원본 아래에 있어도 다시 인덱싱하지 않습니다.
- 파일과 인덱싱 설정에 변경이 없으면 내용을 다시 추출하지 않습니다.
- 동시에 실행된 `index` 작업은 생성 인덱스와 위키의 경쟁 갱신을 막도록 단일 writer lock을 사용합니다.
- 인덱싱이 중단되면 다음 `index` 실행에서 생성 위키를 자동으로 복구합니다.
- 생성 경로가 파일·symlink·reparse point이거나 쓸 수 없으면 인덱싱 전에 설정 오류로 거부합니다.
- `venv`, `site-packages`, `build`, `dist`, CSV 같은 캐시/배포성 파일은 기본 제외됩니다.
- 본문을 읽을 수 없는 파일도 상대 경로 전용 청크를 만들어 파일명으로 검색할 수 있습니다.
- 삭제된 원본은 플러그인이 관리하는 카탈로그와 위키 페이지만 정리합니다.

### 내용 추출

- UTF-8, CP949, UTF-16 등 일반 텍스트 인코딩
- Markdown, JSON, XML, HTML, 소스 코드와 설정 파일
- 확장자가 없거나 생소해도 text sniffing을 통과한 파일
- DOCX, PPTX, XLSX의 ZIP/XML 텍스트
- 레거시 PPT는 LibreOffice `soffice --headless --convert-to pptx --outdir` 또는
  Windows PowerPoint COM 자동화로 비대화형 변환한 뒤 추출합니다.
  변환기가 없으면 파일명/경로 검색만 유지됩니다.
- Office/XML parser를 사용할 수 없는 환경에서도 해당 파일만 `error` 상태로 남고 전체 인덱싱은 계속됩니다.
- `pdftotext` 또는 선택적으로 설치된 PyMuPDF를 이용한 PDF 텍스트
- 추출된 본문은 파일 전체가 아니라 SQLite external-content FTS5 청크로 저장합니다.

바이너리·이미지·동영상·손상 문서처럼 의미 있는 텍스트를 추출할 수 없는 파일도 경로, 크기, 수정 시각, 추출 상태를 가진 위키 페이지로 남습니다.
변환기 없는 레거시 `.ppt` 파일은 `error` 상태로 남지만, 파일명과 경로는 계속 검색할 수 있습니다.

### 한국어 검색

- 한글 문서를 문자 bigram 인덱스로 보강해 붙여쓴 복합어도 찾을 수 있습니다.
  예: 본문이 `온도보정알고리즘`인 문서를 `온도 보정 알고리즘`으로,
  `온도 보정 알고리즘` 문서를 `온도보정알고리즘`으로 검색할 수 있습니다.
- 파일명에 포함된 한국어도 동일하게 검색됩니다.
- 검색어들이 한 파일에 동시 출현하지 않으면 BM25 순위 OR 폴백으로 근거를 반환하고,
  그마저 없을 때만 빈 결과를 돌려줍니다.
- `unsupported`/`error` 파일은 정상 파일보다 순위에서 뒤로 물러나되 계속 검색됩니다.

### 저장 공간 최적화

- `catalog_entries`에는 파일 경로와 상태 같은 메타데이터만 저장합니다.
- 추출 본문은 UTF-8 기준 기본 32 KiB의 토큰 안전 청크로 나눠 `catalog_chunks`에 한 번 저장합니다.
- 한국어 검색을 위한 문자 bigram은 청크별 `ngrams` 컬럼에 함께 저장되며,
  CJK 비중이 높은 자료일수록 FTS 인덱스 크기가 최대 약 2배까지 늘어날 수 있습니다.
- `catalog_search`는 `catalog_chunks`를 참조하는 external-content FTS5 인덱스이므로 본문 사본을 위한 `catalog_search_content` 테이블을 만들지 않습니다.
- FTS5 테이블·trigger·행 수를 열 때 확인하며, 손상되거나 비어 있으면 `catalog_chunks`에서 자동 재구축합니다.
- 한 파일의 여러 청크가 검색되더라도 파일별 최상위 결과 하나로 묶습니다.
- 검색어가 청크 경계 양쪽에 나뉘면 파일 단위 교집합 검색으로 보완합니다.
- 변경되지 않고 인덱싱 설정도 같은 파일은 청크를 다시 읽거나 Markdown 페이지를 다시 생성하지 않습니다.
- 스캔 오류가 발생한 실행에서는 기존 카탈로그 레코드를 삭제하지 않아 부분 스캔으로 인한 오삭제를 막습니다.
- `index`, `status`, `wiki/overview.md`는 `extracted`, `too_large`, `unsupported`, `error` 상태를 동일한 현재 파일 집계로 보여줍니다. `extraction_errors`는 `error` 상태만 의미합니다.

`SAVE_YOUR_MEMORY_CHUNK_BYTES`는 목표 크기입니다. 하나의 검색 토큰이 목표보다 길면 검색 가능성을 보존하기 위해 해당 토큰을 자르지 않습니다.

### 지속 가능한 위키

- 파일별 안정적인 Markdown 페이지 이름
- 원본 절대 경로와 상대 경로
- 추출 방식과 상태
- SHA-256 내용 해시
- append-only ingest/query 로그
- 누락·고아 페이지 lint

## 요구 사항

- Windows 10/11
- Python 3.11 이상
- SQLite FTS5가 포함된 Python
- 선택 사항: `pdftotext` 또는 PyMuPDF
- 구형 `.ppt` 본문 추출 시 LibreOffice 또는 Microsoft PowerPoint
- AI 답변 사용 시 GitHub Copilot 또는 Codex

핵심 Python 런타임에는 필수 서드파티 패키지가 없습니다.

## 빠른 시작

### 1. 저장소 복제

```powershell
git clone https://github.com/m1nd0322/save-your-memory.git
cd save-your-memory
```

### 2. 환경 설정

```powershell
Copy-Item .env.example .env
```

`.env`에 자신의 로컬 경로를 입력합니다. 실제 `.env`는 Git에 포함되지 않습니다.

```dotenv
SAVE_YOUR_MEMORY_ROOT="D:\Documents\Knowledge"
SAVE_YOUR_MEMORY_HOME="D:\SaveYourMemoryData"
SAVE_YOUR_MEMORY_MAX_FILE_BYTES=26214400
SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORIES="vendor, third_party"
SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORY_GLOBS="cache-*"
SAVE_YOUR_MEMORY_EXCLUDED_EXTENSIONS=".csv, .tsv"
SAVE_YOUR_MEMORY_CHUNK_BYTES=32768
```

`SAVE_YOUR_MEMORY_HOME`은 원본 폴더 밖의 별도 경로를 권장합니다.
`SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORIES`, `SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORY_GLOBS`, `SAVE_YOUR_MEMORY_EXCLUDED_EXTENSIONS`는 기본 제외 목록에 추가됩니다. 기본값은 `venv`, `.venv`, `site-packages`, `build`, `dist`, `downloads`, `vendor`, `third_party`, `*.git`, `.csv` 등을 제외합니다.

기본 제외 규칙은 항상 유지되며 위 환경변수는 제외 대상을 추가합니다. CSV를 포함한 대용량 데이터 파일을 검색해야 한다면 필요한 형식만 선별적으로 허용하는 별도 설정 기능이 추가되기 전까지 원본 범위를 더 작은 폴더로 나누는 방식을 권장합니다.

이 버전은 스키마 버전 5를 사용합니다. 직전 버전(2, 3, 4) 카탈로그는 다음 `index` 실행 시 ngrams와 인덱싱 설정 메타데이터를 보강하며 자동 업그레이드되지만, 그 이전 카탈로그는 자동 삭제되지 않으므로 생성 데이터 폴더를 백업 또는 비운 다음 `index`를 다시 실행해야 합니다.

### 3. 최초 인덱싱

```powershell
python scripts/save_your_memory.py --env-file .env index --json
```

첫 실행은 자료량에 따라 오래 걸릴 수 있습니다. 다음 실행부터는 변경된 파일만 처리하며, `SAVE_YOUR_MEMORY_MAX_FILE_BYTES` 또는 `SAVE_YOUR_MEMORY_CHUNK_BYTES`를 바꾸면 필요한 파일을 다시 처리합니다. 실행이 중단된 흔적이 있으면 다음 실행에서 생성 위키를 복구합니다.

### 4. 검색

```powershell
python scripts/save_your_memory.py --env-file .env query "찾고 싶은 주제" --limit 5 --json
```

CLI `query`는 검색 근거를 JSON으로 반환합니다. GitHub Copilot 또는 Codex 플러그인을 사용하면 이 결과를 읽고 자연어 답변과 출처 링크를 생성합니다.

## VS Code GitHub Copilot에서 설치

이 저장소는 루트 [plugin.json](plugin.json)을 사용하는 Agent Plugins 1.0 패키지입니다. 플러그인을 설치하면 최초 인덱싱부터 검색, 상태 확인까지 모든 기능을 Copilot Chat 대화로 실행할 수 있습니다.

### 사전 준비

- 최신 Visual Studio Code와 GitHub Copilot 확장(로그인 완료)
- Python 3.11 이상(FTS5 포함 빌드)
- 질문을 실행할 **workspace 폴더의 `.env`** — [빠른 시작](#2-환경-설정)과 같은 형식입니다. `.env`가 없으면 Copilot이 `SAVE_YOUR_MEMORY_ROOT` 경로를 물어보니 먼저 만들어 두세요.

### 설치

1. VS Code Command Palette에서 **Chat: Install Plugin From Source**를 실행합니다.
2. 다음 URL을 입력합니다.

```text
https://github.com/m1nd0322/save-your-memory
```

3. 설치 source와 trust 정보를 확인합니다.
4. **Chat: Open Customizations** → **Plugins**에서 `save-your-memory`가 enabled인지 확인합니다. 보이지 않으면 **Developer: Reload Window**를 실행합니다.

### Copilot Chat에서 실행

1. Copilot Chat을 열고 Chat 모드를 **Agent**로 선택합니다.
2. `/`를 입력해 `/save-your-memory:save-your-memory` 스킬을 선택하거나, 메시지 앞에 직접 입력합니다.

```text
/save-your-memory:save-your-memory 내 위키에서 원하는 자료를 찾아 요약해줘.
```

플러그인 제공 스킬은 `/<plugin-name>:<skill-name>` 형식으로 표시되므로 이름이 두 번 반복되는 것이 정상입니다. 처음 실행할 때 Copilot이 플러그인에 포함된 Python CLI(`scripts/save_your_memory.py`) 실행 승인을 요청할 수 있습니다. 실행 대상을 확인한 뒤 승인하세요.

### 사용 가능한 기능 전체

스킬은 내부적으로 이 저장소의 Python CLI(`index`, `query`, `status`, `lint`)를 실행합니다. 아래 표의 기능은 모두 Copilot Chat 메시지 하나로 실행됩니다.

| 기능 | 예시 요청 |
| --- | --- |
| 최초 인덱싱 | `내 위키를 처음 만들어줘` / `SAVE_YOUR_MEMORY_ROOT 폴더를 인덱싱해줘` |
| 증분 재인덱싱 | `새로 추가된 파일만 반영해서 위키를 갱신해줘` |
| 읽기 실패 파일 재시도 | `PDF 변환기를 설치했으니 읽지 못했던 파일을 다시 추출해줘` |
| 검색 후 출처 링크 답변 | `온도 보정 관련 자료를 찾아 원본 경로와 함께 요약해줘` |
| 원본 위치 탐색 | `TinyML 자료가 어느 원본 파일에 있는지 알려줘` |
| 카탈로그 상태 확인 | `위키 인덱스 상태를 보여줘` (파일 수, 추출 오류 건수 등) |
| 위키 일관성 검사 | `위키에서 누락된 페이지와 고아 페이지를 검사해줘` |

동작 방식:

- Copilot Agent는 플러그인에 포함된 [SKILL.md](skills/save-your-memory/SKILL.md) 지침에 따라 CLI를 실행하고, 결과 JSON의 `wiki_path`와 `source_path`를 근거로 답변합니다.
- 환경 파일은 사용자가 지정한 경로 → 환경변수 `SAVE_YOUR_MEMORY_ENV_FILE` → 현재 workspace의 `.env` → 플러그인 설치 폴더의 `.env` 순서로 선택됩니다.
- 검색 결과가 비어 있으면 한 번만 재인덱싱 후 다시 시도하며, 근거가 없으면 추측하지 않고 없다고 답변합니다.

문제 해결과 로컬 개발 버전 등록 방법은 [VS Code GitHub Copilot 설치 가이드](docs/vscode-copilot.md)를 참고하세요.

## Codex에서 사용

Codex용 manifest는 [.codex-plugin/plugin.json](.codex-plugin/plugin.json)에 있습니다. 로컬 marketplace에 이 저장소를 등록한 뒤 `save-your-memory` 플러그인을 활성화하면 다음과 같이 요청할 수 있습니다.

```text
$save-your-memory 내 위키에서 원하는 자료를 찾아 요약해줘.
```

## CLI 명령

```powershell
# 변경분 반영
python scripts/save_your_memory.py --env-file .env index --json

# 이전 unsupported/error 항목 재시도
# 새 문서 변환기를 설치한 뒤에도 이 명령으로 기존 항목을 다시 추출합니다.
python scripts/save_your_memory.py --env-file .env index --retry-unreadable --json

# 검색 근거 조회
python scripts/save_your_memory.py --env-file .env query "질문" --limit 5 --json

# 카탈로그 상태
python scripts/save_your_memory.py --env-file .env status --json

# 위키 일관성 검사
python scripts/save_your_memory.py --env-file .env lint --json
```

## 프로젝트 구조

```text
.codex-plugin/plugin.json          Codex plugin manifest
plugin.json                        Agent Plugins 1.0 manifest
skills/save-your-memory/SKILL.md   portable Agent Skill
scripts/save_your_memory.py        CLI 진입점
save_your_memory/                  인덱서·추출기·검색·위키 엔진
tests/                              unit/integration tests
docs/                               설계와 설치 문서
AGENTS.md                           AI 에이전트·기여자 작업 지침
```

## 개인정보와 정보보안

- `.env`는 `.gitignore`에 포함돼 있으며 공개 저장소에 올리지 않습니다.
- 원본 파일과 생성 위키·SQLite DB는 저장소에 포함되지 않습니다.
- 예제 설정에는 실제 사용자 이름, 사내 경로, 자격증명을 넣지 않습니다.
- 원본 자료는 읽기 전용으로 처리됩니다.
- 질문 결과에는 로컬 원본 경로가 표시될 수 있으므로 화면 공유 시 주의하세요.
- 플러그인 설치 전 manifest, skill, script 내용을 검토하는 것을 권장합니다.

공개 저장소에는 코드, 일반화된 예제, 테스트 fixture만 포함합니다.

## 제한사항

- 이미지 기반 문서에는 별도 OCR extractor가 필요합니다.
- 암호화되거나 손상된 PDF는 추출하지 못할 수 있습니다.
- 바이너리·동영상·압축파일은 메타데이터만 저장될 수 있습니다.
- 구형 `.ppt` 변환기가 없거나 변환에 실패해도 파일명·경로 검색은 유지되지만 본문은 검색할 수 없습니다.
- 대규모 첫 ingest에는 충분한 디스크 공간과 시간이 필요합니다.
- 데이터가 변경되면 `index`를 다시 실행해야 합니다.
- 검색 성능은 청크 크기와 파일 수에 영향을 받습니다. 기본 청크 크기를 유지하고, 제외 규칙으로 빌드/가상환경/CSV 같은 잡음을 줄이는 것이 좋습니다.

## 개발 및 검증

```powershell
python -m unittest discover -s tests -v
python -m compileall save_your_memory scripts tests
```

테스트는 표준 라이브러리 `unittest`만 사용하며 별도 의존성 설치가 필요 없습니다. 이 저장소에서 작업하는 AI 에이전트와 기여자는 [AGENTS.md](AGENTS.md)의 명령어, 불변 조건, 스키마·매니페스트 동기화 규칙을 먼저 확인하세요.

테스트는 다음을 포함합니다.

- Windows 경로와 `.env` 처리
- symlink/reparse point 안전성
- 텍스트·OOXML·PDF 추출
- 증분 인덱싱과 FTS 검색
- external-content FTS5 트리거 일관성과 본문 중복 방지
- UTF-8 청크 경계, 장문 토큰, 파일 단위 검색 병합
- 대규모 catalog 스트리밍
- 대규모 파일·다수 파일 증분 인덱싱, FTS 복구, 중단 후 재실행과 writer lock contention
- Markdown provenance와 lint
- Codex 및 VS Code Copilot plugin manifest

## 기여

Issue와 Pull Request를 환영합니다. 버그를 보고할 때는 실제 문서나 개인정보 대신 재현 가능한 최소 fixture를 사용해 주세요.

## 라이선스

MIT License. 자세한 내용은 [LICENSE](LICENSE)를 참고하세요.
