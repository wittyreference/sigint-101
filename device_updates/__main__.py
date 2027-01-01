# ABOUTME: Device timer, desktop startup and post-exit trial cleanup.
# ABOUTME: Keep local startup independent of the repository and network.
import argparse

from . import switch
from .fetch import look
from .store import Store


def show_page(store, page):
    """Desktop presentation belongs here."""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["look", "at-start", "cleanup"])
    command = parser.parse_args().command
    store = Store()
    if command == "look":
        look(store, prepare=switch.recover)
    elif command == "cleanup":
        with store.lock() as held:
            if held:
                switch.recover(store)
    else:
        page = switch.at_start(store)
        if page:
            show_page(store, page)


if __name__ == "__main__":
    main()
