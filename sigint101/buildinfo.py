# ABOUTME: Defines the interface for reading checkout build metadata.
# ABOUTME: The reader obtains the checked-out revision from Git files without launching Git.


def read_build(root):
    """Return the commit, short SHA, branch, and reason for the checkout at root."""
    raise NotImplementedError
