"""One module per game. Each turns a finished match into core.models.Match."""


class AdapterError(Exception):
    """The match can't be read. The message is shown to the user as is."""
