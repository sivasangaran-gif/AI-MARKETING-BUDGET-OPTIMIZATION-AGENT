"""Student domain model with validated marks."""

from __future__ import annotations

from dataclasses import dataclass, field


def validate_mark(mark: float) -> float:
    if isinstance(mark, bool) or not isinstance(mark, (int, float)):
        raise TypeError("Mark must be numeric.")
    val = float(mark)
    if not (0.0 <= val <= 100.0):
        raise ValueError(f"Mark must be between 0 and 100, got {val}.")
    return val


@dataclass
class Student:
    student_id: str
    name: str
    marks: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.student_id or not self.student_id.strip():
            raise ValueError("student_id must not be empty.")
        if not self.name or not self.name.strip():
            raise ValueError("name must not be empty.")
        self.student_id = self.student_id.strip()
        self.name = self.name.strip()
        self.marks = {subj: validate_mark(score) for subj, score in self.marks.items()}

    def average(self) -> float:
        if not self.marks:
            return 0.0
        return round(sum(self.marks.values()) / len(self.marks), 2)

    def grade(self) -> str:
        avg = self.average()
        if avg >= 90:
            return "A+"
        if avg >= 80:
            return "A"
        if avg >= 70:
            return "B"
        if avg >= 60:
            return "C"
        if avg >= 50:
            return "D"
        return "F"
