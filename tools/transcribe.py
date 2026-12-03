"""단원 폴더의 강의자료(PDF)와 영상을 매칭해서 음성 인식(STT)을 수행한다.

입력:  input/<과목>/<단원>/
         w13*.pdf              강의자료 (w + 주차 번호로 시작)
         13_1*.mp4, 13_2*.mp4  영상/녹음 (주차_순번으로 시작, 모두 같은 PDF 사용)
출력:  output/<과목>/<단원>/
         slides.md             PDF 페이지별 텍스트
         terms.txt             PDF에서 뽑은 영어 용어 (Whisper 힌트로 사용)
         raw/13_1.json, .txt   영상별 Whisper 결과 (타임스탬프 포함)

사용법:
  uv run tools/transcribe.py input/<과목>/<단원> [...]   # 단원 지정
  uv run tools/transcribe.py input/<과목>                # 과목 아래 모든 단원
  uv run tools/transcribe.py --check input               # 매칭 검사만

백엔드는 자동 선택: Apple Silicon → mlx-whisper, CUDA GPU → faster-whisper(cuda), 그 외 → cpu
언어는 기본 자동 감지. 강의 언어를 알면 --language ko|en 으로 지정한다.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INPUT = ROOT / "input"
OUTPUT = ROOT / "output"

MEDIA_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg"}
PDF_RE = re.compile(r"^w(\d+)", re.IGNORECASE)
MEDIA_RE = re.compile(r"^(\d+)_(\d+)")


def ensure_cuda_libs() -> None:
    """pip으로 설치한 cuBLAS/cuDNN을 찾을 수 있도록 LD_LIBRARY_PATH를 설정하고 재실행한다."""
    import site

    libdirs = []
    for sp in site.getsitepackages():
        for sub in ("nvidia/cublas/lib", "nvidia/cudnn/lib"):
            p = Path(sp) / sub
            if p.is_dir():
                libdirs.append(str(p))
    current = os.environ.get("LD_LIBRARY_PATH", "")
    missing = [d for d in libdirs if d not in current.split(":")]
    if missing:
        os.environ["LD_LIBRARY_PATH"] = ":".join(missing + ([current] if current else []))
        os.execv(sys.executable, [sys.executable, *sys.argv])


@dataclass
class Unit:
    path: Path
    pdfs: list[Path]
    media: list[Path]  # 순번 순으로 정렬됨

    @property
    def rel(self) -> Path:
        return self.path.resolve().relative_to(INPUT.resolve())

    @property
    def out(self) -> Path:
        return OUTPUT / self.rel


def scan_unit(d: Path) -> tuple[Unit, list[str]]:
    """단원 폴더를 읽고 매칭 규칙을 검사한다. (단원, 문제 목록)을 돌려준다."""
    problems: list[str] = []
    pdfs, media, ignored = [], [], []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.name.startswith("."):
            continue
        ext = f.suffix.lower()
        if ext == ".pdf" and PDF_RE.match(f.name):
            pdfs.append(f)
        elif ext in MEDIA_EXT and MEDIA_RE.match(f.name):
            media.append(f)
        else:
            ignored.append(f.name)

    media.sort(key=lambda f: tuple(map(int, MEDIA_RE.match(f.name).groups())))

    if not pdfs:
        problems.append("w<주차>로 시작하는 PDF가 없음")
    if not media:
        problems.append("<주차>_<순번>으로 시작하는 영상/녹음이 없음")
    if ignored:
        problems.append(f"규칙에 맞지 않아 무시한 파일: {', '.join(ignored)}")

    weeks_pdf = {int(PDF_RE.match(p.name).group(1)) for p in pdfs}
    weeks_media = {int(MEDIA_RE.match(m.name).group(1)) for m in media}
    if pdfs and media and weeks_pdf != weeks_media:
        problems.append(f"주차 불일치: PDF {sorted(weeks_pdf)} / 영상 {sorted(weeks_media)}")

    seq = [MEDIA_RE.match(m.name).groups() for m in media]
    dup = [k for k, c in Counter(seq).items() if c > 1]
    if dup:
        problems.append(f"순번 중복: {', '.join('_'.join(k) for k in dup)}")

    return Unit(d, pdfs, media), problems


def find_units(paths: list[Path]) -> list[Path]:
    """주어진 경로 아래에서 PDF나 미디어 파일을 직접 가진 폴더를 단원으로 본다."""
    units = []
    for p in paths:
        for d in sorted({p, *[x for x in p.rglob("*") if x.is_dir()]}):
            if any(
                f.is_file() and (f.suffix.lower() == ".pdf" or f.suffix.lower() in MEDIA_EXT)
                for f in d.iterdir()
            ):
                units.append(d)
    return units


# ---------- PDF ----------

STOPWORDS = set(
    """a an the of to in on for and or not is are was were be been by with as at from this that these those
    it its if then else than we you they he she can will may must should would could do does did so such
    into out up down over under all any each other some more most no yes also only one two three use used
    using via per e g i ie eg etc vs page lecture week chapter example examples figure fig table note""".split()
)


def extract_pdf(pdfs: list[Path], out: Path) -> list[str]:
    import pymupdf

    words: Counter[str] = Counter()
    lines = []
    for pdf in pdfs:
        doc = pymupdf.open(pdf)
        lines.append(f"# {pdf.name}\n")
        for i, page in enumerate(doc, 1):
            text = page.get_text().strip()
            lines.append(f"## p.{i}\n\n{text}\n")
            for w in re.findall(r"[A-Za-z][A-Za-z0-9+#\-]*[A-Za-z0-9+#]|[A-Z]", text):
                if w.lower() not in STOPWORDS and len(w) > 1:
                    words[w] += 1

    (out / "slides.md").write_text("\n".join(lines), encoding="utf-8")

    # 대소문자 변형은 가장 많이 쓰인 표기 하나로 합친다.
    merged: dict[str, Counter[str]] = {}
    for w, c in words.items():
        merged.setdefault(w.lower(), Counter())[w] += c
    ranked = sorted(merged.values(), key=lambda c: -sum(c.values()))
    terms = [c.most_common(1)[0][0] for c in ranked]
    (out / "terms.txt").write_text("\n".join(terms) + "\n", encoding="utf-8")
    return terms


# ---------- STT ----------


def fmt(t: float) -> str:
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


SAMPLE_RATE = 16000

# mlx 백엔드에서 쓸 Hugging Face 저장소. '/'가 들어간 이름은 그대로 저장소로 쓴다.
MLX_REPOS = {
    "tiny": "mlx-community/whisper-tiny",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}


def load_audio(path: Path):
    """PyAV로 16kHz 모노 float32 배열을 만든다. (ffmpeg CLI 불필요)"""
    import av
    import numpy as np

    chunks = []
    with av.open(str(path)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(audio=0):
            chunks += [f.to_ndarray() for f in resampler.resample(frame)]
        chunks += [f.to_ndarray() for f in resampler.resample(None)]
    return np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0


def pick_backend(choice: str) -> str:
    """auto: Apple Silicon이면 mlx, CUDA GPU가 있으면 cuda, 둘 다 아니면 cpu."""
    if choice != "auto":
        return choice
    if sys.platform == "darwin" and platform.machine() == "arm64":
        return "mlx"
    import ctranslate2

    return "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"


class Transcriber:
    def __init__(self, backend: str, model: str, language: str | None = None):
        self.backend = backend
        self.model_name = model
        self.language = language  # None이면 자동 감지
        self._model = None

    def __call__(self, audio, terms: str) -> list[dict]:
        if self.backend == "mlx":
            return self._mlx(audio, terms)
        return self._faster_whisper(audio, terms)

    def _faster_whisper(self, audio, terms: str) -> list[dict]:
        if self._model is None:
            from faster_whisper import WhisperModel

            compute = "float16" if self.backend == "cuda" else "int8"
            self._model = WhisperModel(self.model_name, device=self.backend, compute_type=compute)
        segments, info = self._model.transcribe(
            audio,
            language=self.language,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,  # 긴 강의에서 반복 환각 방지
            hotwords=terms,  # 매 구간마다 PDF 용어를 힌트로 제공
        )
        print(f"  감지 언어: {info.language} ({info.language_probability:.2f})")
        out = []
        for s in segments:
            out.append({"start": s.start, "end": s.end, "text": s.text})
            print(f"\r  {fmt(s.end)} / {fmt(info.duration)}", end="", flush=True)
        print()
        return out

    def _mlx(self, audio, terms: str) -> list[dict]:
        import mlx_whisper

        repo = self.model_name if "/" in self.model_name else MLX_REPOS.get(self.model_name)
        if repo is None:
            sys.exit(f"mlx 모델 저장소를 모름: {self.model_name} (예: mlx-community/whisper-large-v3-mlx)")
        # mlx-whisper에는 hotwords가 없고, initial_prompt는 condition_on_previous_text=False면
        # 첫 구간 이후 버려진다. 그래서 이전 문맥을 이어가되 무음 구간 환각은 따로 걸러낸다.
        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=repo,
            language=self.language,
            initial_prompt=terms,
            condition_on_previous_text=True,
            word_timestamps=True,
            hallucination_silence_threshold=2.0,
            verbose=False,
        )
        return [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in result["segments"]]


def transcribe(run: Transcriber, media: Path, terms: str, out_raw: Path) -> None:
    audio = load_audio(media)
    duration = len(audio) / SAMPLE_RATE
    segs = []
    for s in run(audio, terms):
        text = s["text"].strip()
        if text:
            segs.append({"start": round(s["start"], 2), "end": round(s["end"], 2), "text": text})

    stem = media.stem
    (out_raw / f"{stem}.txt").write_text(
        "".join(f"[{fmt(s['start'])}] {s['text']}\n" for s in segs), encoding="utf-8"
    )
    (out_raw / f"{stem}.json").write_text(
        json.dumps(
            {"source": media.name, "backend": run.backend, "model": run.model_name,
             "duration": round(duration, 2), "segments": segs},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--check", action="store_true", help="매칭 검사만 하고 종료")
    ap.add_argument("--force", action="store_true", help="이미 있는 결과도 다시 생성")
    ap.add_argument("--model", default="large-v3", help="faster-whisper 모델명, mlx는 MLX_REPOS 키 또는 HF 저장소")
    ap.add_argument("--backend", default="auto", choices=["auto", "mlx", "cuda", "cpu"])
    ap.add_argument("--max-terms", type=int, default=80)
    ap.add_argument("--language", default="auto", help="인식 언어 (예: ko, en). 기본 auto는 자동 감지")
    args = ap.parse_args()
    if sys.platform != "darwin":
        ensure_cuda_libs()  # 출력 전에 재실행해야 로그가 두 번 찍히지 않는다

    units = []
    fatal = False
    for d in find_units([p.resolve() for p in args.paths]):
        unit, problems = scan_unit(d)
        print(f"[{unit.rel}]")
        for p in unit.pdfs:
            print(f"  PDF   {p.name}")
        for m in unit.media:
            print(f"  미디어 {m.name}")
        for msg in problems:
            print(f"  ! {msg}")
        # 무시한 파일 경고는 진행을 막지 않는다.
        if any(not m.startswith("규칙에 맞지 않아") for m in problems):
            fatal = True
        units.append(unit)

    if not units:
        sys.exit("단원 폴더를 찾지 못했습니다.")
    if fatal:
        sys.exit("\n매칭 문제가 있어 중단합니다. 파일 이름/배치를 확인하세요.")
    if args.check:
        return

    backend = pick_backend(args.backend)
    print(f"\n백엔드: {backend} / 모델: {args.model} / 언어: {args.language}")
    if backend == "cpu":
        print("  ! GPU를 찾지 못해 CPU로 실행합니다. large-v3는 매우 느릴 수 있습니다.")
    run = Transcriber(backend, args.model, None if args.language == "auto" else args.language)

    for unit in units:
        out_raw = unit.out / "raw"
        out_raw.mkdir(parents=True, exist_ok=True)
        terms = extract_pdf(unit.pdfs, unit.out)
        hotwords = ", ".join(terms[: args.max_terms])
        print(f"\n[{unit.rel}] 용어 {len(terms)}개 추출 → {unit.out.relative_to(ROOT)}/terms.txt")

        for m in unit.media:
            if (out_raw / f"{m.stem}.json").exists() and not args.force:
                print(f"  {m.name}: 이미 있음, 건너뜀")
                continue
            print(f"  {m.name}")
            transcribe(run, m, hotwords, out_raw)


if __name__ == "__main__":
    main()
