"""A cloned voice on this machine's graphics card. Recordings and text never leave the PC.

    python voice_server/server.py      # then record at http://localhost:8030

It needs its own environment, because it uses another version of torch than the demo:
    pip install torch==2.8.0+cu128 torchaudio==2.8.0+cu128 --extra-index-url https://download.pytorch.org/whl/cu128
    pip install omnivoice soundfile fastapi uvicorn

OmniVoice's weights are licensed CC-BY-NC: fine for this demo, not for a paid product.
Only clone a voice whose owner agreed to it.
"""
from __future__ import annotations

import io
import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from omnivoice import OmniVoice
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
VOICES = Path(os.getenv("VOICES_DIR") or HERE / "voices")  # ignored by git
MODEL, REVISION = "k2-fsa/OmniVoice", "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"
RATE = 24000
STEPS = int(os.getenv("VOICE_STEPS", "16"))  # 32 sounds a little better and takes twice as long
# Read this aloud in a natural, friendly tone. It mixes both languages because the agent does.
SCRIPT = ("السلام علیکم، میں آپ کی کیا مدد کر سکتی ہوں؟ آپ کا بیلنس two lakh fifty thousand rupees ہے۔",
          "Assalam-o-alaikum, main aap ki kya madad kar sakti hoon? Aap ka balance two lakh fifty thousand rupees hai.")


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language: str = Field(pattern="^(ur|en)$")
    slow: bool = False


class Cloner:
    def __init__(self) -> None:
        from huggingface_hub import snapshot_download
        folder = snapshot_download(MODEL, revision=REVISION, cache_dir=os.getenv("OMNI_MODELS_DIR"))
        self._model = OmniVoice.from_pretrained(folder, device_map="cuda:0", dtype=torch.float16)
        self._lock = threading.Lock()  # one sentence at a time on the card
        self._prompt = None
        self.load()

    @property
    def ready(self) -> bool:
        return self._prompt is not None

    def load(self) -> None:
        if (VOICES / "agent.wav").exists():
            with self._lock:
                self._prompt = self._model.create_voice_clone_prompt(
                    ref_audio=str(VOICES / "agent.wav"), ref_text=(VOICES / "agent.txt").read_text(encoding="utf8"))

    def say(self, text: str, language: str, slow: bool) -> np.ndarray:
        with self._lock:
            torch.manual_seed(0)  # the same sentence always sounds the same
            return self._model.generate(text=text, language=language, voice_clone_prompt=self._prompt, num_step=STEPS,
                                        speed=0.82 if slow else 1.0)[0]


def wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    loudest = float(np.abs(samples).max(initial=0))
    sf.write(out, samples * (0.85 / loudest) if loudest else samples, RATE, format="WAV", subtype="PCM_16")
    return out.getvalue()


def create_app(cloner: Cloner) -> FastAPI:
    app = FastAPI(title="Cloned voice")

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(HERE / "record.html")

    @app.get("/health")
    def health():
        return {"ready": cloner.ready, "script": SCRIPT}

    @app.post("/voice", status_code=204)
    async def voice(request: Request):
        body = await request.body()
        if len(body) > 5_000_000:
            raise HTTPException(413, "the recording is too long")
        try:
            samples, rate = sf.read(io.BytesIO(body), dtype="float32", always_2d=True)
        except sf.LibsndfileError:
            raise HTTPException(400, "send a WAV file") from None
        samples = samples.mean(axis=1)
        if not 4 <= len(samples) / rate <= 20:
            raise HTTPException(400, "the recording should be 4 to 20 seconds long")
        if np.abs(samples).max() < 0.05:
            raise HTTPException(400, "the recording is almost silent")
        VOICES.mkdir(parents=True, exist_ok=True)
        sf.write(VOICES / "agent.wav", samples, rate)
        (VOICES / "agent.txt").write_text(SCRIPT[0], encoding="utf8")
        cloner.load()

    @app.post("/speak")
    def speak(body: Say):
        if not cloner.ready:
            raise HTTPException(409, "no voice has been recorded")
        started = time.perf_counter()
        audio = wav(cloner.say(re.sub(r"\s+", " ", body.text).strip(), body.language, body.slow))
        return Response(audio, media_type="audio/wav", headers={"X-Ms": str(round((time.perf_counter() - started) * 1000))})

    return app


if __name__ == "__main__":
    uvicorn.run(create_app(Cloner()), host="127.0.0.1", port=int(os.getenv("PORT", "8030")))
