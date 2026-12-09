#!/usr/bin/env python3
"""Invoke the agent-channel CLI through the Orchestra package."""

import sys

from orchestra.agent_channel_adapters import cli

if __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:], sys.stdin, sys.stdout))
