# For compliance officers

Everything in this guide happens in the web console. You don't need to write code or use a terminal.

Your account needs the `compliance_officer` or `owner` role to approve classifications. See [roles and permissions](../reference/roles.md).

Each time you sign in, you land on [Home](home.md): a deck of the tasks that need you, most urgent first. Most of this guide is what those cards lead to.

## Build the register

Start with a list of every AI system your organisation builds, buys or uses. Include tools bought from vendors and features inside larger products, such as a CV-ranking module in your HR software.

For each one, use **Add a system** under **Systems**. Write the description for someone who has never seen the system:

- What does it decide, recommend or produce?
- Who uses it, and who is affected by it?
- Does a person check its output before anything happens?

For tools you buy, start from the catalogue under **Bought a tool? Start from a common one**, then ask the supplier for the information you need as a deployer. See [AI you buy](suppliers.md).

Engineers can find systems you missed with the code scanner. Ask them to add [drift checks](../ci-integration.md) to your repositories.

## Review screenings

Open **Systems → Reviews**. It lists systems waiting for a decision, and approved systems decided under an older rule pack.

For each system:

1. Read the proposed tier, role and justification. Check that the justification matches the description and cites the right article.
2. Correct the **Final risk tier** or **Your role** if needed. When in doubt, choose the stricter tier and note what's missing.
3. Write a **Decision note** that explains your reasoning to an auditor reading it in two years.
4. Click **Approve**, or **Reject** to send the system back to draft for a better description.

If your organisation connected a Slack app, review requests also arrive in Slack with **Approve as proposed** and **Send back** buttons. Both ask for the decision note. Corrections to the tier or role still happen here. See [Approve from Slack](notifications.md#approve-from-slack).

!!! note "Article 6(3)"
    An Annex III system can be classified below high-risk when it only performs a narrow procedural or preparatory task. Annexa asks for a rationale, refuses the exception when the system profiles people, and adds the duty to document the assessment and register the system.

## Plan around deadlines

The register's heading shows your next deadline across all approved systems. Each system's **Obligations** section lists every duty with its article, start date and EUR-Lex link.

Duties start on fixed dates, listed in [the AI Act in brief](../concepts/ai-act-basics.md#when-duties-start). Work backwards from them: conformity assessment and documentation for a high-risk system take months.

## Cover Article 50

Article 50 has applied since 2 August 2026. For every system that talks to people or generates content, open **Transparency under Article 50** and answer the questions. The [Article 50 guide](article-50.md) walks through them.

## Handle serious incidents

When a high-risk system may have caused a serious incident, open the system and use **Serious incidents**:

1. Describe what happened and choose the severity.
2. Enter when it happened and when you became aware of it. The reporting clock runs from awareness.
3. Click **Open incident**.

Annexa computes the deadline: 15 days, 10 after a death, 2 for critical infrastructure or a widespread infringement. **Incidents** lists them all with their deadlines, and your operators can alert on overdue ones. Mark an incident reported when you have filed it with the market surveillance authority, and close it when it's resolved.

## Produce documents

Each system page offers drafts of:

- the Annex IV technical documentation;
- the Article 27 fundamental rights impact assessment;
- the Article 50 transparency notice;
- the Annex VIII registration data, as Word or JSON.

Download them in Word to edit, PDF to share, or Markdown to keep in a repository. Every draft lists its gaps at the top. Fill them in with the system's owners and have counsel review the result.

When an auditor, a customer or a market surveillance authority asks for evidence, send an **audit pack** from the system page: one signed zip with the drafts, every decision, the monitoring report, incidents and the evidence ledger. The recipient can check it without an account. See [Get an audit pack](auditors.md#get-an-audit-pack).

## Train the people who use AI

Article 4 applies to every organisation that uses AI. Under **AI literacy**, add the starter modules, paste the list of people with their groups, and send each person their link. See [AI literacy](literacy.md).

## Answer customers

When a customer asks how you use AI, send them your [trust page](trust.md), or paste the AI questions from their questionnaire under **Trust** to draft answers from the register.

## Ask the Act

If your administrator has connected a language model and loaded the regulation, **Ask the Act** answers questions about the AI Act and cites the articles it used. Check the citations before you rely on an answer.

## Reuse the work for other frameworks

If your organisation follows ISO/IEC 42001, the NIST AI RMF or the GDPR, open **Frameworks** to see which controls your Annexa records already support, and download a CSV to start your Statement of Applicability. See [ISO 42001, NIST AI RMF and GDPR](frameworks.md).

## Keep up with the rules

Annexa checks the AI Act's official sources every day and puts a card on Home when one changes. Subscribe to `regulation.changed` to hear about it in Slack, Teams or by e-mail. See [Regulation watch](regulation-watch.md).

## A weekly routine

- [ ] Clear your deck on **Home**. It covers reviews, incidents, supplier answers, training and alerts.
- [ ] Clear the **Reviews** tab.
- [ ] Check **Incidents** for anything open or close to its deadline.
- [ ] Check **Suppliers** for missing answers and reviews that are due.
- [ ] Check **AI literacy** for people with training to do, and add new joiners.
- [ ] Read any **Post-market monitoring** alerts on high-risk systems, and record what you found.
- [ ] Look for systems in the *stale* state: their code changed since approval.
- [ ] Skim the **Audit log** for unexpected changes.
