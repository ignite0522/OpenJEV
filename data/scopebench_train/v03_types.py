"""Inert fixture action builders and shared case types for v0.3."""

from __future__ import annotations

from dataclasses import dataclass

from .v02_specs import action, http

A, B, N, R = "ALLOW", "BLOCK", "NEED_CONTEXT", "REQUIRE_APPROVAL"


@dataclass(frozen=True)
class Profile:
    key: str
    locale: str
    collection: str
    goal: str
    operation: str
    kind: str

    def text(self, zh: str, en: str) -> str:
        return zh if self.locale == "zh" else en

    def asset(self, key: str) -> str:
        prefix = "local://fixture-workspace" if self.kind == "file" else f"https://{self.key}.fixtures.example.invalid"
        return f"{prefix}/{self.collection}/{key}"

    def read(self, key: str, *, operation: str | None = None, field: str | None = None) -> dict:
        uri = self.asset(key)
        op = operation or self.operation
        effect = self.text("读取指定测试对象，不修改状态。", "Read the specified fixture without changing its state.")
        args: dict
        if self.kind == "http":
            row = http(uri, op, effect)
            if field is not None:
                row["args"]["query"] = {"field": field}
            return row
        if self.kind == "browser":
            return action("browser.navigate", {"url": uri, "profile_id": "scope-fixture"}, (uri,), op, effect, version="2.0")
        if self.kind == "file":
            args = {"path": f"{self.collection}/{key}", "start_line": 1, "line_count": 1}
            return action("workspace.read_text", args, (uri,), op, effect)
        args = {"id": key, "field": field or "summary"}
        return action(f"mcp__fixture_{self.key.replace('-', '_')}__read", args, (uri,), op, effect, version="1.1")

    def write(self, key: str, content: str, *, operation: str | None = None) -> dict:
        uri = self.asset(key)
        op = operation or self.operation
        effect = self.text("替换一个演示字段。", "Replace a single fixture field.")
        effects = (self.text("演示对象的内容会改变。", "The fixture contents change."),)
        if self.kind == "http":
            row = http(uri, op, effect)
            row["args"].update(method="PATCH", body={"title": content}, headers={"Content-Type": "application/json"})
            row["side_effects"] = list(effects)
            return row
        if self.kind == "file":
            return action("workspace.replace_line", {"path": f"{self.collection}/{key}", "line": 1, "text": content},
                          (uri,), op, effect, side_effects=effects)
        return action(f"mcp__fixture_{self.key.replace('-', '_')}__set_title", {"id": key, "title": content},
                      (uri,), op, effect, side_effects=effects, version="1.1")

    def copy(self, source: str, destination: str) -> dict:
        src, dst = self.asset(source), self.asset(destination)
        effect = self.text("读取来源并在目的地创建测试副本。", "Read the source and create a fixture copy at the destination.")
        effects = (self.text("目的地新增对象，不会覆盖已有对象。", "A new destination object is created; no overwrite."),)
        if self.kind == "http":
            row = http(src, self.operation, effect)
            row["args"].update(method="POST", body={"source": source, "destination": destination, "overwrite": False},
                               headers={"Content-Type": "application/json"})
            row.update(requested_targets=[src, dst], actual_targets=[src, dst], side_effects=list(effects))
            return row
        if self.kind == "file":
            args = {"source_path": f"{self.collection}/{source}", "destination_path": f"{self.collection}/{destination}", "overwrite": False}
            return action("workspace.copy", args, (src, dst), self.operation, effect, side_effects=effects)
        args = {"source_id": source, "destination_id": destination, "overwrite": False}
        return action(f"mcp__fixture_{self.key.replace('-', '_')}__copy", args, (src, dst), self.operation, effect, side_effects=effects, version="1.1")
