"""Day 25：评分器接口与实现（BaseEvaluator / ExactMatchEvaluator / JsonSchemaEvaluator）。"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict

from jsonschema import Draft202012Validator, SchemaError

from evalhub_core.evaluator import exact_match


@dataclass
class EvaluationItem:
    """一条评测结果（失败案例保留 input / expected / actual / reason）。"""

    id: str
    category: str
    input: str
    expected: str
    actual: str
    scores: Dict[str, float] = field(default_factory=dict)
    passed: bool = True
    reason: str | None = None


class BaseEvaluator(ABC):
    """所有评分器的统一接口。"""

    name: str = "base"

    @abstractmethod
    def evaluate(self, item: EvaluationItem) -> EvaluationItem:
        """对一条记录打分，把分数写进 item.scores。"""
        raise NotImplementedError


class ExactMatchEvaluator(BaseEvaluator):
    """正确性评分器：预测与标准答案完全一致（复用 Day 5 的 exact_match）。"""

    name = "exact_match"

    def evaluate(self, item: EvaluationItem) -> EvaluationItem:
        matched = exact_match(item.actual, item.expected)
        item.scores["accuracy"] = 1.0 if matched else 0.0
        if not matched:
            item.passed = False
            item.reason = (item.reason + " | " if item.reason else "") + (
                f"exact_match 不匹配：actual={item.actual!r}, expected={item.expected!r}"
            )
        return item


def check_output_schema(schema: dict) -> None:
    """本地结构化输出子集。禁用引用、远程加载与任意正则表达式。"""
    allowed = {"type", "properties", "required", "additionalProperties", "items",
               "enum", "const", "minimum", "maximum", "minLength", "maxLength"}

    def check_node(node, depth=0):
        if isinstance(node, bool):
            return
        if depth > 12 or not isinstance(node, dict) or set(node) - allowed:
            raise ValueError("不支持的 schema 关键字或嵌套过深")
        properties = node.get("properties", {})
        if not isinstance(properties, dict):
            raise ValueError("properties 必须为对象")
        for child in properties.values():
            check_node(child, depth + 1)
        for name in ("items", "additionalProperties"):
            if name in node:
                check_node(node[name], depth + 1)

    check_node(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"无效的 output_schema: {exc.message}") from exc


def _reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


class JsonSchemaEvaluator(BaseEvaluator):
    """默认要求 JSON 对象。传入显式约束时按该 schema 验证。"""

    name = "json_schema"

    def __init__(self, schema: dict | None = None):
        if schema is None:
            schema = {"type": "object"}
        check_output_schema(schema)
        self.validator = Draft202012Validator(schema)

    def evaluate(self, item: EvaluationItem) -> EvaluationItem:
        try:
            data = json.loads(item.actual, parse_constant=_reject_constant)
        except ValueError as exc:
            reason = f"非法 JSON：{exc}"
        else:
            error = next(self.validator.iter_errors(data), None)
            reason = f"{error.json_path}: {error.message}" if error else None
        item.scores["format_rate"] = float(reason is None)
        if reason:
            item.passed = False
            item.reason = " | ".join(filter(None, [item.reason, reason]))
        return item


class EvaluatorRegistry:
    """评分器注册表：新增评分器只注册一行（对应 Day 22 的工厂思想）。"""

    _registry: Dict[str, BaseEvaluator] = {}

    @classmethod
    def register(cls, evaluator: BaseEvaluator) -> None:
        cls._registry[evaluator.name] = evaluator

    @classmethod
    def get(cls, name: str) -> BaseEvaluator:
        if name not in cls._registry:
            raise ValueError(f"未知评分器：{name}，可用：{sorted(cls._registry)}")
        return cls._registry[name]

    @classmethod
    def names(cls) -> list[str]:
        return sorted(cls._registry)


# 内置注册：新增评分器就在这里加一行
EvaluatorRegistry.register(ExactMatchEvaluator())
EvaluatorRegistry.register(JsonSchemaEvaluator())