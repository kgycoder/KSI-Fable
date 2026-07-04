# KSI

권한이 확인된 대상(직접 소유한 시스템, 명시적으로 점검을 허가받은 호스트, 버그바운티 인스코프 대상, CTF/랩 환경)을 대상으로
정찰·점검을 돕는 AI 보안 점검 어시스턴트입니다. 사용자의 요청을 듣고 계획을 세운 뒤, 직접 만든 Python 도구로
실제 점검(포트 스캔, 보안 헤더 점검, TLS 인증서 점검, 공통 경로 탐색, DNS 조회)을 수행하고, 결과를 분석해 취약점과
예상 페이로드를 설명합니다. AI 모델은 Google AI Studio(Gemini) 또는 GroqCloud 중 선택해 연결합니다.

> ⚠️ **사용 범위**: 이 도구는 정찰성 점검만 수행하며 실제 공격/익스플로잇 코드를 실행하지 않습니다. 그래도 본인 소유가
> 아니거나 점검 권한이 없는 시스템에는 절대 사용하지 마세요.

## 구조

```
KSI/
├── backend/
│   ├── main.py            # FastAPI 앱 + WebSocket 엔드포인트
│   ├── agent.py           # 계획 -> 도구 호출 -> 분석 -> 답변 루프
│   ├── llm_providers.py   # Gemini / Groq 공통 인터페이스
│   ├── tools.py           # 실제 점검 도구 (포트스캔, 헤더체크 등)
│   ├── prompts.py         # 시스템 프롬프트(KSI 페르소나)
│   └── config.py          # 환경설정
├── frontend/
│   ├── index.html
│   ├── style.css          # 블랙 테마, Apple/iOS 스타일 라운드 UI
│   └── app.js             # WebSocket 클라이언트 + 실시간 렌더링
└── requirements.txt
```

## 설치 및 실행

```bash
cd KSI
pip install -r requirements.txt
python -m backend.main
# 또는: uvicorn backend.main:app --reload
```

브라우저에서 `http://127.0.0.1:8000` 접속.

좌측 사이드바의 **API 설정**에서 제공자(Gemini / Groq)와 API 키, 모델명을 입력 후 "저장 및 연결"을 누르면
세션이 시작됩니다. API 키는 디스크에 저장되지 않고 해당 브라우저 세션 동안 서버 메모리에서만 사용됩니다.
(반복 입력이 번거롭다면 `.env`에 `GEMINI_API_KEY` / `GROQ_API_KEY`를 넣어 기본값으로 쓸 수도 있습니다 — `.env.example` 참고.)

- **Gemini 모델명 예시**: `gemini-2.5-flash`, `gemini-2.5-pro` 등 — 정확한 현재 모델 ID는
  [Google AI Studio 문서](https://ai.google.dev/gemini-api/docs/models)에서 확인하세요.
- **Groq 모델명 예시**: `llama-3.3-70b-versatile` 등 — 현재 지원 모델은
  [GroqCloud 문서](https://console.groq.com/docs/models)에서 확인하세요.
  (모델 목록은 두 제공사 모두 자주 바뀌므로 입력 필드를 직접 수정할 수 있게 해두었습니다.)

## 에이전트가 사용하는 도구

| 도구 | 설명 |
|---|---|
| `tcp_port_scan` | TCP connect 스캔 + 가능한 경우 배너 수집 |
| `http_security_headers` | CSP/HSTS/X-Frame-Options 등 보안 헤더 점검, 기술스택 힌트 |
| `ssl_certificate_check` | TLS 인증서 발급자/만료일/프로토콜·암호 확인 |
| `common_path_probe` | `/admin`, `/.git/HEAD`, `/.env` 등 흔한 경로 노출 확인 |
| `dns_lookup` | 호스트명 -> IP 조회 |
| `payload_suggestions` | SQLi/XSS/CMDi/LFI/SSRF/SSTI용 공개된 테스트 문자열 제공 |

모든 도구는 패시브/저영향 점검만 수행하며, 실제 공격 트래픽을 보내지 않습니다.

## 확장하기

- 새 도구를 추가하려면 `backend/tools.py`의 `TOOL_REGISTRY`와 `TOOL_SPECS`에 함수와 스키마를 추가하면
  `agent.py`가 자동으로 모델에 노출합니다.
- 다른 LLM 제공사를 추가하려면 `backend/llm_providers.py`에 `chat(system_prompt, history, tool_specs) -> ChatResult`
  를 구현하는 새 클래스를 추가하고 `get_provider()`에 등록하세요.
- 현재는 대화 기록이 브라우저 메모리에만 있습니다(새로고침 시 사라짐). 영속 저장이 필요하면
  `backend/session.py` 같은 파일 기반 저장소를 추가해 `Agent.history`를 디스크에 직렬화하면 됩니다.
