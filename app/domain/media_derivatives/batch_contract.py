from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BATCH_KIND = "media_derivative_batch"
BATCH_CONTRACT: Final = "media_derivative_batch_request.v1"
BATCH_PROFILE = "media.transform.batch.pilot"


class BatchSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    artifact_id: str = Field(pattern=r"^art_[0-9a-f]{32}$")
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class MediaDerivativeBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    contract_version: Literal["media_derivative_batch_request.v1"] = BATCH_CONTRACT
    sources: list[BatchSource] = Field(min_length=2, max_length=1000)
    target_format: Literal["webp"] = "webp"
    quality: int = Field(default=82, ge=1, le=100)

    @model_validator(mode="after")
    def distinct_sources(self) -> "MediaDerivativeBatchRequest":
        if len({source.artifact_id for source in self.sources}) != len(self.sources):
            raise ValueError("duplicate batch source")
        return self
