"""PyInstaller entry point for the TTL Windows Agent."""

from ttl_windows_agent.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
