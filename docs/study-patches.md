# Study patches to Aural

The study runs Aural at upstream commit `6f85fee`. Only the patches listed here change Aural's own code (`src/`, `server/`, `supabase/`). `code/grade.py` leaves these files out of its `aural_dirty` check and logs them in each row's `study_patches` field.

## 1. Chat report: label the candidate's turns "Participant" (2026-12-06)

**File:** `src/app/api/ai/summarize/route.ts`

**Bug:** Messages are stored with roles `"USER"` and `"ASSISTANT"` (the `MessageRole` enum in `supabase/migrations/001_initial_schema.sql`). The chat report route passed those roles to `buildSummaryPrompt` unchanged, but that function only writes `Participant:` for role `"user"` (`src/lib/ai/prompts/summary.ts:26`). As a result, every turn of a chat transcript was labelled `Interviewer:`, including the candidate's answers. The voice path (`src/app/api/voice/save/route.ts`) already converts roles to lowercase, so voice reports were not affected.

**Fix:** Map the roles the same way as the voice path: `"USER"` becomes `"user"`, and every other role becomes `"assistant"`.

**Check:** With a stored `ASSISTANT` question and a `USER` answer, the prompt transcript changes:
- before: `Interviewer: Q… | Interviewer: A list is mutable.`
- after: `Interviewer: Q… | Participant: A list is mutable.`

**Effect on the study:**
- **Condition A is unchanged.** `grade.py` already sends lowercase `"user"` and does not use this route, so its prompts and prompt hashes are the same as before.
- **Live chat sessions now get the same transcript labels as Condition A.**
- **Reports generated before this patch were built from the mislabelled transcript.** Regenerate them, or keep them apart from later reports.
- **Paper:** report this as a deviation from upstream Aural and as an upstream bug.

## 2. Onboarding: allow skipping the audio test when Seed TTS is unavailable (2026-12-06)

**File:** `src/components/session/interviewee-onboarding.tsx` (`MicCheck`, `playTTS`)

**Problem:** The candidate checklist requires a speaker/microphone test even for chat-only interviews. The test plays a message through Volcengine Seed TTS (`POST /api/voice/tts-s2s`), which needs `DOUBAO_APP_ID` and `DOUBAO_ACCESS_TOKEN`. Without them the route returns 503. The component then shows "Unable to play Seed TTS" and returns to the `idle` phase, which has no skip link, so **Next** stays disabled and the interview cannot start.

**Fix:** When TTS fails, go to the `confirm` phase instead of `idle` if skipping is allowed (anti-cheating off). That phase already shows "skip this step". With anti-cheating on, the behaviour is unchanged.

**Effect on the study:** UI only. Grading, prompts and transcripts are unchanged. Chat sessions do not use TTS.

## 3. Voice over a plain OpenAI API key (2026-12-06)

Upstream Aural's voice features need either Volcengine (Doubao) credentials or an Azure OpenAI Realtime deployment. The study has neither, only an OpenAI API key.

**Files:**
- `src/app/api/voice/tts-s2s/route.ts`: if no Doubao credentials are set and `OPENAI_API_KEY` is, the speech for the speaker test (and coach speech) comes from OpenAI `/v1/audio/speech`. The model is `OPENAI_TTS_MODEL` (default `gpt-4o-mini-tts`) and the voice is `OPENAI_TTS_VOICE` (default `ash`). The response format is the same as the Seed path (wav, mp3 or float32 PCM), and responses carry `X-Aural-TTS-Provider: openai:<model>`.
- `server/openai-voice-relay.ts`: if `AZURE_OPENAI_ENDPOINT` is not set and `OPENAI_API_KEY` is, the relay connects to `wss://api.openai.com/v1/realtime?model=$OPENAI_REALTIME_MODEL` (default `gpt-realtime`) with a Bearer header. Azure's `/openai/v1/realtime` uses the same GA event format, so nothing else changes. Transcription stays `whisper-1`. Azure is still used when it is configured.

**Config (`.env.local`):** `NEXT_PUBLIC_VOICE_RELAY_PRIMARY=openai`, `NEXT_PUBLIC_OPENAI_VOICE_RELAY_URL=ws://localhost:8767`. Run the relay with `npm run dev:openai-voice` next to `npm run dev`.

**Effect on the study:** Condition A is unchanged. Voice sessions use OpenAI's realtime model as the interviewer and Whisper for transcripts. The report is still graded by gpt-4o from the saved transcript, so Condition C (voice) transcripts are Whisper's, which the paper should say.

## 4. Voice: participant-controlled question changes (2026-12-06)

**File:** `server/openai-voice-relay.ts`

**Problem:** Upstream the relay ends a user turn after about 1.6 s of silence and asks the model to reply. The model may move to the next question once the participant has spoken 20 words and 15 s have passed. Participants reading a scripted answer pause between sentences, so the interviewer replied mid-answer and moved on before the answer was finished.

**Fix (opt-in, `.env.local`):**
- `VOICE_MANUAL_ADVANCE=1`: the relay does not ask the model to reply after user turns, and it rejects any forward question change the model starts. Only the participant moves on: the **Next question** button, or saying "next question" / "skip" (Aural's fast-path navigation). The interviewer still speaks each new question.
- The browser resends the last transcript when the interviewer stays silent for about 8 s (a watchdog in `src/hooks/use-voice.ts`). In this mode the relay drops those replays, and typed text is added to the conversation without a reply.
- `VOICE_USER_PAUSE_MS=5000`: silence before a user turn is finalised (upstream 1600 ms).

Without these variables the relay behaves as upstream.

**Effect on the study:** voice sessions match the chat protocol (no follow-ups, the participant clicks Next question). The saved transcript is unchanged in format.
