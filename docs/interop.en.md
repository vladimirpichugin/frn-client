# Free Radio Network interoperability

[Русский](interop.md) · **English** · [Back to the client guide](../README.en.md)

FRN Client 0.1.0 targets direct connections to a private server. The feature set reflects behavior shared by several clients and servers. Command usage statistics and reliable installation rankings were unavailable.

## References and design decisions

| Reference | What informed the implementation |
| --- | --- |
| [Draft FRN 2014000 protocol](https://freeradionetwork.eu/frnprotocol.htm) | Sign-in (`CT`), temporary password (`DP`), directory (`SM`), password email request (`IG`), status (`ST`), chat (`TM`), binary packets and administrator commands |
| [FRN client manual](https://freeradionetwork.eu/frn_client_user_manual.htm) and [radio interface guide](https://freeradionetwork.eu/interface.htm) | PC and gateway modes, push-to-talk, software VOX on the receiver input and the delay before VOX resumes |
| [FRN server manual](https://freeradionetwork.eu/frn_server_user_manual.htm) | Networks, participants, access control and transmission time limits |
| [Java FRN Client](https://freeradionetwork.de/frn_client.html) and [Java FRN Server](https://freeradionetwork.de/frn_server.html) | Network directory, station and message management in the graphical interface, and console server startup |
| [SvxLink FRN module](https://github.com/sm0svx/svxlink/blob/master/src/svxlink/modules/frn/QsoFrn.cpp) and [discussion of the delay after transmission](https://github.com/sm0svx/svxlink/issues/228) | Distinguishing a transmit request from the end of a transmission and preserving the final audio block |
| [N8-WalkiTalki FRN source](https://github.com/dhartmann1979/N8-WalkiTalki/blob/27f590a602a4ed143e163f1ee61a13d2755d4e43/src/frn/frn_client.c) | Byte order, `DT3` and `DT4` fields, voice exchange and the end of a transmission. This client also served as an independent implementation for testing. |
| [frn-py](https://github.com/george-hopkins/frn-py) | Parsing servers, networks and users in the directory response |

## Protocol

The client sends text over TCP with CRLF line endings and advertises protocol version `2014000`. The `CT` sign-in command specifies the network and call sign. After a successful sign-in, the client sends `RX0`.

The `DT3` station list contains station IDs. A voice packet identifies the speaker by their **one-based position** in the latest list, encoded as a two-byte integer with the most significant byte first. Public and private chat use station IDs for addressing.

### Voice transmission

1. Pressing PTT sends `TX0` to request permission to transmit. The client holds captured audio in a bounded buffer until the server grants permission with `DT1`.
2. Each 200 ms of audio starts as 1,600 mono 16-bit PCM samples at 8 kHz. The client sends `TX1` followed by 325 bytes of GSM 6.10 WAV49 data.
3. The client pads a partial final block with silence, sends it and returns to receive mode with `RX0`.

The draft protocol also lists `TX0` as an end-of-transmission command. For compatibility with SvxLink and N8, `TX0` during an active transmission represents a pause.

## Verification results

These are the results recorded for the 0.1.0 compatibility tests.

- **Windows build.** Tests ran on Windows 10 x64, build 19045, with Python 3.15.3 and Tk 9. They covered display scaling from 100% to 200% and launching the standalone executable outside the project directory.
- **Independent client.** The N8 FRN client source was compiled locally with an I/O adapter. It signed in to the private Python server, retrieved participant and network lists, changed status, exchanged public and private messages with the Python client, sent and received audio, and exercised Echo. The runs used ASCII text encoded as UTF-8 and accented characters in Latin-1. Russian chat was tested between Python implementations. The distributions exclude N8 code and external test tools.
- **Audio comparison.** Across ten test blocks, the Windows codec and FFmpeg with `libgsm_ms` produced identical output for the test signals, totaling 3,250 bytes of GSM and 32,000 bytes of decoded PCM. Three blocks matched in each direction between N8 and the Python implementation.
- **Session behavior.** Tests covered releasing PTT before the server replied, discarding buffered audio after a refusal, timers, automatic reconnection in PC mode, half-duplex VOX, network isolation, long transmissions, user blocks and authentication failures.
- **System Manager.** A local protocol simulator checked request contents and the handling of successful and unsuccessful responses. The tests sent no real email.

## Scope and limits

The test run excluded physical sound cards, radio hardware, older Windows 10 releases and connections to public servers. The independent N8 tests cover the exchanges described above. Other FRN implementations may behave differently.

The standalone server authenticates its own users and does not register with the public System Manager. The implementation lacks standby server support, inter-server synchronization, remote assignment of owner privileges and serial-port radio control.
