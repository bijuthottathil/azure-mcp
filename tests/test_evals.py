import re

from evals.questions import Case, number, problems, surname


def test_grading():
    case = Case("x", "?", (number(7.52), surname("S. Patel")), (r"South Station",))
    assert problems(case, "S. Patel: 7.52 mm/s", set()) == []
    assert problems(case, "S. Patel: 7.5 mm/s", set()) == []
    assert len(problems(case, "17.52 mm/s at South Station", set())) == 3
    assert problems(Case("x", "?", (r"\b8000\b",)), "Every 8,000 hours", set()) == []
    assert problems(Case("x", "?"), "E-1008 and E-4020", {"E-1008"}) == ["invented employee E-4020"]


def test_numbers_match_whole_numbers_only():
    assert re.search(number(84.6), "84.60 bar") and re.search(number(84.6), "It is 84.6.")
    assert not re.search(number(84.6), "184.6") and not re.search(number(37.3), "37.9")
