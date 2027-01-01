# ABOUTME: Device timer, desktop startup and post-exit trial cleanup.
# ABOUTME: Keep local startup independent of the repository and network.
import argparse

from . import page, switch
from .fetch import look
from .store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["look", "at-start", "open", "cleanup"])
    command = parser.parse_args().command
    store = Store()
    if command == "look":
        look(store, prepare=switch.recover)
    elif command == "cleanup":
        with store.page_lock() as free:
            if free:
                with store.lock() as held:
                    if held:
                        switch.recover(store)
                page.stop_browser()
    else:
        page.show(store, menu=command == "open")


if __name__ == "__main__":
    main()
