# Video stack (7 tools)

Researched 2026-12-02 from each project's public README/docs. Star counts, versions, and prices are deliberately omitted because they go stale.

## Contents
HyperFrames · Remotion · three.js · GSAP · Manim · Blender MCP · FFmpeg · Choosing · Agent skills

## HyperFrames (heygen-com/hyperframes)
- **What:** open-source framework that renders deterministic MP4 from HTML/CSS + media + seekable animation. Built for AI agents (non-interactive CLI).
- **Authoring:** HTML files with data attributes for timing (`data-start`, `data-duration`, `data-track-index`, composition size). No build step, no React required.
- **Animation:** bring GSAP, CSS, Lottie, three.js, Anime.js, WAAPI, or a custom frame adapter. Library-clock animations are seekable and frame-accurate.
- **CLI:** `init`, `preview` (live reload), `lint`, `render`, `transcribe`, `tts`, `doctor`.
- **Packages:** core (parsers, linter, runtime), engine (Puppeteer + FFmpeg capture), producer (capture + encode + audio mix), studio (browser editor), player (web component), shader-transitions.
- **Agent skills:** ships ~20 skills with a router skill `/hyperframes`; includes website-to-video, PR-to-video, remotion-to-hyperframes (one-way port), gsap. Install command documented as `npx skills add heygen-com/hyperframes` (user must run it; see safety rules).
- **License:** Apache-2.0.
- **Limits:** single-machine rendering today (per its own comparison); needs headless Chrome and FFmpeg; Git LFS may be needed to clone.

## Remotion (remotion-dev/remotion)
- **What:** make videos programmatically with React components; render locally, bulk, or on cloud; embeddable Player; has official agent skills.
- **License: source-available, not OSI open source.** Per its site: a free license for individuals, teams of up to 3, and non-profits; a paid Company License for others (usage-based options exist). Always tell the user to check remotion.dev license/terms before commercial team use. Prices change; do not quote them from memory.
- **Choose when:** the team already works in React, needs distributed rendering (Lambda/Cloud Run), or wants the Player inside an app.

## three.js (mrdoob/three.js)
- **What:** JavaScript 3D library (WebGL/WebGPU) for scenes, cameras, lights, materials, shaders.
- **Use in video:** render 3D shots inside a HyperFrames/Remotion composition, or build interactive 3D pages.
- **License:** MIT (not re-checked this session; confirm in the repo).
- **Tip:** deterministic video needs the scene stepped by frame time, not wall-clock time.

## GSAP (greensock/GSAP)
- **What:** JavaScript animation platform: timelines, easing, ScrollTrigger, SplitText, Flip, MorphSVG and more.
- **License:** GreenSock "standard no charge" license (now maintained under Webflow). Public statements say all plugins, including formerly paid ones, are free including commercial use. The license has prohibited uses (notably tools that let users build visual animations competing with Webflow); read it if building such a product.
- **Agent skills:** GreenSock publishes `gsap-skills`; HyperFrames includes a `gsap` skill.
- **Install note:** `npm install gsap` includes the plugins; register each with `gsap.registerPlugin(...)`.

## Manim (3b1b/manim and ManimCommunity/manim)
- **What:** Python engine for precise programmatic animation, mainly explanatory math videos.
- **Two editions:** ManimGL (3Blue1Brown's repo, package `manimgl`) and Manim Community Edition (package `manim`, more active ecosystem, recommended for new projects). Instructions for one break the other; never mix them.
- **License:** MIT (Community edition is dual-copyright MIT).
- **Needs:** Python, FFmpeg, LaTeX for math text.
- **Skills:** community repo `adithya-s-k/manim_skill` (MIT) offers best-practice skills for both editions.
- **Note:** the 3b1b/videos repo content is for 3Blue1Brown's own use, not a free asset library.

## Blender MCP (ahujasid/blender-mcp)
- **What:** connects Blender to Claude and other MCP clients through a socket add-on, enabling prompt-driven modeling, materials, scene inspection, rendering, and Poly Haven asset access.
- **License:** MIT.
- **Current install note:** the README says new installs should use the successor package `mcp-for-blender` (with a setup command). Older docs use `uvx blender-mcp`. Check the repo before giving commands.
- **Risks:** `execute_blender_code` runs arbitrary Python inside Blender (save first; run one MCP server instance only). Telemetry, if enabled, can send prompts, screenshots, and scene metadata; recommend disabling by default. It is a third-party integration, not made by Blender.

## FFmpeg
- **What:** the standard command-line toolkit for decoding, encoding, filtering, muxing, and streaming audio/video. HyperFrames and Manim both rely on it.
- **License:** LGPL-2.1+ or GPL-2+ depending on build options (not re-checked this session; confirm for the exact build, especially if redistributing binaries).
- **Typical jobs:** trim, concat, scale/crop to 9:16, burn subtitles, extract/replace audio, loudness normalization, GIF/WebM export, frame extraction.
- **Rule:** show the full command and explain each flag before the user runs it; never run destructive commands (overwrite with `-y`) on originals.

## Choosing
- HTML authoring + agent-first + permissive license → **HyperFrames**.
- React team, distributed rendering, embedded Player → **Remotion** (license check).
- Math/diagram precision → **Manim CE**.
- Photoreal or heavy 3D → **Blender** (+ MCP); lightweight real-time 3D → **three.js**.
- Anything involving encode/convert/mux → **FFmpeg** at the end of the pipeline.
- Motion inside any web-based composition → **GSAP**.

## Agent skills (these are instructions, not magic)
Several of these projects ship `SKILL.md` skills. Reading them is fine; installing them means running a third-party installer. Offer the command, explain it, and let the user decide.
