"""Stand-in TTS worker: one 1 s 200 Hz tone per job; appends the job count to $CALLS_FILE."""

import json
import math
import os
import struct
import sys
import wave
from pathlib import Path

spec = json.loads(Path(sys.argv[1]).read_text())
with open(os.environ["CALLS_FILE"], "a") as f:
    f.write(f"{len(spec['jobs'])}\n")
SR = 24000
tone = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 200 * n / SR))) for n in range(SR))
for job in spec["jobs"]:
    Path(job["out"]).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(job["out"], "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(tone)
    print(json.dumps({"done": job["out"]}), flush=True)
