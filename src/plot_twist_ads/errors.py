class PtaError(Exception):
    """Base class for user-facing errors; the CLI prints them as `error: <message>`."""


class ProjectError(PtaError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


class RightsError(PtaError):
    pass


class SourceError(PtaError):
    pass


class ToolError(PtaError):
    pass


class RenderError(PtaError):
    pass


class DubError(PtaError):
    pass
