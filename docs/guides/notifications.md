# Notifications and tickets

Annexa can tell people when something needs their attention, in the tools they already use: Slack, Microsoft Teams, e-mail, a webhook, or a ticket in GitHub Issues, Jira or Linear.

Owners and admins set this up through the API. Each target names a channel, a destination and the events it wants, or `*` for all of them.

## Events

| Event | When |
| --- | --- |
| `assessment.requested` | A system was screened and waits for a decision |
| `system.approved` | A classification was approved |
| `assessment.rejected` | A classification was sent back |
| `system.stale` | A system's AI components changed after approval |
| `system.retired` | A system was retired |
| `drift.detected` | CI reported a change in AI components |
| `incident.opened` | A serious incident was opened |
| `supplier.responded` | A supplier answered the questionnaire |
| `monitoring.alert` | A system's monitoring alerts changed |
| `regulation.changed` | A watched AI Act source changed |

Messages go through a transactional outbox: they're stored with the change that caused them and sent by the worker, with retries and backoff. A destination that refuses a message, for example with an invalid token, stops getting retries.

## Slack, Teams, e-mail and webhooks

```bash
curl -X POST https://annexa.example.com/integrations/notification-targets \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"channel": "slack", "destination": "https://hooks.slack.com/services/...",
       "event_types": ["assessment.requested", "incident.opened"]}'
```

Use `teams` with a Teams incoming webhook URL, `email` with an address (this needs `SMTP_HOST`), or `webhook` with any HTTPS URL. Webhook requests carry the event name in `X-Annexa-Event` and the message id in `Idempotency-Key`, so you can drop duplicates.

## Approve from Slack

With a Slack app instead of an incoming webhook, `assessment.requested` messages get two buttons: **Approve as proposed** and **Send back**. Either one opens a dialog that asks for the reason, then records the decision in Annexa as if it had been made in the console.

### Set it up

1. At [api.slack.com/apps](https://api.slack.com/apps), create an app from scratch in your workspace.
2. Under **OAuth & Permissions**, add the bot scopes `chat:write`, `users:read` and `users:read.email`, install the app, and copy the **Bot User OAuth Token** (`xoxb-...`).
3. Under **Basic Information**, copy the **Signing Secret**.
4. Invite the app to the channel (`/invite @your-app`) and copy the channel ID from the channel's details.
5. Create the target:

    ```bash
    curl -X POST https://annexa.example.com/integrations/notification-targets \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"channel": "slack_app", "destination": "C0123ABCDEF",
           "event_types": ["assessment.requested", "incident.opened"],
           "secrets": {"bot_token": "xoxb-...", "signing_secret": "..."}}'
    ```

6. Under **Interactivity & Shortcuts**, turn interactivity on and set the Request URL to `https://annexa.example.com/integrations/slack/TARGET_ID/interactions`, using the `id` the API returned.

The target can carry any event, not just reviews; only `assessment.requested` gets buttons.

### Who can decide

Annexa looks up the Slack user's e-mail address and matches it to an active Annexa account in the same organisation. Only people whose role can approve classifications (owners and compliance officers) can decide; everyone else gets a private message saying so. Four-eyes approval applies as in the console, and the decision is recorded in the audit log under the person's Annexa account.

Slack approves the proposed classification as it stands. To change the risk tier or role, or to claim the Article 6(3) exception, review the system in the console.

Every request from Slack is checked against the signing secret and rejected if it's more than five minutes old.

## Tickets

A ticket target opens an issue for each event, with a link back to the system in Annexa. It suits events someone has to act on: `assessment.requested`, `system.stale`, `incident.opened` and `monitoring.alert`.

Tokens go in `secrets`. Annexa encrypts them with `SECRET_ENCRYPTION_KEY` and never returns them; the API only says `has_secrets: true`.

### GitHub Issues

```bash
curl -X POST https://annexa.example.com/integrations/notification-targets \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"channel": "github", "destination": "acme/compliance",
       "event_types": ["assessment.requested", "system.stale"],
       "options": {"labels": "annexa, ai-act"},
       "secrets": {"token": "github_pat_..."}}'
```

Use a fine-grained token limited to that repository with **Issues: read and write**. Issues get the `annexa` label unless you set `labels`.

### Jira

```bash
curl -X POST https://annexa.example.com/integrations/notification-targets \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"channel": "jira", "destination": "https://acme.atlassian.net",
       "event_types": ["incident.opened"],
       "options": {"email": "compliance-bot@acme.com", "project": "COMP", "issue_type": "Task"},
       "secrets": {"token": "..."}}'
```

The token is an Atlassian API token for the account in `email`, which needs permission to create issues in the project. `issue_type` defaults to `Task`.

### Linear

```bash
curl -X POST https://annexa.example.com/integrations/notification-targets \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"channel": "linear", "destination": "TEAM_ID",
       "event_types": ["monitoring.alert"],
       "secrets": {"api_key": "lin_api_..."}}'
```

The destination is the team's ID, which Linear shows under the team's settings, and the key is a personal API key.

!!! note
    A ticket is created once per event. If the tracker accepts an issue but the reply is lost on the way back, Annexa retries and the tracker may get a second issue. Each issue names the Annexa message id, so duplicates are easy to spot.

## Manage targets

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/integrations/notification-targets
curl -X DELETE -H "Authorization: Bearer $TOKEN" \
  https://annexa.example.com/integrations/notification-targets/$TARGET_ID
```

Adding and removing targets is recorded in the audit log.
