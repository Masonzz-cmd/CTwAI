# AI media, voice, dictation, recording (4 tools)

Researched 2026-12-02. Verify licenses in each repo before commercial use.

## Contents
OpenHiggsfield / Open Generative AI · VoiceStudio · OpenWhisper · Cap

## OpenHiggsfield / Open Generative AI (Anil-matcha)
- **Repos:** `Anil-matcha/Open-Generative-AI` (the one cited in the source video) and an earlier `Open-Higgsfield-AI`. Many forks exist; confirm the owner before cloning.
- **What:** self-hostable AI image, video, cinema (camera/lens controls), and lip-sync studio, positioned as an open alternative to Higgsfield, Freepik, Krea. Desktop installers (macOS, Windows, Linux) and run-from-source (Node.js) are offered. Later releases mention audio studio, clipping, and a design agent.
- **Model access:** uses a model gateway (Muapi.ai) with API keys, and also supports local engines (e.g., Wan2GP, sd.cpp) in recent releases. So "free and local" is only true for the local-engine path; the hosted path costs API credits.
- **License:** the earlier Open-Higgsfield-AI README states MIT; for Open-Generative-AI, verify the LICENSE file.
- **Risk:** the project markets itself as "uncensored / no content filters." Do not use it to produce sexual content involving real people, minors, deepfakes of real people, or other illegal/harmful content. Apply the user's local law and the models' own licenses.
- **Install friction:** unsigned/non-notarized builds trigger macOS Gatekeeper and Windows SmartScreen warnings; advise downloading only from the official Releases page and checking checksums if provided.

## VoiceStudio (debpalash/VoiceStudio, a.k.a. OmniVoice Studio)
- **What:** local-first voice studio: zero-shot voice cloning from a short clip, voice design (age/accent/pitch/style), video dubbing, dictation, transcription, stories/audiobooks, batch generation; multi-engine TTS (switchable); claims a very wide language range.
- **Surfaces:** desktop app (Electron), Docker, from source (bun + Python), HTTP API. The README mentions an agent-install guide and an optional skill (`npx skills add debpalash/VoiceStudio`).
- **License:** AGPL-3.0 per repo metadata; bundled models keep their own licenses. One third-party mirror mentions a commercial license for business use, so verify on the official repo/site before commercial work.
- **Status:** README labels it **active beta**; prefer the latest release over `main` for real work.
- **Privacy:** core creation is local; network features are opt-in; the app ships no authentication, so never expose the Docker port publicly without a reverse proxy with auth.
- **Consent rule:** clone only voices you own or have written permission to use. Dubbing jobs that pin a speaker need a clone-capable engine.

## OpenWhisper (name is ambiguous, ask which one)
Several unrelated projects use this name or close variants. Examples found in search: `OpenWhispr/openwhispr` (Electron dictation app; local whisper.cpp or cloud API; auto-paste at cursor), `Knuckles92/OpenWhisper` (dictation, file transcription, meeting notes; local models or OpenAI API; optional AI cleanup), `juferdinand/OpenWhisper` (desktop dictation with optional local/CLI text revision), and `initcore0/openwhisp` (macOS menu-bar, whisper.cpp, MIT). The source video did not state a repo, so **do not assume**.
- **Common pattern:** hold a hotkey, speak, get text pasted into the focused app; local Whisper-family models for privacy; optional LLM cleanup.
- **Permissions:** microphone, and on macOS accessibility for auto-paste.
- **Use for:** dictation, subtitles source text, meeting notes, caption drafts for video.
- **Check per project:** license, whether cloud keys are required, OS support.

## Cap (CapSoftware/Cap)
- **What:** open-source Loom alternative: record screen/camera/mic, two modes (Instant: upload while recording and get a link; Studio: local recording and editor with backgrounds, zoom, trim, captions, export), comments, transcripts, analytics, team workspaces.
- **Hosting:** Cap Cloud, own S3-compatible storage, or full self-host (Docker Compose, Railway, Coolify). Desktop apps for macOS and Windows.
- **Stack:** Rust + TypeScript (Tauri, Next.js, Drizzle, MySQL).
- **License:** mostly AGPL-3.0, with some capture crates under MIT and third-party parts under their own licenses.
- **Use in a video pipeline:** record raw product walkthroughs in Studio mode, export, then composite in HyperFrames/Remotion with FFmpeg.
- **Privacy:** screen recordings may contain secrets; remind users to hide notifications, tokens, and personal data before recording and before sharing links.
