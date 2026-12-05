# Plain Chinese

Offline Mandarin practice. No INTERNET permission; the only permission is the microphone, and nothing runs when the app is not on screen.

## Tabs

- **Speak** – say something (mic) or type Chinese. You get every word with pinyin and meaning; tap a word for its readings, each character's stroke order, radical, parts and where it comes from. After a recording, every syllable shows how your pitch really moved against the tone's shape.
- **Library** – A1–C2 (old HSK 1–6): 12 everyday topics per level with sentences and words, plus each level's full HSK word list. Search by Chinese, pinyin or English.
- **Quiz** – pick level, topic, words/sentences and a mode: pick the meaning, pick the Chinese, listen and pick, or speak it.

## How speech is judged

Speech recognisers quietly "fix" wrong tones (say 泥号妈 and they print 你好吗), so the app does not trust one:

1. A word model writes the characters.
2. A second, sound-only model writes the syllables it heard (initial + final) with their start times.
3. Tones come from your pitch: an F0 tracker gives a five-point contour per syllable, a small network (`ToneNet.kt`) names the tone, relative to your own voice range (remembered; "Forget my voice range" in the menu).

A sound is **right** when the sound model agrees, **unsure** (grey, never counted as a mistake) when only the word model does, **wrong** when neither does. A tone is called wrong only when the pitch reading is very confident (≥ 0.9) and the app knows the speaker's range (learnt from any utterance of four or more syllables). Standard tone changes (3+3, 不, 一) are accepted.

Measured with the app's own voice (`tools/eval/single_words.py`, `one_syl.py`): a correctly spoken syllable is confirmed 98% of the time in phrases, 97% in two-syllable words, but a correct one-syllable word is misheard about one time in five. So a lone syllable's sound is never called wrong, only "not sure" with what was heard; its tone is still judged.

Tones (`tools/eval/cal_tone.py`, each of 13 voices judged by a network trained on the other 12): the network names the tone right 60–75% of the time on an unheard voice, so the verdict is deliberately cautious. At the 0.9 threshold a correctly said tone is called wrong about 1 time in 80, and only about a quarter of really wrong tones turn red; the rest stay grey and the learner compares the solid line (their pitch) with the dotted one (the tone's shape). The pitch measurement itself is sound: on slow single words of one voice the tone is named right 88% of the time (`sanity_tone.py`).

Limits: evaluated with synthetic voices only, not with real learners.

## Build

```
tools/copy_models.sh                      # models -> app/src/main/assets/models (198 MB, not in git)
.\gradlew.bat testDebugUnitTest assembleRelease            # arm64 + x86_64
.\gradlew.bat assembleRelease -PphoneOnly                  # arm64 only
```

Needs `../PlainShared` and the signing key in `../PlainSigning`. The public source copy leaves out the big files: put `sherpa-onnx-2.0.3.aar` (from the sherpa-onnx releases on GitHub) in `app/libs/` and the models in `app/src/main/assets/models/` (`asr`, `py`, `tts`; names above under Sources).

Data: `tools/.venv/Scripts/python -X utf8 tools/build_data.py` rebuilds `assets/data/*.tsv` from CC-CEDICT, Make Me a Hanzi, the HSK lists and `tools/library/L1..L6.tsv` (the hand-written topic content; `pinyin_fix.tsv` overrides readings).

Tone network: `tools/eval/gen_tone_data.py` makes samples, `WRITE=1 python train_tone.py tone/*.npz` writes `ToneNet.kt`. `pitch.py` must stay the twin of `Pitch.kt`.

Debug self-test (voice speaks, app listens to it): `adb shell am start -n app.plain.chinese/.SpeakActivity --es selftest "你好吗"`.

## Sources and licences

- sherpa-onnx 2.0.3 (Apache-2.0) with: zipformer-ctc-small-zh (words), kws-zipformer-wenetspeech-3.3M (sounds), matcha-icefall-zh-baker + vocos (voice). The Baker voice data is for **non-commercial use**.
- CC-CEDICT (CC BY-SA 4.0), Make Me a Hanzi (LGPL / Arphic PL), HSK word lists.
- Word meanings are in English only; the interface is English / Türkçe.
