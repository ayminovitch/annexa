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
