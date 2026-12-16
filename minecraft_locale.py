"""Read the player's installed Minecraft language resources for English-to-Chinese terms."""

from functools import lru_cache
from hashlib import sha1
import json
import os
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile


_VERSION = re.compile(r"^(\d+\.\d+(?:\.\d+)?)(?:[- +]|$)")
_ASSET_INDEX = re.compile(r"[A-Za-z0-9._-]{1,32}")
_MAX_JSON = 8 * 1024 * 1024
_WORD = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*")
_ITEM_KEYS = (
    "block.minecraft.", "item.minecraft.", "entity.minecraft.", "effect.minecraft.",
    "enchantment.minecraft.", "biome.minecraft.", "trim_pattern.minecraft.",
)
_LEVEL_KEYS = ("options.", "menu.", "selectWorld.", "multiplayer.", "key.", "gui.", "advancements.")


def _read_bounded(path):
    with path.open("rb") as stream:
        data = stream.read(_MAX_JSON + 1)
    if len(data) > _MAX_JSON:
        raise ValueError("Minecraft language resource exceeds the supported size.")
    return data


def _read_locale(game, version):
    meta = json.loads(_read_bounded(version / f"{version.name}.json"))
    index_name = meta["assetIndex"]["id"]
    if not _ASSET_INDEX.fullmatch(index_name):
        raise ValueError("Invalid Minecraft asset index.")
    assets = game / "assets"
    index = json.loads(_read_bounded(assets / "indexes" / f"{index_name}.json"))
    digest = index["objects"]["minecraft/lang/zh_cn.json"]["hash"]
    if not re.fullmatch(r"[0-9a-f]{40}", digest):
        raise ValueError("Invalid Minecraft language resource hash.")
    chinese = _read_bounded(assets / "objects" / digest[:2] / digest)
    if sha1(chinese).hexdigest() != digest:
        raise ValueError("Minecraft language resource does not match its asset index.")
    with ZipFile(version / f"{version.name}.jar") as archive:
        english = archive.getinfo("assets/minecraft/lang/en_us.json")
        if english.file_size > _MAX_JSON:
            raise ValueError("Minecraft language resource exceeds the supported size.")
        return json.loads(archive.read(english)), json.loads(chinese), digest


def _normalized(text):
    return " ".join(text.strip().casefold().split())


def _unique(pairs):
    translations, ambiguous = {}, set()
    for label, target in pairs:
        if label in translations and translations[label] != target:
            ambiguous.add(label)
        translations[label] = target
    return {label: target for label, target in translations.items() if label not in ambiguous}


@lru_cache(maxsize=1)
def installed_locale():
    app_data = os.environ.get("APPDATA")
    if not app_data:
        return {}, {}, None
    game = Path(app_data) / ".minecraft"
    versions = []
    try:
        for child in (game / "versions").iterdir():
            if match := _VERSION.match(child.name):
                rank = tuple(map(int, match[1].split(".")))
                versions.append((rank, child.name, child))
    except OSError:
        return {}, {}, None

    for _, _, version in sorted(versions, reverse=True):
        try:
            english, chinese, digest = _read_locale(game, version)
        except (OSError, ValueError, KeyError, TypeError, BadZipFile, RuntimeError):
            continue
        if not isinstance(english, dict) or not isinstance(chinese, dict):
            continue
        labels, terms = [], []
        for key, source in english.items():
            target = chinese.get(key)
            if not isinstance(source, str) or not isinstance(target, str) or "%" in source or "%" in target:
                continue
            label = _normalized(source)
            if not label or not target or "\n" in source or not re.search(r"[\u3400-\u9FFF]", target):
                continue
            if key.startswith(_ITEM_KEYS):
                labels.append((label, target))
                words = tuple(label.split())
                if 2 <= len(words) <= 6 and all(_WORD.fullmatch(word) for word in words):
                    terms.append((words, target))
            elif key.startswith(_LEVEL_KEYS):
                labels.append((label.rstrip(".!?…"), target.rstrip("。！？…")))
        return _unique(labels), _unique(terms), {"version": version.name, "zh_cn_asset_sha1": digest}
    return {}, {}, None


def exact_locale_label(text):
    labels, _, _ = installed_locale()
    return labels.get(_normalized(text))


def locale_term_spans(line):
    _, terms, _ = installed_locale()
    if not terms:
        return []
    words = list(_WORD.finditer(line))
    matches = []
    for start in range(len(words)):
        before = words[start].start() - 1
        if before >= 0 and (line[before].isdigit() or line[before] == "_"):
            continue
        parts = [words[start][0].casefold()]
        for stop in range(start + 1, min(start + 6, len(words))):
            gap = line[words[stop - 1].end():words[stop].start()]
            if not gap or gap.strip(" \t"):
                break
            parts.append(words[stop][0].casefold())
            after = words[stop].end()
            if after < len(line) and (line[after].isdigit() or line[after] == "_"):
                break
            if target := terms.get(tuple(parts)):
                matches.append((words[start].start(), words[stop].end(), target))
    return matches
