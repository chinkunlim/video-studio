"""Dual-engine Avatar presenter adapter: Route B (FFmpeg lightweight) & Route A (SadTalker lip-sync)."""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from video_studio.config.settings import load_config

logger = logging.getLogger(__name__)
DEFAULT_PORTRAIT_BG_RGB = (245, 242, 235)
SADTALKER_MAX_CHUNK_SEC = 25.0


@dataclass(frozen=True)
class AvatarResult:
    """Result metadata from generating or compositing an avatar presenter clip.

    Attributes:
        engine: Engine used ('lightweight' or 'sadtalker').
        avatar_video: Path to the standalone talking-head clip.
        composited_video: Path to the final video with PiP overlay, if composited.
    """

    engine: str
    avatar_video: Path
    composited_video: Path | None = None


def avatar_environment_status(sadtalker_dir: Path | None) -> dict[str, Any]:
    """Inspect readiness of Route B (ffmpeg) and Route A (SadTalker under DATA_DIR).

    Args:
        sadtalker_dir: Configured SadTalker installation directory.

    Returns:
        Dictionary describing availability of both avatar engines.
    """
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    sad_exists = bool(sadtalker_dir and sadtalker_dir.is_dir())
    venv_py = (sadtalker_dir / ".venv" / "bin" / "python") if sadtalker_dir else None
    ckpt_dir = (sadtalker_dir / "checkpoints") if sadtalker_dir else None
    checkpoints = (
        sorted(p.name for p in ckpt_dir.glob("*.safetensors"))
        + sorted(p.name for p in ckpt_dir.glob("*.pth*"))
        if ckpt_dir and ckpt_dir.is_dir()
        else []
    )
    return {
        "lightweight": {"ready": ffmpeg_ok, "note": "Route B: FFmpeg animated presenter PiP"},
        "sadtalker": {
            "ready": bool(sad_exists and venv_py and venv_py.exists() and checkpoints),
            "dir": str(sadtalker_dir) if sadtalker_dir else "",
            "dir_exists": sad_exists,
            "venv_ready": bool(venv_py and venv_py.exists()),
            "checkpoints": checkpoints,
        },
    }


def has_alpha_channel(image_path: Path) -> bool:
    """Return True if an image file has a non-opaque alpha channel.

    Args:
        image_path: Path to portrait image file.

    Returns:
        True when alpha band exists and contains transparent pixels.
    """
    with Image.open(image_path) as raw:
        if "A" not in raw.getbands():
            return False
        min_alpha = raw.getchannel("A").getextrema()[0]
        return not (isinstance(min_alpha, int) and min_alpha == 255)


def _video_has_alpha(video_path: Path) -> bool:
    """Return True when a video stream carries an alpha pixel format (e.g. rgba, yuva420p).

    Args:
        video_path: Path to video clip.

    Returns:
        True if ffprobe reports an alpha-capable pixel format.
    """
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=pix_fmt",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    pix_fmt = proc.stdout.strip().lower()
    return "rgba" in pix_fmt or "yuva" in pix_fmt or "bgra" in pix_fmt


def ensure_opaque_portrait(
    image_path: Path,
    work_dir: Path,
    bg_rgb: tuple[int, int, int] = DEFAULT_PORTRAIT_BG_RGB,
) -> Path:
    """Composite transparent RGBA portrait images onto an opaque cream background.

    Args:
        image_path: Source portrait image path.
        work_dir: Working directory where the flattened PNG is written if needed.
        bg_rgb: Solid RGB background color used behind alpha transparency.

    Returns:
        Original path when already opaque, or path to flattened RGB PNG.
    """
    with Image.open(image_path) as raw:
        if "A" not in raw.getbands():
            return image_path
        min_alpha = raw.getchannel("A").getextrema()[0]
        if isinstance(min_alpha, int) and min_alpha == 255:
            return image_path
        rgba = raw.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (*bg_rgb, 255))
        work_dir.mkdir(parents=True, exist_ok=True)
        out_path = work_dir / f"{image_path.stem}_opaque.png"
        Image.alpha_composite(bg, rgba).convert("RGB").save(out_path)
    logger.info("Composited transparent portrait onto opaque background: %s", out_path)
    return out_path


def _sadtalker_env() -> dict[str, str]:
    """Build subprocess environment for SadTalker with PyTorch 2.6+ and Apple MPS flags.

    Returns:
        Environment dictionary inheriting AppConfig process settings.
    """
    env = load_config().process_env()
    env.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
    env.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    return env


def _probe_duration(media_path: Path) -> float:
    """Measure media duration in seconds using ffprobe.

    Args:
        media_path: Path to audio or video file.

    Returns:
        Duration in seconds.

    Raises:
        ProviderError: If ffprobe fails.
    """
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {media_path}: {proc.stderr.strip()}")
    return max(1.0, float(proc.stdout.strip() or "1.0"))


def render_lightweight_avatar(
    image_path: Path,
    audio_path: Path,
    out_mp4: Path,
    fps: int = 30,
) -> Path:
    """Render Route B lightweight animated portrait clip synced to narration audio duration.

    Args:
        image_path: Source portrait image (e.g. Einstein PNG/JPG).
        audio_path: Narration audio track.
        out_mp4: Output MP4 path for the avatar clip.
        fps: Frames per second.

    Returns:
        Path to generated avatar MP4.

    Raises:
        ProviderError: If ffmpeg exits non-zero.
    """
    duration = _probe_duration(audio_path)
    frames = max(1, int(round(duration * fps)))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    alpha_mode = out_mp4.suffix.lower() == ".mov" and has_alpha_channel(image_path)
    src_img = image_path if alpha_mode else ensure_opaque_portrait(image_path, out_mp4.parent)
    pix_fmt = "rgba" if alpha_mode else "yuv420p"
    v_codec = "png" if alpha_mode else "libx264"
    vf = (
        "scale=512:512:force_original_aspect_ratio=increase,"
        "crop=512:512,"
        f"zoompan=z='1.0+0.025*sin(2*PI*on/{fps}/4)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=512x512:fps={fps},"
        f"format={pix_fmt}"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(src_img),
        "-i",
        str(audio_path),
        "-vf",
        vf,
        "-c:v",
        v_codec,
        "-c:a",
        "aac",
        "-shortest",
        str(out_mp4),
    ]
    logger.info("Rendering Route B lightweight avatar: %s", out_mp4)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg lightweight avatar failed: {proc.stderr[-400:]}")
    return out_mp4


def _assert_sadtalker_ready(sadtalker_dir: Path) -> None:
    """Validate that SadTalker venv and checkpoints exist before inference.

    Args:
        sadtalker_dir: Path to isolated SadTalker repo.

    Raises:
        RuntimeError: If SadTalker is not ready.
    """
    status = avatar_environment_status(sadtalker_dir)["sadtalker"]
    if not status["ready"]:
        raise RuntimeError(
            f"SadTalker 尚未完成安裝或缺少 checkpoints（dir={sadtalker_dir}, "
            f"venv={status['venv_ready']}, checkpoints={len(status['checkpoints'])}）。"
            "請先補齊 SadTalker 模型權重，或改用 Route B (lightweight)。"
        )


def _run_sadtalker_single(
    sadtalker_dir: Path,
    src_img: Path,
    audio_path: Path,
    result_dir: Path,
) -> Path:
    """Execute a single SadTalker inference pass and return the generated MP4 path.

    Args:
        sadtalker_dir: Path to isolated SadTalker repo with .venv and checkpoints/.
        src_img: Opaque source portrait image path.
        audio_path: Driving audio clip path.
        result_dir: Directory where SadTalker writes its raw output MP4.

    Returns:
        Path to the generated SadTalker MP4 inside result_dir.

    Raises:
        RuntimeError: If SadTalker inference fails or produces no MP4.
    """
    venv_py = sadtalker_dir / ".venv" / "bin" / "python"
    result_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(venv_py),
        str(sadtalker_dir / "inference.py"),
        "--driven_audio",
        str(audio_path),
        "--source_image",
        str(src_img),
        "--result_dir",
        str(result_dir),
        "--preprocess",
        "full",
        "--still",
    ]
    logger.info("Running Route A SadTalker inference in %s", sadtalker_dir)
    proc = subprocess.run(
        cmd, cwd=str(sadtalker_dir), env=_sadtalker_env(), capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SadTalker inference failed: {proc.stderr[-500:]}")
    mp4s = sorted(result_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        raise RuntimeError("SadTalker finished but produced no .mp4 file")
    return mp4s[0]


def _split_audio_chunks(audio_path: Path, chunks_dir: Path, chunk_sec: float) -> list[Path]:
    """Split a long audio file into fixed-duration WAV segments for SadTalker.

    Args:
        audio_path: Source narration audio file.
        chunks_dir: Directory where chunk_NNN.wav files are written.
        chunk_sec: Maximum segment duration in seconds.

    Returns:
        Sorted list of generated WAV chunk paths.

    Raises:
        RuntimeError: If ffmpeg segmentation fails or outputs no chunks.
    """
    chunks_dir.mkdir(parents=True, exist_ok=True)
    pattern = chunks_dir / "chunk_%03d.wav"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(audio_path),
        "-f",
        "segment",
        "-segment_time",
        f"{chunk_sec:.2f}",
        "-reset_timestamps",
        "1",
        "-c:a",
        "pcm_s16le",
        str(pattern),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio segmentation failed: {proc.stderr[-400:]}")
    chunks = sorted(chunks_dir.glob("chunk_*.wav"))
    if not chunks:
        raise RuntimeError("FFmpeg audio segmentation produced no chunks")
    return chunks


def _transcode_h264(src_mp4: Path, out_mp4: Path) -> Path:
    """Transcode a SadTalker MP4 (mp4v) to H.264/AAC for QuickTime and browser playback.

    Args:
        src_mp4: Raw SadTalker MP4 path.
        out_mp4: Destination H.264 MP4 path.

    Returns:
        Path to transcoded MP4 file.

    Raises:
        RuntimeError: If ffmpeg transcoding fails.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src_mp4),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg H.264 transcode failed: {proc.stderr[-400:]}")
    return out_mp4


def _concat_mp4_clips(clips: list[Path], out_mp4: Path, work_dir: Path) -> Path:
    """Concatenate ordered MP4 clips into a single seamless video file.

    Args:
        clips: Ordered list of SadTalker chunk MP4 paths.
        out_mp4: Final concatenated MP4 destination path.
        work_dir: Working directory for the FFmpeg concat list file.

    Returns:
        Path to concatenated MP4 file.

    Raises:
        RuntimeError: If ffmpeg concatenation fails.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    list_file = work_dir / "concat_list.txt"
    list_file.write_text(
        "".join(f"file '{c.resolve().as_posix()}'\n" for c in clips),
        encoding="utf-8",
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg SadTalker concat failed: {proc.stderr[-400:]}")
    return out_mp4


def render_sadtalker_avatar(
    image_path: Path,
    audio_path: Path,
    out_mp4: Path,
    sadtalker_dir: Path,
) -> Path:
    """Render Route A lip-synced talking-head video via isolated SadTalker installation.

    Args:
        image_path: Source portrait image.
        audio_path: Narration audio track.
        out_mp4: Destination MP4 path.
        sadtalker_dir: Path to isolated SadTalker repo with .venv and checkpoints/.

    Returns:
        Path to generated SadTalker MP4.

    Raises:
        RuntimeError: If SadTalker is not ready or inference fails.
    """
    _assert_sadtalker_ready(sadtalker_dir)
    result_dir = out_mp4.parent / "sadtalker_raw"
    result_dir.mkdir(parents=True, exist_ok=True)
    src_img = ensure_opaque_portrait(image_path, result_dir)
    duration = _probe_duration(audio_path)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    # Refs: ISSUE-006 — chunk long audio (<=25s) to avoid Apple Silicon MPS OOM.
    if duration <= SADTALKER_MAX_CHUNK_SEC:
        clip = _run_sadtalker_single(sadtalker_dir, src_img, audio_path, result_dir)
        return _transcode_h264(clip, out_mp4)

    chunks = _split_audio_chunks(audio_path, result_dir / "audio_chunks", SADTALKER_MAX_CHUNK_SEC)
    logger.info("Chunking %.1fs audio into %d SadTalker segments", duration, len(chunks))
    clips = [
        _run_sadtalker_single(sadtalker_dir, src_img, chunk, result_dir / f"chunk_{idx:03d}")
        for idx, chunk in enumerate(chunks)
    ]
    return _concat_mp4_clips(clips, out_mp4, result_dir)


def overlay_avatar_pip(
    main_video: Path,
    avatar_video: Path,
    out_video: Path,
    position: str = "bottom-right",
    scale: float = 0.22,
    switch_to_left_sec: float | None = None,
) -> Path:
    """Composite an avatar talking-head video as a corner PiP overlay onto main_video.

    Args:
        main_video: Base video with audio track.
        avatar_video: Talking-head avatar video.
        out_video: Output composited video path.
        position: Corner placement ('bottom-right', 'bottom-left', 'top-right', 'top-left',
            or 'stage-bottom-right').
        scale: Relative width ratio of avatar overlay vs main video width.
        switch_to_left_sec: Optional timestamp (s) to move bottom-right PiP to bottom-left.

    Returns:
        Path to composited output video.

    Raises:
        ProviderError: If ffmpeg fails during overlay compositing.
    """
    if switch_to_left_sec is not None and position == "bottom-right":
        coords = f"if(lt(t\\,{switch_to_left_sec:.2f})\\,W-w-24\\,24):H-h-124"
    else:
        coords = {
            "bottom-right": "W-w-24:H-h-124",
            "stage-bottom-right": "W-w:H-h-135",
            "bottom-left": "24:H-h-124",
            "top-right": "W-w-24:24",
            "top-left": "24:24",
        }.get(position, "W-w-24:H-h-124")
    if _video_has_alpha(avatar_video):
        filter_complex = (
            f"[1:v][0:v]scale2ref=w=iw*{scale}:h=ow/mdar[pip][base];"
            f"[pip]format=rgba[pip_a];"
            f"[base][pip_a]overlay={coords}:shortest=1[v]"
        )
    else:
        circle_alpha = "if(lte(pow(X-W/2,2)+pow(Y-H/2,2),pow(min(W,H)/2-2,2)),255,0)"
        filter_complex = (
            f"[1:v][0:v]scale2ref=w=iw*{scale}:h=ow/mdar[pip][base];"
            f"[pip]format=yuva420p,geq=lum='p(X,Y)':a='{circle_alpha}'[pip_circle];"
            f"[base][pip_circle]overlay={coords}:shortest=1[v]"
        )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(main_video),
        "-i",
        str(avatar_video),
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-c:a",
        "copy",
        str(out_video),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg avatar PiP overlay failed: {proc.stderr[-400:]}")
    return out_video
