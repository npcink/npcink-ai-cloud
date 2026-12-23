from sqlalchemy import create_engine, literal, or_, select, union_all
from sqlalchemy.sql.util import ClauseAdapter

from app.domain.site_knowledge.article_projection import _lexical_match
from app.domain.site_knowledge.service import _article_terms


def test_lexical_prefilter_keeps_original_field_and_escaping_semantics() -> None:
    samples = [
        ("网页上的小人", ""),
        ("网页", "小人"),
        ("", "小人在网页上"),
        ("AI生成封面", ""),
        ("", "生成封面 ai"),
        ("封面", "AI"),
        ("WordPress 插件安装", ""),
        ("a%_b", ""),
        ("aBBBb", ""),
        ("搜索插件", ""),
        ("插件wp", ""),
        ("", "WP 和插件"),
        ("wordpress", "插件安装"),
        ("", "插件安装 WordPress"),
        ("", "100%_a/b"),
        ("", ""),
    ]
    rows = union_all(
        *[
            select(
                literal(i).label("id"),
                literal(title).label("title"),
                literal(body).label("chunk_text"),
            )
            for i, (title, body) in enumerate(samples)
        ]
    ).subquery()
    adapter = ClauseAdapter(rows, adapt_on_names=True)
    with create_engine("sqlite://").connect() as conn:
        for query in (
            "网页上的小人", "AI生成封面", "WordPress插件安装", "a%_b", "网页",
            "插件WP", "搜索插件", "100%_a/b",
        ):
            pairs = _article_terms(query)
            expected = []
            for col in (rows.c.title, rows.c.chunk_text):
                expected.append(col.icontains(query, autoescape=True))
                for left, right in pairs:
                    expected.append(
                        col.icontains(left, autoescape=True) & col.icontains(right, autoescape=True)
                    )
            original = list(conn.scalars(select(rows.c.id).where(or_(*expected))))
            actual = adapter.traverse(_lexical_match(query, pairs))
            assert original and list(conn.scalars(select(rows.c.id).where(actual))) == original


def test_case_sensitive_guard_requires_a_common_han_term() -> None:
    from sqlalchemy.dialects import postgresql

    def sql(query: str, pairs: list[tuple[str, str]]) -> str:
        return str(_lexical_match(query, pairs).compile(dialect=postgresql.dialect()))

    for phrase in ("网页上的小人", "AI生成封面", "插件WP", "搜索插件"):
        clause = sql(phrase, _article_terms(phrase))
        assert clause.count("CASE WHEN") == 2
        assert " LIKE " in clause and " ILIKE " in clause
    assert "CASE WHEN" not in sql("mixedCASE", [("mixed", "CASE")])
    assert "CASE WHEN" not in sql("甲乙丙丁", [("甲", "乙"), ("丙", "丁")])
