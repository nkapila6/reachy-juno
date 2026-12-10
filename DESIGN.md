# Design

Two acts in one process:

1. **Job hunt** (my 5 min slot): normal back-and-forth conversation with tool calls.
2. **MC** (rest of the event): mostly idle, acts only when cued.

```
JOB_HUNT --"you're hired"--> MC_IDLE --cue--> MC_INTRO --done--> MC_IDLE
                                ^                                   |
                                +-----------------------------------+
```

## Fixed so far

- Speech-to-text, LLM and TTS all go through OpenRouter. No ElevenLabs.
- OpenRouter STT takes whole clips, not a stream, so we detect utterances on the robot and interrupt locally.
- One event inbox, one worker. Utterances, cues and timers are all events, so the robot never talks over itself.
- Mic is off in MC_IDLE. It does not listen to other people's talks.
- `speakers.json` holds the lineup plus a cursor, saved to disk so a restart resumes at the right speaker.
- Speakers opt in, and only the link they give us goes on screen.

## Open decisions

| # | Decision | Options | Leaning |
|---|---|---|---|
| 1 | How MC mode is cued | phone button / wake phrase / both | |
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
