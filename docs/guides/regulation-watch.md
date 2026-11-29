# Regulation watch

The AI Act keeps moving after publication: amending acts, Commission guidelines, AI Office answers and harmonised standards. Annexa checks the official sources once a day and tells you when one changes.

## What's watched

| Source | Why it matters |
| --- | --- |
| EUR-Lex, AI Act versions and amendments | Consolidated versions and the acts that amend the Regulation, such as the Digital Omnibus |
| AI Act Service Desk, guidelines and resources | Commission guidelines, codes of practice and templates |
| AI Act Service Desk, frequently asked questions | The AI Office's answers to common questions |
| European Commission, AI regulatory framework | Implementation news and application dates |
| CEN-CENELEC, AI standards | Progress on the harmonised standards that give a presumption of conformity |

The first check records how each page looks. Later checks compare the page's text, without menus, scripts and footers, and record the lines that were added or removed.

## See what changed

When a source changed in the last two weeks, a card on [Home](home.md) says so. **See what changed** opens the list of changes, with the new and removed lines and a link to the source, and shows when each source was last checked. A source that couldn't be read, for example because the site showed a bot check, is marked so you know the check didn't happen.

Through the API:

```bash
curl -H "Authorization: Bearer $TOKEN" https://annexa.example.com/regulation/watch
```

A changed page doesn't always change your obligations. Read the source. When the Act itself is amended, update the rule pack and run `annexa-admin ingest-act`, so that screenings, obligations and Ask the Act follow the new text.

## Get notified

Owners and admins can add a notification target for the `regulation.changed` event through the API:

```bash
curl -X POST https://annexa.example.com/integrations/notification-targets \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"channel": "slack", "destination": "https://hooks.slack.com/services/...", "event_types": ["regulation.changed"]}'
```

The message names the source, links to it, and lists up to five added and five removed lines. See [Notifications and tickets](notifications.md) for other channels.

## Run it yourself

The `beat` scheduler runs the check once a day. To check now:

```bash
annexa-admin watch-regulation
```

To watch other pages, such as your national market surveillance authority, copy `catalog/regulation_sources.yaml`, add sources and point `REGULATION_SOURCES_PATH` at your copy. Each source has a `key`, `name`, `url` (HTTPS only), `description`, and an optional `include` regular expression that keeps only matching lines, which helps on pages with changing banners. Set `REGULATION_WATCH_ENABLED=false` to turn the daily check off.
