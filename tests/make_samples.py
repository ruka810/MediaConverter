"""Generate small media samples for smoke tests using FFmpeg + Pillow."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw

from ffmpeg_tools import FFmpegTools


def _ffmpeg(tools: FFmpegTools, args: list[str]) -> None:
    rc, _, err = tools.run_capture([tools.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error", *args], timeout=180)
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed: {err.strip()}")


def make_samples(tools: FFmpegTools, out_dir: str) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}

    sample_mkv = out / "sample.mkv"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
        "-ac", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-crf", "28",
        "-c:a", "aac", "-b:a", "96k", "-shortest", str(sample_mkv),
    ])
    paths["mkv"] = str(sample_mkv)

    sample2_mkv = out / "sample2.mkv"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=44100:duration=2",
        "-ac", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-crf", "28",
        "-c:a", "aac", "-b:a", "96k", "-shortest", str(sample2_mkv),
    ])
    paths["mkv2"] = str(sample2_mkv)

    slow_mkv = out / "slow.mkv"
    if not slow_mkv.is_file():
        _ffmpeg(tools, [
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=20",
            "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=20",
            "-ac", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-crf", "32",
            "-c:a", "aac", "-b:a", "64k", "-shortest", str(slow_mkv),
        ])
    paths["slow"] = str(slow_mkv)

    tone_wav = out / "tone.wav"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-ac", "2", "-c:a", "pcm_s16le", str(tone_wav),
    ])
    paths["wav"] = str(tone_wav)

    tone2_wav = out / "tone2.wav"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=44100:duration=2",
        "-ac", "2", "-c:a", "pcm_s16le", str(tone2_wav),
    ])
    paths["wav2"] = str(tone2_wav)

    tone_mp3 = out / "tone.mp3"
    _ffmpeg(tools, ["-i", str(tone_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(tone_mp3)])
    paths["mp3"] = str(tone_mp3)

    # Loud stereo 48k/16 audio (~0.98 full-scale sine, needs about -1 dB headroom)
    hot_wav = out / "hot.wav"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i", "aevalsrc=0.98*sin(2*PI*440*t):s=48000:d=3",
        "-ac", "2", "-af", "volume=3dB", "-c:a", "pcm_s16le", str(hot_wav),
    ])
    paths["hot"] = str(hot_wav)

    # Song used for waveform sync detection (8 s)
    song_wav = out / "song.wav"
    _ffmpeg(tools, [
        "-f", "lavfi", "-i",
        "aevalsrc=0.5*sin(2*PI*(180+40*sin(2*PI*0.37*t))*t)+0.25*sin(2*PI*520*t)+0.15*sin(2*PI*910*t):s=44100:d=8",
        "-ac", "2", "-c:a", "pcm_s16le", str(song_wav),
    ])
    paths["song"] = str(song_wav)

    # Video whose original soundtrack is the song delayed by 500 ms (for auto-sync test)
    sync_video = out / "sync_video.mkv"
    if not sync_video.is_file():
        _ffmpeg(tools, [
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=9",
            "-i", str(song_wav),
            "-af", "adelay=500:all=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-crf", "32",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(sync_video),
        ])
    paths["sync_video"] = str(sync_video)

    # Picture
    pic = out / "pic.png"
    img = Image.new("RGB", (640, 480), (30, 60, 120))
    draw = ImageDraw.Draw(img)
    for y in range(480):
        draw.line([(0, y), (640, y)], fill=(30 + y // 4, 60 + y // 6, 120 - y // 8))
    draw.rectangle([80, 80, 300, 240], fill=(240, 180, 60))
    draw.ellipse([360, 220, 580, 420], fill=(220, 70, 90))
    img.save(pic, "PNG")
    paths["png"] = str(pic)

    # Transparent logo watermark
    logo = out / "logo.png"
    logo_img = Image.new("RGBA", (160, 80), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(logo_img)
    ldraw.rounded_rectangle([0, 0, 159, 79], radius=16, fill=(255, 255, 255, 140))
    ldraw.text((24, 28), "LOGO", fill=(40, 80, 160, 230))
    logo_img.save(logo, "PNG")
    paths["logo"] = str(logo)

    # Subtitle
    srt = out / "subs.srt"
    srt.write_text(
        "1\n00:00:00,200 --> 00:00:02,500\n第一行字幕 Hello\n\n"
        "2\n00:00:02,600 --> 00:00:03,000\nSecond cue\n",
        encoding="utf-8",
    )
    paths["srt"] = str(srt)

    return paths
