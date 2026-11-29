# AI literacy

Article 4 of the AI Act asks every provider and deployer to take measures so that their staff, and others who operate AI systems for them, understand AI well enough for their role. It has applied since 2 February 2025, whatever the risk tier of your systems. The Digital Omnibus softened the wording from "ensure" to "take measures to support", but you still need to show what you did.

Most people who use AI at work will never have an Annexa account, so Annexa tracks them separately: you list the people, assign training by group, and each person confirms their training through a personal link.

## Set up the training

Open **AI literacy** in the console. Owners, admins and compliance officers can manage it; everyone else can see it.

Click **Add starter modules** to begin with three short modules written for this purpose:

| Module | For |
| --- | --- |
| AI and the EU AI Act: the basics | Everyone |
| Using AI tools at work | Everyone |
| Overseeing high-risk AI | The *Compliance*, *Engineering* and *HR* groups |

Open a module to edit it. You can also **Add a module** of your own, with text written in Annexa, a link to material in your learning platform, or both.

Groups
:   A module with groups applies only to people in those groups. A module without groups applies to everyone.

Renew every
:   How long a completion stays valid: 6, 12 or 24 months, or never.

Ask everyone to complete it again
:   Tick this when you change a module enough that earlier completions no longer count.

Assigned
:   Untick to archive a module without losing its records.

## Add the people

Under **People**, paste one person per line as *name, e-mail, group*, straight from a spreadsheet. A header row is ignored. People whose e-mail address is already listed are updated, not duplicated.

Deactivate people who leave. Their records stay, and their link stops working.

## Send the links

Each person reads their modules and confirms them through a personal link, without an account:

- **Create link** next to a person shows their link once, ready to copy into a message.
- **Download links for everyone** gives you a CSV of names, e-mail addresses, groups and links for a mail merge.

A new link replaces the previous one for that person. On their page, people see what they need to do, read each module, tick **I have read and understood this module** and click **Mark as done**.

## Record training done elsewhere

If someone took equivalent training in another system or in person, use **Record training done elsewhere** with the date and a note about the evidence, such as where the certificate is kept.

## Show your coverage

**Coverage** shows the share of people who are up to date with all their training, and progress per module. **Download every completion as CSV** gives you the full record for an auditor or regulator. Every completion is also in the organisation export and the audit log.

Your literacy records also feed:

- the **AI literacy** topic when you [draft answers to a customer questionnaire](trust.md#answer-a-customer-questionnaire), with your current coverage;
- your [trust page](trust.md), which says that people who work with AI are trained for their role.

## Through the API

```bash
curl -X POST https://annexa.example.com/literacy/modules/starter -H "Authorization: Bearer $TOKEN"

curl -X POST https://annexa.example.com/literacy/people/import \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"people": "Sam Lee, sam@acme.example, HR\nAna Ruiz, ana@acme.example, Sales"}'

curl -X POST https://annexa.example.com/literacy/links \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}'
```

`GET /literacy` returns modules, coverage and each person's status. `GET /literacy/completions.csv` returns every completion.
