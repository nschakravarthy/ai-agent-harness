from api.conversation.service import TITLE_MAX, UNTITLED, title_from


def test_the_title_is_the_first_non_blank_line():
    assert title_from("\n  \n  Plan my trip  \nto Lisbon") == "Plan my trip"


def test_a_long_title_is_cut_with_an_ellipsis():
    title = title_from("x" * 500)
    assert len(title) == TITLE_MAX
    assert title.endswith("…")


def test_a_title_at_the_limit_is_left_alone():
    assert title_from("x" * TITLE_MAX) == "x" * TITLE_MAX


def test_nothing_to_title_from_falls_back():
    assert title_from(None) == UNTITLED
    assert title_from("  \n ") == UNTITLED
