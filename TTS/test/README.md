# Test takes

Generated through the local API (`http://127.0.0.1:8000/api/synthesize`, Libra TTS on ONNX Runtime). Seed `0`, gap `0.3 s`.
Re-create every file with `venv\Scripts\python.exe test\generate.py` on Windows, or `venv/bin/python test/generate.py` on Linux/macOS.

| # | File | Voice | Style | Pace | Lang | Temp | Audio | Gen |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `01-bedtime-story_nina_warm_slow.wav` | nina | warm | slow | auto | 0.5 | 13.68 s | 89.28 s |
| 2 | `02-scared_sofia_frightened.wav` | sofia | frightened | natural | auto | 0.5 | 7.76 s | 29.5 s |
| 3 | `03-hype_sam_excited_fast.wav` | sam | excited | fast | auto | 0.5 | 4.4 s | 19.45 s |
| 4 | `04-sarcasm_jon_wry_temp0_3.wav` | jon | wry | natural | auto | 0.3 | 5.52 s | 19.45 s |
| 4 | `04-sarcasm_jon_wry.wav` | jon | wry | natural | auto | 0.5 | 5.2 s | 21.45 s |
| 4 | `04-sarcasm_jon_wry_temp0_8.wav` | jon | wry | natural | auto | 0.8 | 4.96 s | 17.86 s |
| 5 | `05-whisper_maya_whispering.wav` | maya | whispering | natural | auto | 0.5 | 5.52 s | 24.01 s |
| 6 | `06-documentary_omar_documentary.wav` | omar | documentary | natural | auto | 0.5 | 12.96 s | 52.86 s |
| 7 | `07-morning-cheer_aliya_cheerful_fast.wav` | aliya | cheerful | fast | auto | 0.5 | 6.08 s | 25.51 s |
| 8 | `08-grave-warning_bob_serious.wav` | bob | serious | natural | auto | 0.5 | 8.32 s | 32.13 s |
| 9 | `09-sad_maya_sad_slow.wav` | maya | sad | slow | auto | 0.5 | 6.4 s | 27.38 s |
| 10 | `10-tender_nina_tender.wav` | nina | tender | natural | auto | 0.5 | 6.08 s | 26.24 s |
| 11 | `11-theatrical_sofia_dramatic_slow_temp0_8.wav` | sofia | dramatic | slow | auto | 0.8 | 7.2 s | 28.74 s |
| 12 | `12-mixed-languages_aliya_cheerful.wav` | aliya | cheerful | natural | auto | 0.5 | 7.8 s | 28.64 s |
| 13 | `13-spanish_nina_warm.wav` | nina | warm | natural | es | 0.5 | 5.04 s | 18.95 s |
| 14 | `14-phonetic-respelling_bob_documentary.wav` | bob | documentary | natural | en | 0.5 | 5.28 s | 19.1 s |
| 15 | `15-mixed-hindi-english_aliya_cheerful.wav` | aliya | cheerful | natural | auto | 0.5 | 22.38 s | 71.73 s |

## Scripts

**1 · bedtime-story**

> Once upon a time, in a quiet little village, a lantern glowed in every window. <short pause> And every night, the whole town slept soundly.

**2 · scared**

> Did you hear that? <short pause> Something is moving in the hallway. <gasp> The door... it's opening.

**3 · hype**

> We did it! <laugh> The model is live, and it sounds incredible!

**4 · sarcasm**

> Oh, wonderful. <sigh> Another meeting that could have been an email.

**4 · sarcasm**

> Oh, wonderful. <sigh> Another meeting that could have been an email.

**4 · sarcasm**

> Oh, wonderful. <sigh> Another meeting that could have been an email.

**5 · whisper**

> Shh. <breath> Keep your voice down. Everyone is finally asleep.

**6 · documentary**

> Deep beneath the ocean, the water is cold, dark, and perfectly still. Life here moves slowly, and nothing is wasted.

**7 · morning-cheer**

> Good morning! The sun is out, the coffee is hot, and today is going to be great!

**8 · grave-warning**

> Listen carefully. <long pause> This is not a drill, and we have very little time.

**9 · sad**

> I still keep your letter. <sob> I read it every night, even now.

**10 · tender**

> Come here, little one. <breath> You're safe now, and I'm not going anywhere.

**11 · theatrical**

> And then, <long pause> from the darkness, a single voice began to sing.

**12 · mixed-languages**

> Hello, how are you? नमस्ते, आप कैसे हैं? 你好，很高兴见到你。

**13 · spanish**

> Hola, ¿cómo estás? Espero que tengas un día maravilloso.

**14 · phonetic-respelling**

> The pianist Michael Nye-man composed the score.

**15 · mixed-hindi-english**

> Okay, you won't believe what just happened! <laugh> आज सुबह मैंने अपनी पहली नौकरी की चिट्ठी खोली, और मेरे हाथ काँप रहे थे। I read it three times, just to be sure. <short pause> उन्होंने मुझे चुन लिया, सच में चुन लिया! I'm so happy right now. मैं शब्दों में बता ही नहीं सकता।
