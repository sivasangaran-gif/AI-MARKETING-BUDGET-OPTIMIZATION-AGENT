import pytest
from grade_manager import GradeManager
from student import Student


def test_add_and_prevent_duplicate_ids() -> None:
    mgr = GradeManager()
    mgr.add_student(Student("S01", "Asha", {"Math": 90, "AI": 95}))
    with pytest.raises(ValueError):
        mgr.add_student(Student("S01", "Duplicate Asha", {"Math": 50}))


def test_mark_validation_range() -> None:
    with pytest.raises(ValueError):
        Student("S02", "Ravi", {"Math": 105})
    with pytest.raises(ValueError):
        Student("S03", "Meera", {"Math": -5})
    mgr = GradeManager()
    mgr.add_student(Student("S04", "Kiran"))
    with pytest.raises(ValueError):
        mgr.record_mark("S04", "Physics", 120)


def test_average_and_grade_assignment() -> None:
    s1 = Student("S01", "Asha", {"Math": 92, "CS": 94})
    assert s1.average() == 93.0
    assert s1.grade() == "A+"
    s2 = Student("S02", "Dev", {"Math": 72, "CS": 74})
    assert s2.average() == 73.0
    assert s2.grade() == "B"
    s3 = Student("S03", "Nila", {"Math": 40, "CS": 45})
    assert s3.grade() == "F"


def test_highest_scorer_and_empty_dataset() -> None:
    mgr = GradeManager()
    assert mgr.highest_scorer() is None
    assert mgr.class_average() == 0.0
    mgr.add_student(Student("S01", "Asha", {"Math": 80}))
    mgr.add_student(Student("S02", "Bala", {"Math": 96}))
    top = mgr.highest_scorer()
    assert top is not None and top.student_id == "S02"
    assert mgr.class_average() == 88.0


def test_missing_student_raises() -> None:
    mgr = GradeManager()
    with pytest.raises(KeyError):
        mgr.get_student("MISSING")
