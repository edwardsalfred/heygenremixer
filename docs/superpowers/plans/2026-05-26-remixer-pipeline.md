# Remixer Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `remixer` orchestrator skill that turns a short-form video URL into a 9:16 stacked vertical video with a HeyGen avatar reading a remixed script over the source's own (or fallback) music bed.

**Architecture:** A Claude skill (`SKILL.md`) drives the eight-step pipeline by invoking small, single-purpose Python helpers for the local/free steps (download, caption strip, audio extract, stem separation, music match, ffmpeg mix) and using MCP tool calls for the HeyGen step. One human checkpoint pauses execution between script remix and HeyGen render. Two existing skills are reused via direct script invocation: `viral-script-remix/scripts/transcribe.py` for transcription and `shorts-bottom-blackout/scripts/process_video.py` for the final stack.

**Tech Stack:** Python 3.11+, `yt-dlp` (via `python -m yt_dlp`), `ffmpeg` on PATH, `demucs` (PyTorch-based stem separator), `numpy` + `soundfile` for RMS measurement, `pytest` for unit tests, HeyGen MCP server (HTTP transport), and the existing `video-subtitle-remover` install at `vsr_test/video-subtitle-remover/`.

**Spec:** `docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md`

---

## File Structure

```
heygenremixer/
├── .gitignore                          # already exists
├── README.md                           # NEW (Task 12)
├── requirements.txt                    # NEW (Task 1)
├── conftest.py                         # NEW (Task 1) — pytest sys.path setup
├── docs/superpowers/
│   ├── specs/2026-05-26-remixer-pipeline-design.md  # exists
│   └── plans/2026-05-26-remixer-pipeline.md         # this plan
├── skills/remixer/                     # NEW (Task 1)
│   ├── SKILL.md                        # NEW (Task 11)
│   └── scripts/
│       ├── lib/
│       │   ├── __init__.py             # NEW (Task 1)
│       │   └── paths.py                # NEW (Task 2)
│       ├── manifest.py                 # NEW (Task 3)
│       ├── download.py                 # NEW (Task 4)
│       ├── caption_strip.py            # NEW (Task 5)
│       ├── audio_extract.py            # NEW (Task 6)
│       ├── stems.py                    # NEW (Task 7)
│       ├── music_match.py              # NEW (Task 8)
│       └── mix_bed.py                  # NEW (Task 9)
└── tests/                              # NEW (Task 1)
    ├── __init__.py
    ├── test_paths.py                   # NEW (Task 2)
    ├── test_manifest.py                # NEW (Task 3)
    ├── test_stems_rms.py               # NEW (Task 7)
    └── test_music_match.py             # NEW (Task 8)
```

**External edit (Task 10):** `C:\Users\edwar\.claude\skills\shorts-bottom-blackout\scripts\process_video.py` — add a `--local-source` flag so the stacker can skip its download step and use our pre-cleaned source file.

---

## Decisions Locked In From Spec §9 Open Items

These were left for the plan:

1. **HeyGen prompt template (caption styling):** Hard-coded in `SKILL.md` (Task 11). Uses "viral TikTok-style word-by-word highlight captions, large bold sans-serif, yellow highlight on the active word."
2. **Vibe-inference logic for fallback music:** Claude (the SKILL.md operator) reads `remixed_script.txt` and passes up to 3 inferred vibe tags as CLI args to `music_match.py`. No LLM round-trip — Claude is already in the loop.
3. **Keep `vocals.wav` after step 4:** Yes, kept by default for debugging. Spec §4 already lists it in the output layout.
4. **Skill location:** `skills/remixer/` lives inside the repo. User activates it by symlinking or copying to `~/.claude/skills/remixer/`. README explains both.

---

## Task 1: Project Scaffolding

**Files:**
- Create: `requirements.txt`
- Create: `conftest.py`
- Create: `tests/__init__.py`
- Create: `skills/remixer/scripts/lib/__init__.py`

- [ ] **Step 1: Create the directory layout**

Run:
```bash
mkdir -p tests skills/remixer/scripts/lib
```

- [ ] **Step 2: Write `requirements.txt`**

Create `requirements.txt`:
```
yt-dlp>=2026.03.17
demucs>=4.0.0
numpy>=1.24
soundfile>=0.12
pytest>=7.0
```

Note: `ffmpeg` is not pip-installable; the user already has it on PATH (confirmed). `video-subtitle-remover` has its own venv at `vsr_test/video-subtitle-remover/.venv/` and is invoked via that interpreter, not as an importable package.

- [ ] **Step 3: Write `conftest.py`** (lets pytest find the scripts)

Create `conftest.py` at repo root:
```python
import sys
from pathlib import Path

# Make skills/remixer/scripts importable in tests
SCRIPTS_DIR = Path(__file__).parent / "skills" / "remixer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
```

- [ ] **Step 4: Write empty `__init__.py` files**

Create `tests/__init__.py` and `skills/remixer/scripts/lib/__init__.py`. Both empty.

- [ ] **Step 5: Install dependencies**

Run:
```bash
python -m pip install -r requirements.txt
```

Expected: installs cleanly; pytest is now available as `python -m pytest`.

- [ ] **Step 6: Commit**

```bash
git add requirements.txt conftest.py tests/__init__.py skills/
git commit -m "feat: scaffold remixer skill directory and test setup"
```

---

## Task 2: Slug and Run Directory Helper

**Files:**
- Create: `skills/remixer/scripts/lib/paths.py`
- Test: `tests/test_paths.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_paths.py`:
```python
from datetime import date
from pathlib import Path

from lib.paths import derive_slug, unique_run_dir


def test_derive_slug_basic():
    assert derive_slug("Hello World!") == "hello-world"


def test_derive_slug_strips_specials():
    assert derive_slug("a@b#c") == "a-b-c"


def test_derive_slug_collapses_hyphens():
    assert derive_slug("a--b") == "a-b"


def test_derive_slug_strips_edges():
    assert derive_slug("---abc---") == "abc"


def test_derive_slug_caps_length():
    out = derive_slug("x" * 100, max_len=20)
    assert len(out) <= 20


def test_derive_slug_truncate_doesnt_leave_trailing_hyphen():
    # The 60th char lands mid-word, but we strip trailing hyphens after truncation
    out = derive_slug("aaa-bbb-ccc-ddd", max_len=8)
    assert not out.endswith("-")


def test_unique_run_dir_first(tmp_path):
    result = unique_run_dir(tmp_path, date(2026, 5, 26), "my-video")
    assert result.name == "2026-05-26_my-video"
    assert result.is_dir()


def test_unique_run_dir_collision(tmp_path):
    (tmp_path / "2026-05-26_my-video").mkdir()
    result = unique_run_dir(tmp_path, date(2026, 5, 26), "my-video")
    assert result.name == "2026-05-26_my-video-2"


def test_unique_run_dir_multi_collision(tmp_path):
    (tmp_path / "2026-05-26_my-video").mkdir()
    (tmp_path / "2026-05-26_my-video-2").mkdir()
    result = unique_run_dir(tmp_path, date(2026, 5, 26), "my-video")
    assert result.name == "2026-05-26_my-video-3"
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
python -m pytest tests/test_paths.py -v
```

Expected: collection error or ImportError (`lib.paths` doesn't exist yet).

- [ ] **Step 3: Implement `paths.py`**

Create `skills/remixer/scripts/lib/paths.py`:
```python
import re
from datetime import date
from pathlib import Path


def derive_slug(title: str, max_len: int = 60) -> str:
    s = title.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    s = s[:max_len].rstrip("-")
    return s


def unique_run_dir(base: Path, run_date: date, slug: str) -> Path:
    base_name = f"{run_date.isoformat()}_{slug}"
    candidate = base / base_name
    i = 2
    while candidate.exists():
        candidate = base / f"{base_name}-{i}"
        i += 1
    candidate.mkdir(parents=True)
    return candidate
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
python -m pytest tests/test_paths.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Commit**

```bash
git add skills/remixer/scripts/lib/paths.py tests/test_paths.py
git commit -m "feat(remixer): add slug derivation and unique run dir helper"
```

---

## Task 3: Manifest Builder

**Files:**
- Create: `skills/remixer/scripts/manifest.py`
- Test: `tests/test_manifest.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_manifest.py`:
```python
import json
from pathlib import Path

from manifest import init_manifest, update_manifest, mark_step_complete


def test_init_writes_file(tmp_path):
    init_manifest(tmp_path, url="https://x", slug="my-vid",
                  avatar_look_id="A", voice_id="V")
    data = json.loads((tmp_path / "manifest.json").read_text())
    assert data["url"] == "https://x"
    assert data["slug"] == "my-vid"
    assert data["avatar_look_id"] == "A"
    assert data["voice_id"] == "V"
    assert data["steps_completed"] == []
    assert data["heygen_session_id"] is None


def test_init_includes_run_date(tmp_path):
    init_manifest(tmp_path, url="u", slug="s", avatar_look_id="a", voice_id="v")
    data = json.loads((tmp_path / "manifest.json").read_text())
    assert "run_date" in data and len(data["run_date"]) == 10  # YYYY-MM-DD


def test_update_merges_kwargs(tmp_path):
    init_manifest(tmp_path, url="u", slug="s", avatar_look_id="a", voice_id="v")
    update_manifest(tmp_path, heygen_session_id="sess123", duration_sec=42)
    data = json.loads((tmp_path / "manifest.json").read_text())
    assert data["heygen_session_id"] == "sess123"
    assert data["duration_sec"] == 42
    assert data["url"] == "u"  # untouched


def test_mark_step_complete_appends(tmp_path):
    init_manifest(tmp_path, url="u", slug="s", avatar_look_id="a", voice_id="v")
    mark_step_complete(tmp_path, "download")
    mark_step_complete(tmp_path, "caption_strip")
    data = json.loads((tmp_path / "manifest.json").read_text())
    assert data["steps_completed"] == ["download", "caption_strip"]


def test_mark_step_complete_no_dupes(tmp_path):
    init_manifest(tmp_path, url="u", slug="s", avatar_look_id="a", voice_id="v")
    mark_step_complete(tmp_path, "download")
    mark_step_complete(tmp_path, "download")
    data = json.loads((tmp_path / "manifest.json").read_text())
    assert data["steps_completed"] == ["download"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
python -m pytest tests/test_manifest.py -v
```

Expected: ImportError on `manifest`.

- [ ] **Step 3: Implement `manifest.py`**

Create `skills/remixer/scripts/manifest.py`:
```python
import json
from datetime import datetime
from pathlib import Path


MANIFEST_FILENAME = "manifest.json"


def init_manifest(run_dir: Path, *, url: str, slug: str,
                  avatar_look_id: str, voice_id: str) -> None:
    data = {
        "url": url,
        "slug": slug,
        "run_date": datetime.now().date().isoformat(),
        "avatar_look_id": avatar_look_id,
        "voice_id": voice_id,
        "heygen_session_id": None,
        "heygen_session_url": None,
        "music_source": None,
        "music_file": None,
        "music_tags_matched": [],
        "steps_completed": [],
        "duration_sec": None,
    }
    (run_dir / MANIFEST_FILENAME).write_text(json.dumps(data, indent=2))


def update_manifest(run_dir: Path, **kwargs) -> None:
    path = run_dir / MANIFEST_FILENAME
    data = json.loads(path.read_text())
    data.update(kwargs)
    path.write_text(json.dumps(data, indent=2))


def mark_step_complete(run_dir: Path, step: str) -> None:
    path = run_dir / MANIFEST_FILENAME
    data = json.loads(path.read_text())
    if step not in data["steps_completed"]:
        data["steps_completed"].append(step)
    path.write_text(json.dumps(data, indent=2))


# CLI for SKILL.md to call
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--run-dir", required=True)
    p_init.add_argument("--url", required=True)
    p_init.add_argument("--slug", required=True)
    p_init.add_argument("--avatar-look-id", required=True)
    p_init.add_argument("--voice-id", required=True)

    p_update = sub.add_parser("update")
    p_update.add_argument("--run-dir", required=True)
    p_update.add_argument("--set", action="append", default=[],
                          help='key=value (value parsed as JSON if it looks like JSON)')

    p_step = sub.add_parser("mark-step")
    p_step.add_argument("--run-dir", required=True)
    p_step.add_argument("--step", required=True)

    args = parser.parse_args()
    run_dir = Path(args.run_dir)

    if args.cmd == "init":
        init_manifest(run_dir, url=args.url, slug=args.slug,
                      avatar_look_id=args.avatar_look_id, voice_id=args.voice_id)
    elif args.cmd == "update":
        kwargs = {}
        for kv in args.set:
            k, _, v = kv.partition("=")
            try:
                kwargs[k] = json.loads(v)
            except json.JSONDecodeError:
                kwargs[k] = v
        update_manifest(run_dir, **kwargs)
    elif args.cmd == "mark-step":
        mark_step_complete(run_dir, args.step)
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
python -m pytest tests/test_manifest.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add skills/remixer/scripts/manifest.py tests/test_manifest.py
git commit -m "feat(remixer): add manifest builder with init/update/mark-step CLI"
```

---

## Task 4: Source Video Downloader

**Files:**
- Create: `skills/remixer/scripts/download.py`

This script wraps `python -m yt_dlp`. Verification is via the smoke test (Task 13) — unit tests for subprocess wrappers add little value here.

- [ ] **Step 1: Implement `download.py`**

Create `skills/remixer/scripts/download.py`:
```python
"""Download a short-form video and emit metadata as JSON to stdout."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def download(url: str, out_path: Path) -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # 1) Fetch metadata (no download)
    meta_proc = subprocess.run(
        ["python", "-m", "yt_dlp", "--dump-single-json", "--no-download", url],
        capture_output=True, text=True, check=True,
    )
    meta = json.loads(meta_proc.stdout)

    # 2) Download to the requested path
    subprocess.run(
        [
            "python", "-m", "yt_dlp", url,
            "-o", str(out_path),
            "--merge-output-format", "mp4",
            "--no-playlist",
        ],
        check=True,
    )

    if not out_path.exists():
        raise RuntimeError(f"yt-dlp finished but {out_path} is missing")

    return {
        "title": meta.get("title") or "untitled",
        "duration_sec": meta.get("duration"),
        "uploader": meta.get("uploader"),
        "path": str(out_path),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--out", required=True, help="output mp4 path")
    args = parser.parse_args()

    result = download(args.url, Path(args.out))
    json.dump(result, sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Manual smoke-check the CLI shape (no actual download)**

Run:
```bash
python skills/remixer/scripts/download.py --help
```

Expected: argparse help text listing `url` and `--out`.

- [ ] **Step 3: Commit**

```bash
git add skills/remixer/scripts/download.py
git commit -m "feat(remixer): add yt-dlp downloader with metadata capture"
```

---

## Task 5: Caption Stripper (video-subtitle-remover Wrapper)

**Files:**
- Create: `skills/remixer/scripts/caption_strip.py`

Reference: VSR's CLI is documented in `vsr_test/video-subtitle-remover/README.md` and lives at `vsr_test/video-subtitle-remover/backend/main.py`. Default inpaint mode is `sttn-auto`. If no `-c` coords are passed, the tool auto-detects subtitles across the whole frame.

VSR has its own virtualenv at `vsr_test/video-subtitle-remover/.venv/`. We invoke its Python directly so we don't pollute our env with VSR's dependencies.

- [ ] **Step 1: Implement `caption_strip.py`**

Create `skills/remixer/scripts/caption_strip.py`:
```python
"""Strip burned-in captions from a video using video-subtitle-remover."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def strip_captions(input_video: Path, output_video: Path, vsr_dir: Path) -> Path:
    """
    Run VSR's backend/main.py on input_video, write to output_video.
    Uses VSR's own .venv Python if present, falls back to system python.
    """
    backend = vsr_dir / "backend" / "main.py"
    if not backend.exists():
        raise FileNotFoundError(f"VSR backend not found at {backend}")

    # Prefer VSR's bundled virtualenv interpreter (Windows layout)
    venv_python = vsr_dir / ".venv" / "Scripts" / "python.exe"
    if not venv_python.exists():
        # POSIX layout
        venv_python = vsr_dir / ".venv" / "bin" / "python"
    interpreter = str(venv_python) if venv_python.exists() else sys.executable

    output_video.parent.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            interpreter, str(backend),
            "-i", str(input_video),
            "-o", str(output_video),
            "--inpaint-mode", "sttn-auto",
        ],
        check=True,
        cwd=str(vsr_dir),
    )

    if not output_video.exists():
        raise RuntimeError(f"VSR finished but {output_video} is missing")

    return output_video


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--vsr-dir",
        default=str(Path(__file__).resolve().parents[3] / "vsr_test" / "video-subtitle-remover"),
        help="Path to the video-subtitle-remover checkout",
    )
    args = parser.parse_args()
    strip_captions(Path(args.input), Path(args.output), Path(args.vsr_dir))


if __name__ == "__main__":
    main()
```

Note on the default `--vsr-dir`: `parents[3]` from `skills/remixer/scripts/caption_strip.py` resolves to the repo root, then we append `vsr_test/video-subtitle-remover`. The SKILL.md will pass an explicit `--vsr-dir` so this default is just a fallback for direct use.

- [ ] **Step 2: Smoke-check the CLI**

Run:
```bash
python skills/remixer/scripts/caption_strip.py --help
```

Expected: argparse help listing `--input`, `--output`, `--vsr-dir`.

- [ ] **Step 3: Commit**

```bash
git add skills/remixer/scripts/caption_strip.py
git commit -m "feat(remixer): add video-subtitle-remover wrapper"
```

---

## Task 6: Audio Extractor

**Files:**
- Create: `skills/remixer/scripts/audio_extract.py`

- [ ] **Step 1: Implement `audio_extract.py`**

Create `skills/remixer/scripts/audio_extract.py`:
```python
"""Extract audio from a video file to a 44.1kHz stereo WAV."""

import argparse
import subprocess
from pathlib import Path


def extract_audio(input_video: Path, output_wav: Path) -> Path:
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(input_video),
            "-vn",
            "-ac", "2",
            "-ar", "44100",
            "-sample_fmt", "s16",
            str(output_wav),
        ],
        check=True,
    )
    return output_wav


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    extract_audio(Path(args.input), Path(args.output))


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-check the CLI**

Run:
```bash
python skills/remixer/scripts/audio_extract.py --help
```

Expected: argparse help listing `--input`, `--output`.

- [ ] **Step 3: Commit**

```bash
git add skills/remixer/scripts/audio_extract.py
git commit -m "feat(remixer): add ffmpeg audio extraction wrapper"
```

---

## Task 7: Stem Separation and RMS Measurement

**Files:**
- Create: `skills/remixer/scripts/stems.py`
- Test: `tests/test_stems_rms.py`

`stems.py` does three things:
1. Run `python -m demucs --two-stems=vocals` on the input WAV.
2. Measure the RMS (in dBFS) of the resulting `no_vocals.wav`.
3. If RMS is above the threshold (default -45 dBFS, per spec §5), copy `no_vocals.wav` to `<run_dir>/music_bed.wav` and return that path. Otherwise return `None`.

The CLI has two subcommands so the SKILL.md can drive each step independently and write the audit log between them.

We unit-test the pure RMS measurement function with synthetic WAVs.

- [ ] **Step 1: Write the failing RMS tests**

Create `tests/test_stems_rms.py`:
```python
import math
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from stems import measure_rms_dbfs


def _write_sine(path: Path, amplitude: float, sample_rate: int = 44100, duration: float = 0.5):
    t = np.linspace(0, duration, int(sample_rate * duration), endpoint=False)
    data = amplitude * np.sin(2 * np.pi * 440 * t)
    sf.write(str(path), data.astype(np.float32), sample_rate)


def test_rms_silence(tmp_path):
    path = tmp_path / "silence.wav"
    sf.write(str(path), np.zeros(44100, dtype=np.float32), 44100)
    assert measure_rms_dbfs(path) == -math.inf


def test_rms_full_scale_sine(tmp_path):
    # A 0 dBFS sine wave has RMS = 1/sqrt(2) ≈ -3.01 dBFS
    path = tmp_path / "loud.wav"
    _write_sine(path, amplitude=1.0)
    assert measure_rms_dbfs(path) == pytest.approx(-3.01, abs=0.1)


def test_rms_quiet_sine(tmp_path):
    # A sine wave at amplitude 0.001 → very quiet, should be around -60 dBFS
    path = tmp_path / "quiet.wav"
    _write_sine(path, amplitude=0.001)
    rms = measure_rms_dbfs(path)
    assert -65 < rms < -55


def test_rms_threshold_decision_above(tmp_path):
    # An audible sine should be ABOVE the -45 dBFS threshold
    path = tmp_path / "audible.wav"
    _write_sine(path, amplitude=0.1)  # ≈ -23 dBFS
    assert measure_rms_dbfs(path) > -45


def test_rms_threshold_decision_below(tmp_path):
    # A near-silent stem should be BELOW the -45 dBFS threshold
    path = tmp_path / "tiny.wav"
    _write_sine(path, amplitude=0.001)  # ≈ -60 dBFS
    assert measure_rms_dbfs(path) < -45
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
python -m pytest tests/test_stems_rms.py -v
```

Expected: ImportError on `stems`.

- [ ] **Step 3: Implement `stems.py`**

Create `skills/remixer/scripts/stems.py`:
```python
"""Run Demucs two-stems separation and measure music-bed usability."""

import argparse
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf


DEFAULT_RMS_THRESHOLD_DBFS = -45.0
DEMUCS_MODEL = "htdemucs"


def run_demucs(audio_path: Path, output_root: Path) -> tuple[Path, Path]:
    """
    Run `python -m demucs --two-stems=vocals` on `audio_path`.
    Returns (vocals_path, no_vocals_path).
    Demucs writes to <output_root>/<model>/<basename>/{vocals,no_vocals}.wav
    """
    output_root.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "python", "-m", "demucs",
            "--two-stems=vocals",
            "-o", str(output_root),
            str(audio_path),
        ],
        check=True,
    )
    stem = audio_path.stem
    demucs_out = output_root / DEMUCS_MODEL / stem
    vocals = demucs_out / "vocals.wav"
    no_vocals = demucs_out / "no_vocals.wav"
    if not vocals.exists() or not no_vocals.exists():
        raise RuntimeError(f"Demucs output not found at {demucs_out}")
    return vocals, no_vocals


def measure_rms_dbfs(audio_path: Path) -> float:
    data, _ = sf.read(str(audio_path), dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    if data.size == 0:
        return -math.inf
    rms = float(np.sqrt(np.mean(np.square(data))))
    if rms == 0.0:
        return -math.inf
    return 20.0 * math.log10(rms)


def promote_to_bed(no_vocals: Path, run_dir: Path,
                   threshold_dbfs: float = DEFAULT_RMS_THRESHOLD_DBFS) -> tuple[Path | None, float]:
    """
    Return (music_bed.wav path or None, measured_rms_dbfs).
    Copies no_vocals.wav → run_dir/music_bed.wav when RMS exceeds threshold.
    """
    rms = measure_rms_dbfs(no_vocals)
    if rms <= threshold_dbfs:
        return None, rms
    dest = run_dir / "music_bed.wav"
    shutil.copy2(no_vocals, dest)
    return dest, rms


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sep = sub.add_parser("separate", help="Run Demucs two-stems")
    p_sep.add_argument("--input", required=True)
    p_sep.add_argument("--output-root", required=True)

    p_rms = sub.add_parser("measure-rms")
    p_rms.add_argument("--input", required=True)

    p_prom = sub.add_parser("promote")
    p_prom.add_argument("--no-vocals", required=True)
    p_prom.add_argument("--run-dir", required=True)
    p_prom.add_argument("--threshold", type=float, default=DEFAULT_RMS_THRESHOLD_DBFS)

    args = parser.parse_args()

    if args.cmd == "separate":
        vocals, no_vocals = run_demucs(Path(args.input), Path(args.output_root))
        print(f"vocals={vocals}")
        print(f"no_vocals={no_vocals}")
    elif args.cmd == "measure-rms":
        rms = measure_rms_dbfs(Path(args.input))
        print(f"{rms:.2f}")
    elif args.cmd == "promote":
        bed, rms = promote_to_bed(Path(args.no_vocals), Path(args.run_dir), args.threshold)
        print(f"rms_dbfs={rms:.2f}")
        print(f"music_bed={bed if bed else 'none'}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
python -m pytest tests/test_stems_rms.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Smoke-check the CLI**

Run:
```bash
python skills/remixer/scripts/stems.py --help
```

Expected: argparse help listing `separate`, `measure-rms`, `promote` subcommands.

- [ ] **Step 6: Commit**

```bash
git add skills/remixer/scripts/stems.py tests/test_stems_rms.py
git commit -m "feat(remixer): add Demucs wrapper, RMS measurement, music-bed promotion"
```

---

## Task 8: Tagged-Filename Music Matcher

**Files:**
- Create: `skills/remixer/scripts/music_match.py`
- Test: `tests/test_music_match.py`

Per spec §5: flat folder of MP3s, filename pattern `<tag1>_<tag2>_<tag3>_<slug>.mp3`, tag vocabulary is fixed (`upbeat`, `chill`, `cinematic`, `dramatic`, `lofi`, `emotional`, `comedic`, `corporate`), score = count of matching tags, ties broken alphabetically. When everything ties at score 0, the alphabetically first file still wins (we always return a track if the folder is non-empty — score is reported in `music_source.txt` so a 0-score selection is visible).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_music_match.py`:
```python
from pathlib import Path

from music_match import parse_tags, match_track, TAG_VOCAB


def test_parse_tags_known():
    tags = parse_tags("dramatic_cinematic_emotional_my-song.mp3")
    assert tags == {"dramatic", "cinematic", "emotional"}


def test_parse_tags_ignores_unknown():
    tags = parse_tags("dramatic_xyz_emotional_my-song.mp3")
    assert tags == {"dramatic", "emotional"}


def test_parse_tags_no_recognized():
    tags = parse_tags("just-a-title.mp3")
    assert tags == set()


def test_match_empty_library(tmp_path):
    result = match_track(tmp_path, ["dramatic"])
    assert result is None


def test_match_single_file(tmp_path):
    (tmp_path / "dramatic_cinematic_song.mp3").touch()
    result = match_track(tmp_path, ["dramatic"])
    assert result is not None
    assert result.name == "dramatic_cinematic_song.mp3"


def test_match_picks_higher_score(tmp_path):
    (tmp_path / "dramatic_song.mp3").touch()                    # score 1
    (tmp_path / "dramatic_cinematic_emotional_song.mp3").touch()  # score 3
    (tmp_path / "chill_song.mp3").touch()                       # score 0
    result = match_track(tmp_path, ["dramatic", "cinematic", "emotional"])
    assert result.name == "dramatic_cinematic_emotional_song.mp3"


def test_match_ties_break_alphabetically(tmp_path):
    (tmp_path / "dramatic_zzz.mp3").touch()
    (tmp_path / "dramatic_aaa.mp3").touch()
    result = match_track(tmp_path, ["dramatic"])
    assert result.name == "dramatic_aaa.mp3"


def test_match_zero_score_still_returns(tmp_path):
    # No vibe matches any file's tags — fallback to alphabetical first
    (tmp_path / "chill_zzz.mp3").touch()
    (tmp_path / "chill_aaa.mp3").touch()
    result = match_track(tmp_path, ["dramatic"])
    assert result.name == "chill_aaa.mp3"


def test_match_ignores_non_mp3(tmp_path):
    (tmp_path / "dramatic_song.wav").touch()
    (tmp_path / "dramatic_other.txt").touch()
    result = match_track(tmp_path, ["dramatic"])
    assert result is None


def test_tag_vocab_is_closed_set():
    # Spec §5 defines exactly these eight tags
    assert TAG_VOCAB == {"upbeat", "chill", "cinematic", "dramatic",
                        "lofi", "emotional", "comedic", "corporate"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
python -m pytest tests/test_music_match.py -v
```

Expected: ImportError on `music_match`.

- [ ] **Step 3: Implement `music_match.py`**

Create `skills/remixer/scripts/music_match.py`:
```python
"""Pick the best-matching track from a tagged-filename music library."""

import argparse
from pathlib import Path


TAG_VOCAB = {
    "upbeat", "chill", "cinematic", "dramatic",
    "lofi", "emotional", "comedic", "corporate",
}


def parse_tags(filename: str) -> set[str]:
    stem = Path(filename).stem
    return {part for part in stem.split("_") if part in TAG_VOCAB}


def match_track(library: Path, wanted_tags: list[str]) -> Path | None:
    if not library.exists():
        return None
    candidates = sorted(library.glob("*.mp3"))
    if not candidates:
        return None
    wanted = set(wanted_tags)
    # (-score, name) → highest score first, ties broken alphabetically
    scored = sorted(
        candidates,
        key=lambda p: (-len(parse_tags(p.name) & wanted), p.name),
    )
    return scored[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", required=True)
    parser.add_argument(
        "--tags", nargs="*", default=[],
        help="Space-separated vibe tags inferred from the script",
    )
    args = parser.parse_args()

    result = match_track(Path(args.library), args.tags)
    if result is None:
        print("none")
    else:
        # Also surface the matched tags for the audit log
        matched = parse_tags(result.name) & set(args.tags)
        print(str(result))
        print(f"matched_tags={','.join(sorted(matched))}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
python -m pytest tests/test_music_match.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add skills/remixer/scripts/music_match.py tests/test_music_match.py
git commit -m "feat(remixer): add tagged-filename music matcher"
```

---

## Task 9: Music Bed Mixer

**Files:**
- Create: `skills/remixer/scripts/mix_bed.py`

Mixes a music bed under the HeyGen voice at -18 dB using ffmpeg's `amix` filter. Per spec §3 step 7.

- [ ] **Step 1: Implement `mix_bed.py`**

Create `skills/remixer/scripts/mix_bed.py`:
```python
"""Mix a music bed under HeyGen voice video at a configurable dB level."""

import argparse
import subprocess
from pathlib import Path


DEFAULT_BED_DB = -18.0


def mix_bed(voice_video: Path, bed_audio: Path, output: Path,
            bed_db: float = DEFAULT_BED_DB) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    filter_complex = (
        f"[1:a]volume={bed_db}dB[bed];"
        f"[0:a][bed]amix=inputs=2:duration=first:dropout_transition=0[a]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(voice_video),
            "-i", str(bed_audio),
            "-filter_complex", filter_complex,
            "-map", "0:v",
            "-map", "[a]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            str(output),
        ],
        check=True,
    )
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice-video", required=True)
    parser.add_argument("--bed-audio", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--bed-db", type=float, default=DEFAULT_BED_DB)
    args = parser.parse_args()

    mix_bed(
        Path(args.voice_video),
        Path(args.bed_audio),
        Path(args.output),
        bed_db=args.bed_db,
    )


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-check the CLI**

Run:
```bash
python skills/remixer/scripts/mix_bed.py --help
```

Expected: argparse help listing `--voice-video`, `--bed-audio`, `--output`, `--bed-db`.

- [ ] **Step 3: Commit**

```bash
git add skills/remixer/scripts/mix_bed.py
git commit -m "feat(remixer): add ffmpeg music-bed mixer at -18 dB default"
```

---

## Task 10: Add `--local-source` Flag to shorts-bottom-blackout

**Files:**
- Modify: `C:\Users\edwar\.claude\skills\shorts-bottom-blackout\scripts\process_video.py`

The existing `shorts-bottom-blackout` skill always downloads its source from a URL. We need it to accept the already-cleaned local file instead. This is a small additive change — the URL path keeps working unchanged.

This task is **outside the heygenremixer repo**. The change lives in the user's `~/.claude/skills/` tree. Note this in the commit message; do not try to commit it to heygenremixer.

- [ ] **Step 1: Read the existing argparser and download flow**

Run:
```bash
grep -n "argparse\|add_argument\|def download\|def composite\|def main" C:/Users/edwar/.claude/skills/shorts-bottom-blackout/scripts/process_video.py
```

Expected: prints the line numbers for `parse_args`, `download`, and `composite`/`main`. Use those to locate the right edit points.

- [ ] **Step 2: Add the `--local-source` flag**

In the `composite` subparser block (look for `sub.add_parser("composite"` or similar), add:
```python
p_composite.add_argument(
    "--local-source",
    default=None,
    help="Path to a pre-downloaded source MP4 (skips the URL download for the top half)",
)
```

In the `composite` command handler, replace:
```python
src_path = download(args.url, ...)
```
with:
```python
if args.local_source:
    src_path = Path(args.local_source)
    if not src_path.exists():
        raise FileNotFoundError(f"--local-source {src_path} does not exist")
else:
    src_path = download(args.url, ...)
```

If the existing code stores the downloaded source in a specific temp dir, mirror that — only the source of the path changes, not how downstream filters use it. Keep variable names identical.

- [ ] **Step 3: Smoke-test that the URL path still works**

Run (with a known-working short URL the user provides during execution):
```bash
python C:/Users/edwar/.claude/skills/shorts-bottom-blackout/scripts/process_video.py composite --help
```

Expected: help text now includes `--local-source`.

- [ ] **Step 4: Commit in the shorts-bottom-blackout repo (if it has its own git)**

If `~/.claude/skills/shorts-bottom-blackout/` is its own git repo, commit there:
```bash
cd C:/Users/edwar/.claude/skills/shorts-bottom-blackout
git add scripts/process_video.py
git commit -m "feat: add --local-source flag to composite for pre-cleaned inputs"
```

If it's not a repo, just save the file. Either way, **do not stage this file in heygenremixer**.

- [ ] **Step 5: Record the change in the heygenremixer repo**

Add a short note to `docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md` under §9 noting the external change:
```markdown
- 2026-05-26: shorts-bottom-blackout extended with `--local-source` flag so step 8 can stack our cleaned local source instead of re-downloading.
```

Commit:
```bash
git add docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md
git commit -m "docs: record external shorts-bottom-blackout --local-source addition"
```

---

## Task 11: The Remixer SKILL.md

**Files:**
- Create: `skills/remixer/SKILL.md`

This is the orchestrator — the file Claude reads when the user says "remix this URL." It chains all steps, surfaces the human checkpoint, and writes the audit log. The SKILL.md must be self-contained: another Claude with no prior context should be able to execute it.

- [ ] **Step 1: Write `SKILL.md`**

Create `skills/remixer/SKILL.md`:
````markdown
---
name: remixer
description: End-to-end short-form video remix pipeline. Takes a YouTube Short / Instagram Reel / TikTok URL and produces a 9:16 stacked vertical video with the cleaned source on top and a HeyGen avatar (reading a remixed script over the source's own music bed) on the bottom. Trigger on phrases like "remix this video", "remix this Short", "run the full Remixer pipeline", "stack a HeyGen avatar under this Reel with the original music". Uses viral-script-remix for transcription/remix, video-subtitle-remover for caption stripping, Demucs for stem separation, HeyGen MCP for the avatar render, and shorts-bottom-blackout for the final stack. Pauses once for human approval before HeyGen renders (the only credit-burning step).
---

# Remixer

End-to-end pipeline: URL → cleaned source on top + HeyGen avatar with music bed on bottom, 9:16 vertical.

Spec: see `docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md` in the heygenremixer repo.

## When to use this skill

Use Remixer when the user wants the full remix pipeline run from one prompt. Triggers:
- "Remix this video: <url>"
- "Run the Remixer on <url>"
- "Stack a HeyGen avatar under this Short with the original music"

For just the script remix without HeyGen, use `viral-script-remix` directly. For just the stack without HeyGen automation, use `shorts-bottom-blackout` directly.

## Inputs

- One URL (YouTube Short, regular YouTube, Instagram Reel, TikTok).
- Defaults baked into this skill (override by editing this file):
  - Avatar Look ID: `c91d0f5ff9ab4ceca7ded9aff0964f4a`
  - Voice ID: `72309b8919a04654a64eece6344e736d`
  - Output base: `C:/Users/edwar/OneDrive/Desktop/Remixer/output/`
  - Music fallback library: `C:/Users/edwar/OneDrive/Desktop/Remixer/music/`
  - RMS threshold for usable source music: `-45.0` dBFS
  - Music bed level: `-18` dB
  - Repo root (where the scripts live): `C:/Users/edwar/OneDrive/Desktop/Remixer/`
  - VSR install: `C:/Users/edwar/OneDrive/Desktop/Remixer/vsr_test/video-subtitle-remover/`
  - viral-script-remix scripts: `C:/Users/edwar/.claude/skills/viral-script-remix/scripts/`
  - shorts-bottom-blackout scripts: `C:/Users/edwar/.claude/skills/shorts-bottom-blackout/scripts/`

## The 8 steps + 1 checkpoint

Steps 1–5 run unattended. After step 5 the pipeline **stops** and presents the script + music decision to the user. Only on `approve` (or `edit:`) does it call HeyGen.

Throughout, after each successful step, mark the manifest:
```bash
python <repo>/skills/remixer/scripts/manifest.py mark-step --run-dir <run_dir> --step <name>
```

### Step 0: Set up the run

Derive the slug and create the output folder. Use yt-dlp to fetch metadata only (no download yet) so we can use the real title for the slug:

```bash
python -m yt_dlp --dump-single-json --no-download "<URL>"
```

Take the `title` field. Then in Python (or via the CLI helpers):
```python
from lib.paths import derive_slug, unique_run_dir
from datetime import date
slug = derive_slug(title)
run_dir = unique_run_dir(Path("<output base>"), date.today(), slug)
```

(In practice you'll do this inside a one-off `python -c` call from the orchestrator.)

Then initialize the manifest:
```bash
python <repo>/skills/remixer/scripts/manifest.py init \
  --run-dir <run_dir> \
  --url "<URL>" \
  --slug <slug> \
  --avatar-look-id c91d0f5ff9ab4ceca7ded9aff0964f4a \
  --voice-id 72309b8919a04654a64eece6344e736d
```

### Step 1: Download

```bash
python <repo>/skills/remixer/scripts/download.py "<URL>" --out <run_dir>/source.mp4
```

Captures stdout JSON for the manifest's `duration_sec` field:
```bash
python <repo>/skills/remixer/scripts/manifest.py update --run-dir <run_dir> \
  --set duration_sec=<duration_from_json>
```

Mark step: `download`.

### Step 2: Strip burned-in captions

```bash
python <repo>/skills/remixer/scripts/caption_strip.py \
  --input <run_dir>/source.mp4 \
  --output <run_dir>/source_clean.mp4 \
  --vsr-dir <vsr install>
```

Mark step: `caption_strip`.

### Step 3: Extract audio

```bash
python <repo>/skills/remixer/scripts/audio_extract.py \
  --input <run_dir>/source.mp4 \
  --output <run_dir>/source.wav
```

Mark step: `audio_extract`.

### Step 4: Stem separation

```bash
python <repo>/skills/remixer/scripts/stems.py separate \
  --input <run_dir>/source.wav \
  --output-root <run_dir>/demucs_out
```

Then promote (or not) the no_vocals stem:
```bash
python <repo>/skills/remixer/scripts/stems.py promote \
  --no-vocals <run_dir>/demucs_out/htdemucs/source/no_vocals.wav \
  --run-dir <run_dir> \
  --threshold -45
```

Parse the `music_bed=` line from stdout. If it's `none`, the source had no usable music — drop to the fallback library (step 4b). Also copy `vocals.wav` and `no_vocals.wav` into `<run_dir>/` for the layout in spec §4.

Mark step: `stems`.

**Step 4b — Fallback music selection (only if source music was unusable):**

First, read `<run_dir>/remixed_script.txt` — wait, that doesn't exist yet at this point. The fallback selection actually happens AFTER step 5, because we need the remixed script to infer vibe tags. Mentally bookmark "music_bed = none" and continue. Run the fallback after step 5.

Pragmatic order:
1. Step 4: run Demucs + promote.
2. If music_bed is `none`, defer the fallback decision until after step 5.
3. Step 5: run script remix.
4. Step 5b (only if needed): infer vibe tags from the remixed script and call `music_match.py`.

### Step 5: Script remix

Invoke the existing `viral-script-remix` skill's transcribe script first:
```bash
python C:/Users/edwar/.claude/skills/viral-script-remix/scripts/transcribe.py "<URL>" -o <run_dir>/transcript_original.txt
```

Then apply the remix rules from `viral-script-remix/SKILL.md` (rules 1–7: keep hook verbatim, keep proper nouns/numbers, match sentence count, rephrase verbs/adjectives, preserve CTA action, match tone, add/remove nothing). The rules are *applied by Claude*, not by a script. Read `<run_dir>/transcript_original.txt`, write the result to `<run_dir>/remixed_script.txt`.

Mark step: `remix`.

**If music_bed was `none` after step 4:**
Infer 1–3 vibe tags from the remixed script. The tag vocabulary is exactly: `upbeat`, `chill`, `cinematic`, `dramatic`, `lofi`, `emotional`, `comedic`, `corporate`. Pick the ones that best match the script's tone. Then:
```bash
python <repo>/skills/remixer/scripts/music_match.py \
  --library "C:/Users/edwar/OneDrive/Desktop/Remixer/music/" \
  --tags <tag1> <tag2> <tag3>
```

The script prints either `none` (folder empty) or the matched path on the first line and `matched_tags=...` on the second. Update the manifest:
```bash
python <repo>/skills/remixer/scripts/manifest.py update --run-dir <run_dir> \
  --set music_source=\"fallback_library\" \
  --set music_file=\"<path or null>\" \
  --set music_tags_matched=<json list>
```

If source music was usable instead, set:
```bash
python <repo>/skills/remixer/scripts/manifest.py update --run-dir <run_dir> \
  --set music_source=\"source_video\" \
  --set music_file=\"<run_dir>/music_bed.wav\"
```

If neither (folder empty), set `music_source="none"`, `music_file=null`.

Write `<run_dir>/music_source.txt` per spec §5 with these fields:
```
source: source_video | fallback_library | none
file:   <path or "none">
rms:    <measured dBFS or "n/a">
tags_inferred:   [t1, t2, ...]   # only when fallback used
tags_matched:    [t1, t2, ...]   # only when fallback used
reason: <one-line>
```

### HUMAN CHECKPOINT

Pause and print:
```
═══════════ HUMAN CHECKPOINT ═══════════
Source URL:   <url>
Output slug:  <slug>
Output dir:   <run_dir>

ORIGINAL TRANSCRIPT:
<contents of transcript_original.txt>

REMIXED SCRIPT (HeyGen will read this):
<contents of remixed_script.txt>

MUSIC BED:
  source: <source_video | fallback_library | none>
  file:   <path or "none">
  reason: <one-line>

About to call HeyGen — this is the only credit-burning step.

Reply with:
  approve              → proceed with the script above
  edit: <new script>   → replace remixed_script.txt and proceed
  cancel               → stop here; nothing else runs
```

Wait for the user's reply. On `edit:`, overwrite `<run_dir>/remixed_script.txt` with their text. On `cancel`, stop cleanly and surface the run dir path so they can resume manually. On `approve` (or `edit:`), continue.

### Step 6: HeyGen avatar render

Use the HeyGen MCP. Call `create_video_agent` with `mode="chat"` and a prompt that instructs the avatar render + caption style:

```
Render an avatar video reading the following script.

AVATAR: <Avatar Look ID>
VOICE:  <Voice ID>
ASPECT: 9:16, 1080x1920
CAPTIONS: viral TikTok style — word-by-word reveal, large bold sans-serif,
yellow highlight on the active word, centered, lower-third placement.

SCRIPT:
<contents of remixed_script.txt>
```

After the MCP call returns `session_id`, **immediately** surface to the user:
> `https://app.heygen.com/video-agent/{session_id}` — your render is at this link.

Then poll `get_video_agent_session` until `status` is `completed`. On completion, download the resulting MP4 to `<run_dir>/heygen.mp4` (use the URL the session resource exposes; `get_video_agent_resource` returns it).

Update manifest with `heygen_session_id` and `heygen_session_url`. Mark step: `heygen`.

### Step 7: Mix music bed under voice

If a music bed exists (`music_file` is not null):
```bash
python <repo>/skills/remixer/scripts/mix_bed.py \
  --voice-video <run_dir>/heygen.mp4 \
  --bed-audio <music_file from manifest> \
  --output <run_dir>/heygen_with_bed.mp4
```

If no bed, **skip this step entirely** and use `heygen.mp4` directly in step 8. Note this in the manifest's `music_source` field (already `"none"`).

Mark step: `mix`.

### Step 8: Stack composite

Use the modified shorts-bottom-blackout `--local-source` flag from Task 10:

```bash
python C:/Users/edwar/.claude/skills/shorts-bottom-blackout/scripts/process_video.py \
  composite "<URL>" \
  <run_dir>/heygen_with_bed.mp4   # or heygen.mp4 if no bed \
  -o <run_dir>/final.mp4 \
  --local-source <run_dir>/source_clean.mp4 \
  --heygen-anchor top
```

The `--audio` flag defaults to `heygen`, which is exactly what we want (the heygen_with_bed.mp4 audio = voice + bed).

Mark step: `stack`.

### Final report

Print to the user:
```
✅ Remixer complete.
Output: <run_dir>/final.mp4
Manifest: <run_dir>/manifest.json
```

## Error handling

- Any step's subprocess exits non-zero → surface the failing command and stderr, then stop. Do not auto-retry. The partial run dir stays on disk; the manifest's `steps_completed` shows where to resume from.
- HeyGen polling timeout (default 10 min) → stop and surface the session URL; the user can finish manually.
- If yt-dlp fails on a private/geo-blocked URL, retry with `--cookies-from-browser chrome` (see viral-script-remix SKILL.md notes).

## Activation

This skill lives in the `heygenremixer` repo at `skills/remixer/`. To activate it:

**Option A — symlink** (recommended on POSIX, requires admin on Windows):
```bash
mklink /D C:\Users\edwar\.claude\skills\remixer C:\Users\edwar\OneDrive\Desktop\Remixer\skills\remixer
```

**Option B — copy** (works on Windows without admin):
```bash
xcopy /E /I C:\Users\edwar\OneDrive\Desktop\Remixer\skills\remixer C:\Users\edwar\.claude\skills\remixer
```

After activation Claude Code will surface the skill on matching prompts.
````

- [ ] **Step 2: Verify the SKILL.md parses (frontmatter only)**

Run:
```bash
python -c "import yaml,sys; doc=open('skills/remixer/SKILL.md').read(); fm=doc.split('---')[1]; print(yaml.safe_load(fm))"
```

Expected: prints a dict with `name: remixer` and a `description:` string.

- [ ] **Step 3: Commit**

```bash
git add skills/remixer/SKILL.md
git commit -m "feat(remixer): add orchestrator SKILL.md driving the 8-step pipeline"
```

---

## Task 12: README Quickstart

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write `README.md`**

Create `README.md` at repo root:
````markdown
# heygenremixer

End-to-end Remixer pipeline: drop a YouTube Short / Instagram Reel / TikTok URL into Claude Code, get back a 9:16 stacked vertical with the cleaned source on top and a HeyGen avatar reading a remixed script (over the source's own music bed) on the bottom.

## What's in here

- `skills/remixer/SKILL.md` — the orchestrator skill Claude reads
- `skills/remixer/scripts/` — Python helpers for download, caption-strip, audio, stems, music match, mix
- `docs/superpowers/specs/` — design specs
- `docs/superpowers/plans/` — implementation plans
- `tests/` — pytest unit tests for the pure helpers

## Prerequisites

On your machine:
- Python 3.11+
- `ffmpeg` on PATH
- `video-subtitle-remover` installed at `vsr_test/video-subtitle-remover/` with its own `.venv`
- Existing skills: `viral-script-remix` and `shorts-bottom-blackout` in `~/.claude/skills/`
- HeyGen MCP configured (see `~/.claude.json` mcpServers.heygen)

Install Python deps:
```bash
python -m pip install -r requirements.txt
```

## Activating the skill

Copy or symlink `skills/remixer/` into your Claude skills directory:

```bash
# Windows copy:
xcopy /E /I skills\remixer C:\Users\edwar\.claude\skills\remixer
```

## Running

In Claude Code, say:
> "Remix this video: <YouTube Short / Reel / TikTok URL>"

The pipeline runs steps 1–5 unattended, pauses to show you the remixed script and music decision, then on your approval runs HeyGen + mix + stack to produce `output/<date>_<slug>/final.mp4`.

## Tests

```bash
python -m pytest -v
```

## Specs and plans

- Design spec: `docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md`
- Implementation plan: `docs/superpowers/plans/2026-05-26-remixer-pipeline.md`
````

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add README quickstart"
```

---

## Task 13: End-to-End Smoke Test

**Files:** none new — this is a manual verification step against the user's environment.

The previous tasks unit-tested every pure function. This task verifies the integration against real services. It is **manual** — there is no test code to write. The point is to walk the pipeline against a known short URL and confirm each artifact appears at the right path with reasonable contents.

- [ ] **Step 1: Activate the skill**

```bash
xcopy /E /I /Y skills\remixer C:\Users\edwar\.claude\skills\remixer
```

- [ ] **Step 2: Pick a known-working test URL**

Use a short YouTube Short (under 60s) that's public and unrestricted. The user should provide this. If none is provided, use a previously-validated URL from the Remixer project memory (e.g. one already known to play in yt-dlp).

- [ ] **Step 3: Run the pipeline up to the human checkpoint**

In Claude Code, prompt: `Remix this video: <URL>`

Verify after the pipeline pauses:
- `output/<date>_<slug>/source.mp4` exists, plays.
- `output/<date>_<slug>/source_clean.mp4` exists, plays, captions are gone or significantly reduced.
- `output/<date>_<slug>/source.wav` exists.
- `output/<date>_<slug>/demucs_out/htdemucs/source/vocals.wav` and `no_vocals.wav` exist.
- `output/<date>_<slug>/music_bed.wav` exists if source had music (RMS > -45); absent otherwise.
- `output/<date>_<slug>/transcript_original.txt` matches what's spoken in the source.
- `output/<date>_<slug>/remixed_script.txt` follows the viral-script-remix rules (hook verbatim, proper nouns intact, body rephrased).
- `output/<date>_<slug>/music_source.txt` describes the music decision.
- `output/<date>_<slug>/manifest.json` has the first five steps in `steps_completed`.

- [ ] **Step 4: Approve the checkpoint and finish the run**

At the checkpoint prompt, reply `approve`.

Verify:
- HeyGen session URL is surfaced as a clickable link.
- `output/<date>_<slug>/heygen.mp4` is downloaded after polling completes.
- `output/<date>_<slug>/heygen_with_bed.mp4` exists if there's a bed; absent otherwise.
- `output/<date>_<slug>/final.mp4` exists, is 1080x1920 9:16, source on top, avatar on bottom, audio is voice + bed (or just voice if no bed).
- `manifest.json` has all eight step names in `steps_completed`.

- [ ] **Step 5: Try the `edit:` path**

Run the pipeline again on the same URL (it'll get a `-2` slug). At the checkpoint, reply with `edit: <a slightly different script>`. Verify `remixed_script.txt` is overwritten with the new text and HeyGen reads the new script.

- [ ] **Step 6: Try the `cancel` path**

Run the pipeline once more (`-3` slug). At the checkpoint, reply `cancel`. Verify:
- No HeyGen call is made (no `heygen_session_id` in manifest).
- Partial outputs are left in place.
- The orchestrator surfaces the run dir and exits cleanly.

- [ ] **Step 7: Commit the smoke-test results (notes only)**

If anything in the run revealed bugs, fix them in the relevant script and re-run. Once the three checkpoint paths all work, mark this task complete. No code commit is required for this task itself — the smoke test verifies prior commits.

---

## Self-Review

### Spec coverage check

Walking through `docs/superpowers/specs/2026-05-26-remixer-pipeline-design.md` section by section:

- **§1 Overview / §2 Inputs and Outputs:** Covered by SKILL.md (Task 11) — handles URL input, produces `output/<date>_<slug>/final.mp4`.
- **§3 Architecture — 8 steps + 1 checkpoint:** All steps mapped:
  - Step 1 Download → Task 4 (`download.py`)
  - Step 2 Caption strip → Task 5 (`caption_strip.py`)
  - Step 3 Audio extract → Task 6 (`audio_extract.py`)
  - Step 4 Stems → Task 7 (`stems.py`)
  - Step 5 Remix → Task 11 (SKILL.md calls viral-script-remix's transcribe.py and applies remix rules)
  - Checkpoint → Task 11 (SKILL.md)
  - Step 6 HeyGen → Task 11 (SKILL.md via MCP)
  - Step 7 Mix → Task 9 (`mix_bed.py`)
  - Step 8 Stack → Task 10 (shorts-bottom-blackout `--local-source` extension) + Task 11 (SKILL.md call)
- **§4 Output folder layout:** Task 3 manifest schema matches §4 exactly; SKILL.md produces every listed file (Task 11).
- **§5 Music selection:** Task 7 (Demucs + RMS), Task 8 (tag matcher), Task 11 (SKILL.md decision tree + music_source.txt write).
- **§6 Human checkpoint:** Task 11 (SKILL.md presents the prompt, handles approve / edit: / cancel).
- **§7 Error handling and resumability:** Task 11 SKILL.md "Error handling" section; Task 3 manifest tracks `steps_completed`.
- **§8 Non-goals:** Honored — no UI, no batch, no copyright tracking, one URL per run.
- **§9 Open items:** All four decisions locked at the top of this plan (prompt template, vibe inference, vocals.wav retention, skill location).

### Placeholder scan

No "TBD" / "TODO" / "implement later" anywhere. The one place a script's exact CLI is *not* fully pinned (VSR coords) is intentional — VSR auto-detects when coords are omitted, which is the right default per its README. The smoke test (Task 13) catches any gap by running the actual pipeline.

### Type consistency

- `init_manifest`, `update_manifest`, `mark_step_complete` — used with identical signatures in Task 3 tests, Task 11 SKILL.md CLI calls, and the manifest CLI subparsers.
- `derive_slug`, `unique_run_dir` — Task 2 names match Task 11 SKILL.md call.
- `run_demucs`, `measure_rms_dbfs`, `promote_to_bed` — Task 7 names match Task 11 SKILL.md call (`stems.py separate` / `promote`).
- `parse_tags`, `match_track`, `TAG_VOCAB` — Task 8 names consistent across tests, CLI, SKILL.md.
- `mix_bed` and its `--voice-video / --bed-audio / --output / --bed-db` flags — Task 9 matches SKILL.md call in Task 11.
- `--local-source` flag on shorts-bottom-blackout — Task 10 names match the SKILL.md call in Task 11.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-05-26-remixer-pipeline.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task with full plan context, review between tasks, fast iteration. Best for a 13-task plan like this where context drift would otherwise creep in.

**2. Inline Execution** — Execute tasks in this session using `superpowers:executing-plans`, batch execution with checkpoints for review.

**Which approach?**
