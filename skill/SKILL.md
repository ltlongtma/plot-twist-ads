---
name: plot-twist-ads
description: Use when making a plot-twist promo video, a 9:16 MP4 where a known film or video clip is re-subtitled, chosen lines are re-voiced in the on-screen actor's own voice, and at the twist the video cuts to a product segment. Covers source search, project.yaml scripting, the plot-twist-ads CLI, the report fix loop and the legal note.
---

# plot-twist-ads

You do the judgment (clip, twist point, script, product scenes). The `plot-twist-ads` CLI does the deterministic, cached work. One project directory per video; `project.yaml` is the only file you edit by hand.

Global flag: `-p DIR` / `--project DIR` selects the project directory (default: current directory). It goes before the command: `plot-twist-ads -p my-promo build`.

References (read when you reach that step):

- `references/script-writing.md`: how to write cues and `say` lines.
- `references/templates.md`: every scene template, its params and a YAML example.
- `references/legal.md`: rights and consent, by channel.

## Before you start

Run `plot-twist-ads doctor`. It checks ffmpeg, Chrome, the compute device (MPS/CUDA/CPU), vocal separation and the voice-cloning venv. Required checks must pass. Dubbing needs two optional installs: the `[stems]` extra for vocal separation (`uv tool install "plot-twist-ads[stems] @ git+https://github.com/ltlongtma/plot-twist-ads"`, or `pip install "plot-twist-ads[stems] @ git+https://github.com/ltlongtma/plot-twist-ads"` inside a venv; the package is not on PyPI) and the voice-cloning venv (`plot-twist-ads doctor --install-tts`, run once; it downloads model weights, so tell the user first). If either doctor check fails and the user wants dubbing, install it. Without them a dubbed build stops with an `error:` line. Dubbing languages: `ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh`. For any other language (for example Vietnamese) set `dub.language` to it anyway: the build gives subtitles only, keeps the original audio, and writes `dub.status: skipped` into the report, and neither install is needed.

## Workflow

Follow the seven steps in order.

### 1. Brief

Ask for what you do not know: product (name, url, pitch, brand colour and font, and a logo file if there is one), audience, **channel** (internal or public: this sets the legal warning level), subtitle languages, target length, tone. Scaffold the project:

```sh
plot-twist-ads init my-promo
```

This writes a commented `my-promo/project.yaml` skeleton. Fill `product`, `layout.hook` (one hook line per subtitle language), `subtitles.languages` (first is the primary line, an optional second is the smaller line) and `dub.language` now.

### 2. Source

The user gave a file or link:

```sh
plot-twist-ads -p my-promo fetch <URL|FILE>
```

Otherwise search:

```sh
plot-twist-ads search "<what the clip should show>" -n 5
```

It prints a JSON array of candidates (Creative Commons first) with link, duration, license, views and uploader. Present 3 to 5 to the user with link, duration, license and why each fits. The user picks one. Then run `fetch` on the chosen URL.

**Rights rule: never run `fetch --i-have-rights` before the user confirms rights for a non-CC clip.** A `creativeCommon` clip needs no flag. For any other license, `fetch` refuses until you pass the flag. Ask the user in plain words ("This clip is copyrighted. Do you have the right to use it for this video?"), wait for an explicit yes, and only then run:

```sh
plot-twist-ads -p my-promo fetch <URL|FILE> --i-have-rights
```

`fetch` writes the clip into `source/` and records `source.file`, `source.origin`, `source.license` and `source.rights_confirmed` in `project.yaml`, overwriting what was there. A local file is recorded as `user-owned`; a URL gets the license YouTube reports. For a clip the user owns, fetch it with the flag after they confirm.

### 3. Analyze

```sh
plot-twist-ads -p my-promo analyze
```

Set `source.range` first (seconds of the clip to use; the analysis covers only this range). `analyze` checks only `source` (file, range, rights): the placeholder cues, `twist` and `scenes` from `init` may sit outside the new range until you write them in steps 4–5. `dub`, `render` and `build` check everything. Outputs:

- `work/analysis.json`: `movie_box`, scene `cuts`, and `segments` with `start`, `end`, `text`, `words` (each `{start, end, text}`), `median_st` (median pitch, semitones relative to 100 Hz), `iqr_st`, `rms`. All times are absolute source seconds.
- `work/contact.jpg`: a labelled contact sheet. Look at it.

Decide:

- **Range** (`source.range`): the part of the clip you need, ending at the twist payoff.
- **Twist** (`twist`): a question beat. The line just before the cut asks where, who or what, and the product segment answers it.
- **Speakers**: group segments by `median_st` (a gap of several semitones usually means a different voice) and confirm in the contact-sheet frames. Declare each in `dub.speakers` (for example `a: {}`, `b: {}`).
- **Letterbox**: leave `layout.movie_box: auto`. If the box in `analysis.json` looks wrong against the contact sheet, set `[x, y, w, h]` in source pixels.

`analyze` never changes `source.range`. Before `build`, `scenes[-1].until` must equal `source.range[1]`.

### 4. Script

Write `cues` (sorted, non-overlapping, inside `source.range`). Each cue has `at: [start, end]`, `text: {<lang>: str}` for every subtitle language, and `voice`: `keep` (original audio) or a mapping `{speaker, say, prompt?}`. `say` is what the cloned voice speaks; `prompt` is the window of the original audio that gets cloned (default `at`). The confession lands on `twist`. Read `references/script-writing.md` before writing; the rules in short:

- 2.5 to 3 syllables per second for `say` in its window.
- Keep original lines that carry the story; rewrite only what needs the product.
- No acronyms or brand spellings in `say`; spell them phonetically.
- Short shouted exclamations clone poorly: use `voice: keep`.

### 5. Product segment

Add `scenes`, contiguous from `twist` to `source.range[1]` (each has `until`). Choose from the templates in `references/templates.md`, fill them from the product README or site, add user media from `assets/` (`media: assets/demo.mp4`) or a screenshot (`screenshot: {url: ..., scroll: true}`). Keep text short: scene text must be readable within the scene's duration. End with an `end-card`.

### 6. Build and fix loop

```sh
plot-twist-ads -p my-promo build
```

`build` runs every stale step (dub if possible, render), then writes `out/video.mp4`, `out/report.json` and `out/qa.jpg` (a contact sheet with one frame per cue midpoint `c<i>` and per scene midpoint `s<i>`). Validation errors print as `error: <message>` with the field path (for example `cues[12].at overlaps cues[13]`); fix the named field and rerun. Rights errors are the exception: ask the user, then re-run `fetch` with `--i-have-rights`. Look at `out/qa.jpg` yourself: check subtitles, hook and scenes are in frame and readable.

You can also run the steps alone: `plot-twist-ads -p my-promo dub` (writes `work/mix.wav`, prints one line per cue) and `plot-twist-ads -p my-promo render --mix work/mix.wav`.

Read `out/report.json`: `dub.status` (`done` or `skipped`, with `reason`), `cues[]` (one entry per dubbed cue with `start`, `tempo`, `overflow_s`, `match`, `heard`, `pitch_delta_st`) and `warnings[]`. **Fix at most 3 rebuild rounds** (edit `project.yaml`, `build` again). Each warning maps to one fix:

| Warning | Meaning | Fix |
|---|---|---|
| `cues[i] overflows by X.XXs` | The take is still longer than the window at 1.3× speed-up and is cut at the next cue. | Shorten `say`, or widen `at` (only into a gap that no other cue uses). |
| `cues[i] misheard: '<heard>'` | Whisper did not recognise the take as `say`. `<heard>` is what it understood. | Rewrite `say` phonetically: spell out acronyms ("W B S"), respell brand and odd names ("Claude" becomes "Clawd"). Compare with `heard`. |
| `cues[i] pitch off by X.X st` | The take is more than 3 semitones away from the cloned speaker's pitch. | Move `prompt` to a calmer or louder window of the same speaker, whichever sits nearer the pitch you need. |
| `error: cues[i].voice.prompt [a, b] has no voiced audio; point prompt at a window where speaker 'x' talks` (dub stops before generating) | The prompt window is silence or b-roll. | Point `prompt` at that speaker's speech (find it in `work/analysis.json` `segments`). |

Other failures: an `error:` line about the TTS worker means run `plot-twist-ads doctor`. After round 3, stop. Report to the user what still warns and what you tried.

### 7. Deliver

Give the user `out/video.mp4` and `out/report.json` summary (duration, remaining warnings). Add the legal note for the channel chosen in step 1 from `references/legal.md`. For CC-BY sources, confirm the attribution is in the `end-card` `credit` param.

## Rules

- Edit only `project.yaml` and `assets/`. Never edit `work/` or `out/`.
- Never put clips, reels or cloned voices in a git repo. `source/`, `work/`, `out/` stay local.
- Never edit `source.license` or `source.rights_confirmed` by hand; only `fetch` sets them.
- Never claim success without reading `out/report.json` and looking at `out/qa.jpg`.
