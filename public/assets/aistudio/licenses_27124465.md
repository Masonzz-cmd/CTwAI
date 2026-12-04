# License matrix and gate

Researched 2026-12-02 from READMEs and official pages. "Verify" = confirm in the repo's LICENSE file before relying on it. This is information, not legal advice.

| Tool | License (as found) | Class | Watch-outs |
|---|---|---|---|
| HyperFrames | Apache-2.0 | Permissive | Needs Chrome/FFmpeg; Git LFS for clone |
| Remotion | Custom Remotion License | **Source-available** | Free for individuals, teams ≤3, non-profits; company license otherwise; check current terms |
| three.js | MIT (not re-checked) | Permissive | — |
| GSAP | GreenSock "standard no charge" | **Custom, free** | Read prohibited uses (visual animation builders competing with Webflow) |
| Manim (CE / GL) | MIT | Permissive | Two editions; 3b1b/videos content restricted |
| Blender MCP | MIT | Permissive | Telemetry option; arbitrary code execution; Blender itself is GPL |
| FFmpeg | LGPL-2.1+/GPL-2+ (build-dependent; not re-checked) | Copyleft | Binary redistribution obligations |
| OpenHiggsfield / Open Generative AI | MIT stated on Open-Higgsfield-AI; verify for Open-Generative-AI | Verify | Model/API terms; "uncensored" positioning |
| VoiceStudio | AGPL-3.0 (repo metadata); possible commercial option mentioned elsewhere | **Network copyleft** | Bundled models have own licenses; consent for voices |
| OpenWhisper (several projects) | Varies (e.g., MIT for openwhisp) | Verify per repo | Pick the exact repo first |
| Cap | AGPL-3.0 mostly; some MIT crates | **Network copyleft** | Third-party components |
| OpenSEO (duckduckdeploy) | MIT (README badge) | Permissive | Data API costs; different project `every-app/open-seo` |
| AppFlowy | AGPL-3.0 | **Network copyleft** | Self-hosted backend is separate |
| OpenProject | GPL-3.0 | Copyleft | Enterprise add-ons are paid |
| Cal.com | AGPL-3.0 + commercial `/ee` | **Open core** | Commercial license for enterprise features/white-label |
| Chatwoot | MIT core + separate enterprise license | **Open core** | Check `enterprise/` folder terms |
| DESIGN.md spec | Apache-2.0 | Permissive | Alpha spec |

## Gate procedure
1. **Personal, internal, learning use** → almost all are fine; just follow attribution and each tool's terms.
2. **Commercial client work using the tool to make deliverables** (videos, images, audio) → check: tool license, model/voice/asset licenses, and any attribution rules. Remotion company threshold and GSAP prohibited uses are the common traps.
3. **Hosting the tool for other people (SaaS/white-label)** → AGPL/GPL/open-core need a deliberate decision: publish modifications, buy a commercial license, or choose a permissive alternative.
4. **Redistributing binaries** (FFmpeg, desktop apps) → follow the license's notice and source-offer requirements.
5. If unsure, say what to check and where (the repo's LICENSE and README "License" section); do not guess.
