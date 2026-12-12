# Roundtrip the wake word through OpenRouter TTS -> STT to check it
# comes back spelled the same way.
import base64
import json
import os
import sys
import urllib.request

API = "https://openrouter.ai/api/v1"
KEY = os.environ["OPENROUTER_API_KEY"]
TTS_MODEL = os.environ.get("TTS_MODEL", "elevenlabs/eleven-flash-v2.5")
STT_MODEL = os.environ.get("STT_MODEL", "openai/gpt-4o-transcribe")
VOICE = os.environ.get("VOICE", "george")

# say the name inside a sentence, like it'll be said on stage
PHRASES = ["Hey {}, what do you think?", "{}, you're hired."]


def post(path, body):
    req = urllib.request.Request(
        f"{API}{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def speak(text):
    return post(
        "/audio/speech",
        {"model": TTS_MODEL, "input": text, "voice": VOICE, "response_format": "mp3"},
    )


def transcribe(mp3):
    body = {
        "model": STT_MODEL,
        "input_audio": {"data": base64.b64encode(mp3).decode(), "format": "mp3"},
    }
    return json.loads(post("/audio/transcriptions", body))["text"]


def main(names):
    for name in names:
        hits = 0
        for p in PHRASES:
            heard = transcribe(speak(p.format(name)))
            ok = name.lower() in heard.lower()
            hits += ok
            print(f"{'ok  ' if ok else 'MISS'} {name:8} -> {heard!r}")
        print(f"{name}: {hits}/{len(PHRASES)}\n")


if __name__ == "__main__":
    main(sys.argv[1:] or ["Juno"])
