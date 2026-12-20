# reachy-juno

Juno is a voice agent for Reachy Mini. Say "hey Juno" and it answers out loud, checks its event notes, and browses live pages in a visible Chrome window through PinchTab.

Demoed at AI Tinkerers Dubai Demo Day, Dec 13 2026. The original pitch was a robot that job-hunts in a browser and then MCs the stage. The build ended up as one voice agent with tools, and that's what the talk showed.

Builds on [reachy-control](https://github.com/nkapila6/reachy-control) (the voice loop) and [reachy-mini-11labs-agents](https://github.com/nkapila6/reachy-mini-11labs-agents) (browser tools). Every model call goes through OpenRouter with one key.

## How it works

Everything runs on the robot except the browser, which is a visible Chrome on the laptop driven through [PinchTab](https://github.com/pinchtab/pinchtab).

```mermaid
flowchart LR
    mic[Robot mic] ==> wake["hey Juno detector<br/>local, ~0.1 s"]
    wake ==>|"nod, or cut Juno off"| gemini["Gemini 3.5 Flash-Lite<br/>hears the clip, writes the reply"]
    gemini ==>|sentences| tts["ElevenLabs Flash<br/>George's voice"]
    tts ==> out[Robot speaker + head motion]
    gemini <-->|tool calls| tools["Browser via PinchTab<br/>web search<br/>notes in context/"]

    mic -.-> stt["gpt-4o-transcribe<br/>every clip, in the background"]
    stt -.->|"confirms Juno was said,<br/>or catches what the detector missed"| gemini
    stt -.->|"no Juno"| drop["ignored, no LLM call"]
```

Bold is a normal turn. Dotted is the safety net.

- Juno only answers when someone says "hey Juno". Everything else is transcribed and dropped, with no LLM call.
- The local detector hears "hey Juno" in about 0.1 s. Juno nods straight away and Gemini starts on the audio clip.
- The transcript still runs on every clip. It confirms the name was really said, so a detector false alarm stays silent. It also catches calls the detector missed, like a plain "Juno", about a second slower.
- Replies start at the first 0.4 s pause instead of waiting a full second. If you keep talking, the early attempt is dropped before anything is said.
- While Juno talks, only "hey Juno" cuts it off. Applause and chatter don't.
- At most 3 sentences per reply. Facts about the event live in `context/*.md` and get read only when needed.

First word lands about 2.3 s after you stop talking when the detector catches the call, about 4 s when only the transcript does.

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

The log prints a phone link (`http://<robot ip>:8080/?key=...`). From there you can shush Juno, mute the mic for quiet stretches, or make it say something.

## Knobs

Everything is an env var in `juno.env`. The useful ones:

| var | default | what |
|---|---|---|
| `JUNO_WAKE` | off | `oww` turns on the local hey Juno detector |
| `JUNO_LLM_MODEL` | `google/gemini-3.5-flash-lite` | the model that hears the clip |
| `JUNO_LLM_HEARS` | `1` | `0` goes back to the old transcribe-then-LLM pipeline, with a 10 s follow-up window |
| `JUNO_VOICE` | `george` | ElevenLabs voice |
| `JUNO_VOLUME` | `4` | soft-clip drive, higher is louder |
| `JUNO_VAD_THRESHOLD` | `800` | mic level that counts as speech |

To fall back to the old pipeline, set `JUNO_LLM_MODEL=anthropic/claude-haiku-5.5` and `JUNO_LLM_HEARS=0`.

[DESIGN.md](DESIGN.md) has the original design notes. It still describes four modes (co-host, job hunt, MC, talk assist), but the build ended up as one mode with tools.
