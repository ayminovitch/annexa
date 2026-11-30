---
hide:
  - navigation
---

# Annexa

Annexa keeps a register of the AI systems your organisation builds or uses, tells you which EU AI Act duties apply to each one and when, and keeps the evidence that you met them.

It is open source under Apache 2.0, and you run it on your own infrastructure.

[Try the live demo](https://annexa-nc1l.onrender.com/console/login) and click *Explore the demo* to step into a sample organisation as its compliance officer and try everything; it resets every night. The first visit can take up to a minute while the free server wakes up. For a 50-second tour, [watch the video on GitHub](https://github.com/ayminovitch/annexa#readme).

![The Annexa console showing a register of AI systems](images/console-register.png)

## Who it is for

Any organisation that builds or uses AI systems and has customers, users or staff in the European Union. The AI Act also covers companies outside the EU when their system, or its output, is used inside it.

- **Compliance officers and DPOs** keep the register, approve classifications, track deadlines and incidents, and download the documents, all from the web console. [Start here](guides/compliance-officers.md).
- **Engineers** send runtime evidence through the API or SDK, scan code for AI components in CI, and get told when a change needs a new review. [Start here](guides/engineers.md).
- **Auditors** read the register, the audit log and a signed evidence ledger they can verify without trusting the database. [Start here](guides/auditors.md).

## What it does

| | |
| --- | --- |
| **Register and screening** | Describe a system in plain words. Annexa proposes a risk tier and your role, and a person approves or overrides it. |
| **Obligations and deadlines** | A versioned rule pack maps each approved system to the articles that apply and the date each one starts. |
| **AI you buy** | A catalogue of common AI tools to add in one click, and a questionnaire suppliers answer through a link, with the questions each risk tier needs and yearly reviews. |
| **AI literacy** | Article 4 training by group, with starter modules, personal links people confirm without an account, renewals and a record of every completion. |
| **Trust page** | A public page that shows customers which AI systems you use and how you govern them, and draft answers to the AI questions in customers' due-diligence questionnaires. |
| **Article 50 transparency** | A questionnaire per system, ready-to-use disclosure wording in four languages, a chatbot disclosure checker, an inspector for AI markings in generated files, a tool that adds IPTC and signed C2PA markings, and an `<ai-disclosure>` web component for your product. |
| **Documents** | Drafts of the Annex IV technical documentation, the Article 27 FRIA, the Article 50 notice and the Annex VIII registration data, in Word, PDF or Markdown. |
| **Evidence ledger** | A hash-chained, append-only record of runtime decisions, signed every hour with Ed25519. |
| **Notifications and tickets** | Slack, Teams, e-mail and webhooks, or issues in GitHub, Jira and Linear, for the events you choose. Approve classifications from Slack. |
| **Home** | A deck of the tasks that need you, most urgent first, with keyboard shortcuts, a daily goal, the road to your next deadline and the team's momentum. |
| **Regulation watch** | A daily check of EUR-Lex, the AI Act Service Desk, the Commission and CEN-CENELEC, with the changed lines and a notification. |
| **Other frameworks** | Your records mapped to ISO/IEC 42001 Annex A, the NIST AI RMF and the GDPR, with live statuses and a CSV to start a Statement of Applicability. |
| **Audit pack** | One signed zip per system with every decision, document, report and evidence entry, which anyone can check with `sha256sum` and `openssl`. |
| **Post-market monitoring** | Evidence from OpenTelemetry traces, weekly reports, and alerts when overrides rise, outcomes shift, responses slow, evidence stops or one group fares worse than another. |
| **Drift detection** | A GitHub Action finds AI libraries and models in your code and sends systems back to review when they change. |
| **Serious incidents** | Article 73 reporting clocks computed from when you became aware. |

## Where to start

1. [Run it locally](getting-started/quickstart.md) with Docker and a sample organisation, in about five minutes.
2. [Add your first system](getting-started/first-system.md) and follow it from description to obligations.
3. Read [the AI Act in brief](concepts/ai-act-basics.md) if the terms *provider*, *deployer* or *high-risk* are new.

!!! warning "Annexa is not legal advice"
    Annexa organises and documents your compliance work. Its classifications are proposals a person approves, and its rule pack is illustrative. Have qualified counsel review your obligations before you rely on them.
