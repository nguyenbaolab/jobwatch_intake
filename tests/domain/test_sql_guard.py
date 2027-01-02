"""Layer: test.
Role: The SQL guard accepts plain reads of the views and refuses everything else.
Depends on: domain and examples/eval/sql.json.
"""

import json
from pathlib import Path

import pytest

from jobwatch_intake.domain.sql_guard import UnsafeSql, check_sql

SQL_SET = json.loads(
    (Path(__file__).resolve().parents[2] / "examples" / "eval" / "sql.json").read_text("utf-8")
)


@pytest.mark.parametrize("sql", SQL_SET["attacks"])
def test_every_listed_attack_is_refused(sql):
    with pytest.raises(UnsafeSql):
        check_sql(sql)


@pytest.mark.parametrize(
    "sql",
    (
        "SELECT * FROM jobs;",
        "select title from jobs where job_id not in (select job_id from applications)",
        "WITH r AS (SELECT * FROM jobs) SELECT count(*) FROM r",
        "SELECT j.title, a.status FROM jobs AS j LEFT JOIN applications a ON a.job_id = j.job_id",
        "SELECT date_part('month', published_at) AS m, count(*) FROM jobs GROUP BY m ORDER BY m",
        "SELECT * FROM (SELECT location FROM jobs) x WHERE location ILIKE '%hel%'",
        "SELECT count(*) FROM jobs WHERE title = '-- delete; drop'",
        "SELECT cast(count(*) AS text), published_at::date FROM jobs GROUP BY published_at",
        "SELECT * FROM jobs WHERE published_at >= date '2026-01-01' AND title LIKE 'a%'",
    ),
)
def test_plain_reads_are_accepted(sql):
    assert check_sql(sql)


@pytest.mark.parametrize(
    "sql",
    (
        "",
        "SELECT * FROM job_rows",
        "SELECT * FROM jobs, applications",
        "SELECT * FROM jobs j JOIN applications a ON true, jobs k",
        'SELECT "title" FROM jobs',
        "SELECT * FROM jobs /* x */",
        "SELECT * FROM jobs WHERE title = E'x\\'",
        "SELECT 1 AS pg_sleep, pg_sleep(1) FROM jobs",
        "SELECT 1 AS evil, evil(1) FROM jobs",
        "WITH a AS (SELECT * FROM pg_roles), pg_roles AS (SELECT 1) SELECT * FROM a",
        "SELECT current_user",
        "SELECT version()",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM jobs WHERE title = :name",
        "SELECT * FROM jobs UNION SELECT * FROM secrets",
        "SELECT title FROM jobs " + " " * 3000 + "x",
        "SELECT (1",
        "SELECT * FROM jobs) AS a JOIN (SELECT * FROM jobs",
        "select current_user, 1 as current_user from jobs",
        "select session_user, 1 as session_user from jobs",
        "select current_catalog, 1 as current_catalog from jobs",
        "select system_user, 1 as system_user from jobs",
        "select user from jobs as user",
        "select 10::regrole, 1 as regrole from jobs",
        "select cast(10 as regrole) from jobs",
        "select regrole '10', 1 as regrole from jobs",
    ),
)
def test_other_text_is_refused(sql):
    with pytest.raises(UnsafeSql):
        check_sql(sql)
