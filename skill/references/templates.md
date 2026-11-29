# Scene templates

`scenes` run from `twist` to `source.range[1]`. Each scene has `until` (absolute source seconds, strictly increasing, the last equal to `source.range[1]`) and exactly one of `template`, `media` or `screenshot`. Template `params` must use only the fields listed below; fields without "required" are optional. Brand colour (`product.brand.primary`) and font (`product.brand.font`, a Google Fonts family name such as `Inter`; default in the skeleton is `Montserrat`) apply to every template scene. A missing font fails the render with `font '<name>' did not load`. Subtitles and the hook always use Montserrat.

Unknown params, missing required params and wrong types fail validation with the field path, for example `scenes[1].params missing field 'title'`.

## title

A kicker, a large title and a subtitle. Use right after the twist for the confession.

| Param | Type | Required |
|---|---|---|
| `kicker` | str | no |
| `title` | str | yes |
| `subtitle` | str | no |

```yaml
- until: 8.0
  template: title
  params:
    kicker: Meet Acme Notes
    title: Notes that write themselves
    subtitle: No typing. No tidying.
```

## terminal

A terminal window. `prompt` lines are typed; `out`, `ok` (shown with a check mark) and `dim` lines rise in one after another. The sequence is squeezed to fit the scene.

| Param | Type | Required |
|---|---|---|
| `title` | str | yes |
| `lines` | list | yes |

Each entry of `lines` is a mapping with exactly one key from `prompt`, `out`, `ok`, `dim`, whose value is a string. `lines` must not be empty.

```yaml
- until: 12.0
  template: terminal
  params:
    title: acme
    lines:
      - prompt: acme sync notes/
      - dim: reading 42 notes
      - out: found 3 duplicates
      - ok: all notes tidy
```

## feature-grid

A 2-column grid of cards that pop in.

| Param | Type | Required |
|---|---|---|
| `title` | str | yes |
| `items` | list | yes |

`items` needs 2 to 6 entries. Each is a mapping with string keys `icon` (a short glyph or emoji), `name` and `text`; all three are optional but use at least `name`.

```yaml
- until: 14.0
  template: feature-grid
  params:
    title: What you get
    items:
      - {icon: "✎", name: Auto notes, text: Writes while you talk}
      - {icon: "⌕", name: Search, text: Find any line in a second}
      - {icon: "⇄", name: Sync, text: Every device, always}
      - {icon: "★", name: Free tier, text: No card needed}
```

## steps

Numbered steps that appear one after another along a line.

| Param | Type | Required |
|---|---|---|
| `title` | str | yes |
| `steps` | list | yes |

`steps` must not be empty; each entry is a string. Inside a step, `[[text]]` gets an underline sweep and `COUNT<n>` counts up to the number n.

```yaml
- until: 16.0
  template: steps
  params:
    title: Start in a minute
    steps:
      - Install the [[app]]
      - Open any note
      - Save COUNT3 hours a week
```

## offer

A headline, an optional big price and a call-to-action button.

| Param | Type | Required |
|---|---|---|
| `headline` | str | yes |
| `price` | str | no |
| `cta` | str | yes |

```yaml
- until: 18.0
  template: offer
  params:
    headline: Start free today
    price: $0
    cta: Try Acme Notes
```

## end-card

The last scene: the brand logo when `product.brand.logo` is set (a path inside the project, checked by validation), product name, a typed url, a tagline and a small credit line at the bottom.

| Param | Type | Required |
|---|---|---|
| `name` | str | yes |
| `url` | str | no |
| `tagline` | str | no |
| `credit` | str | no |

Put source attribution in `credit` (required for Creative Commons BY clips, see `legal.md`), for example `Clip: "<Title>" by <Author>, CC BY 3.0`.

```yaml
- until: 20.0
  template: end-card
  params:
    name: Acme Notes
    url: acme.example
    tagline: Try it free.
    credit: 'Clip: "Sample Scene" by Jane Doe, CC BY 3.0'
```

## Scenes without a template

Use one of these in place of `template` (no `params`).

`media`: a path inside the project, relative to its folder. An image (`.png .jpg .jpeg .webp .bmp .gif`) is fitted over a blurred fill and slowly pushed in. A video is fitted over a blurred fill, cut to the scene length; if it is shorter, it freezes on its last frame.

```yaml
- until: 17.0
  media: assets/demo.mp4
```

`screenshot`: a Chrome screenshot of a page. Without `scroll` the 1080×1920 viewport is captured and pushed in. With `scroll: true` a page taller than the frame is captured whole and panned from top to bottom over the scene.

```yaml
- until: 19.0
  screenshot: {url: "https://acme.example", scroll: true}
```
