"""データの型で共通に使う部品。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Frozen(BaseModel):
    """変更できず、知らない項目を受け付けないデータの型。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]

# 全国地方公共団体コード（検査数字なしの5桁）。県全域は「都道府県コード + 000」
MunicipalityCode = Annotated[str, StringConstraints(pattern=r"^\d{5}$")]
