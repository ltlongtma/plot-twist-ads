# Legal and safety checklist

This is a checklist for the agent, not legal advice. State the points that apply in your delivery message (step 7).

## Source clip

- **Creative Commons.** `source.license: creativeCommon` needs no flag on `fetch`. CC-BY (and variants that require attribution) needs credit: put it in the `end-card` `credit` param, e.g. `credit: 'Clip: "<Title>" by <Author>, CC BY 3.0'`. Take title, author and license from `source/metadata.json` (or the clip page). Check the license for extra terms (NonCommercial, NoDerivatives): a promo for a product is commercial use, and re-editing is a derivative.
- **Everything else** (`standard`, which is also what an unknown license becomes, and `user-owned`). The rights to a non-CC clip are the user's responsibility. Ask the user to confirm they may use it for this video. Never run `fetch --i-have-rights` before the user says yes. `project.yaml` must have `source.rights_confirmed: true`, which `fetch --i-have-rights` sets; editing it (or `source.license`) by hand is refused.
- Never commit film clips, reels or outputs to a repo. `source/`, `work/` and `out/` stay local.

## Cloned voices

- Dubbed lines are an AI clone of the on-screen actor's real voice. **Get the actor's consent before publicly using a cloned voice of a real actor.** If you cannot, use `voice: keep` for that speaker or do not publish.
- Never make a cloned voice say something defamatory, deceptive or that implies the actor endorses the product, unless they agreed.
- Chatterbox's Perth watermark is kept on every generated take. Do not strip it, and do not describe the output as undetectable.
- Say in the delivery message that the video contains AI-cloned speech. Some platforms require a label for synthetic media.

## Warning level by channel

Choose it in step 1 and use it in step 7.

| Channel | What to tell the user |
|---|---|
| **internal** (team chat, internal demo, training) | Short note: the clip's rights and the voice clone are fine to show internally if the user confirmed rights; keep it off public channels. The video is not for external sharing. |
| **public** (social, ads, website, press) | Full warning: rights for a non-CC clip are the user's responsibility and public use of copyrighted clips is at their own risk; get the actor's consent before public use of a cloned voice; attribute CC-BY sources in `credit`; label AI-generated speech where the platform asks. Suggest a CC clip, a user-owned clip or `voice: keep` if they cannot get consent. |

## Models

Model weights (Chatterbox, Whisper, the vocal separator) are downloaded at runtime from their publishers and are not part of this repo. Their licenses apply to their use.
