import pytest

from jarvis.retrieval import find


def test_keyword_overlap_does_not_hide_the_next_semantic_candidate():
    class Search:
        def search(self, notes, query, limit):
            return [{"id": n["id"]} for n in notes[:limit]]

    notes = [{"title": "会议室", "id": str(i)} for i in range(8)] + [{"title": "讨论间", "id": "extra"}]
    result = find(notes, "会议室", Search(), limit=12)
    assert len(result["exact"]) == 8
    assert result["related"] == [{"id": "extra"}]


def test_empty_recall_is_rejected():
    with pytest.raises(ValueError, match="关键词"):
        find([], "    ")
