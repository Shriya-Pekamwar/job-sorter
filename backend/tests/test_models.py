from datetime import UTC, datetime

from sqlalchemy import inspect, text

from app.db import Base
from app.enums import ClassifiedBy, Group, Signal, Status
from app.models import Application, Email, Event, LlmCall


def test_group_attribute_maps_to_email_group_column():
    assert "email_group" in Email.__table__.columns
    assert "group" not in Email.__table__.columns
    assert Email.group.property.columns[0].name == "email_group"


def test_all_datetime_columns_are_timezone_aware():
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if col.type.python_type is datetime:
                assert col.type.timezone, f"{table.name}.{col.name}"


def test_tables_exist():
    assert set(Base.metadata.tables) == {"applications", "emails", "events", "llm_calls"}


def test_roundtrip_and_relationships(session):
    now = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
    app = Application(company="Acme", company_norm="acme", last_activity_at=now, status=Status.WAITING)
    email = Email(
        message_id="<m1@example.com>",
        received_at=now,
        group=Group.UPDATE,
        signal=Signal.APPLIED,
        classified_by=ClassifiedBy.RULES,
        application=app,
    )
    app.events.append(Event(signal=Signal.APPLIED, occurred_at=now))
    session.add_all([app, email, LlmCall(model="m", valid=True)])
    session.commit()

    got = session.query(Email).one()
    assert got.group == "update"
    assert got.received_at.tzinfo is not None
    assert got.application.company == "Acme"
    assert len(got.application.events) == 1
    cols = {c["name"] for c in inspect(session.get_bind()).get_columns("emails")}
    assert "email_group" in cols
    assert session.execute(text("select count(*) from llm_calls")).scalar_one() == 1
