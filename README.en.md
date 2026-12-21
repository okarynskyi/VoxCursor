<div align="center">
  <img src="assets/logo.png" alt="VoxCursor Logo" width="96" height="96" />
  <h1>VoxCursor</h1>
  <p><a href="README.md">🇺🇦 Українська</a> &nbsp;|&nbsp; 🇬🇧 English</p>
  <p><b>Global voice dictation for Windows in Ukrainian (and 87+ other languages) directly at your cursor, powered by Google Gemini Transcribe Live 1</b></p>

  <p>
    <a href="https://github.com/okarynskyi/VoxCursor/releases/latest/download/VoxCursor_Setup_1.0.1.exe">
      <img src="https://img.shields.io/badge/%E2%AC%87_Download_VoxCursor_Setup_1.0.1.exe-Windows_10%2F11_(x64)-4F46E5?style=for-the-badge" alt="Download VoxCursor Setup" />
    </a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%2064--bit-0078D6?style=flat-square&logo=windows" alt="Windows 10/11 x64" />
    <img src="https://img.shields.io/badge/Powered%20by-Gemini%20Transcribe%20Live%201-06B6D4?style=flat-square&logo=google" alt="Gemini Transcribe Live 1" />
    <img src="https://img.shields.io/badge/License-MIT-22C55E?style=flat-square" alt="MIT License" />
  </p>

  <p>🎬 <a href="promo/VoxCursor_Promo_9x16.mp4"><b>Watch short video guide (Ukrainian)</b></a></p>
</div>

---

## Why VoxCursor?

Built-in Windows voice typing (`Win + H`) does not support Ukrainian, while local offline models often struggle with natural speech, misspell endings, or break when English technical terms (`Telegram`, `Docker`, `PhpStorm`, `commit`) appear inside Ukrainian sentences.

**VoxCursor** solves this: place your cursor in **any text field** (Telegram, Chrome, Slack, PhpStorm, VS Code, Notion, Word), press **`Alt + Space`**, speak naturally — and clean, properly punctuated text is instantly inserted right at your cursor.

---

## Key Features

- **High-accuracy Ukrainian + 88 languages** — powered by Google's real-time **`gemini-transcribe-live-1`** model over WebSocket. Seamlessly handles mixed Ukrainian and English technical vocabulary.
- **`SMART` mode** — automatically removes filler words, fixes self-corrections, and adds proper punctuation. Switch to literal `VERBATIM` mode anytime.
- **Two activation modes**:
  - **Toggle**: press hotkey to start listening → press again to insert text at the cursor.
  - **Push-to-Talk**: hold hotkey while speaking → release to insert text.
- **Keyboard-layout independent** — hotkeys work consistently regardless of which layout (`UKR` or `ENG`) is active in Windows.
- **Non-intrusive floating indicator** — a sleek translucent overlay at the bottom (or top) of the screen shows microphone level and live transcript without stealing focus from your active window.
- **Custom glossary** — add project names, brands, or technical terms so the model always spells them accurately.
- **Secure API key storage** — your API key is encrypted on disk via **Windows DPAPI** (`CryptProtectData`), and your previous clipboard content is automatically restored after pasting.

> **Note (online operation):** VoxCursor uses Google's cloud Gemini model, so an **internet connection is required**. Bandwidth usage is minimal (~190 KB per minute of speech), so it works reliably even over a slow mobile connection.

---

## Installation (No Python Required)

1. Download the installer **[VoxCursor_Setup_1.0.1.exe](https://github.com/okarynskyi/VoxCursor/releases/latest/download/VoxCursor_Setup_1.0.1.exe)** (or from the [Releases](https://github.com/okarynskyi/VoxCursor/releases) page).
2. Run the setup wizard (no Python or administrator rights required).
   > *Windows SmartScreen note:* Because this is an independent open-source app without a paid code-signing certificate, Windows may show a SmartScreen prompt on first launch. Click **More info → Run anyway**.
3. Once launched, the microphone icon appears in the system tray and the **Settings** window opens.

---

## Connecting a Free Gemini API Key (1 Minute)

VoxCursor requires your personal Google AI Studio API key:

1. Go to **[Google AI Studio — API Keys](https://aistudio.google.com/apikey)** and sign in with your Google account.
2. Click **Create API key**, create a new project if needed, and copy the generated key (starts with `AIza...`).
3. Open **VoxCursor → Settings** (double-click the microphone icon in the system tray).
4. Paste the key into the **API Key** field → click **Test connection** → click **Save**.

### Free Tier vs. Paid Tier

- **Free Tier has no expiration date** (it is not a time-limited trial and **does not require a credit card**). It is more than enough for everyday personal dictation.
- **Free Tier limits:**
  1. Rate limit of up to **50,000 tokens per minute** (1 minute of dictation uses only ~1,500–2,000 tokens).
  2. Under Google's Free Tier terms, Google may use requests to improve its products.
- **When to use Paid Tier:** if you need higher rate limits or **strict data privacy** (guaranteed no training on your audio), you can enable billing (*Set up billing*) in Google AI Studio anytime. Pay-as-you-go pricing is only ~$0.0064 per minute of dictation.

---

## Controls & Hotkeys

| Action | Default Hotkey | Description |
| :--- | :--- | :--- |
| **Start / Stop dictation** | `Alt + Space` | **Toggle**: press to start, press again to insert text. **Push-to-Talk**: hold while speaking, release to insert. |
| **Cancel recording** | `Esc` | Immediately cancels recording without inserting text. |
| **Open Settings** | Double-click tray icon | Change hotkey (`Alt+Space`, ``Alt+` ``, `Alt+Q`, ``Ctrl+` ``, `F9`, or custom), microphone, glossary, autostart. |

Right-clicking the tray icon lets you switch `Toggle / Push-to-Talk`, `SMART / VERBATIM`, or **copy the last dictated text** in one click.

---

## System Requirements

- **OS**: Microsoft Windows 10 or Windows 11 (**64-bit**: x64 or ARM64).
- **Hardware**: Any microphone and an internet connection.

---

## Running & Building from Source (Developers)

```powershell
# 1. Clone the repository
git clone https://github.com/okarynskyi/VoxCursor.git
cd VoxCursor

# 2. Create a virtual environment (Python 3.11 - 3.13) and install dependencies
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Run the app
.\.venv\Scripts\python.exe run.py
```

- Build portable `dist\VoxCursor.exe`:
  ```powershell
  .\build_exe.ps1
  ```
- Build Windows installer `dist\VoxCursor_Setup_1.0.1.exe` (requires [Inno Setup 6/7](https://jrsoftware.org/isinfo.php)):
  ```powershell
  .\build_installer.ps1
  ```

---

## License

Distributed under the **[MIT License](LICENSE)**. Third-party library licenses are listed in [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
