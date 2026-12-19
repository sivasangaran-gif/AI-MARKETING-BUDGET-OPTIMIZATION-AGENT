class Student:
    def __init__(self, student_id: str, name: str):
        self.student_id = student_id
        self.name = name
        self.marks = []

    def add_mark(self, mark: float):
        if not (0 <= mark <= 100):
            raise ValueError("Mark must be between 0 and 100")
        self.marks.append(float(mark))

    def calculate_average(self) -> float:
        if not self.marks:
            return 0.0
        return sum(self.marks) / len(self.marks)

    def to_dict(self) -> dict:
        return {
            "student_id": self.student_id,
            "name": self.name,
            "marks": self.marks,
            "average": self.calculate_average()
        }
