"""The call page plus a page for recording real callers, on this PC only.

    python -m evals.record      # http://localhost:8000/record

Recordings are saved in evals/speech/real/, which git ignores.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from server import MAX_RECORDING, create_app, load_voice
from voice.azure import load_env
from voice.speech import RATE, SpeechToText, decode

from .audio import wav
from .listen import MARKS, REAL, hear, phrases, real_recordings
from .run import engine

PAGE = Path(__file__).with_name("record.html")
COLUMNS = ["file", "speaker", "gender", "city", "setting", "line", "kind", "expected", "say", "recorded_at"]
SHORTEST, QUIETEST = 0.3, 0.01  # seconds, and loudest sample out of 1


class Take(BaseModel):
    speaker: str = Field(pattern=r"^[a-z0-9]{1,12}$")  # also a folder name
    setting: Literal["quiet", "noisy"]
    line: str = Field(pattern=r"^[0-9]{2}$")
    gender: Literal["female", "male", "other"]
    city: str = Field("", max_length=40, pattern=r"^(\w[\w .'-]*)?$")


def save_label(folder: Path, row: dict[str, str]) -> None:
    """One row per recording. Recording a line again replaces its row."""
    file = folder / "labels.csv"
    rows = []
    if file.exists():
        with open(file, encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["file"] != row["file"]]
    new = file.with_suffix(".tmp")
    with open(new, "w", encoding="utf-8-sig", newline="") as f:  # the mark at the start lets Excel read Urdu
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(sorted([*rows, row], key=lambda r: r["file"]))
    os.replace(new, file)


def add_recorder(app: FastAPI, ears: SpeechToText, folder: Path = REAL) -> None:
    saving, testing = threading.Lock(), threading.Lock()

    @app.get("/record", include_in_schema=False)
    def page():
        return FileResponse(PAGE)

    @app.get("/record/phrases")
    def list_phrases():
        done = [path.relative_to(folder).with_suffix("").as_posix() for path in folder.glob("*/*/*.wav")]
        return {"phrases": list(phrases().values()), "done": done, "marks": MARKS}

    @app.put("/record/take")
    async def save(request: Request, take: Annotated[Take, Query()]):
        phrase = phrases().get(take.line)
        if phrase is None:
            raise HTTPException(404, "no such phrase")
        recording = bytearray()
        async for chunk in request.stream():
            recording += chunk
            if len(recording) > MAX_RECORDING:
                raise HTTPException(413, "That recording is too long.")

        def keep() -> dict:
            try:
                samples = decode(bytes(recording))
            except Exception:  # noqa: BLE001 - whatever the decoder raises, the file can't be used
                raise HTTPException(422, "That recording couldn't be read.") from None
            if len(samples) < SHORTEST * RATE or abs(samples).max() < QUIETEST:
                raise HTTPException(422, "I couldn't hear anything. Check the microphone.")
            name = f"{take.speaker}/{take.setting}/{take.line}.wav"
            with saving:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(wav(samples, RATE))
                try:
                    save_label(folder, {
                        "file": name, "speaker": take.speaker, "gender": take.gender, "city": take.city,
                        "setting": take.setting, "line": take.line, "kind": phrase["kind"],
                        "expected": phrase["expected"], "say": phrase["say"],
                        "recorded_at": datetime.now().isoformat(timespec="seconds")})
                except PermissionError:
                    raise HTTPException(409, "Close labels.csv in Excel, then record this again.") from None
            return {"file": name, "seconds": round(len(samples) / RATE, 1)}
        return await run_in_threadpool(keep)

    @app.post("/record/test")
    def test(speaker: Annotated[str, Query(pattern=r"^[a-z0-9]{1,12}$")]):
        clips = real_recordings(folder, speaker)
        if not clips:
            raise HTTPException(404, "There are no recordings for this speaker yet.")
        if not testing.acquire(blocking=False):
            raise HTTPException(409, "A test is already running.")

        def results():
            try:
                for case, clip in clips:
                    kind, expected, name = case.fields
                    got, readings = hear(ears, expected, clip)
                    yield json.dumps({"name": name, "kind": kind, "expected": expected, "got": got, "heard": readings,
                                      "total": len(clips)}, ensure_ascii=False) + "\n"
            finally:
                testing.release()
        return StreamingResponse(results(), media_type="application/x-ndjson")


def main() -> None:
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    port = int(os.getenv("PORT", "8000"))
    voice = load_voice()
    app = create_app(voice=voice, engine=engine(), save_in=REAL / "calls")
    add_recorder(app, voice.stt)
    logging.info("Ready: http://localhost:%s/record", port)
    uvicorn.run(app, host="127.0.0.1", port=port)  # never on the network: it saves recordings of people


if __name__ == "__main__":
    main()
