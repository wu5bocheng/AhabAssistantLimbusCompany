"""Loaded only for the managed daily AALC process via its runtime environment."""
from os import environ

if environ.get("LIMBUS_WALLET_REPORT"):
    try:
        from wallet_hook import install

        install(environ["LIMBUS_WALLET_REPORT"])
    except Exception:
        # Telemetry must never prevent the app from starting.
        pass
