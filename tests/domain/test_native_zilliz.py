import sys
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.db import get_session, init_schema
from app.core.models import ServiceSetting
from app.domain.service_secret_reencryption import verify_service_secret_ciphertexts
from app.domain.site_knowledge.backends import SiteKnowledgeBackendError
from app.ops import native_zilliz as ops

TARGET = dict(endpoint="https://example.zillizcloud.com", database="default")
TOKENS = dict(article_token="article-only", media_token="media-only")


@pytest.fixture
def managed(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None, environment="test", database_url=f"sqlite:///{tmp_path / 'test.db'}"
    )
    init_schema(settings.database_url)
    settings.environment = "production"
    return settings, *install_sdk(monkeypatch)


def install_sdk(monkeypatch):
    calls = []

    class Client:
        exists = True
        metric = "COSINE"

        def __init__(self, **kwargs):
            self.token = kwargs["token"]
            calls.append(kwargs)

        def has_collection(self, name):
            calls.append(name)
            if self.exists == "error":
                raise OSError("private")
            return self.exists

        def describe_collection(self, name):
            calls.append("schema")
            fields = (
                "site_id post_id source_type source_id parent_post_id chunk_index "
                "post_type post_status title url chunk_text content_hash indexed_at"
            )
            return dict(
                auto_id=False,
                fields=[
                    dict(name="id", type="str", is_primary=True),
                    dict(name="vector", type="float", params={"dim": 4096}),
                    *[dict(name=k) for k in fields.split()],
                ]
            )

        def list_indexes(self, **kwargs):
            calls.append("indexes")
            return ["vector"]

        def describe_index(self, **kwargs):
            calls.append("metric")
            return dict(metric_type=self.metric, index_type="AUTOINDEX")

        def close(self):
            calls.append("close")

        def __getattr__(self, name):
            pytest.fail(f"Unexpected SDK operation {name}")

    monkeypatch.setitem(
        sys.modules,
        "pymilvus",
        SimpleNamespace(
            DataType=SimpleNamespace(VARCHAR="str", FLOAT_VECTOR="float"), MilvusClient=Client
        ),
    )
    return Client, calls


def test_separate_credentials_and_explicit_metadata_only_checks(managed):
    settings, _, calls = managed
    ops.stage(settings, **TARGET, **TOKENS)
    report = verify_service_secret_ciphertexts(settings.database_url, settings=settings)
    assert report.total == report.current == 2
    assert not calls
    for scope in ("article", "media"):
        ops.verify(settings, **TARGET, scope=scope)
        assert calls == [
            dict(
                uri=TARGET["endpoint"],
                db_name="default",
                token=TOKENS[scope + "_token"],
                timeout=settings.site_knowledge_zilliz_timeout_seconds,
            ),
            ops.COLLECTIONS[scope],
            "schema",
            "indexes",
            "metric",
            "close",
        ]
        calls.clear()
    with get_session(settings.database_url) as session:
        row = session.get(ServiceSetting, ops.SETTING)
        assert not row.enabled and row.status == "staged"
        assert all(t not in str(vars(row)) for t in TOKENS.values())
    assert settings.site_knowledge_vector_backend == "zilliz_cloud"


@pytest.mark.parametrize(
    "exists,metric,code",
    [
        (False, "COSINE", "index_not_ready"),
        (None, "COSINE", "zilliz_collection_failed"),
        ("error", "COSINE", "zilliz_collection_failed"),
        (True, "L2", "zilliz_schema_incompatible"),
    ],
)
def test_no_provision_or_retry(managed, exists, metric, code):
    settings, client, calls = managed
    client.exists, client.metric = exists, metric
    ops.stage(settings, **TARGET, **TOKENS)
    with pytest.raises(SiteKnowledgeBackendError) as caught:
        ops.verify(settings, **TARGET, scope="article")
    assert caught.value.error_code == "site_knowledge." + code
    assert calls[1:] == [
        ops.COLLECTIONS["article"],
        *(["schema", "indexes", "metric"] if exists is True else []),
        "close",
    ]


@pytest.mark.parametrize("fault", ["other_primary", "auto", "field_auto", "unknown"])
def test_activation_requires_stable_chunk_ids(managed, monkeypatch, fault):
    settings, client, calls = managed
    describe = client.describe_collection

    def drift(self, name):
        schema = describe(self, name)
        if name == ops.COLLECTIONS["media"]:
            if fault == "other_primary":
                schema["fields"][0].pop("is_primary")
                schema["fields"][2]["is_primary"] = True
            elif fault == "auto":
                schema["auto_id"] = True
            elif fault == "field_auto":
                schema["fields"][0]["auto_id"] = True
            else:
                schema.pop("auto_id")
        return schema

    monkeypatch.setattr(client, "describe_collection", drift)
    ops.stage(settings, **TARGET, **TOKENS)
    with pytest.raises(SiteKnowledgeBackendError) as caught:
        ops.activate(settings, **TARGET)
    assert caught.value.error_code == "site_knowledge.zilliz_schema_incompatible"
    assert calls.count("close") == 2 and calls.count("indexes") == 1
    with get_session(settings.database_url) as db:
        row = db.get(ServiceSetting, ops.SETTING)
        assert not row.enabled and row.status == "staged"


def test_no_implicit_or_rebound_credentials(managed):
    settings, _, calls = managed
    settings.site_knowledge_zilliz_token = "ignored"
    with pytest.raises(SiteKnowledgeBackendError):
        ops.verify(settings, **TARGET, scope="article")
    for override in (
        dict(endpoint="https://example.org"),
        dict(database="bad/name"),
        dict(media_token=TOKENS["article_token"]),
    ):
        with pytest.raises(SiteKnowledgeBackendError):
            ops.stage(settings, **{**TARGET, **TOKENS, **override})
    ops.stage(settings, **TARGET, **TOKENS)
    for override in (
        dict(scope="other"),
        dict(database="other"),
        dict(endpoint="https://other.zillizcloud.com"),
    ):
        with pytest.raises(SiteKnowledgeBackendError):
            ops.verify(settings, **{**TARGET, "scope": "article", **override})
    with get_session(settings.database_url) as session:
        row = session.get(ServiceSetting, ops.SETTING)
        secrets = row.secret_ciphertext_json
        row.secret_ciphertext_json = dict(article=secrets["media"], media="broken")
        session.commit()
    for scope in ("article", "media"):
        with pytest.raises(SiteKnowledgeBackendError):
            ops.verify(settings, **TARGET, scope=scope)
    settings.environment = "development"
    with pytest.raises(SiteKnowledgeBackendError):
        ops.stage(settings, **TARGET, **TOKENS)
    assert not calls


def test_explicit_activation_and_scoped_runtime(managed, monkeypatch):
    from app.domain.site_knowledge import article_projection, media_projection
    from app.domain.site_knowledge.backends import native_backend

    settings, client, calls = managed
    settings.site_knowledge_vector_backend = "zilliz_cloud"
    ops.stage(settings, **TARGET, **TOKENS)
    ops.verify(settings, **TARGET, scope="article")
    calls.clear()
    with pytest.raises(SiteKnowledgeBackendError):
        article_projection._backend(settings)
    assert not calls
    with monkeypatch.context() as patch:
        patch.setattr(
            client, "has_collection", lambda self, name: name == ops.COLLECTIONS["article"]
        )
        with pytest.raises(SiteKnowledgeBackendError):
            ops.activate(settings, **TARGET)
    assert [c["token"] for c in calls if isinstance(c, dict)] == list(TOKENS.values())
    with get_session(settings.database_url) as db:
        row = db.get(ServiceSetting, ops.SETTING)
        assert not row.enabled and row.status == "staged"
    ops.activate(settings, **TARGET)
    calls.clear()
    with pytest.raises(SiteKnowledgeBackendError):
        native_backend(
            settings, article_projection.SECRET, "media_runtime", article_projection.COLLECTION
        )
    assert not calls
    for scope, module in (("article", article_projection), ("media", media_projection)):
        backend = module._backend(settings)
        assert backend.collection == ops.COLLECTIONS[scope]
        assert calls[0]["token"] == TOKENS[scope + "_token"]
        backend.client.close()
        calls.clear()
    ops.deactivate(settings, **TARGET)
    with pytest.raises(SiteKnowledgeBackendError):
        article_projection._backend(settings)
    with pytest.raises(SiteKnowledgeBackendError):
        ops.stage(settings, **dict(TARGET, database="other"), **TOKENS)
    assert not calls
