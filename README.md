# reachy-mc-job

Reachy Mini moves to Dubai. It hunts for a job, fills in the application live in a real browser, gets interviewed by the audience, and if hired, MCs the rest of the session.

Built for AI Tinkerers Dubai Demo Day, Dec 13 2026. The robot is called Juno.

Builds on [reachy-control](https://github.com/nkapila6/reachy-control) (the voice loop) and [reachy-mini-11labs-agents](https://github.com/nkapila6/reachy-mini-11labs-agents) (browser tools). Every model call goes through OpenRouter with one key.

## How it works

Everything runs on the robot except the browser, which is a visible Chrome on the laptop driven through [PinchTab](https://github.com/pinchtab/pinchtab).

```mermaid
flowchart LR
    mic[Robot mic] --> wake["hey Juno detector<br/>local, every 80 ms"]
    mic --> vad["VAD<br/>0.4 s pause starts early<br/>1.0 s pause confirms"]

    wake -->|instant| react[Nod, or stop talking]
    wake -->|"heard hey Juno"| gate

    vad -->|clip| stt[gpt-4o-transcribe]
    vad -->|clip audio| gemini["Gemini 3.5 Flash-Lite<br/>hears the clip"]
    vad -->|confirmed or cancelled| gate

    stt -->|"said Juno?"| gate{Gate}
    gemini -->|sentences| gate
    gemini <-->|tool calls| tools["Browser via PinchTab<br/>web search<br/>notes in context/"]

    gate -->|"follow-up without the name"| haiku["Claude Haiku<br/>answers or passes"]
    gate -->|open| tts[ElevenLabs Flash, George]
    haiku --> tts
    tts --> out[Robot speaker + head motion]
```

The short version:

- Gemini listens to the audio clip directly and starts writing a reply while a transcript runs alongside it.
- The gate holds the speaker until Juno is sure the line was meant for it. Either the local wake word fired, or the transcript says "Juno".
- Replies start at the first 0.4 s pause instead of waiting a full second. If you keep talking, the early attempt is dropped before anything is said.
- After Juno speaks it listens for 10 s without needing its name. Haiku decides whether those lines are for Juno or just chatter, and replies `[pass]` to stay quiet.
- Talking over Juno interrupts it, same as the Go agent.
- At most 3 sentences per reply. Facts about the event live in `context/*.md` and get read only when needed.

First word lands about 2.3 s after you stop talking. The head reacts to "hey Juno" within about 0.1 s.

The wake word model is its own project: [hey-juno-wakeword](https://github.com/nkapila6/hey-juno-wakeword), also on [Hugging Face](https://huggingface.co/nkapila6/hey-juno-openwakeword).

## Run it

Secrets live only on the robot, in `~/juno/juno.env`:

```
OPENROUTER_API_KEY=...
PINCHTAB_URL=http://<laptop ip>:9867
PINCHTAB_TOKEN=...
JUNO_CONTROL_KEY=...
JUNO_WAKE=oww
```

Start PinchTab on the laptop, then from the repo:

```bash
./deploy.sh run
```

That syncs the code (committed or not), installs deps with uv, and starts Juno. Ctrl+C stops it and puts the robot to sleep. `./deploy.sh run juno-mic` checks the mic and what Juno hears, and `./deploy.sh run juno-say "hello"` checks the speaker.

The log prints a phone link (`http://<robot ip>:8080/?key=...`). From there you can shush Juno, mute the mic for MC stretches, or make it say something.

## Knobs

Everything is an env var in `juno.env`. The useful ones:

| var | default | what |
|---|---|---|
| `JUNO_WAKE` | off | `oww` turns on the local hey Juno detector |
| `JUNO_LLM_MODEL` | `google/gemini-3.5-flash-lite` | the model that hears the clip |
| `JUNO_LLM_HEARS` | `1` | `0` goes back to plain transcribe, then LLM |
| `JUNO_TEXT_MODEL` | `anthropic/claude-haiku-5.5` | follow-ups and interruptions |
| `JUNO_VOICE` | `george` | ElevenLabs voice |
| `JUNO_VOLUME` | `4` | soft-clip drive, higher is louder |
| `JUNO_VAD_THRESHOLD` | `800` | mic level that counts as speech |

To fall back to the old pipeline, set `JUNO_LLM_MODEL=anthropic/claude-haiku-5.5` and `JUNO_LLM_HEARS=0`.

[DESIGN.md](DESIGN.md) has the original design notes. It still describes four modes, but the build ended up as one mode with tools.
