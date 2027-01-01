# ABOUTME: Device update timer entry point.
# ABOUTME: Look for a signed release using the current user's private store.
import argparse

from .fetch import look
from .store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["look"])
    parser.parse_args()
    look(Store())


if __name__ == "__main__":
    main()
