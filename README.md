# scriptize

컴퓨터공학 강의 영상으로 강의 대본을 만드는 도구.

강의는 한국어 또는 영어로 진행되고, 한국어 강의에도 영어 용어가 많이 나온다. 음성 인식(Whisper)만으로는 용어가 자주 틀리기 때문에, 강의자료 PDF에서 용어를 뽑아 두 단계에서 활용한다.

1. **인식 단계**: PDF 용어를 Whisper에 힌트로 넣어 오인식을 줄인다.
2. **정리 단계**: 인식 결과의 용어 표기를 PDF에 맞게 고친다.

## 동작 흐름

```
input/<과목>/<단원>/                       output/<과목>/<단원>/
  w13_*.pdf  ──── 텍스트·용어 추출 ───────▶  slides.md, terms.txt
                                                │ (Whisper 힌트)
  13_1_*.mp4 ┐                                  ▼
  13_2_*.mp4 ├─── 음성 인식 (영상별) ──────▶  raw/13_1.json|txt ...
  13_3_*.mp4 │                                  │
  13_4_*.mp4 ┘                                  ▼
                       용어 교정 + 대본 정리 ─▶  glossary.md, script/13_1.md ...
```

## 폴더 규칙

강의자료와 영상의 짝은 **같은 단원 폴더에 들어 있는지**와 **파일명 접두어**로 정한다.

| 종류 | 위치 | 파일명 규칙 | 예 |
|---|---|---|---|
| 강의자료 | `input/<과목>/<단원>/` | `w` + 주차로 시작 | `w13_scheduling.pdf` |
| 영상/녹음 | `input/<과목>/<단원>/` | `주차_순번`으로 시작 | `13_1_intro.mp4`, `13_2.m4a` |
| 결과물 | `output/<과목>/<단원>/` | 자동 생성 | |

- 한 단원의 영상 여러 개(13_1 ~ 13_4)가 PDF 하나(w13)를 함께 쓴다.
- 영상 순서는 순번을 숫자로 비교한다 (13_2 < 13_10).
- 아래 경우는 매칭 오류로 보고 실행을 중단한다.
  - PDF와 영상의 주차 번호가 다를 때
  - 순번이 중복될 때
  - PDF나 영상이 없을 때
- 규칙에 맞지 않는 파일은 경고만 하고 무시한다.
- 지원하는 미디어 형식: mp4, mkv, webm, mov, avi, m4a, mp3, wav, aac, flac, ogg
- `input/`과 `output/`의 내용은 git에 올리지 않는다. 폴더 구조만 유지한다.

## 설치

[uv](https://docs.astral.sh/uv/)로 의존성을 관리한다.

```bash
uv sync
```

플랫폼마다 필요한 패키지만 설치된다 (`pyproject.toml`의 환경 마커).

| 환경 | 음성 인식 엔진 | 비고 |
|---|---|---|
| Apple Silicon (macOS arm64) | [mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) | `mlx-community/whisper-large-v3-mlx` |
| Linux + NVIDIA GPU | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CUDA, float16) | cuBLAS/cuDNN은 pip 패키지로 설치 |
| 그 외 | faster-whisper (CPU, int8) | 느림 |

ffmpeg는 따로 설치하지 않아도 된다. 오디오는 PyAV로 디코딩한다.

## 사용법

```bash
# 매칭 검사만
uv run tools/transcribe.py --check input

# 단원 하나 처리
uv run tools/transcribe.py input/운영체제/w13

# 과목 전체 처리 (하위 단원 폴더를 모두 찾는다)
uv run tools/transcribe.py input/운영체제
```

| 옵션 | 설명 |
|---|---|
| `--backend auto\|mlx\|cuda\|cpu` | 엔진 선택. 기본값 auto: Apple Silicon → mlx, CUDA GPU → cuda, 그 외 → cpu |
| `--model large-v3` | 모델. mlx는 `tiny`, `large-v3`, `large-v3-turbo` 또는 Hugging Face 저장소 이름 |
| `--language auto\|ko\|en` | 인식 언어. 기본값 auto는 자동 감지. 실제 강의 언어와 다르게 고정하면 번역·반복 환각으로 구간을 놓친다 |
| `--force` | 이미 처리한 영상도 다시 인식 |
| `--max-terms 80` | Whisper 힌트로 넣을 PDF 용어 개수 |

### 결과물

| 파일 | 내용 |
|---|---|
| `slides.md` | PDF 페이지별 텍스트 (`## p.N`) |
| `terms.txt` | PDF의 영어 용어, 많이 나온 순. 대소문자 표기는 가장 많이 쓰인 형태로 통일 |
| `raw/<영상>.txt` | `[mm:ss] 문장` 형식의 인식 결과 |
| `raw/<영상>.json` | 구간별 시작·끝 시간, 텍스트, 사용한 엔진과 모델 |
| `glossary.md` | 용어 표기 기준 (대본 작성 단계에서 정리) |
| `script/<영상>.md` | 최종 강의 대본 |

## 대본 작성

음성 인식이 끝나면 Claude Code가 아래 순서로 대본을 작성한다. 작업 규칙은 `CLAUDE.md`에 있다.

1. `slides.md`를 읽고 `glossary.md`에 용어 표기 기준을 정리한다.
2. `raw/*.txt`에서 잘못 인식된 용어를 PDF 표기로 고친다.
3. 슬라이드 흐름에 맞춰 절을 나누고 `script/<영상>.md`로 저장한다.

## 구현 메모

- **반복 환각 방지 (faster-whisper)**: 긴 강의에서 같은 문장이 반복되지 않도록 `condition_on_previous_text=False`로 둔다. 대신 PDF 용어는 `hotwords`로 매 구간마다 넣는다. VAD로 무음 구간을 건너뛴다.
- **mlx-whisper의 용어 힌트 제약**: `hotwords` 옵션이 없고, `initial_prompt`는 `condition_on_previous_text=False`일 때 첫 구간 이후 버려진다. 그래서 이전 문맥을 이어가도록 두고, 무음 구간 환각은 `hallucination_silence_threshold`로 거른다. CUDA보다 용어 인식이 약할 수 있다.
- **CUDA 라이브러리 경로**: pip로 설치한 cuBLAS/cuDNN을 찾도록 스크립트가 `LD_LIBRARY_PATH`를 설정한 뒤 스스로 재실행한다.
- **PyAV 버전 고정 (`av<16`)**: faster-whisper 1.2.1은 PyAV 16 이상에서 제거된 `metadata_errors` 인자를 사용한다.
- **검증 범위**: Linux와 RTX 5070 Ti에서 cuda/cpu 엔진으로 wav·m4a 파일 처리를 확인했다. mlx 엔진은 실제 Mac에서는 아직 돌려보지 않았고, 패키지 소스와 API가 맞는지만 확인했다.
