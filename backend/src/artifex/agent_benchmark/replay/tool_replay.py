from ..fixtures import FixtureManager

class ToolReplay:
    def __init__(self, fixtures: FixtureManager): self.fixtures = fixtures
    def invoke(self, tool_name: str, arguments: dict, *, version: str = "1"): return self.fixtures.tool_result(tool_name, arguments, version=version)
