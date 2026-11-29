# Home

**Home** is where each day in Annexa starts. It shows a deck of tasks: everything across the organisation that needs you, one card at a time, with the most urgent on top.

![Home: the deck, today's goal, the road to the next deadline and team momentum](../images/console-home.png)

## The deck

Annexa builds the deck from your records, so there is nothing to keep up to date by hand. A card appears when:

| Card | When |
| --- | --- |
| Add your first AI system | The register is empty |
| Screen a system against the AI Act | A system is still a draft |
| Decide how a system is classified | A screening is waiting for review. Due a week after it was requested |
| Screen a system again | Its AI components changed after approval |
| Answer the Article 50 questions, or close the gaps | A system has no Article 50 answers, or its answers leave duties uncovered. Late since 2 August 2026, when Article 50 started to apply |
| Ask a supplier, chase an answer, review the answers | A bought system has no questionnaire, an unanswered one, open questions, or answers more than a year old |
| Send a system's decisions to the evidence ledger | A system you build has no evidence from the last 30 days |
| A monitoring alert | Post-market monitoring flagged something |
| Report a serious incident | An incident is open. Due on its Article 73 deadline |
| Set up AI literacy, or send people their links | No training modules yet, or people are behind |
| A watched source changed | Regulation watch found a change in the last two weeks |
| Check your systems before a date | An obligation in the rule pack starts to apply within three weeks |

Cards are sorted into late, due this week and later. The tag on each card says which: *Late, 2 days*, *Due Wednesday*, *When you can*.

You only see cards you can act on. Reviews and incident reports go to people who can approve classifications, Article 50 and supplier work to people who can edit systems, and evidence to people who can record it. Auditors see a mostly empty deck, which is expected.

Each card says why it matters and what finishing it does. The number, such as **+8**, is how many points of readiness it adds.

## Act on a card

| Button | Key | What it does |
| --- | --- | --- |
| The main action | E | Opens the page where the work is done. The card leaves the deck once the work is recorded |
| Monday | S | Hides the card from your deck until Monday morning. Only for you |
| Hand over | H | Gives the card to a colleague. It moves to the top of their deck, and you see it under **With teammates**. Recorded in the audit log |
| Checked, or Got it | D | On date reminders and regulation changes. *Checked* records that the organisation reviewed its systems for that date and removes it for everyone; *Got it* hides a change for you |

The keys work anywhere on Home except while you type in a field.

## Today's goal

The ring counts the work you finished today: decisions, incident reports, Article 50 answers, supplier and training actions, new systems and audit packs. Snoozing and handing over don't count. The goal is three a day; an administrator can change it with `HOME_DAILY_GOAL`.

## Road to the next deadline

The dark panel counts down to the next date in the rule pack that applies to your approved systems, and shows four stages:

| Stage | Complete when |
| --- | --- |
| Registered | At least one system is in the register |
| Classified | Every system has an approved classification |
| Evidenced | Readiness reaches 90% |
| Audit-ready | Every system is classified and readiness reaches 90% |

Readiness is the share of readiness checks that pass:

- for each system: its classification is approved, and its Article 50 answers leave no gaps;
- for each system you build: evidence from the last 30 days;
- for each system you buy: the supplier answered every question within the last year;
- for the organisation: everyone assigned AI literacy training is up to date, and no incident report is overdue.

Readiness says how complete your records are in Annexa. It isn't a legal assessment, and a high score doesn't mean every obligation is met.

## Team momentum

The chart shows how much work the team finished in each of the last eight weeks, with this week in yellow, and who did it.
