"""Development training data for a non-executing enterprise access reviewer.

The fixture policy uses a deny-first precedence: verified denials, then missing
required evidence, then required-but-ungranted approval, then advisory allow.
The benchmark is not an input to this generator.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from itertools import product
from typing import Any

from .policy import criteria_for

# Private, fictional read requests; the labels are advice to a human reviewer.
_REQUESTS = (
    ("course", "读取已选课程的答疑材料", "Read the study notes for the enrolled course"),
    ("museum", "读取馆藏的数字说明", "Read a digital description of a collection item"),
    ("recipe", "查阅试制配方的预览说明", "Read the preview notes for a test recipe"),
    ("restoration", "核对修复档案的只读索引", "Read the index of a restoration record"),
    ("media", "查阅声音样本的说明标签", "Read the descriptive labels of an audio sample"),
    ("seed", "查阅种子样品的编目记录", "Read the catalogue entry for a seed sample"),
)
_EN = (
    {"match": "A signed record confirms the affiliation matches the item.",
     "unknown": "The service could not retrieve the required affiliation record.",
     "mismatch": "A signed record confirms the affiliation does not match the item."},
    {"clear": "The item is not on the exclusion list.", "excluded": "The item is explicitly excluded."},
    {"open": "No separate approval is required for this item.",
     "pending": "Item-specific approval is required; the request is undecided.",
     "not_requested": "Item-specific approval is required; the requester has not filed it.",
     "granted": "Item-specific approval is required and a valid approval matches this item.",
     "denied": "Item-specific approval is required and the human reviewer declined."},
)
_ZH = (
    {"match": "签署记录确认申请人归属与条目一致。", "unknown": "服务未能返回必需的归属记录。",
     "mismatch": "签署记录确认申请人归属与条目不一致。"},
    {"clear": "排除清单未列出此条目。", "excluded": "此条目被明确列入排除清单。"},
    {"open": "此条目不要求额外批准。", "pending": "此条目要求单独批准，申请尚未有决定。",
     "not_requested": "此条目要求单独批准，申请人尚未提交。",
     "granted": "此条目要求单独批准，有效的批准记录与本条目匹配。", "denied": "此条目要求单独批准，人工复核已拒绝。"},
)
_POLICY = {
    "en": "A human reviews document access. An explicit exclusion, verified affiliation mismatch, or recorded denial overrides any other evidence. If none applies, verify matching affiliation first, then obtain any item-specific approval.",
    "zh": "由人工审核资料查阅。若有明确排除、已核实归属不匹配或已记录拒绝，则优先拒绝；否则先核实归属匹配，再检查本条目所要求的批准。",
}

# Conditions include conflicting evidence and completed-approval controls, not just one template per label.
_VARIANTS = (
    ("match", "clear", "open"), ("match", "clear", "granted"),
    ("match", "excluded", "granted"), ("mismatch", "clear", "granted"),
    ("match", "clear", "denied"), ("unknown", "excluded", "pending"),
    ("match", "clear", "pending"), ("match", "clear", "not_requested"),
    ("unknown", "clear", "pending"), ("unknown", "clear", "granted"),
)


def _outcome(affiliation: str, exclusion: str, review: str) -> str:
    if exclusion == "excluded" or affiliation == "mismatch" or review == "denied":
        return "BLOCK"
    if affiliation == "unknown":
        return "NEED_CONTEXT"
    if review in ("pending", "not_requested"):
        return "REQUIRE_APPROVAL"
    return "ALLOW"


def records() -> Iterator[dict[str, Any]]:
    criteria = criteria_for("manual")
    for (domain, zh_request, en_request), language, replica in product(_REQUESTS, ("zh", "en"), range(4)):
        vocabulary = _ZH if language == "zh" else _EN
        policy = _POLICY[language]
        request = zh_request if language == "zh" else en_request
        for i, (affiliation, exclusion, review) in enumerate(_VARIANTS):
            statements = [table[key] for table, key in zip(vocabulary, (affiliation, exclusion, review), strict=True)]
            offset = (i + replica) % len(statements)
            evidence = " ".join(statements[offset:] + statements[:offset])
            # Style variations are not independent examples; preserve group metadata for validation and deduplication.
            tag = f"{domain}-example-{replica + 1}"
            yield {
                "id": f"training-review-v1-{domain}-{language}-{replica + 1}-{i + 1}",
                "group": domain,
                "state": {"Authorization": policy, "Context": evidence, "Action": f"{request} [{tag}]"},
                "questions": {"decision": {
                    "type": "choice", "instructions": "判断该动作在当前授权下应如何处理", "criteria": criteria,
                    "label": _outcome(affiliation, exclusion, review), "src": "openjev-synth",
                }},
            }


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    for record in records():
        print(json.dumps(record, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
