class AdiError(Exception):
    """Base error for ADI parsing and conversion failures."""


class UnsupportedAdiError(AdiError):
    """Raised when a valid ADI container uses unsupported structures."""


class CorruptAdiError(AdiError):
    """Raised when required ADI container fields are inconsistent."""

