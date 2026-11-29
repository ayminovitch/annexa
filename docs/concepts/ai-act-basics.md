# The AI Act in brief

The EU AI Act, Regulation (EU) 2024/1689, sets rules for AI systems according to the risk they pose. The Digital Omnibus on AI, Regulation (EU) 2026/1744, amended it in 2026 and moved several dates. This page covers the terms you'll meet in Annexa. It is a summary, not legal advice.

## Does it apply to you?

Usually yes, if you build or use an AI system and it is placed on the EU market, used in the EU, or its output is used in the EU. That includes companies based outside the EU.

There are exclusions, such as purely personal use, military and national security, and scientific research before a system is placed on the market.

## Your role

The Act gives different duties to different parties. Annexa records one role per system.

Provider
:   You develop the system, or have it developed, and place it on the market or put it into service under your own name. Most duties fall here.

Deployer
:   You use a system under your authority in a professional capacity. A bank that buys a credit-scoring tool is its deployer.

Importer and distributor
:   You bring a system from outside the EU to the market, or make it available further down the supply chain.

The same organisation can be the provider of one system and the deployer of another. Changing a bought system substantially, or rebranding it, can make you its provider.

## Risk tiers

<span class="tier tier-prohibited">Prohibited</span> **Article 5.** Practices banned outright: social scoring, manipulation and exploiting vulnerabilities, predicting crime from profiling, untargeted scraping of face images, emotion recognition at work or in education, biometric categorisation by sensitive traits, and real-time remote biometric identification in public for law enforcement, with narrow exceptions. The Omnibus adds generating non-consensual intimate imagery and child sexual abuse material.

<span class="tier tier-high">High-risk</span> **Article 6(2) and Annex III.** Systems used in sensitive areas: biometrics, critical infrastructure, education, employment, access to essential services such as credit and insurance, law enforcement, migration and border control, and justice and democratic processes. Article 6(3) lets a system escape this tier when it only does a narrow procedural or preparatory task, but never when it profiles people.

<span class="tier tier-product">High-risk product</span> **Article 6(1) and Annex I.** AI that is a safety component of a product already covered by EU product law, such as machinery, toys, medical devices, vehicles, lifts and radio equipment.

<span class="tier tier-gpai">General-purpose model</span> **Articles 51 to 55.** Models that others build on, such as large language models offered through an API or as open weights. Duties fall on the model's provider.

<span class="tier tier-transparency">Transparency risk</span> **Article 50.** Systems that talk to people, generate synthetic content, produce deepfakes, or recognise emotions or biometric categories outside the prohibited cases. People must be told. See the [Article 50 guide](../guides/article-50.md).

<span class="tier tier-minimal">Minimal risk</span> Everything else, such as spam filters or demand forecasts. No specific duties beyond AI literacy, though voluntary codes are encouraged.

A system can carry more than one set of duties. A high-risk chatbot that screens job applicants must also tell candidates they are talking to an AI.

## When duties start

These are the dates in Annexa's rule pack `2026.3.0`. They follow the Act as amended by the Omnibus.

| From | What applies |
| --- | --- |
| 2 February 2025 | Article 5 prohibitions. Article 4 AI literacy for staff. |
| 2 August 2025 | Duties for general-purpose model providers. Models already on the market have until 2 August 2027. |
| 2 August 2026 | Article 50 transparency duties. |
| 2 December 2026 | New prohibitions on generating non-consensual intimate imagery and child sexual abuse material. |
| 2 December 2027 | High-risk duties for Annex III systems: risk management, data governance, documentation, logging, human oversight, quality management, conformity assessment, registration, post-market monitoring, deployer duties, fundamental rights impact assessments and serious incident reporting. |
| 2 August 2028 | High-risk duties for AI in Annex I products. |

The rule pack links each obligation to its article on EUR-Lex. When the rules change, Annexa ships a new pack and flags systems decided under the old one.

## Key documents

Annex IV technical documentation
:   What a high-risk provider must document about the system, its data, its testing and its risk management.

Fundamental rights impact assessment (FRIA)
:   Article 27. Certain deployers of high-risk systems, such as public bodies and providers of credit or insurance, must assess the effect on people's rights before first use.

Annex VIII registration
:   The data a high-risk system must have in the EU database before it is placed on the market.

Serious incident report
:   Article 73. Providers of high-risk systems must report serious incidents within 15 days of becoming aware, 10 days after a death, and 2 days for critical infrastructure or widespread infringements.

## Penalties

Fines reach 35 million euros or 7% of worldwide annual turnover for prohibited practices, and 15 million euros or 3% for most other breaches, with lower caps for small companies.
