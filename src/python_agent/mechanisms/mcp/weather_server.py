"""Launch IBM's installed stdio weather server with Windows parent monitoring."""

from .worker_lifetime import watch_windows_parent


if __name__ == "__main__":
    watch_windows_parent()
    from chuk_mcp_open_meteo.server import main

    main()
