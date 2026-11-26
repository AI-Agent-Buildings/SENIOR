# AERIS Voice Assistant – setup

Two pieces:
- **AERIS_Voice_Assistant.json** is the n8n workflow. It turns voice recordings into text (Gemini), understands the command, reads Home Assistant and switches devices.
- **VA.html** is the phone app: a microphone button, spoken replies, English and Arabic. It is hosted at https://ai-agent-buildings.github.io/AI-AGENT-IN-BUILDINGS/VA.html

The workflow only calls Home Assistant's standard `turn_on` / `turn_off` services and reads states. It changes nothing in the Home Assistant configuration or the digital twin.

## 1. n8n workflow
1. In n8n, go to **Workflows → Import from file** and choose `AERIS_Voice_Assistant.json`.
2. Open **Get All States** and **Call HA Service**. Select your existing **Home Assistant account** credential in both.
   Then open **Transcribe (Gemini)** and **Transcribe (backup model)** and select your existing **Google Gemini** credential in both (the same one the Agentic AI workflow uses). If Google ever retires the model name `gemini-flash-latest` in its URL, swap in a current Flash model.
3. Open **Parse Command**. In the CONFIG block at the top:
   - Change `ACCESS_KEY` to your own secret.
   - Check the smart-plug entity IDs in Home Assistant (**Settings → Devices & services → Entities**): coffee machine, microwave, water dispenser, kettle and printer. The lights, TV, presence sensors and climate sensor already use the names from the university system.
   - The printer has no plug yet. Until it does, the assistant replies "I can't find the printer…".
4. **Publish / activate** the workflow. Your app URL is the *production* webhook: `https://<your-n8n>/webhook/voice`.

## 2. Phone app
1. Host `VA.html` over **https**, because browsers only allow the microphone on secure pages. The easiest way is GitHub Pages:
   - make a new repository and upload `VA.html`;
   - go to **Settings → Pages** and choose to deploy from the `main` branch;
   - the app's address is `https://<user>.github.io/<repo>/`.
2. Open that address on the phone, then use **Share → Add to Home Screen** (iPhone) or **⋮ → Add to Home screen** (Android).
3. Tap ⚙︎, paste the webhook URL and access key, then tap **Test connection**.
4. How the mic hears you:
   - **Android / desktop Chrome:** the browser's own speech recognition (instant).
   - **iPhone, or any browser that refuses its speech service:** the app records a short clip (it stops by itself when you pause) and n8n transcribes it with Gemini. This needs the live n8n connection.
   - You can force either one in Settings → Voice input. In Demo mode on iPhone, use the 🎤 on the keyboard instead.

**Remote control:** the phone talks to n8n, and n8n talks to Home Assistant. To use the app off campus, n8n must be reachable from the internet (n8n Cloud, or a tunnel to the university server) and n8n must be able to reach Home Assistant.

**Hands-free conversation** (on by default, in Settings): tap the mic once and talk. AERIS answers out loud, then listens again by itself, like Siri. Tap while it is speaking to interrupt it. Say "thanks", "stop" or "bye" (or "شكراً" / "خلاص") to finish, or tap ✕. If you say nothing for about 5 seconds, it stops listening.
For a nicer voice on iPhone, download an enhanced voice: Settings → Accessibility → Spoken Content → Voices → English (e.g. Ava or Samantha, Enhanced) and Arabic (Majed). The app picks the best installed voice automatically.

**Demo mode** (in Settings) runs the same logic on the phone with simulated devices. Use it to present without a connection.

## If a voice message says it "couldn't turn the recording into text"
The app now shows the reason under the reply. The usual causes:
- **"Gemini is very busy" / 503:** Google's servers are overloaded for a moment. The workflow already retries 3 times and then tries a backup model (`gemini-flash-lite-latest`), so just try again shortly.
- **"no credential":** open **Transcribe (Gemini)** in n8n and select your Gemini credential, then save.
- **"run out of free requests" / 429:** the Gemini key's free quota is used up (the Agentic AI workflow shares it). Wait a minute, or use a second Gemini key just for the voice assistant.
- **"rejected the API key" / 400 / 403:** the Gemini credential's key is wrong or restricted.
- **"model isn't available" / 404:** in the Transcribe node's URL, change `gemini-flash-latest` to `gemini-2.5-flash`.
In n8n, **Executions** shows every request, and the red node in a failed run shows the full error.

## What you can say
| Type | English | Arabic |
|---|---|---|
| Switch | "turn off the lab light", "switch on the corridor TV", "turn on the coffee machine and the microwave", "turn off all the lights" | "أطفئ إضاءة المختبر"، "شغّل ماكينة القهوة" |
| Readings | "what's the temperature / humidity / pressure?", "is anyone in the mailroom?", "is the lab door open?", "how much power is the water dispenser using?" | "كم درجة الحرارة؟"، "هل يوجد أحد في غرفة البريد؟" |
| Overview | "what's on right now?" | "ما الذي يعمل الآن؟" |

## Safety rules built in
- **Occupied rooms:** turning a light or the TV off while the presence sensor shows someone in the room asks "Turn it off anyway?" first. Answer by voice ("yes" / "no") or with the buttons.
- **Fridge:** it is never switched by voice.
- **Access key:** requests without the correct key are refused.
- **Device problems:** unavailable or missing devices are reported instead of failing silently. If Home Assistant is offline, the assistant says so.

## Tested
The workflow was run end to end on n8n 2.45 against a mock Home Assistant API, covering:
- switching, the confirmation flow, Arabic commands and readings;
- missing and unavailable devices, a wrong key and Home Assistant offline;
- the browser CORS pre-check from another domain.

The app was tested at phone size in both live and demo modes.
