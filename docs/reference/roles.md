# Roles and permissions

Each member of an organisation has one role. Owners can add and deactivate members under **Settings → Members**; admins can manage everyone except owners.

| Permission | Owner | Admin | Compliance officer | Engineer | Auditor |
| --- | :-: | :-: | :-: | :-: | :-: |
| `systems:read` Read the register, assessments and obligations | ✓ | ✓ | ✓ | ✓ | ✓ |
| `systems:write` Add, edit, screen and retire systems; open incidents; answer Article 50 questions; record suppliers and send questionnaires | ✓ | ✓ | ✓ | ✓ | |
| `systems:approve` Approve or reject classifications; mark incidents reported or closed; publish the trust page | ✓ | | ✓ | | |
| `evidence:read` Read evidence and verify ledgers | ✓ | ✓ | ✓ | ✓ | ✓ |
| `evidence:write` Record runtime decisions | ✓ | ✓ | | ✓ | |
| `documents:read` Download document drafts | ✓ | ✓ | ✓ | ✓ | ✓ |
| `regulation:ask` Use Ask the Act | ✓ | ✓ | ✓ | ✓ | |
| `audit:read` Read the audit log | ✓ | ✓ | ✓ | | ✓ |
| `users:manage` Add and deactivate members | ✓ | ✓ | | | |
| `api_keys:manage` Create and revoke API keys | ✓ | ✓ | | | |
| `integrations:manage` CI webhooks, notifications and single sign-on | ✓ | ✓ | | | |

AI literacy training is managed by owners, admins and compliance officers, and visible to everyone.

Admins run the organisation but can't approve classifications, so the people who decide compliance questions are named.

Only the owner can export or delete the whole organisation.

## API keys

API keys belong to the organisation, not a person. A key can only carry `systems:read`, `evidence:read`, `evidence:write` and `documents:read`, so a leaked key can't change classifications, members or settings.

## Four-eyes approval

Set `REQUIRE_FOUR_EYES_APPROVAL=true` to stop the person who requested a screening from approving it.
