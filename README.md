# TTS-Router

Routes Text-to-Speech (TTS) requests to one of many other TTS servers depending on the language of the content.
(specifically tested with GradiumAIs Phonon [Docker](https://github.com/gradium-ai/xn-ptts/tree/main/ptts-openai-server))
Allows user specific voice preferences, if an email is provided in the request header.
As of now, preferences have to be edited manually in the docker volume.
Uses Open-AI compatible API.

[Voice samples](https://huggingface.co/gradium/phonon-voices)

## Setup

GradiumAIs Phonon 40b models are licensed CC-BY-NC,
they ensure your acknowledgment by gating the model.
To get access, sign into HuggingFace, accept the models (e.g.
[en](https://huggingface.co/gradium/phonon-40m-en) &
[de](https://huggingface.co/gradium/phonon-40m-de))
Terms&Conditions and provide a (read-only) HuggingFace-API-Token
in a `.env`-file adjacent to compose.yaml like.

When using the vulkan images of PTTS, depending on the systems rights,
the container must be added to the render group.

To get the system specific group ID use
```bash
$ getent group render | cut -d: -f3
```

Example `.env`
```bash
HF_TOKEN=hf_xKcdD0EsuRm0M
RENDER_GID=105
```


## Test the router

Since we published the router on localhost port 8882, you can inspect it directly.

List all available voices:
```bash
curl -s http://localhost:8880/voices | python3 -m json.tool
```

Example structure:
```json
{
  "languages": {
    "en": {
      "voices": ["..."],
      "aliases": {},
      "default": "default"
    },
    "de": {
      "voices": ["..."],
      "aliases": {},
      "default": "default"
    }
  }
}
```
Test automatic German detection:
```bash
curl -sS -X POST http://localhost:8880/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{
    "model": "tts-1",
    "input": "Guten Morgen! Wie geht es dir?",
    "voice": "default"
  }' \
  -o /tmp/german-test.mp3
```
Test automatic English detection:
```bash
curl -sS -X POST http://localhost:8880/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{
    "model": "tts-1",
    "input": "Good morning! How are you today?",
    "voice": "default"
  }' \
  -o /tmp/english-test.mp3
```
Test explicit language selection:
```bash
curl -sS -X POST http://localhost:8880/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{
    "model": "tts-1",
    "input": "Guten Morgen!",
    "language": "de"
  }' \
  -o /tmp/german-explicit.mp3
```
The router logs should show the selected backend language, user and voice.


## Disclaimer

This was mostly handed to me by AI during a moment of hyperfocus.
Use only inside a compose network where no malice can be found.
