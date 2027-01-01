"""Writes quizzes and grades code answers. Multiple choice is graded by comparing numbers."""

import random
from collections import Counter

from ..contracts import Objective
from ..llm import LLM, BadOutput, Guard, Output, data

MCQ_COUNT = 4
WRITE_SYSTEM = (
    "You write short quizzes that check whether a developer can use a skill at work. Ask about "
    "choices, behavior and debugging, not trivia or definitions. Each multiple choice question "
    "has four options and exactly one correct answer. Wrong options must be believable mistakes, "
    "similar in length to the right one. Explain the answer by its content, never by option "
    "number, because the options are shuffled. The code question needs at most 15 lines and can "
    "be judged by reading it."
)
GRADE_SYSTEM = (
    "You grade one short code answer. It is correct if it solves the task, even if the style "
    "differs or there is a small typing slip. It is wrong if it would fail, misses the point or is "
    "empty. Explain in one or two sentences, speaking to the learner."
)


class WrittenMcq(Output):
    concept: str
    prompt: str
    options: list[str]
    correct_option: int
    explanation: str


class WrittenCode(Output):
    concept: str
    prompt: str
    starter: str
    model_answer: str


class WrittenQuiz(Output):
    multiple_choice: list[WrittenMcq]
    code: WrittenCode


class CodeGrade(Output):
    correct: bool
    explanation: str


def write_quiz(
    llm: LLM, guard: Guard, objective: Objective, concepts: list[str], asked: list[str]
) -> list[dict]:
    """Questions with their answers. Answers stay on the server until grading."""

    def check(quiz: WrittenQuiz) -> None:
        if len(quiz.multiple_choice) != MCQ_COUNT:
            raise BadOutput(f"Write exactly {MCQ_COUNT} multiple choice questions.")
        for q in quiz.multiple_choice:
            if len(q.options) != 4 or len({o.strip().lower() for o in q.options}) != 4:
                raise BadOutput("Each question needs four different options.")
            if not 0 <= q.correct_option <= 3:
                raise BadOutput("correct_option must be 0, 1, 2 or 3.")
        used = [q.concept for q in quiz.multiple_choice] + [quiz.code.concept]
        if any(c not in concepts for c in used):
            raise BadOutput("Use only concepts from the list, spelled the same.")
        if max(Counter(used).values()) > max(2, -(-len(used) // len(concepts))):
            raise BadOutput("Spread the questions across the concepts.")
        if not quiz.code.prompt.strip():
            raise BadOutput("The code question needs a prompt.")

    avoid = "\n".join(f"- {p}" for p in asked[-15:])
    quiz = llm.complete(
        WrittenQuiz,
        WRITE_SYSTEM,
        f"Skill: {objective.skill}\nGoal: {objective.goal}\nConcepts: {'; '.join(concepts)}\n\n"
        f"Write {MCQ_COUNT} multiple choice questions and one code question. Count correct_option "
        "from 0." + (f"\n\nDo not repeat these earlier questions:\n{avoid}" if asked else ""),
        guard,
        effort="medium",
        check=check,
    )
    questions = []
    for n, q in enumerate(quiz.multiple_choice, 1):
        # Models favor some positions, so the order is shuffled here.
        order = random.sample(range(4), 4)  # noqa: S311
        questions.append(
            {
                "id": f"q{n}",
                "type": "mcq",
                "concept": q.concept,
                "prompt": q.prompt,
                "options": [q.options[i] for i in order],
                "correct_option": order.index(q.correct_option),
                "explanation": q.explanation,
            }
        )
    questions.append(
        {
            "id": f"q{MCQ_COUNT + 1}",
            "type": "code",
            "concept": quiz.code.concept,
            "prompt": quiz.code.prompt,
            "starter": quiz.code.starter,
            "model_answer": quiz.code.model_answer,
        }
    )
    return questions


def grade_code(llm: LLM, guard: Guard, question: dict, code: str) -> CodeGrade:
    if not code.strip() or code.strip() == question["starter"].strip():
        return CodeGrade(
            correct=False, explanation=f"No answer given. One solution: {question['model_answer']}"
        )
    return llm.complete(
        CodeGrade,
        GRADE_SYSTEM,
        f"Task: {question['prompt']}\n\nStarter code:\n{question['starter']}\n\n"
        f"One correct answer:\n{question['model_answer']}\n\n{data('learner answer', code)}",
        guard,
        effort="medium",
    )
