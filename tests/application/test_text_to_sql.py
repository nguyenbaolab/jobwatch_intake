"""Layer: test.
Role: The agent checks before it runs, and tries again with the reason.
Depends on: application and the replayed writer.
"""

from jobwatch_intake.adapters.outbound.llm_sql_writer import LlmSqlWriter, ReplaySqlWriter
from jobwatch_intake.application.llm import LlmCompletion
from jobwatch_intake.application.text_to_sql import AskDatabase, QueryFailed, Rows


class _Database:
    def __init__(self, fail: str = ""):
        self.ran: list[str] = []
        self._fail = fail

    def query(self, sql, limit):
        self.ran.append(sql)
        if self._fail and self._fail in sql:
            raise QueryFailed("column does not exist")
        return Rows(("n",), ((1,),))


def test_an_unsafe_statement_never_reaches_the_database():
    database = _Database()
    answer = AskDatabase(ReplaySqlWriter(["DELETE FROM jobs"]), database).execute("empty it")
    assert database.ran == []
    assert answer.rows is None and len(answer.failures) == 3


def test_a_failed_statement_is_tried_again():
    database = _Database(fail="source")
    writer = ReplaySqlWriter(["SELECT source FROM jobs", "SELECT title FROM jobs;"])
    answer = AskDatabase(writer, database).execute("titles")
    assert answer.sql == "SELECT title FROM jobs"
    assert answer.failures == (("SELECT source FROM jobs", "column does not exist"),)


def test_a_blank_question_asks_nothing():
    assert AskDatabase(ReplaySqlWriter([]), _Database()).execute("  ").sql is None


def test_the_model_writer_sends_the_views_and_the_earlier_reason():
    sent = []

    class Llm:
        def complete(self, messages):
            sent.append(messages)
            return LlmCompletion("```sql\nSELECT 1\n```", "fake")

    assert LlmSqlWriter(Llm()).write("q", (("bad", "no such view"),)) == "SELECT 1"
    assert "jobs(job_id, title" in sent[0][0].content
    assert sent[0][2].content == "bad" and "no such view" in sent[0][3].content
