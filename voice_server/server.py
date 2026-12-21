"""A cloned voice, made on this machine. Recordings and text never leave the PC.

    python voice_server/server.py      # then record at http://localhost:8030

It needs its own environment, because it uses another version of torch than the demo:
    pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
    pip install omnivoice soundfile fastapi uvicorn transformers==5.3.0
    pip uninstall kernels                      # its current version breaks that transformers

A processor takes several seconds for a sentence, so every sentence is kept on disk once it is made. Run
`python -m evals.prepare_voice` before a demo to make them all. That store holds made-up customers only: switch it off
(KEEP_AUDIO=no) before any real one. With a graphics card build of torch it is fast enough without it.

OmniVoice's weights are licensed CC-BY-NC, so this is for testing. A paid product needs another voice model.
Only clone a voice whose owner agreed to it.
If this folder is synced to a cloud (OneDrive, Google Drive), set VOICES_DIR to one that is not, so recordings stay here.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from omnivoice import OmniVoice
from pydantic import BaseModel, Field

from cleaning import clean, hush, trim

HERE = Path(__file__).parent
VOICES = Path(os.getenv("VOICES_DIR") or HERE / "voices")  # ignored by git
MODEL, REVISION = "k2-fsa/OmniVoice", "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"
RATE = 24000
KEEP = os.getenv("KEEP_AUDIO", "yes") == "yes"
PAUSE = np.zeros(int(RATE * 0.22), dtype=np.float32)  # between sentences
STEPS = int(os.getenv("VOICE_STEPS", "16"))  # 32 sounds a little better and takes twice as long
# Read this aloud in a natural, friendly tone. The voice copies how each sound is said here, so the script holds the ones
# that are easily confused: ر ڑ, د ڈ, ت ٹ, تھ ٹھ, ک کھ خ ق, گ گھ غ, چ چھ, ز ذ, ے ی. What is read must match it.
SCRIPT = ("السلام علیکم، خوش آمدید۔ اچھا، ذرا ٹھہریں، میں آپ کی درخواست دیکھ رہی ہوں۔ "
          "گھبرائیں نہیں، تھوڑی دیر میں آپ کا غلط کارڈ بند ہو جائے گا۔ "
          "آپ کے بڑے اکاؤنٹ میں دو لاکھ پچاس ہزار روپے باقی ہیں۔",
          "Assalam-o-alaikum, khush aamdeed. Achha, zara thehrein, main aap ki darkhwast dekh rahi hoon. "
          "Ghabrayein nahin, thori der mein aap ka ghalat card band ho jaye ga. "
          "Aap ke baray account mein do lakh pachaas hazaar rupay baaqi hain.")


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language: str = Field(pattern="^(ur|en)$")
    slow: bool = False
    take: int = Field(0, ge=0, le=9)  # another try at the same words
    choose: bool = False  # play this take from now on


class Cloner:
    def __init__(self) -> None:
        from huggingface_hub import snapshot_download
        folder = os.getenv("OMNIVOICE_DIR") or snapshot_download(MODEL, revision=REVISION)
        card = torch.cuda.is_available()
        self._model = OmniVoice.from_pretrained(folder, device_map="cuda:0" if card else "cpu",
                                                dtype=torch.float16 if card else torch.float32)
        self._lock = threading.Lock()  # one sentence at a time
        self._prompt, self._who = None, ""
        self.load()

    @property
    def ready(self) -> bool:
        return self._prompt is not None

    def load(self) -> None:
        if (VOICES / "agent.wav").exists():
            with self._lock:
                self._prompt = self._model.create_voice_clone_prompt(
                    ref_audio=str(VOICES / "agent.wav"), ref_text=(VOICES / "agent.txt").read_text(encoding="utf8"))
                self._who = hashlib.sha256((VOICES / "agent.wav").read_bytes()
                                           + (VOICES / "agent.txt").read_bytes()).hexdigest()

    def say(self, text: str, language: str, slow: bool, take: int = 0, choose: bool = False) -> np.ndarray:
        """Sentence by sentence, so the fixed ones are ready and only a new amount has to be made."""
        parts = []
        for sentence in re.findall(r"[^.?!۔؟]+(?:[.?!۔؟]+(?=\s|$)|[.?!۔؟])*", text):
            if sentence.strip():
                parts += [self._sentence(sentence.strip(), language, slow, take, choose), PAUSE]
        return np.concatenate(parts[:-1]) if parts else PAUSE

    def _sentence(self, text: str, language: str, slow: bool, take: int, choose: bool) -> np.ndarray:
        key = hashlib.sha256("\n".join((self._who, str(STEPS), language, str(slow), text)).encode()).hexdigest()
        main = VOICES / "kept" / f"{key}.wav"
        kept = main.with_stem(f"{key}-{take}") if take else main
        if kept.exists():
            if choose and take:
                shutil.copyfile(kept, main)
            return sf.read(kept, dtype="float32")[0]
        with self._lock:
            if kept.exists():  # asked for twice, and made while this one waited
                return sf.read(kept, dtype="float32")[0]
            torch.manual_seed(take)  # the same sentence always sounds the same
            audio = np.asarray(self._model.generate(text=text, language=language, voice_clone_prompt=self._prompt,
                                                    num_step=STEPS, speed=0.82 if slow else 1.0)[0], dtype=np.float32)
        audio = trim(hush(audio, RATE), RATE, quiet=40)
        loudest = float(np.abs(audio).max(initial=0))
        audio = audio * (0.85 / loudest) if loudest else audio
        if KEEP:
            kept.parent.mkdir(parents=True, exist_ok=True)
            sf.write(kept, audio, RATE, subtype="PCM_16")
        return audio


def wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    sf.write(out, samples, RATE, format="WAV", subtype="PCM_16")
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
    async def voice(request: Request, said: str = Query(SCRIPT[0], min_length=10, max_length=600)):
        body = await request.body()
        if len(body) > 5_000_000:
            raise HTTPException(413, "the recording is too long")
        try:
            samples, rate = sf.read(io.BytesIO(body), dtype="float32", always_2d=True)
        except sf.LibsndfileError:
            raise HTTPException(400, "send a WAV file") from None
        samples = samples.mean(axis=1)
        if not 4 <= len(samples) / rate <= 30:
            raise HTTPException(400, "the recording should be 4 to 30 seconds long")
        if np.abs(samples).max() < 0.05:
            raise HTTPException(400, "the recording is almost silent")
        VOICES.mkdir(parents=True, exist_ok=True)
        sf.write(VOICES / "as-recorded.wav", samples, rate)
        sf.write(VOICES / "agent.wav", clean(samples, rate), rate)
        (VOICES / "agent.txt").write_text(" ".join(said.split()), encoding="utf8")
        await run_in_threadpool(cloner.load)

    @app.get("/voice")
    def cleaned():
        if not (VOICES / "agent.wav").exists():
            raise HTTPException(404, "no voice has been recorded")
        return FileResponse(VOICES / "agent.wav", headers={"Cache-Control": "no-store"})

    @app.post("/speak")
    def speak(body: Say):
        if not cloner.ready:
            raise HTTPException(409, "no voice has been recorded")
        started = time.perf_counter()
        audio = wav(cloner.say(re.sub(r"\s+", " ", body.text).strip(), body.language, body.slow, body.take, body.choose))
        return Response(audio, media_type="audio/wav", headers={"X-Ms": str(round((time.perf_counter() - started) * 1000))})

    return app


if __name__ == "__main__":
    uvicorn.run(create_app(Cloner()), host="127.0.0.1", port=int(os.getenv("PORT", "8030")))
