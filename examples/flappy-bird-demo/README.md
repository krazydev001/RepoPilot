# Flappy Bird bug demo

A tiny canvas Flappy Bird game used to demonstrate RepoPilot MCP detecting a bug and verifying the fix.

## What was wrong

The first version had two problems:

1. **Wrong physics:** `const GRAVITY = -0.25;` pulled the bird upward instead of down, so it flew off the top of the canvas immediately.
2. **Unsafe code:** `pipeGap()` used `eval("PIPE_GAP_START + level * 10")`.

RepoPilot `repopilot_find_bugs` reported the second one:

- **Title:** `Use of eval() can execute arbitrary JavaScript`
- **File:** `game.js`
- **Line:** `16`
- **Rule:** `js-eval`
- **Severity:** critical
- **Category:** security
- **Confidence:** confirmed
- **Suggestion:** remove `eval()` and use explicit expressions.

## Fix

```js
const GRAVITY = 0.25;

function pipeGap() {
  return PIPE_GAP_START + level * 10;
}
```

After rescanning with `repopilot_scan_project`, `repopilot_find_bugs` reported **no findings** for this demo, and `repopilot_read_file` confirmed the fixed source.

Open `index.html` in a browser and click or press Space to flap.
