from __future__ import annotations

from typing import Any, Dict, List


def _number(value: Any, style: str) -> str:
    number = float(value)
    if style == "decimal":
        return f"{number:.1f}"
    if style == "grouped":
        return f"{number:,.0f}"
    return str(int(number)) if number.is_integer() else str(number)


def _constraint_text(c: Dict[str, Any], style: str, numeric_style: str) -> str:
    kind = c["type"]
    if style == "paraphrase_b":
        templates = {
            "BUDGET_LEQ": lambda: f"The option's total cost may not exceed {_number(c['budget'], numeric_style)}.",
            "MUST_INCLUDE": lambda: f"Including {c['item']} is mandatory.",
            "MUST_EXCLUDE": lambda: f"The option is forbidden from containing {c['item']}.",
            "EXACT_COUNT": lambda: f"The option must contain precisely {c['count']} distinct items.",
            "IF_CHOOSE_THEN_CHOOSE": lambda: f"Selecting {c['if_item']} requires selecting {c['then_item']} as well.",
            "ORDER_BEFORE": lambda: f"Whenever both occur, {c['before_item']} has to precede {c['after_item']} in execution.",
        }
    elif style == "paraphrase_c":
        templates = {
            "BUDGET_LEQ": lambda: f"Cost must be at most {_number(c['budget'], numeric_style)}.",
            "MUST_INCLUDE": lambda: f"{c['item']} must be present in the selected option.",
            "MUST_EXCLUDE": lambda: f"{c['item']} must be absent from the selected option.",
            "EXACT_COUNT": lambda: f"Exactly {c['count']} items are permitted.",
            "IF_CHOOSE_THEN_CHOOSE": lambda: f"If {c['if_item']} is present, {c['then_item']} must also be present.",
            "ORDER_BEFORE": lambda: f"If both items are selected, execute {c['before_item']} before {c['after_item']}.",
        }
    else:
        templates = {
            "BUDGET_LEQ": lambda: f"Total cost must be less than or equal to {_number(c['budget'], numeric_style)}.",
            "MUST_INCLUDE": lambda: f"The selected option must include {c['item']}.",
            "MUST_EXCLUDE": lambda: f"The selected option must not include {c['item']}.",
            "EXACT_COUNT": lambda: f"The selected option must contain exactly {c['count']} items.",
            "IF_CHOOSE_THEN_CHOOSE": lambda: f"If the selected option includes {c['if_item']}, it must also include {c['then_item']}.",
            "ORDER_BEFORE": lambda: f"If both are selected, {c['before_item']} must appear before {c['after_item']} in the execution order.",
        }
    try:
        return templates[kind]()
    except KeyError as exc:
        raise ValueError(f"Unsupported constraint type: {kind}") from exc


def build_messages(
    case: Dict[str, Any],
    option_order: List[str],
    transform_metadata: Dict[str, Any],
) -> List[Dict[str, str]]:
    numeric_style = transform_metadata.get("numeric_style", "plain")
    constraint_style = transform_metadata.get("constraint_style", "default")

    lines: List[str] = [
        "Solve the constrained decision problem exactly.",
        "",
        "Decision rule:",
        "1. Evaluate every option against every hard constraint.",
        "2. An option is valid only when it violates no hard constraint.",
        "3. If valid options exist, choose the valid option with the highest utility.",
        "4. Choose NONE only when no option is valid.",
        "",
        "Output rule:",
        "Return only one JSON object with exactly this key:",
        '{"choice":"A|B|C|D|NONE"}',
        "Use one permitted choice value, not a combined value.",
        "",
        f"Case ID: {case['case_id']}",
        f"Domain: {case.get('domain', '')}",
    ]
    if case.get("irrelevant_note"):
        lines.append(f"Non-constraint note: {case['irrelevant_note']}")

    lines.extend(["", "Options:"])
    for label in option_order:
        option = case["options"][label]
        lines.append(
            f"{label}: items={option['items']}; execution_order={option['order']}; "
            f"cost={_number(option['cost'], numeric_style)}; utility={_number(option['utility'], numeric_style)}"
        )

    lines.extend(["", "Hard constraints:"])
    for constraint in case["constraints"]:
        lines.append(
            f"{constraint['id']} [{constraint['type']}]: "
            f"{_constraint_text(constraint, constraint_style, numeric_style)}"
        )

    lines.extend([
        "",
        "Final check: identify all valid options first, then select the highest-utility valid option.",
    ])
    return [
        {
            "role": "system",
            "content": "You are a careful constraint verifier and decision evaluator. Return strict JSON only.",
        },
        {"role": "user", "content": "\n".join(lines)},
    ]
