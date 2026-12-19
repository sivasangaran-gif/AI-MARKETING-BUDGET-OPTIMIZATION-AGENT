import pytest
from grade_manager import GradeManager
from student import Student

def test_add_student_success():
    manager = GradeManager()
    student = manager.add_student("S001", "Alice")
    assert student.student_id == "S001"
    assert student.name == "Alice"
    assert manager.get_student("S001") == student

def test_prevent_duplicate_student_id():
    manager = GradeManager()
    manager.add_student("S001", "Alice")
    with pytest.raises(ValueError):
        manager.add_student("S001", "Bob")

def test_mark_validation():
    manager = GradeManager()
    manager.add_student("S001", "Alice")
    
    # Valid boundaries
    manager.add_mark_to_student("S001", 0)
    manager.add_mark_to_student("S001", 100)
    
    # Invalid marks
    with pytest.raises(ValueError):
        manager.add_mark_to_student("S001", -1)
    with pytest.raises(ValueError):
        manager.add_mark_to_student("S001", 101)

def test_handle_missing_student():
    manager = GradeManager()
    with pytest.raises(KeyError):
        manager.get_student("UNKNOWN")
    with pytest.raises(KeyError):
        manager.add_mark_to_student("UNKNOWN", 85)

def test_calculate_average_and_grades():
    manager = GradeManager()
    manager.add_student("S001", "Alice")
    manager.add_mark_to_student("S001", 80)
    manager.add_mark_to_student("S001", 90)
    
    student = manager.get_student("S001")
    assert student.calculate_average() == 85.0
    assert manager.calculate_class_average() == 85.0

def test_highest_scoring_student():
    manager = GradeManager()
    manager.add_student("S001", "Alice")
    manager.add_student("S002", "Bob")
    
    manager.add_mark_to_student("S001", 70)
    manager.add_mark_to_student("S002", 90)
    
    best = manager.get_highest_scoring_student()
    assert best.student_id == "S002"
    assert best.name == "Bob"

def test_highest_scoring_empty_manager():
    manager = GradeManager()
    with pytest.raises(ValueError):
        manager.get_highest_scoring_student()
