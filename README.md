# plot-twist-ads

Turn a source clip plus a `project.yaml` into a 9:16 "plot twist" promo MP4. The clip is re-subtitled, chosen lines are re-voiced in the actor's own voice, and at the twist the video cuts to a product segment. Ships as a Python CLI and an agent skill.

## Install

```sh
uv tool install "git+https://github.com/ltlongtma/plot-twist-ads"
uv run playwright install chrome      # only if Google Chrome is not already installed
plot-twist-ads doctor --install-tts   # checks dependencies and creates the isolated voice-cloning venv
```

The package is not on PyPI yet, so install it from the GitHub repo. Requires ffmpeg 6 or newer. Vocal separation is an optional extra: `uv tool install "plot-twist-ads[stems] @ git+https://github.com/ltlongtma/plot-twist-ads"`.

## Quick start

```sh
plot-twist-ads init my-promo          # write a project.yaml skeleton
plot-twist-ads search "<what you need>"
plot-twist-ads -p my-promo fetch <url>
plot-twist-ads -p my-promo analyze    # transcript, letterbox box, scene cuts, pitch, contact sheet
plot-twist-ads -p my-promo dub        # re-voice the chosen lines (needs the [stems] extra and doctor --install-tts)
plot-twist-ads -p my-promo render --mix work/mix.wav   # subtitles, hook, product scenes, composite with the dub (leave --mix out for the original audio)
plot-twist-ads -p my-promo build      # everything, cached, with out/report.json
plot-twist-ads doctor                 # check ffmpeg, Chrome, device, stems, TTS
```

## Example

`examples/cc-demo` builds a promo from the Creative Commons Sintel trailer with subtitles only. Its README has the attribution and the commands, and CI renders it on every push and checks the result with `tests/smoke_check.py`.

## Legal and safety

- This repo ships code, templates and a CC-licensed example only: no film clips, no reels, no cloned voices, no company assets.
- You are responsible for holding the rights to any source clip and for the consent of anyone whose voice you clone. Public use of copyrighted clips or of real actors' cloned voices is at your own risk.
- Chatterbox's Perth watermark is kept on every generated take.
- Model weights (Chatterbox, MelBand RoFormer, Whisper) are downloaded at runtime from their publishers; none are bundled here.

## License

MIT
