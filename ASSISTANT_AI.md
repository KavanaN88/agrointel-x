# AgriAgent Assistant: voice-first, multilingual (Request I)

Page: `/app/assistant` (also reachable from the floating widget "expand" icon and the "Talk to AgriAgent" button on AI Farm Intelligence).

## What is real, and what needs your keys

| Feature | Without keys | With keys |
|---|---|---|
| Farm questions (irrigation, weather, soil, yield, crop health, "what to do today") | Answered from your records by transparent rules, in the 7-part layout, with "Information used" | Same facts, worded by the model in the farmer's language |
| General questions / small talk | Honest message: "no language model is connected" (nothing guessed) | Answered by the model, labelled "General knowledge (AI), not your farm records" |
| Streaming | One block | Real token streaming (SSE) from the provider |
| Voice input | Browser recogniser (Chrome/Edge). Kannada support depends on browser and OS | Server speech-to-text via `STT_URL` (recording + waveform + upload) |
| Read aloud | Browser voices only. Kannada is read only if the device has a Kannada voice; otherwise the page says so | Same (no server TTS is built) |
| Photos | Colour measurement only ("not a diagnosis") | If `LLM_VISION=true`, the model also sees the photo under strict "observations, not diagnosis" rules |

Every answer carries a label: *From your farm records + AI*, *General knowledge (AI)*, *From your farm records (rule-based, no AI model)* or *No AI model connected*.

## Configure (backend/.env, never in the frontend)
```
LLM_API_KEY=...            # enables real answers
LLM_MODEL=claude-sonnet-5-5
LLM_URL=https://api.anthropic.com/v1/messages
LLM_PROVIDER=anthropic     # or openai (any OpenAI-compatible chat/completions URL)
LLM_VISION=false           # true only if the model accepts images
STT_URL=https://.../v1/audio/transcriptions   # OpenAI-compatible
STT_API_KEY=...  STT_MODEL=whisper-1  STT_MAX_MB=10
```
Run `python backend/scripts/init_db.py` once (adds `chat_attachments`, `assistant_prefs`).

## API (all require sign-in; all data scoped to the signed-in farmer)
- `GET /api/chatbot/ai/status`: what is configured (no keys/URLs returned)
- `POST /api/chatbot/message/stream` (multipart: message ≤800, conversation_id, farm_id, lang, source text|voice, kind, regenerate, images ≤3 × 8 MB): SSE `meta`, `delta*`, `done` | `error`
- `POST /api/chatbot/message`: same pipeline, JSON reply
- `POST /api/chatbot/voice/transcribe` (audio ≤ STT_MAX_MB): 501 if not configured
- `GET /api/chatbot/conversations?q=&farm_id=`: search / filter; `GET .../{id}/export?format=md|json`; existing rename/delete/feedback
- `GET|PUT /api/chatbot/prefs`: speak_replies, voice_name, language

## Design notes
- `backend/app/ai/`: `llm_service` (provider layer, real SSE), `speech_to_text`, `tool_registry` (fixed allow-list of read-only tools; the model never runs queries), `orchestrator` (routing, prompt, fallback), `response_formatter` (7-part layout), `image_analyzer` (magic-byte validation), `lang` (Kannada vs English).
- Tools are chosen by rules from the question, not by the model, so "Information used" lists only what was actually read, including what was missing.
- Short follow-ups ("and how much?") keep the farm's records; a new full question does not.
- Raw audio and raw photos are never stored. Photos: SHA-256 + short analysis only. Voice: only the text sent.
- Stopping an answer keeps exactly the text that was shown (saved with `stopped`).
- Hands-free voice mode starts only on a tap, shows "Listening" only after the microphone really started, ends on close/Esc/tab hidden, and stops after 3 empty listens.

## Not built / limits
- No live model or live speech key was available here: model, speech-to-text and the microphone were tested against **stand-in services** (streaming, uploads, UI states are verified; model quality, Kannada recognition accuracy and Kannada wording are NOT).
- No server-side TTS; no continuous barge-in by voice (you tap to interrupt); no PDF/lab-report reading inside chat (use the Soil page).
- `voice_sessions` / `conversation_farm_context` tables were not created: transcripts are stored as normal messages (`meta.input="voice"`), farm context is the conversation's `farm_id`.
- Lime/dark theme kept, not the navy palette. Kannada strings need a native speaker's review.
- Rate limit 20 messages/min and 20 transcriptions/min per user.

## Tests
`cd backend && python -m pytest` → 270 passed (22 new in `tests/test_ai_assistant.py`: SSE parsing, key never exposed, grounding, no-model honesty, failure fallback, isolation, search/export/regenerate, photo validation, STT errors, prefs, stop-mid-stream).
