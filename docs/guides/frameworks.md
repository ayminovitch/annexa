# ISO 42001, NIST AI RMF and GDPR

Most of what you record for the AI Act also counts towards other frameworks. **Frameworks** in the console maps your Annexa records to:

- the 38 Annex A controls of **ISO/IEC 42001:2023**, the AI management system standard;
- the 19 categories of the **NIST AI Risk Management Framework 1.0**;
- the **GDPR** articles that meet the AI Act most often: 5(2), 13 and 14, 22, 25, 28, 30, 32, 33 and 34, and 35.

Each control shows how Annexa helps, which AI Act articles it relates to, and what your records show today.

## What the statuses mean

| Status | Meaning |
| --- | --- |
| Evidenced | Annexa holds the records this control asks for, and they're complete. |
| Partly evidenced | Annexa holds some of the records, or the control asks for more than Annexa can cover. |
| Gap | Annexa can evidence this control, but your records don't yet. The line under the control says what's missing. |
| Not applicable | The records it depends on don't apply to you, for example supplier controls when you buy no AI. |
| Outside Annexa | Annexa doesn't hold anything for this control, such as data quality or computing resources. |

A control takes the weakest status of the records it depends on. Some controls are marked as ones Annexa can only partly cover, such as GDPR breach notification, which has its own 72-hour deadline. Those never show as fully evidenced.

The statuses come from the same facts as the trust page and questionnaire answers:

| Record | Evidenced when |
| --- | --- |
| AI register | At least one system is registered |
| Approved classifications | Every system has an approved classification |
| Named approvals | Four-eyes approval is on |
| Document drafts | Always partly evidenced: drafts need finishing |
| Article 50 answers | Every system is assessed, with no gaps |
| Supplier questionnaires | Every bought system's supplier answered every question |
| AI literacy training | Everyone assigned a module is up to date |
| Runtime evidence | Every system you build sent evidence in the last 30 days |
| Incident handling | No serious incident report is overdue |
| Audit log | Always |
| Trust page | The trust page is published |

## Start a Statement of Applicability

ISO/IEC 42001 asks you to record which Annex A controls apply, and why, in a Statement of Applicability. **Download CSV** gives one row per control with its status, how Annexa helps, the evidence it holds and the related AI Act articles, plus empty columns for applicability, justification and owner.

The control titles are references only. The control text is in the standard itself, which you need for certification.

!!! note
    Annexa's records support a control; they don't certify it. A certification body audits your whole management system, including policies and processes that live outside Annexa.

## Through the API

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/frameworks

curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/frameworks/iso-42001

curl -H "Authorization: Bearer $TOKEN" -o soa.csv \
  "https://annexa.example.com/frameworks/iso-42001?format=csv"
```

The keys are `iso-42001`, `nist-ai-rmf` and `gdpr`. Anyone who can read the register can read the reports.

## Use your own mapping

The mapping is a YAML file, `catalog/frameworks.yaml`. To change it, or to add a framework, copy the file, edit it and point `FRAMEWORKS_PATH` at your copy. Each control names the records it depends on (`inventory`, `classification`, `accountability`, `documentation`, `transparency`, `suppliers`, `literacy`, `runtime_evidence`, `incidents`, `audit_trail` or `trust_page`), the related AI Act articles, and optionally `coverage: partial`.
