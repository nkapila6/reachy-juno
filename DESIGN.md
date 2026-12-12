# Design

The robot goes by **Juno** on stage. That is also its wake word.

Four modes in one process:

1. **Opening co-host**: discusses talks and trends with me and CSK, or with CSK alone. Speaks only when it hears "Juno".
2. **Job hunt** (my 5 min slot): normal back-and-forth conversation with tool calls.
3. **MC** (rest of the event): mostly idle, acts only when cued.
4. **Talk assist** (if I present on resourceful engineering): chimes in with questions when it hears "Juno".

```
OPENING_COHOST -> JOB_HUNT --"you're hired"--> MC_IDLE --cue--> MC_INTRO --done--> MC_IDLE
                                                  ^
                                   TALK_ASSIST <--+  (switched from the phone)
```

## Turn-taking

- Wake word is matched on the transcript, not with a hotword engine. Close variants count ("Juno's").
- Whoever is talking to Juno points the mic at it. It does not try to follow the whole room.
- Mic is muted while Juno speaks, so it never answers itself.
- Each mode has a hard length cap (co-host: 2 sentences).
- A "shush" button on the phone stops it mid-sentence.
- Modes switch from the phone, never by voice.
- Head and antennas show listening / thinking / about to speak.

## Fixed so far

- Speech-to-text, LLM and TTS all go through OpenRouter. No direct ElevenLabs API.
- Models: STT `openai/gpt-4o-transcribe`, LLM `anthropic/claude-haiku-5.5`, TTS `elevenlabs/eleven-flash-v2.5` (voice `george`). "Juno" roundtrips cleanly through TTS -> STT (`scripts/wake_check.py`).
- OpenRouter STT takes whole clips, not a stream, so we detect utterances on the robot and interrupt locally.
- One event inbox, one worker. Utterances, cues and timers are all events, so the robot never talks over itself.
- Mic is off in MC_IDLE. It does not listen to other people's talks.
- `speakers.json` holds the lineup plus a cursor, saved to disk so a restart resumes at the right speaker.
- Speakers opt in, and only the link they give us goes on screen.

## Open decisions

| # | Decision | Options | Leaning |
|---|---|---|---|
| 1 | How MC intros are cued | phone button / wake word / both | phone button |
| 2 | Voice detection | energy-based (no dep) / silero (dep) | |
| 3 | Job board | mock site we host / real job site | |
| 4 | What to prepare in the background | intro text / + TTS audio / + preloaded tab | |
| 5 | Code reuse | copy modules from reachy-control / depend on it / fresh | |

## Modules (draft)

| Module | Role |
|---|---|
| `stt.py` | voice detection + OpenRouter transcription |
| `llm.py`, `tts.py` | from reachy-control |
| `audio.py`, `motion.py` | from reachy-control |
| `agent.py` | inbox, worker, state machine |
| `tools/` | browser (PinchTab), web search, `uae_visa`, `next_speaker` |
| `mc.py` | lineup, cursor, intro preparation |
| `control.py` | phone control page |
| `site/` | mock job board and application form |
