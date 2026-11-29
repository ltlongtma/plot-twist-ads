"""Chatterbox TTS worker, run by the isolated TTS interpreter: `python worker.py <jobs.json>`.

The file is `{"language", "device", "jobs": [{"text", "prompt", "exaggeration", "seed", "cfg_weight", "out"}]}`.
Prints `{"done": <out>}` per finished job and exits non-zero on error.
Imports only the stdlib, torch, torchaudio and chatterbox: it never imports `plot_twist_ads`.
"""

import json
import sys
import time
from pathlib import Path


def _load_with_retries(load, attempts: int = 3, base_delay: float = 2.0):
    """Model weights download on first use: wait 2 s, then 4 s, then raise."""
    for i in range(attempts):
        try:
            return load()
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(base_delay * 2**i)


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    language, device = spec["language"], spec["device"]

    import torch
    import torchaudio

    if language == "en":
        from chatterbox.tts import ChatterboxTTS as Model
    else:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS as Model

    model = _load_with_retries(lambda: Model.from_pretrained(device))
    for job in spec["jobs"]:
        torch.manual_seed(job["seed"])
        kwargs = {"audio_prompt_path": job["prompt"], "exaggeration": job["exaggeration"], "cfg_weight": job["cfg_weight"]}
        if language != "en":
            kwargs["language_id"] = language
        wav = model.generate(job["text"], **kwargs)
        out = Path(job["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        torchaudio.save(str(out), wav.detach().cpu(), model.sr)
        print(json.dumps({"done": job["out"]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
