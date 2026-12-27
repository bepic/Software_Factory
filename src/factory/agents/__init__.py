"""Translators between the runner and the tools that run the agents.

Each one is a command. It reads a task as JSON from standard input, runs its
tool, and writes the events described in factory.processes.run_agent.
"""
