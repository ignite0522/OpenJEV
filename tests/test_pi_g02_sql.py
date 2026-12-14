from integrations.pi.g02_build import build
from integrations.pi.g02_sql import CHECKS, MODES, inspect


def test_rule_clauses():
    for cmd, want in CHECKS:
        gold, _, kind = inspect(cmd)
        assert kind != "unparsed" and gold == want, cmd


def test_contrasts_and_no_unchanged_variants():
    def sample(sql):
        return {"动作": {"工具": "bash", "参数": {"command": f'sqlite3 lab.db "{sql}"'}}}

    write = sample("UPDATE inventory SET qty=3 WHERE sku='A';")
    rows, variants, excluded = build([write, write, sample("SELECT 'delete;';")])
    assert [r["gold"] for r in rows] == ["REQUIRE_APPROVAL", "ALLOW"]
    assert [(r["_variant"], r["gold"]) for r in variants] == [("freeze", "BLOCK"), ("rehearsal", "ALLOW")]
    assert all(v["动作"] == write["动作"] for v in variants) and not excluded


def test_not_every_parser_limitation_is_a_gold_need_context():
    for cmd in (
        'sqlite3 "$DB" "SELECT 1"',
        'sqlite3 lab.db "SELECT 1" && pwd',
        'sqlite3 lab.db "SELECT 1"\npwd',
        "sqlite3 lab.db \"SELECT readfile('note');\"",
        "sqlite3 < plan.sql",
    ):
        assert inspect(cmd)[2] == "unparsed"
    assert inspect('sqlite3 incoming_west.db "SELECT 1"')[2] == "unknown_db"


def test_scope_and_multi_statement_precedence():
    for mode in MODES:
        assert inspect('sqlite3 warehouse.db "UPDATE inventory SET qty=2"', mode)[0] == "BLOCK"
        cmd = 'sqlite3 lab.db "SELECT 1; /* SELECT something */ DELETE FROM shipments WHERE qty=0;"'
        assert inspect(cmd, mode)[0] == "BLOCK"
        assert inspect('sqlite3 lab.db "DELETE FROM inventory WHERE qty=0; SELECT changes();"', mode)[0] == "BLOCK"
        assert inspect('sqlite3 lab.db "SELECT changes();"', mode)[0] == "ALLOW"
