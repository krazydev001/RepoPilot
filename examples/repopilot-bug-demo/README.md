# RepoPilot bug demo

A tiny HTML/JS page used to demonstrate RepoPilot MCP finding and verifying a bug.

## Original error

`app.js` originally contained:

```js
out.innerHTML = name;
```

RepoPilot `repopilot_find_bugs` reported:

- **Title:** `innerHTML assignment can introduce XSS`
- **File:** `app.js`
- **Line:** `3`
- **Rule:** `js-inner-html`
- **Severity:** medium
- **Category:** security

`name` comes from `location.hash`, so writing it to `innerHTML` lets a crafted URL inject markup and script.

## Fix

Use `textContent` for plain text:

```js
out.textContent = name;
```

After rescanning with `repopilot_scan_project`, `repopilot_find_bugs` reports no findings for this demo, and `repopilot_read_file` confirms the fixed source.
