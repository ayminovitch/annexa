# Your first system

This walk-through takes one AI system from a plain description to a list of dated obligations. It uses the console, so no code is needed. Allow 15 minutes.

The example is a customer support chatbot. Use one of your own systems if you prefer.

## 1. Add the system to the register

On the register page, find **Add a system** and fill in:

Name
:   `Support assistant`

Repository *(optional)*
:   The GitHub repository the system lives in, such as `acme/support-bot`. Drift checks use it to link code changes to this system.

What it does, who uses it and on whom
:   `Chat assistant on our website that answers customers' questions about orders and returns, and hands over to a human agent on request.`

Click **Add to register**. The system starts in the *draft* state.

!!! tip "Write the description for a stranger"
    Screening only knows what you write. Say what the system decides or produces, who uses it, and who is affected. "Ranks applicants" and "suggests wording to a recruiter who decides" lead to different tiers.

## 2. Screen it

On the system page, click **Screen this system**. Annexa proposes:

- a **risk tier**: prohibited, high-risk, high-risk product, general-purpose model, transparency risk or minimal risk;
- **your role**: provider if you built it or sell it under your name, deployer if you use someone else's;
- a **justification** that cites the articles it relied on.

For the chatbot, expect *transparency risk* under Article 50(1). The system moves to *in review* and appears in the **Reviews** tab for compliance officers.

## 3. Approve or correct the proposal

Sign in as a compliance officer or owner. In the **Assessment** section:

1. Check the **Final risk tier** and **Your role**. Change them if the proposal is wrong.
2. Write a **Decision note**. It goes in the audit log, so say why.
3. Click **Approve**.

If your organisation turned on four-eyes approval (`REQUIRE_FOUR_EYES_APPROVAL=true`), the person who requested the screening can't approve it.

For an Annex III high-risk system, you can also claim the Article 6(3) exception here with a rationale. Annexa refuses it when the system profiles people, and adds the documentation and registration duty that comes with it.

## 4. Read the obligations

Once approved, the **Obligations** section lists each duty that applies, the article, the date it starts and a link to the text on EUR-Lex. The register's heading now shows your next deadline.

The duties come from a versioned rule pack. When a new pack changes the rules, systems decided under the old one appear in the review queue again.

## 5. Answer the Article 50 questions

The chatbot talks to people, so open **Transparency under Article 50** and click **Answer the questions**. Tick what is true, paste the message people see first, and save. Annexa then:

- marks each Article 50 duty as covered, action needed, exception claimed or not applicable;
- gives you disclosure wording in English, French, German or Spanish;
- lets you check your chatbot's opening message and inspect generated files.

The [Article 50 guide](../guides/article-50.md) explains each question.

## 6. Download the documents

Under **Documents**, download the drafts in Word, PDF or Markdown. Each draft is built from what you recorded and lists its gaps at the top instead of filling them with boilerplate. Treat them as a starting point for your counsel, not a finished filing.

## What next

- Invite your team from **Settings**. See [roles and permissions](../reference/roles.md).
- Ask an engineer to [send runtime evidence](../guides/engineers.md) and add [drift checks to CI](../ci-integration.md).
- Read the [compliance officer's guide](../guides/compliance-officers.md) for the weekly routine.
