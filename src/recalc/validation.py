"""Runtime validation retained when Python is invoked with optimization."""


def require(condition, message="Input or output validation failed"):
    if not condition:
        raise AssertionError(message)
