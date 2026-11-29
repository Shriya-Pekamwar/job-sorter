from app.enums import ClassifiedBy, Group, Signal, Status


def test_all_tuples_match_constants():
    for cls in (Group, Signal, Status, ClassifiedBy):
        constants = {v for k, v in vars(cls).items() if k.isupper() and k != "ALL"}
        assert set(cls.ALL) == constants
        assert len(cls.ALL) == len(set(cls.ALL))


def test_expected_members():
    assert Group.ALL == ("needs_you", "update", "opportunity", "noise", "not_job")
    assert "probably_ghosted" in Status.ALL
    assert Signal.NONE == "none"


def test_classified_by_allows_user():
    assert ClassifiedBy.USER == "user"
    assert ClassifiedBy.ALL == ("rules", "llm", "user")
