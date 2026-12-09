from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class GeoPoint(Schema):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class LocationUpdate(GeoPoint):
    accuracy: float | None = Field(default=None, ge=0, le=100_000)
