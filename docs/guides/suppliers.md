# AI you buy

Most organisations use far more AI than they build: a chat assistant for staff, an AI agent in the help desk, a recruitment tool that ranks applicants. For each of those you are the **deployer**, and the AI Act gives you duties of your own, such as following the provider's instructions for use, keeping logs and reporting serious incidents. To meet them you need information that only the supplier has.

Annexa keeps bought tools in the same register as the ones you build, and asks suppliers for that information with a short questionnaire they answer through a link, without an account.

## Add a bought tool

On the **Suppliers** page, click the tool you use, or under **Systems**, in **Add a system**, pick it from **Bought a tool? Start from a common one** and click **Use this tool**. The catalogue covers common assistants, coding tools, translation, meeting notes, customer service agents, recruitment, sales, and image and voice generation.

Annexa fills in the name and a typical description. **Edit the description so it says how you actually use the tool.** The use decides the risk tier, not the product: the same assistant is minimal risk when staff draft e-mails with it and high-risk when it ranks job applicants.

Click **Add to register**. The system starts as a draft with its supplier already recorded. Screen and approve it like any other system.

For a tool that isn't in the catalogue, add it normally, then open **Bought from a supplier? Record who provides it** on its page.

## Ask the supplier

On the system page, under **Supplier**:

1. Optionally enter the supplier's contact address, then click **Create questionnaire link**.
2. Copy the link and send it to your contact at the supplier. It is shown once and works for 30 days.
3. When they answer, the page shows who answered and when, and you can read every answer.

The supplier only sees your organisation's name, the product, and the questions. They can't see anything else in Annexa.

Creating a new link withdraws the previous one. Use **Withdraw link** if a link went to the wrong person.

### Which questions are asked

Every questionnaire asks the core questions: which features use AI, which models power them, how the supplier classifies the product, its intended purpose and limits, and whether your data trains their models.

Once a classification is approved, Annexa adds the questions its tier needs:

| Approved tier | Extra questions |
| --- | --- |
| High-risk, high-risk product | Instructions for use (Article 13), declared accuracy and limitations, conformity assessment (Article 43), EU database registration (Article 49), human oversight features (Article 14), logs and access to them (Articles 19 and 26(6)), incident contact (Articles 26(5) and 73), and transparency features (Article 50). |
| General-purpose model | Documentation for downstream providers (Article 53) and transparency features. |
| Transparency risk | How the product discloses AI and marks its outputs (Article 50). |

Approve the classification before sending the questionnaire, so the supplier gets the right questions the first time.

### Missing answers and reviews

Annexa compares the answers with the questions the system's current tier needs. If an answer is missing, or the tier changed after the supplier answered, the system page and the **Suppliers** tab say how many answers are missing.

Answers are due for review a year after they were given. Products change, so send a new questionnaire when the review date passes or when the supplier announces a major change.

## The Suppliers tab

**Suppliers** lists every bought system with its supplier, the questionnaire's state and the next step: send a questionnaire, wait for the supplier, chase missing answers or review.

## Notifications and records

- Owners and admins can subscribe a Slack channel, Teams channel, e-mail address or webhook to `supplier.responded` under notification targets.
- Supplier details, questionnaire links and answers are recorded in the audit log. The supplier appears as the actor when they answer.
- The organisation export includes supplier details and answered questionnaires. It never includes questionnaire links.

## Through the API

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/catalog/ai-tools

curl -X POST https://annexa.example.com/systems/from-catalog \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"catalog_key": "intercom-fin", "description": "Fin answers customer chats on our website."}'

curl -X POST https://annexa.example.com/systems/$SYSTEM_ID/supplier/questionnaire \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"recipient_email": "trust@supplier.example"}'
```

The last call returns the questionnaire `url` once. `GET /systems/{id}/supplier` returns the supplier details, the latest questionnaire and its answers, and the keys of any missing answers. `GET /suppliers` lists them all.

## Extend the catalogue

The catalogue is a YAML file, `catalog/ai_tools.yaml`. Point `CATALOG_PATH` at your own copy to add the tools your organisation approves, or open a pull request to add a common tool for everyone.
