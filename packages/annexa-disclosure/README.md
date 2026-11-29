# @annexa/ai-disclosure

A dependency-free `<ai-disclosure>` web component that shows EU AI Act Article 50 notices in chat widgets and beside generated content. The wording matches the notices Annexa generates, in English, French, German and Spanish.

## Use it

Load the script from your Annexa server, or copy `ai-disclosure.js` into your app:

```html
<script src="https://annexa.example.com/static/ai-disclosure.js" defer></script>
```

Then place the element where the notice belongs:

```html
<ai-disclosure variant="first-message" system="Ava" org="Acme Bank"></ai-disclosure>
<ai-disclosure variant="label"></ai-disclosure>
<ai-disclosure variant="banner" org="Acme Bank" lang="de"></ai-disclosure>
<ai-disclosure variant="content" media="video"></ai-disclosure>
<ai-disclosure variant="article" org="Acme News"></ai-disclosure>
```

| Variant | Where | Duty |
| --- | --- | --- |
| `first-message` | The assistant's opening message | Article 50(1) |
| `label` | A badge next to the assistant's name (default) | Article 50(1) |
| `banner` | A visible label beside generated content | Article 50(2) |
| `content` | On or next to a deepfake; `media` is `image`, `audio` or `video` | Article 50(4) |
| `article` | AI-generated text published to inform the public | Article 50(4) |

| Attribute | Meaning |
| --- | --- |
| `system` | The assistant's name. |
| `org` | Your organisation's name. |
| `lang` | `en`, `fr`, `de` or `es`. Region codes such as `fr-BE` work. Defaults to the page's `<html lang>`, then English. |
| `media` | For `content`: `image`, `audio` or `video`. |

The element updates when attributes change. The first message renders with `role="status"`, the others with `role="note"`. Names are always inserted as text.

## Style it

| Custom property | Default |
| --- | --- |
| `--ai-disclosure-background` | light blue for `label`, light grey otherwise |
| `--ai-disclosure-color` | inherited, dark blue for `label` |
| `--ai-disclosure-accent` | `#3355cc` |
| `--ai-disclosure-radius` | `999px` for `label`, `6px` otherwise |
| `--ai-disclosure-padding` | `.5em .75em` |
| `--ai-disclosure-label-size` | `.75em` |

The `box` and `text` parts can be styled with `ai-disclosure::part(box)`.

## Use the wording without the element

```js
const { disclosureText } = require("@annexa/ai-disclosure");

disclosureText({ variant: "first-message", system: "Ava", org: "Acme Bank", lang: "fr" });
```

In a browser without a bundler, the same function is on `window.AnnexaDisclosure`.

## Test

```bash
npm test
```

Have counsel review the final wording for your product. Showing a notice is one part of Article 50; the [Article 50 guide](https://ayminovitch.github.io/annexa/guides/article-50/) covers the rest.
