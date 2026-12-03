# 강의 대본 작성

컴퓨터공학 강의 영상(한국어 또는 영어, 한국어 강의에도 영어 용어 다수)을 받아 강의 대본을 만든다. 대본은 강의자가 말한 언어로 쓰고, 영어 용어는 강의자료 PDF의 표기에 맞춘다.

## 폴더 규칙

```
input/<과목>/<단원>/
  w13*.pdf          강의자료: w + 주차로 시작
  13_1*.mp4 ...     영상/녹음: 주차_순번으로 시작. 단원의 모든 영상이 같은 PDF를 공유
output/<과목>/<단원>/
  slides.md         PDF 페이지별 텍스트 (자동)
  terms.txt         PDF 영어 용어 빈도순 (자동, Whisper hotwords로 사용)
  raw/13_1.json|txt Whisper 결과, 타임스탬프 포함 (자동)
  glossary.md       용어 표기 기준 (대본 작성 시 정리)
  script/13_1.md    최종 대본 (영상별)
```

- PDF와 영상의 주차 번호가 다르거나 순번이 중복되면 `transcribe.py`가 중단한다.
- 영상 순서는 순번을 숫자로 비교한다 (13_2 < 13_10).

## 실행

- 의존성은 uv로 관리한다. `uv add`를 사용하고 pip는 쓰지 않는다.
- `uv run tools/transcribe.py --check input`: 매칭 검사만 수행
- `uv run tools/transcribe.py input/<과목>/<단원>`: STT 실행. 이미 처리한 영상은 건너뛰고, 다시 하려면 `--force`
- 인식 언어는 기본 자동 감지다 (`--language ko|en`으로 지정 가능). 언어를 잘못 고정하면 Whisper가 영어 발화를 한국어로 번역하거나 같은 단어를 반복하며 구간을 통째로 놓친다.
- 백엔드는 자동 선택한다 (`--backend`로 강제 가능).
  - Apple Silicon: mlx-whisper (`mlx-community/whisper-large-v3-mlx`)
  - CUDA: faster-whisper float16. cuBLAS/cuDNN은 pip 패키지를 쓰고, 스크립트가 `LD_LIBRARY_PATH`를 설정한 뒤 재실행한다.
  - 둘 다 없으면 cpu int8 (느림)
- 플랫폼별 의존성은 pyproject의 환경 마커로 나눈다 (mlx-whisper는 darwin/arm64, faster-whisper와 nvidia-*는 그 외).
- 오디오는 PyAV로 직접 디코딩해서 배열로 넘긴다. mlx-whisper는 파일 경로를 주면 ffmpeg CLI를 요구하기 때문이다.
- mlx-whisper에는 `hotwords`가 없어서 PDF 용어를 `initial_prompt`로만 준다. 그래서 cuda보다 용어 인식이 약할 수 있다.
- `av<16`으로 고정했다. faster-whisper 1.2.1은 PyAV 16 이상과 호환되지 않는다 (`metadata_errors` 인자 제거).

## 대본 작성 (STT 이후, Claude가 수행)

1. `slides.md`를 읽고 `glossary.md`에 용어 표기 기준을 정리한다.
2. `raw/*.txt`의 오인식 용어를 PDF 표기로 고친다.
3. 슬라이드 흐름에 맞춰 절을 나누고 `script/<영상>.md`로 작성한다.
