# FRN Client

[Русский](README.md) · **English**

FRN Client connects a Windows PC to Free Radio Network (FRN). Listen to a network, see which station is speaking, talk using push-to-talk (PTT) or voice activation (VOX), and send public or private messages. The interface is in Russian. This guide pairs the on-screen labels with their English meanings.

[Quick start](#quick-start) · [Connections](#connections) · [Profiles](#profiles) · [Server directory](#server-directory) · [On the air](#on-the-air) · [Audio and radio gateway](#audio-and-radio-gateway) · [Accounts and privacy](#accounts-and-privacy) · [Troubleshooting](#troubleshooting) · [Tests and builds](#tests-and-builds)

## Quick start

You can hear your own voice on the `Echo` network with a microphone, headphones and a server running on the same PC. Voice calls use the Microsoft GSM 6.10 codec supplied with Windows.

1. Start `FRNServerManager.exe` and click **Запустить** (Start). Select the **Echo** row and click **Копировать адрес** (Copy address). For server installation and setup, see the [FRN Server guide](https://github.com/vladimirpichugin/frn-server/blob/master/README.en.md).
2. Open `FRNClient.exe` or [run the client from source](#run-from-source). Go to **Подключение** (Connection) and click **Вставить адрес** (Paste address). If you are using the console server with its default settings, enter `127.0.0.1` under **Адрес** (Address), `10024` under **Порт** (Port) and `Echo` under **Начальная сеть** (Initial network).
3. Enter a call sign or name in **Позывной или имя**. Leave **Логин или почта** (Login or email) and **Пароль** (Password) blank for local guest access.
4. Open **Звук** (Audio) and select your microphone and headphones. Leave VOX and the radio gateway off for this test.
5. Click **Подключиться** (Connect). On **Эфир** (On the air), hold **Говорить (PTT)** (Talk), say a few words and release the button. The TX meter should move while you speak. When the server plays your voice back to you, the RX meter should move.

### Run from source

Use 64-bit Python 3.15.3 with Tcl/Tk on Windows and install `uv`. Open PowerShell in the client repository and run the following commands. The first command installs the versions recorded in [uv.lock](uv.lock).

```powershell
uv sync --frozen
uv run --frozen python client.py
```

## Connections

![Connection profile with the selected network, password visibility button and optional Windows password storage](docs/screenshots/connection.png)

**Вставить адрес** (Paste address) fills in the connection form. Review the fields before clicking **Подключиться** (Connect).

| Clipboard text | Address | Port | Initial network |
| --- | --- | --- | --- |
| `127.0.0.1:10024 / Echo` | `127.0.0.1` | 10024 | Echo |
| `[::1]:10024 / Test` | `::1` | 10024 | Test |
| `radio.example.org:10025` | `radio.example.org` | 10025 | Your current selection |

In PC mode, **Восстанавливать соединение** (Reconnect automatically) retries a dropped connection at increasing intervals, from 1 second up to 30 seconds. An authentication rejection stops retries.

For Cyrillic text, select UTF-8 under **Кодировка** (Encoding) on the client and configure the server to match. Some older software requires Windows-1251 or Latin-1. Changes to the address, name and encoding take effect on the next connection.

### Profiles

Create separate profiles for home and club use, even if both registrations use the same server. When you upgrade, **Основной** (Main) starts with your existing settings.

1. Open **Подключение** and click **Новый…** (New). Name the profile. It starts on the same server and network with empty account fields, VOX off and radio gateway mode off.
2. Select the destination and sign-in method. Enter your call sign, login or email and password. Click the eye to reveal the password for 15 seconds. Click again or press `Esc` to hide it sooner.
3. Optionally select **Запомнить пароль в Windows** (Remember password in Windows). Click **Сохранить** (Save) or **Подключиться** (Connect). Each profile also keeps your country, city, description, encoding and audio settings.
4. Disconnect to switch profiles using the **Профиль** list. The client remembers the last selection on restart. Click the name in the sidebar to return to the connection settings.

**Сохранить как…** (Save as) copies the current form into a separate profile. This is useful when only the server and login differ. Use **Ещё** (More) to rename a profile, revert unsaved edits or delete the local profile. Deleting a profile leaves the server registration intact.

Changing the address, port, login or sign-in method clears the password field. To undo an edit, choose **Ещё → Вернуть сохранённые данные…** (More → Restore saved settings). To forget a saved password, clear the checkbox and click **Сохранить**.

### Server directory

Open **Подключение → Каталог серверов** (Connection → Server directory) to fetch networks from `sysman.freeradionetwork.eu:10025`. The screenshot uses sample data.

![FRN server directory with country groups, TCP connection times in milliseconds and starred networks](docs/screenshots/directory.png)

- Click **☆ / ★** or press Space on a row to toggle a favorite. Changes take effect immediately. To add a private network, click **Добавить** (Add) next to **Избранное** (Favorites). Profiles share the list, which stores only the address, port and network. **Только избранное** (Favorites only) includes saved networks missing from the current directory.
- Click **Измерить пинг** (Measure ping) to time TCP connections to public servers matching your filters. The client sends no login data. Networks on the same host and port share one result. The client reuses measurements for 30 seconds. Enable **Пинг TCP при открытии** (TCP ping on open) once to repeat this automatically whenever you open or refresh the directory.
- **Россия** (Russia) appears first. Once measurements finish, each country lists the quickest servers first. Other countries follow in order of their best time. The [FRN directory](https://freeradionetwork.eu/frnprotocol.htm) omits physical server locations. The client estimates the country from the domain suffix or a majority of recognized participant countries. Unknown locations appear last.
- Press `Ctrl+F` to search by country, address, port or network. Press `F5` to refresh. Double-click a network or press Enter to fill in the form. Review the destination and sign-in method before connecting.

## On the air

![On the air page showing three participants on the Moscow network, the active speaker highlighted, the RX and TX meters, PTT and public chat](docs/screenshots/air.png)

For a two-way conversation, select `Test` under **Сеть** (Network) at the top of the page. Connect a second participant to the same network under a different name. To connect from another computer, first configure accounts and the listening address as described in the [FRN Server guide](https://github.com/vladimirpichugin/frn-server/blob/master/README.en.md).

Hold **Говорить (PTT)** with the mouse or hold the space bar on **Эфир**. The client sends voice once the server grants permission. Switching pages or moving focus away from the window ends manual transmission. The space bar works normally while you type in chat.

| **Мой статус** (My status) | What you can do |
| --- | --- |
| **Доступен** (Available) | Listen and talk when the server allows it |
| **Только слушаю** (Listen only) | Listen with the microphone off |
| **Отсутствую** (Away) | Pause both incoming and outgoing audio |

**Chat.** Choose **Общий чат** (Public chat) to write to the network. For a private message, double-click a participant or select their name above the chat. Check the recipient before clicking **Отправить** (Send). If the recipient leaves, the client clears the private draft. Changing networks clears the chat history.

**Moderation.** Administrators can select a participant and open **Действия** (Actions) to revoke or restore transmit permission, disconnect a participant, or block them. The menu also provides access to the block list for unblocking users. Available commands depend on the server.

## Audio and radio gateway

On **Звук** (Audio), click **Найти устройства** (Scan for devices) to refresh the lists. The client marks a disconnected device as unavailable. In PC mode, you can select the Windows default device. The level controls affect this application only.

### Voice activation

**Включать передачу голосом (VOX)** enables voice activation. When VOX is listening, background sounds can start a transmission. Set **Порог срабатывания** (Trigger threshold) above the ambient noise level and use headphones to prevent feedback.

When the input reaches the threshold, the client includes the preceding 200 ms of audio if available. Transmission ends after 600 ms of silence. Voice activation pauses during playback.

### Connect a radio

**Радиошлюз** (Radio gateway) is designed for radios with hardware VOX. Incoming network audio can key the transmitter. Check the cables and levels before going on the air. Use PC mode and headphones for `Echo` tests because the server sends your voice back to the selected output.

1. Disconnect from the server. Under **Радиошлюз**, select **Включить** (Enable) and turn on VOX. Choose specific devices under **Вход станции (RX)** (Receiver input) and **Выход станции (TX)** (Transmitter output). Dedicate the output to the radio and route Windows notifications elsewhere.
2. In **Частота и канал** (Frequency and channel), enter an FRN station description such as `446.03125FM CTC131.8`. Other participants see this description. Set the frequency and hardware VOX on the radio itself.
3. Connect and confirm the network, channel and audio devices. The client resumes listening to the radio 1.5 seconds after the last incoming network voice packet. Switching networks prompts for confirmation again. Reconnect manually after a dropped gateway connection.

This version lacks serial-port PTT, CAT and squelch-line control.

## Accounts and privacy

**Standalone server.** Use direct sign-in with **Динамический пароль FRN** (Dynamic FRN password) off. If the administrator has set up accounts, enter the assigned login in **Логин или почта** (Login or email) and the server password in **Пароль** (Password). The standalone FRN Server manages its own accounts.

**Public account.** Enable **Динамический пароль FRN**. The System Manager receives your email address and primary password. The selected server receives a temporary password. If the request fails, sign-in stops. To request a password by email, select an external server while disconnected, enable the dynamic password option and click **Запросить пароль FRN…** (Request FRN password). Review your profile details before confirming the request.

FRN carries credentials, voice and chat over unencrypted TCP. Use a separate password and a trusted connection such as a VPN for private networks.

The client saves profiles, logins and favorites in `%LOCALAPPDATA%\FRNClient\settings.json`. Password storage is off by default. If enabled, Windows DPAPI encrypts each saved password for the current Windows user with a binding to the profile and sign-in details. You may need to enter the password again on another PC. Temporary FRN passwords, chat history and voice recordings stay off disk.

## Troubleshooting

Open **Диагностика** (Diagnostics) to see events from the current session. The client keeps `client.log` and up to three 1 MB backups in `%LOCALAPPDATA%\FRNClient`.

| Symptom | What to check |
| --- | --- |
| Paste address fails | Copy one line containing the host and port. Enclose an IPv6 address in square brackets. An invalid entry leaves the form intact. |
| The server is unreachable | Check that the server is running. If it chooses a port automatically, copy the address after startup. Use `127.0.0.1` only when the server runs on the same PC. |
| Echo is silent | Select **Доступен** (Available), check for TX activity while speaking and release PTT. If RX moves, check the selected output and volume under **Звук** (Audio). |
| The log reports a GSM 6.10 error | Check that Windows makes the Microsoft GSM codec available to the client. The self-test below exercises encoding and decoding without a microphone. |

## Tests and builds

The client uses Tk 9, WinMM and Microsoft GSM 6.10. The documented Windows test environment was Windows 10 x64, build 19045. After [setting up the source tree](#run-from-source), run these checks in PowerShell.

```powershell
uv run --frozen python client.py --self-test
uv run --frozen ruff check
uv run --frozen pytest -q
```

The self-test uses temporary settings, switches between pages in a hidden window and encodes and decodes a synthetic 440 Hz tone. An exit code of 0 means success. The client/server integration tests use a sibling checkout at `..\frn-server`. If it is absent, pytest skips those tests. A local simulator handles System Manager requests during testing.

To check the complete Echo round trip, start a local guest server with the `Echo` network enabled. Replace `10024` with its actual listening port if needed.

```powershell
uv run --frozen python client.py --self-test --test-port 10024
```

Build the standalone executable with the supplied PowerShell script.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

The script checks the Python and product versions, creates the icon, embeds the DPI manifest and runs the packaged self-test before copying the executable to `dist\FRNClient.exe`.

See [Free Radio Network interoperability](docs/interop.en.md) for packet formats, independent client tests and the limits of the compatibility checks.

## Related projects

[FRN Audio Monitor](https://github.com/vladimirpichugin/frn-audio-monitor/blob/master/README.en.md) lets you hear both sides of a radio gateway on separate speakers. [DIY HAM Radio Repeater](https://github.com/vladimirpichugin/ham-radio-repeater/blob/master/README.en.md) records and replays messages on one radio without an FRN server.
