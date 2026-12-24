"""Memory compaction: duplicate clusters and contradictions (RSI atom A3.1).

``MEMORY.md`` is injected into every turn and has a hard character budget, so it
ages badly: near-duplicates accumulate and contradictory facts sit side by side
with no signal. This module only *proposes*; the merge is applied through the
normal memory batch path (and therefore the normal write-approval gate) once
the user/model approves it.

Pure: entries in, reports/operations out. No file or store access.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Sequence, Tuple

# Words that carry no topical signal for similarity.
_STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could do does for from has have i if in
    into is it its may might must no not of on or our should so than that the
    their them then there these they this to too use used user users was we were
    what when where which while will with would you your
    """.split()
)

# Both the full word and the stem left by tokenizing "don't" (apostrophe splits
# it into "don" + "t").
_NEGATIONS = frozenset(
    {
        "no", "not", "never", "avoid", "without",
        "dont", "don", "doesnt", "doesn", "isnt", "isn", "cant", "can", "wont", "won",
    }
) - {"can"}

# Opposite pairs: seeing one of each with overlapping context is a contradiction.
_ANTONYMS: Tuple[Tuple[str, str], ...] = (
    ("always", "never"),
    ("enable", "disable"),
    ("enabled", "disabled"),
    ("true", "false"),
    ("on", "off"),
    ("prefer", "avoid"),
    ("likes", "dislikes"),
    ("like", "dislike"),
    ("use", "avoid"),
    ("increase", "decrease"),
    ("fast", "slow"),
)

_SUBJECT_RE = re.compile(
    r"^(?P<subject>.{3,60}?)\s*(?::|=|\bis\b|\bare\b|\bprefers?\b|\buses?\b|\bshould\b)\s+(?P<value>.+)$",
    re.IGNORECASE,
)


def _normalize(entry: str) -> str:
    text = " ".join(str(entry or "").lower().split())
    return text.rstrip(" .;!")


def _tokens(entry: str) -> set:
    words = re.findall(r"[a-z0-9_./+-]+", _normalize(entry))
    return {word for word in words if word not in _STOPWORDS and len(word) > 1}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _subject_value(entry: str) -> Tuple[str, str] | None:
    match = _SUBJECT_RE.match(_normalize(entry))
    if not match:
        return None
    subject = " ".join(match.group("subject").split())
    value = " ".join(match.group("value").split())
    if len(subject) < 3 or not value:
        return None
    return subject, value


@dataclass(frozen=True)
class Contradiction:
    left: str
    reason: str
    right: str

    def to_dict(self) -> Dict[str, str]:
        return {"left": self.left, "reason": self.reason, "right": self.right}


@dataclass(frozen=True)
class MergeCluster:
    entries: Tuple[str, ...]
    keep: str

    @property
    def removable(self) -> Tuple[str, ...]:
        return tuple(entry for entry in self.entries if entry != self.keep)

    def to_dict(self, entries: Sequence[str] = ()) -> Dict[str, Any]:
        savings = sum(len(entry) for entry in self.removable)
        return {
            "keep": self.keep,
            "remove": list(self.removable),
            "savings_chars": savings,
            "similarity": "near-duplicate",
        }


def detect_contradictions(entries: Iterable[str]) -> List[Contradiction]:
    """Conservative pairs that look mutually exclusive.

    Only reports; never edits. Two entries need substantial shared context
    before a negation or antonym counts, so unrelated facts stay quiet.
    """
    items = [str(entry) for entry in entries if str(entry or "").strip()]
    found: List[Contradiction] = []

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            left, right = items[i], items[j]
            norm_left, norm_right = _normalize(left), _normalize(right)

            if norm_left == norm_right:
                continue

            tokens_left, tokens_right = _tokens(left), _tokens(right)
            overlap = _jaccard(tokens_left, tokens_right)

            reason = ""

            left_neg = bool(tokens_left & _NEGATIONS)
            right_neg = bool(tokens_right & _NEGATIONS)

            if left_neg != right_neg and overlap >= 0.5:
                reason = "one entry negates the other"

            if not reason:
                subject_left = _subject_value(left)
                subject_right = _subject_value(right)

                # Same short key with two different short values reads as an
                # exclusive choice ("Editor: vim" / "Editor: emacs"). Long
                # subjects/values are too ambiguous to call a contradiction.
                if (
                    subject_left
                    and subject_right
                    and subject_left[0] == subject_right[0]
                    and subject_left[1] != subject_right[1]
                    and len(subject_left[0].split()) <= 4
                    and len(subject_left[1].split()) <= 6
                    and len(subject_right[1].split()) <= 6
                ):
                    reason = "same subject, different value"

            if not reason:
                for positive, negative in _ANTONYMS:
                    if (positive in tokens_left and negative in tokens_right) or (
                        negative in tokens_left and positive in tokens_right
                    ):
                        if overlap >= 0.4:
                            reason = f"opposite terms ({positive}/{negative})"
                            break

            if reason:
                found.append(Contradiction(left=left, reason=reason, right=right))

    return found


def cluster_duplicates(entries: Iterable[str], *, min_similarity: float = 0.6) -> List[MergeCluster]:
    """Group near-duplicate entries; the longest entry is the proposed keeper."""
    items = [str(entry) for entry in entries if str(entry or "").strip()]
    parent = list(range(len(items)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(a: int, b: int) -> None:
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    token_sets = [_tokens(entry) for entry in items]

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            same = _normalize(items[i]) == _normalize(items[j])
            if same or _jaccard(token_sets[i], token_sets[j]) >= min_similarity:
                union(i, j)

    groups: Dict[int, List[str]] = {}
    for index, entry in enumerate(items):
        groups.setdefault(find(index), []).append(entry)

    clusters: List[MergeCluster] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        # Most informative wins: most tokens, then the shortest text (a trailing
        # period must not beat the cleaner identical entry).
        keep = max(group, key=lambda entry: (len(_tokens(entry)), -len(entry)))
        clusters.append(MergeCluster(entries=tuple(group), keep=keep))

    return sorted(clusters, key=lambda cluster: -len(cluster.entries))


def plan_merges(
    entries: Sequence[str], merges: Iterable[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Validate approved merges and turn them into memory batch operations.

    All-or-nothing: any unknown entry rejects the whole plan (no partial
    compaction). An entry can be removed only once.
    """
    available = [str(entry).strip() for entry in entries]
    used: set = set()
    operations: List[Dict[str, Any]] = []
    errors: List[str] = []

    for position, merge in enumerate(merges or []):
        if not isinstance(merge, dict):
            errors.append(f"merge {position + 1}: expected an object")
            continue

        keep = str(merge.get("keep") or "").strip()
        merged = str(merge.get("merged") or "").strip()
        remove = [str(entry).strip() for entry in merge.get("remove") or []]

        if not keep or keep not in available:
            errors.append(f"merge {position + 1}: keep entry not found")
            continue
        if merged and merged != keep:
            operations.append({"action": "replace", "content": merged, "old_text": keep})

        for entry in remove:
            if entry == keep:
                errors.append(f"merge {position + 1}: cannot remove the kept entry")
            elif entry not in available:
                errors.append(f"merge {position + 1}: entry to remove not found")
            elif entry in used:
                errors.append(f"merge {position + 1}: entry removed twice")
            else:
                used.add(entry)
                operations.append({"action": "remove", "old_text": entry})

    if errors:
        return [], errors

    return operations, []


def compaction_report(
    entries: Sequence[str],
    *,
    limit: int = 0,
    current: int = 0,
    delimiter_length: int = 0,
) -> Dict[str, Any]:
    """The proposal the model/user reviews before approving merges."""
    items = [str(entry) for entry in entries if str(entry or "").strip()]
    clusters = cluster_duplicates(items)
    contradictions = detect_contradictions(items)
    savings = sum(len(entry) for cluster in clusters for entry in cluster.removable)
    savings += sum(delimiter_length for cluster in clusters for _ in cluster.removable)

    return {
        "entries": len(items),
        "chars": current,
        "limit": limit,
        "headroom": max(0, limit - current) if limit else 0,
        "estimated_savings_chars": savings,
        "duplicate_clusters": [cluster.to_dict() for cluster in clusters],
        "contradictions": [item.to_dict() for item in contradictions],
        "next": (
            "Approve merges with memory(action='apply_compaction', "
            "merges=[{keep, remove, merged?}]) and resolve contradictions by hand."
        ),
    }
