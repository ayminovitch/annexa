# Article 50 transparency

Article 50 of the AI Act has applied since 2 August 2026. It doesn't depend on a system being high-risk: a simple support chatbot or an image generator is covered. Its message is simple: people must know when they're dealing with AI or AI-made content.

Annexa turns the article into a short questionnaire per system, tells you which duties are covered and which need work, and gives you the wording and checks to close the gaps.

## The duties

| Paragraph | Who | Duty | Exception |
| --- | --- | --- | --- |
| 50(1) | Provider | Design systems that interact with people so they are told they are dealing with an AI. | When it's obvious to a reasonably well-informed person from the context. |
| 50(2) | Provider | Mark synthetic audio, image, video and text in a machine-readable, detectable way. | Assistive editing that doesn't substantially change the input. |
| 50(3) | Deployer | Inform people exposed to emotion recognition or biometric categorisation. | Uses permitted by law to detect or investigate crime. |
| 50(4) | Deployer | Disclose deepfakes: generated or manipulated images, audio or video of real people, places or events. | A lighter disclosure for evidently artistic, satirical or fictional work. |
| 50(4) | Deployer | Disclose AI-generated text published to inform the public on matters of public interest. | Human review where someone holds editorial responsibility. |
| 50(5) | Both | Give the information clearly, at the latest at first interaction or exposure, in an accessible format. | |

Emotion recognition at work or in education is not an Article 50 matter: it is prohibited under Article 5.

## Fill in the questionnaire

Open a system and click **Answer the questions** under *Transparency under Article 50*. The questions follow the table above.

People interact with it directly
:   Tick it for chatbots, voice agents, phone bots and assistants inside apps. Paste the exact text or greeting people get first. Only claim that the AI interaction is obvious if you can explain why in a sentence a regulator would accept; Annexa asks for that explanation, and counsel should confirm it.

It generates content
:   Pick the kinds of content and how outputs are marked. *Not marked* is a gap unless the system only does assistive editing.

You deploy it on people
:   Emotion recognition, biometric categorisation, deepfakes and public-interest text.

Accessibility
:   Confirm that notices work with screen readers and are spoken in voice interfaces.

Click **Save answers**. Each duty then shows as **Covered**, **Action needed**, **Exception claimed** or **Does not apply**, with what to do next. The system page shows how many duties still need action.

Answers are versioned. If a colleague saved while you were editing, Annexa refuses your save instead of overwriting theirs; reload and apply your change again. Every save goes in the audit log.

## Use the ready-made wording

Under **Ready-to-use wording**, Annexa writes notices for the duties that apply, with your system and organisation names filled in:

- the first message of a chat, a label next to the assistant's name, and a voice greeting;
- a visible label for generated content and for deepfakes;
- a note for AI-generated articles;
- a sign or screen notice for emotion recognition.

Switch the language between English, French, German and Spanish. Adapt the tone to your product, and have counsel review the final text.

## Check your chatbot's opening message

Paste the first thing your assistant says into **Opening message** and click **Check wording**. It fails when:

- nothing in the text says the user is talking to an AI, a bot or a virtual assistant;
- the text claims the speaker is human;
- the AI mention comes after the first 280 characters.

It recognises English, French, German, Spanish, Italian and Dutch terms. Passing means the wording is clear, not that the disclosure is shown at the right moment; check that in the product.

The same check is available to tests and CI at `POST /transparency/check-disclosure`.

## Inspect a generated file

Upload an image, audio or video file your system produced under **Generated file**. Annexa looks for:

- a **C2PA manifest**, the content credentials standard used by major camera makers, editing tools and image generators;
- an **IPTC digital source type** marking it as created by a trained algorithm, which many tools write into metadata.

Files up to 25 MB are checked in memory and not stored. Invisible watermarks can't be detected this way; use your watermark vendor's detector for those.

Many pipelines strip metadata when they resize or recompress images. Inspect files at the point users receive them, not only straight from the model.

## Mark a generated file

Article 50(2) asks providers to mark generated images, audio and video in a machine-readable way. Upload a file under **Mark a generated file**, say whether it was made entirely by AI or is a real photo or recording edited with AI, and download the marked copy.

Annexa writes two kinds of marking:

| Marking | Formats | Needs |
| --- | --- | --- |
| IPTC digital source type in XMP metadata | JPEG, PNG | Nothing; always on |
| Signed C2PA content credentials | JPEG, PNG, WebP, MP4, WAV, MP3 and more | A signing certificate |

The pixels are not touched. The file is processed in memory and not stored. The response carries an `X-Annexa-Marking` header listing what was added, for example `iptc,c2pa`.

### Turn on C2PA signing

C2PA credentials are signed with an X.509 certificate. Set `C2PA_SIGNING_CERT` to the certificate chain and `C2PA_SIGNING_KEY` to its private key, either as PEM text or as file paths. See [Configuration](../reference/configuration.md#content-credentials).

To try it out, create a self-issued pair:

```bash
annexa-admin c2pa-test-certificate --organisation "Acme" --directory ./secrets
```

Files signed with a self-issued certificate pass integrity checks, but verifiers such as [Content Credentials](https://contentcredentials.org/verify) show the signer as untrusted. For production, buy a certificate from a certificate authority on the C2PA trust list.

### Mark files from your pipeline

Mark each file as it is produced, after any resizing or compression, so the marking survives to the user:

```bash
curl -X POST https://annexa.example.com/transparency/mark-media \
  -H "Authorization: Bearer $ANNEXA_API_KEY" \
  -F file=@output.png -F source=trainedAlgorithmicMedia -F system_id=$SYSTEM_ID \
  -o output-marked.png
```

Use `source=compositeWithTrainedAlgorithmicMedia` for real media edited with AI. The key needs the `evidence:write` permission. With the Python SDK:

```python
marked = await annexa.mark_media(image_bytes, filename="output.png", system_id=system_id)
```

Formats Annexa can't mark return `415` with an explanation.

## Show the notice in your product

`<ai-disclosure>` is a small web component that renders the same wording as **Ready-to-use wording**, in English, French, German or Spanish. It has no dependencies and works in any framework.

```html
<script src="https://annexa.example.com/static/ai-disclosure.js" defer></script>

<ai-disclosure variant="label"></ai-disclosure>
<ai-disclosure variant="first-message" system="Ava" org="Acme Bank" lang="fr"></ai-disclosure>
<ai-disclosure variant="banner" org="Acme Bank"></ai-disclosure>
<ai-disclosure variant="content" media="video"></ai-disclosure>
```

| Variant | Use it for | Duty |
| --- | --- | --- |
| `first-message` | The assistant's opening message in a chat | Article 50(1) |
| `label` | A small badge next to the assistant's name | Article 50(1) |
| `banner` | A visible label beside generated content | Article 50(2) |
| `content` | A label on or next to a deepfake; set `media` to `image`, `audio` or `video` | Article 50(4) |
| `article` | A note on AI-generated text published to inform the public | Article 50(4) |

Without `lang`, the component follows the page's `<html lang>` and falls back to English. Style it with CSS custom properties such as `--ai-disclosure-background`, `--ai-disclosure-color`, `--ai-disclosure-accent` and `--ai-disclosure-radius`, or with the `box` and `text` parts. Text is always inserted as text, never as markup.

To build the wording yourself, for example in a server-rendered chat or a voice bot, install the package and call `disclosureText`:

```js
const { disclosureText } = require("@annexa/ai-disclosure");
disclosureText({ variant: "first-message", system: "Ava", org: "Acme Bank", lang: "de" });
```

## Through the API

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/systems/$SYSTEM_ID/transparency

curl -X PUT https://annexa.example.com/systems/$SYSTEM_ID/transparency \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
        "expected_version": 0,
        "answers": {
          "interacts_with_people": true,
          "disclosed_at_first_interaction": true,
          "disclosure_text": "Hi, I am Ava, an AI assistant for Acme.",
          "accessible_format": true
        }
      }'

curl -H "Authorization: Bearer $TOKEN" \
  "https://annexa.example.com/systems/$SYSTEM_ID/transparency/notices?language=de"
```

A `PUT` with an out-of-date `expected_version` returns `409`. Answers you leave out are reset to their defaults, so send the full set.
