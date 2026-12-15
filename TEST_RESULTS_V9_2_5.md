# v9.2.5 smart Shorts reframing — test results

## Passed focused tests

| Test group | Result |
|---|---:|
| `test_short_smart_reframe` | 5 passed |
| `test_animated_end_card` | 6 passed |
| `test_model_fallback_503 test_cut_audio_regression test_rerender_output` | 5 passed |
| Selected bot integration tests (smart crop, private policy, audio mastering) | 3 passed |

Python compilation passed for `bot.py`, `bot_editorial_pro.py`, `editorial_vision.py`, `short_reframe.py`, `style_profile.py` and included focused tests.

The real FFmpeg fixture verified an actual vertical render at 360x640 using time-varying crop expressions. A bot-level render fixture selected a moving crop when mocked repeat detections were confident. Audio regression, model fallback and targeted rerender tests also passed.

## Limits
The entire legacy `test_bot_editorial_pro` suite was attempted but exceeded the 180-second test run limit during a later FFmpeg caption-render test. A complete run of that suite is therefore not claimed. The patch has not yet been installed/tested on the user's Windows PC, and no real user footage was rendered for this feature.
