# Business and productivity stack (5 tools)

Researched 2026-12-02. These are self-hostable apps; each needs a server, database, backups, and updates.

## Contents
OpenSEO · AppFlowy · OpenProject · Cal.com · Chatwoot · Self-hosting checklist

## OpenSEO (duckduckdeploy/openseo, the repo shown in the video)
- **What:** open-source alternative to Ahrefs/Semrush: keyword research, SERP checker, competitor/domain research, backlinks, rank tracking, site audit, AI-overview checker, Search Console integration, AI search visibility tools.
- **Agent-ready:** exposes an MCP server (README cites 76 tools) and a Claude Code plugin with skills such as seo-coach, keyword-research, keyword-clustering, competitive-landscape, seo-project-setup.
- **Hosting:** hosted at openseo.gg or self-host with Docker (needs `AUTH_SECRET` and `ENCRYPTION_KEY` in `.env`); README states MIT.
- **Different project warning:** `every-app/open-seo` (openseo.so, DataForSEO-based, Cloudflare/Docker) is a separate project with a similar name. Confirm which one.
- **Cost note:** SEO data usually comes from a paid data API; "free software" does not mean free data.

## AppFlowy (AppFlowy-IO/AppFlowy)
- **What:** open-source Notion alternative / AI workspace: docs, databases, kanban, calendar, sites, templates; Flutter (Dart) + Rust, cross-platform; strong data-ownership focus.
- **License:** AGPL-3.0.
- **Use:** personal/team wiki and planning when data must stay under your control. Self-hosting the cloud/collaboration backend is a separate server setup; follow its docs.
- **Fit:** lighter than OpenProject; weaker for formal scheduling (Gantt) and resource planning.

## OpenProject (opf/openproject)
- **What:** web-based project management: work packages, Gantt timelines, agile boards (Kanban/Scrum), roadmaps, time and cost tracking, meetings, wiki, GitHub/GitLab integration. Positioned as an alternative to Jira, MS Project, Asana, Monday.
- **License:** GPL-3.0. Community edition free; Enterprise add-ons and hosted options are paid.
- **Use:** structured, regulated, or multi-team projects needing transparency and data sovereignty. Heavier to run than lightweight trackers.

## Cal.com (calcom/cal.com)
- **What:** open-source scheduling infrastructure (Calendly alternative): booking pages, team scheduling, calendar integrations, API-driven and white-label.
- **License:** open core. Most code is AGPL-3.0; an `/ee` portion requires a commercial license. Cal.com states it does not officially support Docker installs.
- **Use:** booking calls from SEO/landing pages. For commercial self-hosting or white-label, read the license split first.
- **Setup:** Node.js, PostgreSQL, Google/Microsoft calendar API credentials for integrations.

## Chatwoot (chatwoot/chatwoot)
- **What:** omnichannel support desk (Intercom/Zendesk alternative): live chat widget, email, WhatsApp, Telegram, Instagram, etc.; automation, canned responses, help-center portal, reports, API/webhooks; "Captain" AI assistant.
- **License:** MIT for the core per repository README; an `enterprise` portion is under a separate commercial license. Verify the folder-level license if you rely on enterprise features.
- **Stack:** Ruby on Rails + Vue, PostgreSQL, Redis; Docker/Heroku/Kubernetes deploy paths.
- **Use:** shared inbox for a small team; connect to booking and CRM tools through webhooks.

## Self-hosting checklist (apply to every tool above)
1. Pick a host with enough RAM (Docker Desktop guidance for OpenSEO says at least 4 GB; others vary).
2. Use HTTPS, strong secrets in environment variables, and a reverse proxy with authentication where the app has none.
3. Back up the database and file storage; test a restore.
4. Pin image/version tags; read release notes before upgrading.
5. Subscribe to the project's security advisories.
6. Check the license split (AGPL/GPL/open-core) before offering the service to customers.
