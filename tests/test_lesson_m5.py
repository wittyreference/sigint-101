# ABOUTME: Keeps v1 sort-answer storage compatible with existing progress files.
# ABOUTME: Exercises original table shape and upsert without loading the retired lesson.

import pytest

from sigint101.progress import Progress


def test_progress_sort_answers_table_stores_and_updates_without_breaking_existing_db(tmp_path):
    db = tmp_path / "progress.db"
    prog = Progress(db)
    assert prog.get_sort_answers(1) == {}
    prog.record_sort_answer(1, "aircraft-am", "illegal", correct=False)
    assert prog.get_sort_answers(1) == {"aircraft-am": {"choice": "illegal", "correct": False}}
    # Re-sorting updates in place (learning practice, never a lockout).
    prog.record_sort_answer(1, "aircraft-am", "legal", correct=True)
    prog.record_sort_answer(1, "pocsag-words", "illegal", correct=True)
    prog.close()

    reopened = Progress(db)
    assert reopened.get_sort_answers(1) == {
        "aircraft-am": {"choice": "legal", "correct": True},
        "pocsag-words": {"choice": "illegal", "correct": True},
    }
    with pytest.raises(ValueError, match="blank"):
        reopened.record_sort_answer(1, "", "legal", correct=True)
    with pytest.raises(ValueError, match="blank"):
        reopened.record_sort_answer(1, "aircraft-am", " ", correct=True)
    reopened.close()
