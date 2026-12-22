"""Runs ai-services: python -m app (reads ai-services/.env)."""
import errno
import os
import socket
import sys

import uvicorn

from .env import load_env_file, log


def main() -> None:
    load_env_file()
    if not os.environ.get("AI_SERVICES_TOKEN"):
        log("AI_SERVICES_TOKEN is not set: add it to ai-services/.env (same value as in server/.env)")
        sys.exit(1)
    if "<db_password>" in (os.environ.get("MONGODB_URI") or ""):
        log("MONGODB_URI in ai-services/.env still has <db_password>: put your database user's password there")
        sys.exit(1)

    from .main import build_from_env

    try:
        app = build_from_env()
    except ValueError as err:
        log(err)
        sys.exit(1)

    host = os.environ.get("HOST") or "0.0.0.0"
    port = int(os.environ.get("PORT") or 8090)
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, port))
    except OSError as err:
        if err.errno != errno.EADDRINUSE:
            raise
        log(f"Port {port} is already in use: another ai-services is probably still running.")
        log(f"  Stop it (Ctrl+C in its terminal, or: kill $(lsof -t -i :{port})) and run it again.")
        sys.exit(1)
    finally:
        probe.close()

    log(f"listening on :{port}; {app.state.startup_line}")
    uvicorn.run(app, host=host, port=port, log_level=os.environ.get("LOG_LEVEL") or "warning", proxy_headers=True)


if __name__ == "__main__":
    main()
