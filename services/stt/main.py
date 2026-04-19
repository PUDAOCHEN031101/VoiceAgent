"""
STT 服务：POST /stt 接收短音频 → {"text":"..."}。
数据流：multipart 文件 →（可选 faster-whisper）→ 文本；空文件直接 400。

运行示例（仓库根目录）：
  export PYTHONPATH=.
  export ALLOW_INSECURE_NO_TOKEN=1
  uvicorn services.stt.main:app --host 127.0.0.1 --port 8701
"""

from __future__ import annotations

import io
import os
import wave

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from voiceagent.auth import bearer_dependency
from voiceagent.schemas import HealthResponse, SttResponse

app = FastAPI(title="VoiceAgent STT", version="0.1.0")

# 最大上传约 15MB（与 plan 短片段一致，可再收紧）
_MAX_BYTES = 15 * 1024 * 1024
_MIN_BYTES = 256  # 过小视为无效/空录


def _read_upload_limited(upload: UploadFile) -> bytes:
    """流式读取，避免把整个大文件读进内存。"""
    total = 0
    chunks: list[bytes] = []
    while True:
        block = upload.file.read(1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > _MAX_BYTES:
            raise HTTPException(status_code=413, detail="audio too large")
        chunks.append(block)
    return b"".join(chunks)


def _wav_duration_seconds(raw: bytes) -> float | None:
    """若能解析为 WAV，返回时长；否则 None（交由后端或 mock 处理）。"""
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 1
            return frames / float(rate)
    except Exception:
        return None


def _transcribe_mock(raw: bytes) -> str:
    """无 GPU / 无 faster-whisper 时的占位：便于联调执行链。"""
    mock = os.environ.get("MOCK_STT_TEXT", "").strip()
    if mock:
        return mock
    dur = _wav_duration_seconds(raw)
    hint = f"{dur:.1f}s" if dur is not None else "non-wav/binary"
    return f"[mock-stt 占位转写 len={len(raw)} {hint}]"


def _transcribe_backend(raw: bytes) -> str:
    backend = os.environ.get("STT_BACKEND", "mock").strip().lower()
    if backend == "mock":
        return _transcribe_mock(raw)
    if backend == "faster_whisper":
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-untyped]
        except ImportError as e:
            raise HTTPException(
                status_code=503,
                detail="STT_BACKEND=faster_whisper 但未安装 faster-whisper，请 pip install 或改 mock",
            ) from e
        model_size = os.environ.get("WHISPER_MODEL_SIZE", "small")
        device = os.environ.get("WHISPER_DEVICE", "cuda")
        compute_type = os.environ.get("WHISPER_COMPUTE_TYPE", "float16")
        model = WhisperModel(model_size, device=device, compute_type=compute_type)
        # faster-whisper 接受文件路径；这里写临时内存需落盘或 API 支持 buffer ——首版落临时文件
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
            tmp.write(raw)
            tmp.flush()
            segments, _info = model.transcribe(tmp.name, beam_size=5)
            text = "".join(s.segment for s in segments).strip()
        return text or ""
    raise HTTPException(status_code=500, detail=f"unknown STT_BACKEND={backend!r}")


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(service="stt")


@app.post("/stt", dependencies=[Depends(bearer_dependency)])
async def stt(audio: UploadFile = File(...)) -> JSONResponse:
    if not audio.filename:
        raise HTTPException(status_code=400, detail="missing filename hint")
    raw = _read_upload_limited(audio)
    if len(raw) < _MIN_BYTES:
        raise HTTPException(status_code=400, detail="empty or too short audio")
    max_sec = float(os.environ.get("STT_MAX_DURATION_SEC", "60"))
    dur = _wav_duration_seconds(raw)
    if dur is not None and dur > max_sec:
        raise HTTPException(status_code=400, detail=f"audio too long > {max_sec}s")

    text = _transcribe_backend(raw)
    if not text.strip():
        raise HTTPException(status_code=400, detail="no speech recognized")
    return JSONResponse(SttResponse(text=text).model_dump())
