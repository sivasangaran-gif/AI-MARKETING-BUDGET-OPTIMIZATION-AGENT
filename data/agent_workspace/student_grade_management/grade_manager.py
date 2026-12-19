from student import Student

class GradeManager:
    def __init__(self):
        self.students = {}

    def add_student(self, student_id: str, name: str) -> Student:
        if student_id in self.students:
            raise ValueError(f"Student with ID {student_id} already exists")
        student = Student(student_id, name)
        self.students[student_id] = student
        return student

    def get_student(self, student_id: str) -> Student:
        if student_id not in self.students:
            raise KeyError(f"Student with ID {student_id} not found")
        return self.students[student_id]

    def add_mark_to_student(self, student_id: str, mark: float):
        if mark < 0 or mark > 100:
            raise ValueError("Mark must be between 0 and 100")
        student = self.get_student(student_id)
        student.add_mark(mark)

    def calculate_class_average(self) -> float:
        if not self.students:
            return 0.0
        total_avg = 0.0
        count = 0
        for student in self.students.values():
            if student.marks:
                total_avg += student.calculate_average()
                count += 1
        return total_avg / count if count > 0 else 0.0

    def get_highest_scoring_student(self) -> Student:
        if not self.students:
            raise ValueError("No students in the manager")
        
        best_student = None
        highest_avg = -1.0
        
        for student in self.students.values():
            avg = student.calculate_average()
            if avg > highest_avg:
                highest_avg = avg
                best_student = student
                
        return best_student
