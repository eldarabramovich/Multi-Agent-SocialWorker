feat(publish): crop images to Instagram's range and alert on an invalid token

- images outside 4:5..1.91:1 are center-cropped with a warning instead of failing
- InstagramError keeps Meta's error code; code 190 sends a Telegram alert
- 6 tests: crop sizes including the 4:5 boundary, error code, token never in the message
- README: 34 tests