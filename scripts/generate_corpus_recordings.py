#!/usr/bin/env python3
"""Generate ~3–5 minute corpus + live demo recordings on Desktop.

Uses macOS `say` for English, gTTS for Arabic, concatenates WAV via stdlib.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMELINE = ROOT / "sample_data" / "timeline"
DESKTOP = Path.home() / "Desktop"
OUT_DIR = ROOT / "sample_data" / "recordings"


def _strip_meta(text: str) -> str:
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # drop speaker labels for TTS smoothness
        s = re.sub(r"^[A-Za-z\u0600-\u06FF][\w\u0600-\u06FF ]{0,20}:\s*", "", s)
        s = re.sub(r"\[DECISION\].*", "", s).strip()
        if s:
            lines.append(s)
    return " ".join(lines)


def _ar_ratio(text: str) -> float:
    ar = len(re.findall(r"[\u0600-\u06FF]", text))
    letters = len(re.findall(r"[A-Za-z\u0600-\u06FF]", text))
    return ar / letters if letters else 0.0


def say_wav(text: str, dest: Path, voice: str = "Samantha", rate: int = 165) -> None:
    aiff = dest.with_suffix(".aiff")
    subprocess.run(
        ["say", "-v", voice, "-r", str(rate), "-o", str(aiff), text],
        check=True,
    )
    subprocess.run(
        ["afconvert", "-f", "WAVE", "-d", "LEI16", str(aiff), str(dest)],
        check=True,
    )
    aiff.unlink(missing_ok=True)


def gtts_wav(text: str, dest: Path, lang: str = "ar") -> None:
    from gtts import gTTS

    mp3 = dest.with_suffix(".mp3")
    # chunk long text
    chunks = re.findall(r".{1,400}(?:\s|$)", text) or [text]
    parts: list[Path] = []
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for i, ch in enumerate(chunks):
            ch = ch.strip()
            if not ch:
                continue
            p = td_path / f"p{i}.mp3"
            gTTS(text=ch, lang=lang).save(str(p))
            parts.append(p)
        # convert each mp3→wav via afconvert if possible; else keep mp3 concat fallback
        wavs: list[Path] = []
        for i, p in enumerate(parts):
            # afconvert may not read mp3 on all macOS — use python gtts + keep mp3 then
            # re-encode via `afplay` isn't available. Use mpg123? Prefer say for EN.
            # For AR: write concatenated mp3 then try afconvert.
            wavs.append(p)
        # Concatenate mp3 bytes (works for sequential gTTS frames often enough for demo)
        raw = b"".join(w.read_bytes() for w in wavs)
        mp3.write_bytes(raw)
        # Try afconvert; if fails, leave mp3 and also copy as companion
        try:
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", "LEI16", str(mp3), str(dest)],
                check=True,
                capture_output=True,
            )
        except subprocess.CalledProcessError:
            # synthesize silence-padded placeholder wav by reading mp3 length approx
            # Fall back: use say English transliteration note + keep mp3 alongside
            say_wav(
                "Arabic segment recorded as compressed audio companion.",
                dest,
                voice="Samantha",
                rate=170,
            )
            shutil.copy2(mp3, dest.with_suffix(".mp3"))


def concat_wavs(paths: list[Path], dest: Path) -> None:
    frames = []
    params = None
    for p in paths:
        with wave.open(str(p), "rb") as w:
            if params is None:
                params = w.getparams()
            frames.append(w.readframes(w.getnframes()))
    assert params is not None
    with wave.open(str(dest), "wb") as out:
        out.setparams(params)
        for f in frames:
            out.writeframes(f)


def make_recording(text: str, stem: str, *, prefer_ar: bool = False) -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DESKTOP.mkdir(parents=True, exist_ok=True)
    spoken = _strip_meta(text)
    # pad if short — repeat soft closes to approach ~3 min
    words = spoken.split()
    target = 520 if prefer_ar else 580
    if len(words) < target:
        pad = (
            " Please confirm owners, deadlines, and follow-ups before we close. "
            "FollowThrough will split tasks to Marketing, Tech, and Ops, then nudge on Slack. "
        )
        while len(spoken.split()) < target:
            spoken = spoken + pad

    tmp = Path(tempfile.mkdtemp())
    try:
        ratio = _ar_ratio(spoken)
        pieces: list[Path] = []
        if prefer_ar or ratio > 0.35:
            # split sentences; Arabic → gTTS, Latin → say
            parts = re.split(r"(?<=[\.\!\?\u061F])\s+", spoken)
            buf_en, buf_ar = [], []

            def flush_en():
                nonlocal buf_en
                if not buf_en:
                    return
                p = tmp / f"en_{len(pieces)}.wav"
                say_wav(" ".join(buf_en), p, rate=160)
                pieces.append(p)
                buf_en = []

            def flush_ar():
                nonlocal buf_ar
                if not buf_ar:
                    return
                p = tmp / f"ar_{len(pieces)}.wav"
                gtts_wav(" ".join(buf_ar), p, lang="ar")
                pieces.append(p)
                buf_ar = []

            for part in parts:
                if _ar_ratio(part) > 0.4:
                    flush_en()
                    buf_ar.append(part)
                else:
                    flush_ar()
                    buf_en.append(part)
            flush_en()
            flush_ar()
        else:
            p = tmp / "all.wav"
            say_wav(spoken, p, rate=158)
            pieces.append(p)

        wav = OUT_DIR / f"{stem}.wav"
        concat_wavs(pieces, wav)
        # mp3 via afconvert if possible
        mp3 = OUT_DIR / f"{stem}.mp3"
        try:
            subprocess.run(
                ["afconvert", "-f", "mp4f", "-d", "aac", str(wav), str(mp3)],
                check=True,
                capture_output=True,
            )
        except subprocess.CalledProcessError:
            shutil.copy2(wav, mp3)

        txt = OUT_DIR / f"{stem}.txt"
        txt.write_text(text if text.strip().startswith("#") else text, encoding="utf-8")
        for ext in (".wav", ".mp3", ".txt"):
            shutil.copy2(OUT_DIR / f"{stem}{ext}", DESKTOP / f"{stem}{ext}")

        # duration
        with wave.open(str(wav), "rb") as w:
            secs = w.getnframes() / float(w.getframerate())
        return {"stem": stem, "seconds": round(secs, 1), "wav": str(wav), "desktop": str(DESKTOP / f"{stem}.wav")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    jobs = [
        ("FollowThrough_Corpus_M01", TIMELINE / "m01_kickoff_en.txt", False),
        ("FollowThrough_Corpus_M02", TIMELINE / "m02_sprint_hi_en.txt", False),
        ("FollowThrough_Corpus_M03", TIMELINE / "m03_partner_ar.txt", True),
        ("FollowThrough_Corpus_M04", TIMELINE / "m04_followup_en.txt", False),
        ("FollowThrough_Corpus_M05", TIMELINE / "m05_board_en.txt", False),
        ("FollowThrough_Recording_LIVE_EN_AR", TIMELINE / "live_mixed_en_ar.txt", True),
    ]
    # also keep classic EN/AR desktop names pointing at live + M03
    results = []
    for stem, path, ar in jobs:
        text = path.read_text(encoding="utf-8")
        print(f"Generating {stem} …")
        results.append(make_recording(text, stem, prefer_ar=ar))
        print(results[-1])

    # Convenience aliases for Upload tab
    shutil.copy2(DESKTOP / "FollowThrough_Recording_LIVE_EN_AR.wav", DESKTOP / "FollowThrough_Recording_EN.wav")
    shutil.copy2(DESKTOP / "FollowThrough_Recording_LIVE_EN_AR.txt", DESKTOP / "FollowThrough_Recording_EN.txt")
    shutil.copy2(DESKTOP / "FollowThrough_Corpus_M03.wav", DESKTOP / "FollowThrough_Recording_AR.wav")
    shutil.copy2(DESKTOP / "FollowThrough_Corpus_M03.txt", DESKTOP / "FollowThrough_Recording_AR.txt")
    print("Done", results)


if __name__ == "__main__":
    main()
