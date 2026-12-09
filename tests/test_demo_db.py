"""The demo data fills a new account and reads as a calm, current dashboard."""

from datetime import date

import pytest

from rental_agent import attention, db, demo
from tests.test_accounts_db import ADMIN, DB, account_tables, admin

pytestmark = pytest.mark.skipif(not (DB and ADMIN), reason="no test database configured")


@pytest.fixture
def account():
    def clear():
        admin(f"truncate {', '.join(account_tables())} restart identity cascade")
    clear()
    account_id = admin("insert into accounts (name) values ('Demo') returning id")[0][0]
    token = db.current_account.set(account_id)
    yield account_id
    db.current_account.reset(token)
    clear()
    admin("delete from accounts where id = %s", (account_id,))


@pytest.mark.parametrize("today", [date(2026, 12, 9), date(2027, 1, 31), date(2027, 3, 1)])
def test_seeds_a_current_account_and_refuses_twice(account, today):
    with db.connect(DB) as conn:
        demo.seed(conn, today)
        conn.commit()
        found = attention.items(conn, today)
        # No missing rent or mortgage months, no lease to renew; one expense to review.
        assert not [i for i in found if "/rent" in i.link or "/mortgage" in i.link
                    or i.link == "/renewal"]
        assert [i.link for i in found if i.link.startswith("/review")]
        assert len(db.load_properties(conn)) == 1
        with pytest.raises(ValueError):
            demo.seed(conn, today)
    assert admin("select distinct account_id from properties") == [(account,)]
