"""Lossless internal JSON values: money stays decimal and IDs keep their types."""
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

TYPES = {c.__name__: c for c in (UUID, Decimal, datetime, date, time)}


def pack(value):
    for name, cls in TYPES.items():
        if isinstance(value, cls):
            return {'$type': name, 'value': value.isoformat() if hasattr(value, 'isoformat') else str(value)}
    if isinstance(value, dict):
        return {str(k): pack(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, set)):
        return [pack(v) for v in value]
    return value


def unpack(value):
    if isinstance(value, dict):
        if set(value) == {'$type', 'value'} and value['$type'] in TYPES:
            cls = TYPES[value['$type']]
            return cls.fromisoformat(value['value']) if hasattr(cls, 'fromisoformat') else cls(value['value'])
        return {k: unpack(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unpack(v) for v in value]
    return value
