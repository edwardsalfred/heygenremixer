# Remixer Pipeline — Design Spec

**Date:** 2026-05-26
**Status:** Approved (architecture, output layout, music fallback, human checkpoint)
**Next step:** writing-plans skill → implementation plan

---

## 1. Overview

The Remixer takes a short-form social video (YouTube Short, Instagram Reel, TikTok) and produces a 9:16 stacked vertical: the cleaned source video on top, a HeyGen avatar reading a remixed version of the script on the bottom. The HeyGen avatar reads with viral-style word-by-word captions, and a music bed lifted from the source video (or a tagged fallback) sits under the avatar voice.

The pipeline runs from a single prompt with **one human checkpoint** — after the script is remixed and before HeyGen renders. That single gate exists because HeyGen is the only step that costs credits; everything before it is free or local, so a re-run is cheap. The user can approve, edit the remixed script, or cancel at the gate.

The pipeline lives in a new orchestrator skill called `remixer` that chains three existing skills (`viral-script-remix`, HeyGen MCP, `shorts-bottom-blackout`) plus a handful of CLI tools (`yt-dlp`, `ffmpeg`, `video-subtitle-remover`, Demucs).

---

## 2. Inputs and Outputs

**Input:** one URL string (YouTube Short / Reel / TikTok).

**Output:** a per-run folder at `Remixer/output/<YYYY-MM-DD>_<slug>/` containing the final video plus all intermediates and a manifest.

The slug is derived from the source title (lowercased, alphanumerics + hyphens, capped ~60 chars). If multiple runs in one day land on the same slug, append `-2`, `-3`, etc.

---

## 3. Architecture

Eight functional steps with one human checkpoint between steps 5 and 6.

```
URL
 │
 ▼
[1] Download source              ─→ source.mp4
 │
 ▼
[2] Strip burned-in captions     ─→ source_clean.mp4
 │
 ▼
[3] Extract audio                ─→ source.wav
 │
 ▼
[4] Stem separation (Demucs)     ─→ vocals.wav, no_vocals.wav (music_bed candidate)
 │
 ▼
[5] Remix script (viral-script-remix)
 │                                ─→ transcript_original.txt, remixed_script.txt
 ▼
═══════════════════════════════════════════════════
 [HUMAN CHECKPOINT — pre-HeyGen credit gate]
═══════════════════════════════════════════════════
 │
 ▼
[6] HeyGen avatar render (MCP)   ─→ heygen.mp4
 │
 ▼
[7] Mix music bed under voice    ─→ heygen_with_bed.mp4
 │                                  (ffmpeg, bed at -18 dB)
 ▼
[8] Stack composite              ─→ final.mp4
     (shorts-bottom-blackout)
```

### Step-by-step

**1. Download source** — `python -m yt_dlp <url> -o source.mp4 --merge-output-format mp4`. `yt-dlp` is not on PATH on this machine; always invoke via `python -m yt_dlp`.

**2. Strip burned-in captions** — run `video-subtitle-remover` (already installed at `vsr_test/video-subtitle-remover/`) on `source.mp4` to produce `source_clean.mp4`.

**3. Extract audio** — `ffmpeg -i source.mp4 -vn -ac 2 -ar 44100 source.wav`.

**4. Stem separation** — `python -m demucs --two-stems=vocals source.wav`. Produces `vocals.wav` and `no_vocals.wav` in Demucs's standard output tree; we promote `no_vocals.wav` to `music_bed.wav` if it passes the usability check (see §5).

**5. Remix script** — invoke `viral-script-remix` skill on the transcript. It preserves the viral hook verbatim and rephrases the body for an avatar to read. Writes `transcript_original.txt` and `remixed_script.txt`.

**[HUMAN CHECKPOINT]** — see §6.

**6. HeyGen avatar render** — call HeyGen MCP `create_video_agent` with `mode="chat"`, the remixed script, the user's Avatar Look ID (`c91d0f5ff9ab4ceca7ded9aff0964f4a`), Voice ID (`72309b8919a04654a64eece6344e736d`), and a prompt instructing viral TikTok-style word-by-word captions. Surface the session URL `https://app.heygen.com/video-agent/{session_id}` as a clickable link. Poll `get_video_agent_session` until status is `completed`, then download the resulting video to `heygen.mp4`.

**7. Mix music bed under voice** — `ffmpeg -i heygen.mp4 -i music_bed.wav -filter_complex "[1:a]volume=-18dB[bed];[0:a][bed]amix=inputs=2:duration=first" heygen_with_bed.mp4`. If no music bed is available (see §5), skip this step and use `heygen.mp4` directly in step 8.

**8. Stack composite** — invoke `shorts-bottom-blackout` skill with `source_clean.mp4` on top and `heygen_with_bed.mp4` on bottom. Output: `final.mp4`.

---

## 4. Output Folder Layout

Each run produces one self-contained folder:

```
Remixer/output/<YYYY-MM-DD>_<slug>/
├── source.mp4              # raw download
├── source_clean.mp4        # captions stripped
├── source.wav              # extracted audio
├── vocals.wav              # Demucs vocals stem (kept for debugging)
├── no_vocals.wav           # Demucs instrumental stem (raw)
├── music_bed.wav           # promoted instrumental (only if usable)
├── music_source.txt        # audit log: which track was used and why
├── transcript_original.txt # what the source actually said
├── remixed_script.txt      # what HeyGen will read
├── heygen.mp4              # HeyGen render, dry (no music)
├── heygen_with_bed.mp4     # HeyGen render with music bed mixed in
├── final.mp4               # the deliverable: 9:16 stacked
└── manifest.json           # run metadata
```

`manifest.json` schema:

```json
{
  "url": "<source url>",
  "slug": "<derived slug>",
  "run_date": "YYYY-MM-DD",
  "avatar_look_id": "...",
  "voice_id": "...",
  "heygen_session_id": "...",
  "heygen_session_url": "https://app.heygen.com/video-agent/<id>",
  "music_source": "source_video | fallback_library | none",
  "music_file": "<path or null>",
  "music_tags_matched": ["dramatic", "cinematic"],
  "steps_completed": ["download", "caption_strip", "audio_extract", "stems", "remix", "heygen", "mix", "stack"],
  "duration_sec": <number>
}
```

`source.mp4` is kept (not deleted) so the user can re-stack with different settings without re-downloading or re-paying for HeyGen.

---

## 5. Music Selection (Fallback System)

The default music bed is the source video's own instrumental (Demucs `no_vocals.wav`). When that isn't usable, fall back to a local tagged library.

### Decision tree

```
Demucs ran → measure RMS of no_vocals.wav
  │
  ├── RMS > -45 dBFS → use as music_bed.wav  (source music)
  │
  └── RMS <= -45 dBFS → source has no real music; go to fallback
        │
        ├── Pick best-matching track from C:/Users/edwar/OneDrive/Desktop/Remixer/music/
        │   based on tags inferred from remixed_script.txt vibe
        │
        └── If folder is empty → no music bed; step 7 is skipped
```

The -45 dBFS threshold catches "silent instrumental stem" (i.e., source was just talking, no music underneath). Threshold is configurable via a constant.

### Fallback library structure

Flat folder at `C:/Users/edwar/OneDrive/Desktop/Remixer/music/`. No subfolders. Each file is named:

```
<tag1>_<tag2>_<tag3>_<descriptive-slug>.mp3
```

**Tag vocabulary (closed set):** `upbeat`, `chill`, `cinematic`, `dramatic`, `lofi`, `emotional`, `comedic`, `corporate`.

A track may carry 1–3 tags. The matcher scores each file by counting how many of its tags appear in the inferred vibe tags for the remixed script; highest score wins; ties broken alphabetically.

**Seed track present:** `dramatic_cinematic_emotional_me-and-the-devil-instrumental.mp3` (5.5 MB).

### Audit log

`music_source.txt` records the decision for every run, in this format:

```
source: source_video | fallback_library | none
file:   <path or null>
rms:    <measured dBFS of no_vocals.wav, or null>
tags_inferred:   [tag, tag, ...]   # only when fallback used
tags_matched:    [tag, tag, ...]   # only when fallback used
reason: <one-line human-readable explanation>
```

---

## 6. Human Checkpoint

After step 5 (script remix) completes, the pipeline **stops** and presents:

```
═══════════ HUMAN CHECKPOINT ═══════════
Source URL:   <url>
Output slug:  <slug>

ORIGINAL TRANSCRIPT:
<transcript_original.txt>

REMIXED SCRIPT (HeyGen will read this):
<remixed_script.txt>

MUSIC BED:
  source: source_video | fallback_library | none
  file:   <path or "none">
  reason: <one-line>

About to call HeyGen — this is the only credit-burning step.

Reply with:
  approve              → proceed with the script above
  edit: <new script>   → replace remixed_script.txt and proceed
  cancel               → stop here; nothing else runs
```

The pipeline waits for the user's reply before invoking HeyGen MCP. On `approve` or `edit:`, steps 6–8 run unattended. On `cancel`, the pipeline exits cleanly and leaves the partial output folder in place (so the user can resume manually if they want).

This is the **only** checkpoint. Everything before it is free and local, so failure modes there can re-run cheaply. Everything after it is deterministic (HeyGen MCP call → ffmpeg mix → stack), so no further gating is needed.

---

## 7. Error Handling and Resumability

- Each step writes its output before the next runs; partial outputs stay on disk.
- If a step fails, the orchestrator surfaces the failing command and the partial state; the user can re-run from that step (the manifest's `steps_completed` array tells us where we are).
- HeyGen polling has a max wait (configurable, default 10 min) before erroring out with the session URL still surfaced.

---

## 8. Non-Goals

- Not building a UI. CLI / Claude Code prompt only.
- Not building a queue or batch system. One URL per run.
- Not handling private / paywalled videos.
- Not tracking music license/copyright. Source-extracted music carries the source's license; fallback library is the user's own collection.
- Not building automatic caption styling beyond what HeyGen offers via prompt.

---

## 9. Open Items for Implementation Plan

These were intentionally left to the writing-plans phase:

- Exact prompt template for HeyGen `create_video_agent` (covering caption style + pacing).
- Vibe-inference logic for tagged-fallback matching (lightweight heuristic vs. LLM call).
- Whether `vocals.wav` should be deleted after step 4 to save disk, or kept by default.
- Skill discoverability: where the `remixer` skill lives (`~/.claude/skills/remixer/`?) and what the SKILL.md looks like.

---

## 10. Approval Trail

- 2026-05-26 — Architecture (Section 3): **approved**
- 2026-05-26 — Output layout (Section 4): **approved**
- 2026-05-26 — Music fallback (Section 5): **approved**
- 2026-05-26 — Human checkpoint (Section 6): **approved**
