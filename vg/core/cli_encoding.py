"""Keep offline CLI output UTF-8 even when redirected on Windows."""
import sys


def configure_cli_encoding() -> None:
    for stream, original in ((sys.stdout, sys.__stdout__), (sys.stderr, sys.__stderr__)):
        if stream is original and hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
