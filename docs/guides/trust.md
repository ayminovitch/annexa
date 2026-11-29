# Trust page and customer questions

Customers, especially larger ones, now ask suppliers how they use AI and whether they are ready for the EU AI Act. Annexa answers both kinds of request from your register, so what you tell customers matches what you record.

## Publish a trust page

Open **Trust** in the console. A compliance officer or owner can:

1. Tick **Publish the trust page** and choose its address, such as `/trust/acme`.
2. Add an optional headline, a short introduction and a contact address for questions.
3. Under **Systems to show**, tick the systems customers should see and write a public summary for each, in your own words.
4. Click **Save trust page**.

Only systems with an approved classification can be published.

### What the page shows

The page is public, so it shows only what you choose:

- your organisation's name, headline, introduction and contact address;
- how you govern AI: that every system is registered and classified under the EU AI Act, that a named person approves every classification (and that two people are needed, if you turned on four-eyes approval), which version of the rules you track, that decisions are recorded in a signed evidence ledger if any system sends evidence, that people are trained for their role if you track [AI literacy](literacy.md), and that suppliers are asked about their AI;
- for each published system, its name, your public summary, its risk tier, whether you built it or which supplier provides it, and a note that people are told they are dealing with AI when every Article 50 duty that applies is covered.

It never shows internal descriptions, evidence, assessments, open gaps or incidents. Untick **Publish the trust page** to take it offline straight away.

The same content is available as JSON at `/trust/{address}/feed.json` if you want to show it on your own website.

## Answer a customer questionnaire

Security and procurement questionnaires increasingly include a block of AI questions. Under **Answer a customer questionnaire**, paste the questions, one per line, and click **Draft answers**.

Annexa recognises common topics and drafts each answer from your register:

| Topic | Drafted from |
| --- | --- |
| AI inventory | The number of systems in the register, built and bought. |
| Risk classification | Approved classifications by tier, systems in review and the rule pack version. |
| Human oversight | How classifications are approved, and four-eyes approval. |
| Transparency | Your Article 50 answers. |
| Logging and evidence | The audit log and which systems send signed evidence. |
| Suppliers | Bought systems and the questionnaires suppliers answered. |
| Deadlines | Upcoming obligations for your approved systems. |
| AI literacy | Your [training modules](literacy.md) and current coverage. |
| Incidents, data use, governance, security | A starting point, with what you need to add. |

Anything the register can't answer is marked **[Add details]** and highlighted. Read every answer before you send it, then copy answers one by one or download them all as Word or CSV.

If a [language model](../getting-started/language-models.md) is connected, it rewrites the drafts to fit each question more closely, using only the same facts. It is told never to invent certifications, policies, people, numbers or dates. If the model can't be reached, you get the drafts built from the register.

Every draft request is recorded in the audit log. Answers aren't stored.

## Through the API

```bash
curl -X PUT https://annexa.example.com/trust-page \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"expected_version": 0, "enabled": true, "slug": "acme",
       "contact_email": "ai@acme.example",
       "systems": {"8b6f...": "Answers customer questions in our chat."}}'

curl -X POST https://annexa.example.com/trust/answers \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"questions": "Do you keep an inventory of AI systems?\nIs customer data used to train models?"}'
```

`GET /trust-page` returns the current settings and every system that could be published.
