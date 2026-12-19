"""Buggy isolated dev copy (3 controlled bugs introduced for Level 2 debugging)."""

from dataclasses import dataclass, field


def validate_mark(mark: float) -> float:
    val = float(mark)
    if not (0.0 <= val <= 100.0):
        raise ValueError(f"Mark out of range: {val}")
    return val


@dataclass
class Student:
    student_id: str
    name: str
    marks: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.marks = {subj: validate_mark(score) for subj, score in self.marks.items()}

    def average(self) -> float:
        return round(sum(self.marks.values()) / len(self.marks), 2) if self.marks else 0.0

    def grade(self) -> str:
        avg = self.average()
        if avg >= 90: return "A+"
        if avg >= 80: return "A"
        if avg >= 70: return "B"
        if avg >= 60: return "C"
        if avg >= 50: return "D"
        return "F"
