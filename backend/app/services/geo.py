from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func
from sqlalchemy.sql.elements import ColumnElement

_GEOGRAPHY = Geography(geometry_type="POINT", srid=4326, spatial_index=False)


def wkt_point(lat: float, lon: float) -> WKTElement:
    return WKTElement(f"POINT({float(lon)!r} {float(lat)!r})", srid=4326)


def point_expr(lat: float, lon: float) -> ColumnElement:
    return cast(func.ST_SetSRID(func.ST_MakePoint(float(lon), float(lat)), 4326), _GEOGRAPHY)
