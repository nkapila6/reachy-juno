# Thin OpenRouter client via the OpenAI SDK (OpenRouter speaks the same API).
import base64
import io
import wave

from openai import OpenAI

from juno import config

client = OpenAI(base_url=config.OPENROUTER_URL, api_key=config.OPENROUTER_API_KEY)


STT_HINT = "Juno is a Reachy Mini robot on stage at AI Tinkerers Dubai. People address it as Juno."


def _wav(pcm: bytes, rate: int) -> bytes:
    # pcm is mono int16; a wav header tells the API the format
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def audio_part(pcm: bytes, rate: int) -> dict:
    """A mic clip as a chat message part, for LLMs that can hear."""
    data = base64.b64encode(_wav(pcm, rate)).decode()
    return {"type": "input_audio", "input_audio": {"data": data, "format": "wav"}}


def transcribe(pcm: bytes, sample_rate: int) -> str:
    buf = io.BytesIO(_wav(pcm, sample_rate))
    buf.name = "clip.wav"  # the SDK reads the file type from the name
    text = client.audio.transcriptions.create(model=config.STT_MODEL, file=buf, prompt=STT_HINT,
                                              language="en").text.strip()
    # on noise the model sometimes just reads the hint back; 4+ words so a bare "Juno" still counts
    if len(text.split()) >= 4 and text.rstrip(".") in STT_HINT:
        return ""
    return text


def chat(messages, tools=None, model=None):
    """Yields ("text", chunk) as the reply streams in, then ("tool_calls", [...]) if any."""
    extra = {"tools": tools} if tools else {}
    if (model or config.LLM_MODEL).startswith("google/"):  # reasoning can't be turned off; minimal + fastest provider saves ~0.7s
        extra["extra_body"] = {"reasoning": {"effort": "minimal"}, "provider": {"sort": "latency"}}
    # "with" so that when the caller stops reading early, the request is dropped too
    with client.chat.completions.create(
        model=model or config.LLM_MODEL, messages=messages, stream=True, **extra
    ) as stream:
        calls = {}
        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                yield "text", delta.content
            # tool calls arrive in pieces, stitch them together by index
            for tc in delta.tool_calls or []:
                c = calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                c["id"] = tc.id or c["id"]
                if tc.function:
                    c["name"] += tc.function.name or ""
                    c["args"] += tc.function.arguments or ""
        if calls:
            yield "tool_calls", [calls[i] for i in sorted(calls)]


def speak(text: str) -> bytes:
    # raw int16 mono at config.TTS_SAMPLE_RATE
    return client.audio.speech.create(
        model=config.TTS_MODEL, voice=config.TTS_VOICE, input=text, response_format="pcm"
    ).content
