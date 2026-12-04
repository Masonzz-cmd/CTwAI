# Design system workflow

Goal: make every output (UI, slides, video, thumbnails) look like one brand, without generic "AI template" defaults.

## Contents
What a DESIGN.md is · Workflow · Token checklist · Audit / Document / Extend · Applying to video · Quality floor · Sources

## What a DESIGN.md is
A plain-text design system for AI agents. Google's open spec (`google-labs-code/design.md`, Apache-2.0, marked alpha) combines:
- **YAML front matter** with machine-readable tokens (the normative values), inspired by the W3C Design Tokens format.
- **Markdown body** explaining the why: overview, color roles, typography, layout/spacing, components, do and don't.
Rule of thumb: AGENTS.md tells agents how to build; DESIGN.md tells them how it should look and feel.
Its CLI (`npx @google/design.md`) lints structure and WCAG contrast, diffs versions, and exports to Tailwind or DTCG JSON. Token references resolve by dotted path (e.g. `{colors.primary}`). Because the spec is alpha, check the repo for breaking changes before giving exact commands.

Public collections exist (e.g. VoltAgent/awesome-design-md, getdesign.md, iFurySt/DESIGN.md with a creator skill). They extract publicly visible CSS values from real sites. Treat them as **inspiration, not permission**: do not clone another brand's identity, logo, or trademarks for a competing product.

## Workflow
1. **Brief:** subject, audience, primary job of the artifact, brand constraints, where it ships (web, video, print).
2. **Find or create tokens:** reuse the user's DESIGN.md/Figma/CSS if it exists. Otherwise propose a compact system (below) and get a yes.
3. **Review against generic defaults** (see "Avoid") and revise anything that is a default rather than a choice for this subject.
4. **Write DESIGN.md** (front matter tokens + prose rationale + component rules).
5. **Build** with tokens only: no hardcoded hex, spacing, or font sizes in components.
6. **Audit** the result; fix drift; version the file.

## Token checklist
- **Color:** 4–6 named base values; semantic roles (background, surface, text, muted, accent, danger, success); dark-mode counterparts; contrast checked.
- **Type:** one or two families with clearly different roles; a scale of roughly 9–15 steps with sizes, weights, line heights, letter spacing; line length under about 80 characters.
- **Spacing:** a base unit (e.g., 4 or 8) and a short scale.
- **Shape:** radius scale tied to hierarchy (do not use one radius everywhere); border widths.
- **Elevation:** a few shadow levels, only where depth carries meaning.
- **Motion:** durations, easings, and when motion is allowed (respond to user action; use unprompted motion sparingly).
- **Voice:** tone for UI copy: plain verbs, sentence case, buttons name the exact action ("Save changes", not "Submit"), errors say what happened and how to fix it.

## Avoid (common "generated page" tells)
Warm cream background + serif + terracotta accent by default; near-black with one acid accent by default; identical rounded cards with the same soft shadow; gradient washes as decoration; ALL-CAPS eyebrow above every heading; middle-dot meta strings; accenting a single headline word; numbered markers (01/02/03) on content that is not a sequence; fade-and-slide on every section. These are fine only when the brief asks for them or the subject calls for them.

## Audit / Document / Extend
**Audit** — scan components for: naming inconsistency, hardcoded values vs tokens (colors, spacing, type), missing states (default, hover, active, focus, disabled, loading, error), missing variants/sizes, accessibility gaps. Output: summary counts, tables by category, and 3 prioritized actions.
**Document** — per component: description and when to use, variants table, props (type, default), states, accessibility (role, keyboard, screen reader), do/don't, one code example.
**Extend** — for a new component: problem, existing patterns and why they are not enough, API/props, variants, states, tokens used, accessibility, open questions.
Principles: consistency over cleverness; flexibility within constraints; undocumented means nonexistent; version breaking changes with migration notes.

## Applying the system to video
- Translate tokens into CSS variables at the top of the HTML/React composition; no ad-hoc colors in scenes.
- Map motion tokens to GSAP/timeline defaults (duration, ease) so every scene moves the same way.
- Set safe margins and minimum text size for the target platform (e.g., 9:16 shorts need larger text and bottom-safe areas for UI overlays).
- HyperFrames documents a `frame.md`-style design-system-for-video idea; if the user has one, follow it.
- Check caption contrast over moving backgrounds.

## Quality floor (always)
Responsive down to mobile; visible keyboard focus; reduced-motion respected; WCAG AA contrast for text; spend visual boldness in one place and keep everything else quiet.

## Sources used (ideas rewritten, not copied)
google-labs-code/design.md spec; VoltAgent/awesome-design-md; iFurySt/DESIGN.md; general design-system practice from the installed `design-system` and `frontend-design` skills (principles paraphrased).
