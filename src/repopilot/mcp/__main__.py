"""Allow ``python -m repopilot.mcp`` (equivalent to the server module)."""

from .server import main

raise SystemExit(main())
