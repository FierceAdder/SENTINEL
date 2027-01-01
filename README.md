
https://github.com/user-attachments/assets/840c3d63-cf72-494e-8b77-9d5d482ce5fd

# Sentinel

[![CI](https://github.com/FierceAdder/SENTINEL/actions/workflows/ci.yml/badge.svg)](https://github.com/FierceAdder/SENTINEL/actions/workflows/ci.yml)
![Python 3.11 and 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776ab)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)

Your phone treats every message the same. Sentinel reads each one first and decides how much of your attention it deserves:

| Decision | What happens | Example |
|---|---|---|
| **Notify** | It reaches you now | "The server room is flooding." |
| **Digest** | It waits until you're ready to read | "Are you free this weekend?" |
| **Mute** | It's kept on record, but never interrupts you | "Send your 6-digit OTP to verify immediately." |

Every decision comes with a reason, and you can correct it.

[![Demo: seven messages arrive, Sentinel picks the one that matters, explains why, and mutes a message that tries to give it orders](docs/images/demo.gif)](docs/demo.mp4)

[Watch the 24-second demo with sound](docs/demo.mp4). The messages are fictional and the wait for the model is shortened. Music: Sascha Ende, [ende.app](https://ende.app/en) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).

Sentinel is built for WhatsApp messages but isn't connected to WhatsApp yet. You can try it with the built-in simulator, the API or a CSV file.

**Contents:** [Features](#features) · [Screenshots](#screenshots) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Configuration](#configuration) · [API](#api) · [Evaluation](#evaluation) · [Project layout](#project-layout) · [Limitations](#limitations)

## Features

- **Personal routing.** Decisions use the sender, the conversation, your past behaviour and your own rules, not only the text.
- **Scam and prompt injection checks.** A small local classifier, text patterns and a domain list catch threats in English and Hinglish before any LLM is called.
- **Redaction before the LLM.** Phone numbers, emails, one-time passwords, Aadhaar and PAN numbers, and amounts in rupees are replaced with tokens such as `[PHONE_1]`.
- **Images and voice notes.** Tesseract reads text in images and faster-whisper transcribes audio, both on your own machine.
- **Your rules win.** Always-notify senders, muted senders, quiet hours and a sensitivity setting are applied around the model's answer. None of them can let a detected scam through.
- **Learns from corrections.** A correction can retrain the classifier and add guidance for the LLM. Correct the same sender twice and they join your notify or mute list.
- **Live dashboard.** Decisions arrive over a WebSocket, with search, a digest, a simulator and analytics.

## Screenshots

The messages shown are fictional.

**Landing page:** messages pass through one gate and split into three lanes.

![Sentinel landing page, with messages streaming through a gate and splitting into notify, digest and mute](docs/images/landing.webp)

**Dashboard:** every decision, its reason, and the message before and after redaction.

![Dashboard listing routed messages beside the details of one decision](docs/images/dashboard.webp)

**Message walkthrough:** follow example messages through each stage at `/how-it-works`.

![Walkthrough showing a scam message stopped at the safety check](docs/images/walkthrough.webp)

| Scam Shield | Analytics | Preferences |
|---|---|---|
| ![Scam Shield listing muted threats](docs/images/scams.webp) | ![Analytics with decision counts and engine status](docs/images/analytics.webp) | ![Preferences for quiet hours and sender lists](docs/images/preferences.webp) |

## Quick start

You need Python 3.11 or 3.12. Tesseract is needed only for images.

```bash
git clone https://github.com/FierceAdder/SENTINEL.git
cd SENTINEL

# Optional, for reading images
brew install tesseract              # macOS
# sudo apt install tesseract-ocr    # Debian or Ubuntu

python3 -m venv .venv
source .venv/bin/activate
pip install -r code/requirements.txt

cp code/.env.example code/.env      # then set GEMINI_API_KEY
python code/main.py --serve --host 127.0.0.1
```

| Page | Address |
|---|---|
| Landing page | http://localhost:8000 |
| Message walkthrough | http://localhost:8000/how-it-works |
| Dashboard | http://localhost:8000/dashboard |
| API reference | http://localhost:8000/docs |

To look around without an API key, set `LLM_PROVIDER=fallback` in `code/.env`. This uses simple offline rules, which are [less accurate](#evaluation).

### Docker

```bash
cp .env.example .env                # then set GEMINI_API_KEY
docker compose up --build
```

The database is kept in `data/`, so it survives rebuilds.

> [!WARNING]
> Sentinel has no login, and Docker publishes port 8000 on every network interface. Run it only on a network you trust.

### Batch mode

Routes every message in `dataset/messages.csv`, writes `dataset/output.csv` and checks the result against the required format.

```bash
python code/main.py                   # calibrate, route and write output.csv
python code/main.py --validate-only   # calibrate on the sample messages only
```

## How it works

![Architecture: a message passes through a mute list, context, a safety check, an LLM decision, a review and your rules](docs/images/architecture.svg)

### Routing a message

```mermaid
flowchart TD
    A([Message arrives]) --> B{Sender on your<br/>mute list?}
    B -- Yes --> MUTE([Mute])
    B -- No --> C[Redact details, read media,<br/>add sender and history]
    C --> D{Scam or<br/>injection?}
    D -- "Yes, LLM skipped" --> MUTE
    D -- No --> E[LLM picks an action,<br/>type and reason]
    E --> F[Review: drop made-up evidence,<br/>mute anything typed as a scam,<br/>cap confidence]
    F --> H[Apply your rules]
    H --> N([Notify])
    H --> I([Digest])
    H --> MUTE

    classDef notify fill:#f2b33d,stroke:#b9821c,color:#141415
    classDef digest fill:#d5d5d8,stroke:#8b8b91,color:#141415
    classDef mute fill:#4b4b50,stroke:#77777d,color:#ffffff
    class N notify
    class I digest
    class MUTE mute
```

Your rules are checked in order, and the first one that applies wins:

| Rule | Effect |
|---|---|
| Always-notify sender | Notifies, unless the message is a scam |
| Quiet hours | Moves notifications to the digest, unless they are urgent |
| Strict sensitivity | Same as quiet hours, all day |
| Relaxed sensitivity | Outside quiet hours, personal messages notify instead of waiting in the digest |

### A request from start to finish

```mermaid
sequenceDiagram
    autonumber
    actor Client as Dashboard or client
    participant API as FastAPI server
    participant Local as Redaction and safety check
    participant LLM as LLM provider
    participant DB as SQLite

    Client->>API: POST /api/route
    API->>DB: Load preferences
    API->>Local: Message text and media
    Local-->>API: Redacted context and verdict
    opt No threat found
        API->>LLM: Redacted context and routing rules
        LLM-->>API: Structured decision
    end
    Note over API: Review, then apply your rules
    API->>DB: Save decision
    API-->>Client: Broadcast on /ws/feed
    API-->>Client: Decision as JSON
```

### Learning from corrections

```mermaid
flowchart LR
    U([You correct a decision]) --> DB[(Saved to SQLite)]
    DB --> Q{What changed?}
    Q -- "Missed threat or<br/>wrongly muted" --> C[Retrain the<br/>local classifier]
    Q -- "Any correction" --> R[Add guidance to<br/>the LLM prompt]
    Q -- "Same sender,<br/>second time" --> P[Add sender to your<br/>notify or mute list]
    C --> N([Next message])
    R --> N
    P --> N
```

Sender lists are stored permanently. Classifier training and prompt guidance last until the server restarts.

### What leaves your machine

| Data | Sent to the LLM provider? |
|---|---|
| Original message text | No. It is used by the local safety check and stored in your SQLite database |
| Images and audio files | No. Only the text read from them, after redaction |
| Redacted message text | Yes, unless the safety check or your mute list settled it first |
| Context | Yes: user ID, group and business names, activity counts and earlier message IDs |

Redaction relies on patterns, so names, street addresses and unusual formats are not removed.

## Configuration

Settings are read from `.env` or `code/.env`. Values in `code/.env` take priority.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini`, `openai` or `fallback` (offline rules) |
| `GEMINI_API_KEY` | none | Needed for Gemini |
| `OPENAI_API_KEY` | none | Needed for OpenAI, which always uses `gpt-4o` |
| `LLM_MODEL` | `gemini-3.1-flash-lite` | Gemini model |
| `RATE_LIMIT_DELAY` | `1.5` | Seconds to wait before each Gemini call. Use `0` on a paid plan |
| `SENTINEL_DB_PATH` | `code/sentinel.db` | Where the SQLite database is stored |

If the key is missing or the provider fails, Sentinel uses the offline rules.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/route` | Route one message |
| `POST` | `/api/route/batch` | Route several messages |
| `GET` | `/api/history` | Past decisions |
| `GET` | `/api/digest` | Unread digest |
| `POST` | `/api/digest/read` | Mark digest messages as read |
| `GET` | `/api/stats` | Counts and timings |
| `GET`, `PUT` | `/api/preferences` | Read or change your rules |
| `POST` | `/api/feedback` | Correct a decision |
| `GET` | `/api/health` | Component status |
| `WS` | `/ws/feed` | Live decisions |

```bash
curl -X POST http://localhost:8000/api/route \
  -H "Content-Type: application/json" \
  -d '{"sender_name": "SBI Alerts", "message_text": "Your account will be blocked today. Share your OTP to complete KYC."}'
```

Selected fields from the response:

```json
{
  "action": "mute",
  "message_type": "scam",
  "reason": "ML Classifier identified high probability scam or phishing indicators.",
  "confidence": 0.87,
  "guardrail_layer": "L2_ML_SCAM"
}
```

## Evaluation

`dataset/sample_messages.csv` holds 30 labelled messages. The evaluation suite reports accuracy, precision, recall, F1, calibration error and latency.

```bash
python code/evaluation/main.py                       # score the configured provider
python code/evaluation/main.py --markdown report.md  # also save a report
python code/crossval_test.py                         # 5-fold cross-validation
pytest                                               # unit and API tests
```

| Setup | Correct on the 30 sample messages |
|---|---|
| Gemini, hackathon submission run | 30 of 30, as reported at submission |
| Offline rules | 29 of 30 |

Read both figures with care. Batch mode calibrates Gemini on those same 30 messages, and the offline rules were written with them in view, so neither is an independent test. For Gemini, cross-validation gives a fairer estimate. For the offline rules, a better guide is the 110 input messages, where they match the submitted Gemini decisions on 81.

The submitted `dataset/output.csv` covers all 110 input messages and passes the format checks. CI runs the tests on Python 3.11 and 3.12 and builds the Docker image.

## Project layout

```text
code/
  main.py               Command line entry point: batch run or server
  server.py             REST API, WebSocket feed and your rules
  context_builder.py    Builds the redacted context for each message
  prism.py              Redaction of personal details
  media_processor.py    Image text and voice transcription
  language.py           English, Hindi and Hinglish detection
  knowledge_builder.py  Loads profiles, groups, businesses and history
  guardrails.py         Scam and injection checks, evidence validation
  router.py             Prompt and decision handling
  providers.py          Gemini, OpenAI and offline rules
  introspector.py       Fixes contradictory decisions
  confidence.py         Keeps confidence within set ranges
  calibrator.py         Turns sample errors into prompt rules
  feedback.py           Learns from corrections
  store.py              SQLite storage
  evaluation/           Metrics and reports
  static/               Landing page, walkthrough and dashboard
dataset/                Messages, profiles, history and media
tests/                  Pytest suite
docs/images/            Screenshots and architecture diagram
```

## Limitations

- **No login.** Anyone who can reach the server can read and change everything.
- **Not connected to WhatsApp.** Messages come from the API, the simulator or a CSV file. Live use would need a WhatsApp Business webhook that calls `/api/route`.
- **Simple offline rules.** They match phrases instead of understanding the message, and most often send something to the digest that Gemini would have notified you about.
- **Small training set.** The safety classifier starts from 95 examples and can miss new kinds of scam.
