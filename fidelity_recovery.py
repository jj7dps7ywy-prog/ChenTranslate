"""Validate an unmasked recovery against the original protected text."""

from collections import Counter
import re


def glossary_instruction(source, spans):
    pairs = list(dict.fromkeys((source[start:end], target) for start, end, target in spans))
    if not pairs or len(pairs) > 8 or sum(len(label) + len(target) for label, target in pairs) > 320:
        return None
    glossary = "\n".join(f"{label!r} → {target!r}" for label, target in pairs)
    return (
        "Translate the full passage. Keep every listed term or literal exactly in the Chinese wording below. "
        "Copy numbers and identifiers without changing their roles. Do not output the list itself.\n" + glossary
    )


def glossary_intact(output, spans, ordered_indices):
    expected = Counter(target for _, _, target in spans)
    positions = {}
    reserved = []
    for target in sorted(expected, key=len, reverse=True):
        if not target:
            return False
        escaped = re.escape(target)
        if target and target[0].isascii() and target[0].isalnum():
            escaped = r"(?<![A-Za-z0-9_])" + escaped
        if target and target[-1].isascii() and target[-1].isalnum():
            escaped += r"(?![A-Za-z0-9_])"
        matches = [match.span() for match in re.finditer(escaped, output)
                   if all(match.end() <= start or match.start() >= end for start, end in reserved)]
        if len(matches) != expected[target]:
            return False
        positions[target] = iter(start for start, _ in matches)
        reserved.extend(matches)
    ordered_indices = set(ordered_indices)
    order = []
    for index, (_, _, target) in enumerate(spans):
        offset = next(positions[target])
        if index in ordered_indices or expected[target] > 1:
            order.append(offset)
    return order == sorted(order)
