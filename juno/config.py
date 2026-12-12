# Settings come from the environment so nothing secret lives in the repo.
import os

OPENROUTER_API_KEY = os.environ["OPENROUTER_API_KEY"]
OPENROUTER_URL = "https://openrouter.ai/api/v1"

STT_MODEL = os.environ.get("JUNO_STT_MODEL", "openai/gpt-4o-transcribe")
LLM_MODEL = os.environ.get("JUNO_LLM_MODEL", "google/gemini-3.5-flash-lite")  # hears audio, calls tools
LLM_HEARS = os.environ.get("JUNO_LLM_HEARS", "1") == "1"  # LLM gets the audio clip itself; 0 for text-only models like Haiku
TEXT_MODEL = os.environ.get("JUNO_TEXT_MODEL", "anthropic/claude-haiku-5.5")  # follow-ups and barge-ins: better at passing
TTS_MODEL = os.environ.get("JUNO_TTS_MODEL", "elevenlabs/eleven-flash-v2.5")
TTS_VOICE = os.environ.get("JUNO_VOICE", "george")

WAKE_WORD = "juno"
TTS_SAMPLE_RATE = 24000  # what eleven-flash returns for pcm
VAD_THRESHOLD = int(os.environ.get("JUNO_VAD_THRESHOLD", "800"))  # tune on the robot
ROBOT_HOST = os.environ.get("JUNO_ROBOT_HOST", "localhost")
PINCHTAB_URL = os.environ.get("PINCHTAB_URL", "http://localhost:9867")
PINCHTAB_TOKEN = os.environ.get("PINCHTAB_TOKEN")  # only if your pinchtab requires one
CONTROL_PORT = int(os.environ.get("JUNO_CONTROL_PORT", "8080"))
WAKE = os.environ.get("JUNO_WAKE", "")  # "oww" turns on the local hey Juno detector
CONTROL_KEY = os.environ.get("JUNO_CONTROL_KEY")  # phone opens /?key=...; unset means anyone on the wifi
