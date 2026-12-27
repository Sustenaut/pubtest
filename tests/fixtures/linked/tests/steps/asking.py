"""Asks crates.io: in this process, or as a program."""

import sys


def ask(crates):
    """Ask crates.io for each, however it answers. Only the scenarios that a test of
    pubtest's gives this step need integrations."""
    from integrations import transports
    for crate in crates:
        transports.current_transport().send(transports.Request(
            "GET", f"https://crates.io/api/v1/crates/{crate}", plugin="crates-io.publish", operation="versions"), 5)


if __name__ == "__main__":
    ask(sys.argv[1:])
