# CC example: Sintel trailer

A 10 s promo made from the Sintel trailer, with Vietnamese and English subtitles, a hook, a title scene at the twist and an end card. The dub language is `vi`, which Chatterbox cannot speak, so the original audio is kept and no voice cloning runs.

## Attribution

The source clip is the Sintel trailer, "Sintel © Blender Foundation | durian.blender.org", licensed under [Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/). The clip is downloaded at run time and is not stored in this repo. The end card carries the credit line: `Sintel © Blender Foundation · CC BY 3.0 · durian.blender.org`.

Source URL: <https://download.blender.org/durian/trailer/sintel_trailer-480p.mp4>

## Run it

Copy the folder out of the repo, then fetch and build:

```sh
cp -r examples/cc-demo /tmp/demo
plot-twist-ads -p /tmp/demo fetch https://download.blender.org/durian/trailer/sintel_trailer-480p.mp4 --i-have-rights
plot-twist-ads -p /tmp/demo build
```

Outputs are `/tmp/demo/out/video.mp4`, `/tmp/demo/out/report.json` and the contact sheet `/tmp/demo/out/qa.jpg`. CI runs the same steps and then checks the video:

```sh
python tests/smoke_check.py /tmp/demo/out/video.mp4 "$(jq .layout.subs_y /tmp/demo/out/report.json)"
```

The check passes when the video is 10 s, 1080×1920, and the subtitle band shows text at the middle of both cues.

`layout.movie_box` is set by hand because the trailer is letterboxed (854×364 inside 854×480). With `auto` the build would run Whisper and box detection, which this example does not need.
