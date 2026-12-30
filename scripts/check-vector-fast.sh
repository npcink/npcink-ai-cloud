#!/usr/bin/env bash
set -euo pipefail

# Fast feedback for the vector/native Site Knowledge seam only.
# This lane is intentionally not a replacement for check-pr-backend-gate.sh or
# the required full backend pytest shards.

pytest_files=(
  tests/api/test_native_article_embedding.py
  tests/api/test_article_zilliz_draft.py
  tests/api/test_site_knowledge_runtime.py
  tests/api/test_native_vector_metrics.py
  tests/domain/test_site_knowledge_backends.py
  tests/domain/test_native_zilliz.py
  tests/domain/test_media_projection.py
)

.venv/bin/python -m pytest "${pytest_files[@]}" -q
.venv/bin/ruff check \
  app/core/config.py \
  app/domain/site_knowledge/article_embedding.py \
  app/domain/site_knowledge/article_projection.py \
  app/domain/site_knowledge/article_vectors.py \
  app/domain/site_knowledge/backends.py \
  app/domain/site_knowledge/delivery_settings.py \
  app/domain/site_knowledge/media_host.py \
  app/domain/site_knowledge/media_projection.py \
  app/domain/site_knowledge/metrics.py \
  app/domain/site_knowledge/native_media.py \
  app/domain/site_knowledge/service.py \
  app/domain/site_knowledge/vector_profile.py \
  tests/api/test_native_article_embedding.py \
  tests/api/test_article_zilliz_draft.py \
  tests/api/test_site_knowledge_runtime.py \
  tests/api/test_native_vector_metrics.py \
  tests/domain/test_site_knowledge_backends.py \
  tests/domain/test_native_zilliz.py \
  tests/domain/test_media_projection.py
