# Writing the script

A plot-twist promo is a short scene from a known clip where the character appears to confess the product. You write `cues` in `project.yaml`: what is on screen as subtitles (`text`) and what the voice says (`voice`).

## Structure

1. The scene sets up a question. The original lines build tension.
2. The **twist lands on a question beat**: the last line before `twist` asks where, who or what ("Where did you hide it?", "Who told you?", "What is it?"). The cut to the product segment answers.
3. The product segment is the confession: a title, the feature, the offer, the end-card.

Choose `twist` right after the question line ends.

## Keep, rewrite, add

- **Keep** original lines that carry the story: set `voice: keep` and put the original line in `text`. They sound best and cost nothing.
- **Rewrite** only lines that must change to set up the product. Use `voice: {speaker, say, prompt}`.
- Rewrite as few lines as the story allows; every cloned line is a place where the voice can drift.
- `text` is the subtitle. Make it equal to `say`, or the readable form of it when `say` is spelled phonetically. The dub check matches the take against `say` first.

## Timing: 2.5 to 3 syllables per second

A `say` line fits its window `at` when it has about 2.5 to 3 syllables for each second of the window.

| Window | Syllables |
|---|---|
| 1.0 s | 3 |
| 2.0 s | 5 to 6 |
| 3.0 s | 8 to 9 |

Count syllables aloud, not words. If you are close to the limit, shorten the line instead of widening the window; the dub speeds a take up to 1.3×, and fast takes sound hurried. A longer take is cut at the next cue and the report says `overflows by`.

Cues before `twist` start at the actor's voice onset. Do not leave the window much longer than the voiced part of the original line.

## Avoid what the voice mangles

- **No acronyms in `say`.** Spell them letter by letter: "W B S" not "WBS".
- **Respell brand and unusual names phonetically**: "Claude" as "Clawd". Keep the correct spelling in `text` (the subtitle).
- Write numbers and symbols as words: "twenty four seven", "percent".
- Avoid long strings of consonants, rare words and hyphenated compounds.
- Use plain punctuation. A comma gives a pause; an exclamation mark raises energy and pitch.
- Check the language: the cloned voice speaks `dub.language`. Chatterbox dubs `ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh`. Anything else (for example Vietnamese) gets subtitles only with the original audio.

## Voice choice

- Each speaker is a different voice. Assign speakers by pitch (`median_st` in `work/analysis.json`) and the contact sheet frames.
- `prompt` is the audio that gets cloned. Default is `at`. Point it at a clean, normal-volume stretch of that speaker with no music or other voices.
- **Short shouted exclamations clone poorly** ("No!", "Stop!"). Keep the original audio (`voice: keep`) or rewrite them as a normal-volume line.
- A speaker who barely talks has little to clone. Use `voice: keep` for that speaker.
- Never point `prompt` at b-roll, silence or music. Dub stops with `has no voiced audio`.

## Example

Neutral placeholder product "Acme Notes":

```yaml
cues:
  - at: [1.0, 2.6]
    text: {en: "Where were you last night?"}
    voice: keep
  - at: [3.0, 5.4]
    text: {en: "I was writing it all down."}
    voice:
      speaker: a
      say: I was writing it all down.
      prompt: [3.0, 5.4]
  - at: [5.6, 7.2]
    text: {en: "Writing what?"}
    voice: keep
twist: 7.4
```

Line 2: "I was writing it all down." has 7 syllables in 2.4 s, about 2.9 per second: it fits. A 10-syllable line in the same window would not.
