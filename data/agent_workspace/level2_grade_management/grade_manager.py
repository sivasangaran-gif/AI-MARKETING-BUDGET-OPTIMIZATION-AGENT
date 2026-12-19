"""Student Grade Management System."""

from __future__ import annotations

from student import Student, validate_mark


class GradeManager:
    def __init__(self) -> None:
        self._students: dict[str, Student] = {}

    def add_student(self, student: Student) -> None:
        if student.student_id in self._students:
            raise ValueError(f"Duplicate student ID: '{student.student_id}'.")
        self._students[student.student_id] = student

    def get_student(self, student_id: str) -> Student:
        if student_id not in self._students:
            raise KeyError(f"Student ID not found: '{student_id}'.")
        return self._students[student_id]

    def record_mark(self, student_id: str, subject: str, mark: float) -> None:
        student = self.get_student(student_id)
        student.marks[subject] = validate_mark(mark)

    def list_students(self) -> list[Student]:
        return list(self._students.values())

    def class_average(self) -> float:
        if not self._students:
            return 0.0
        return round(sum(s.average() for s in self._students.values()) / len(self._students), 2)

    def highest_scorer(self) -> Student | None:
        if not self._students:
            return None
        return max(self._students.values(), key=lambda s: (s.average(), s.student_id))
