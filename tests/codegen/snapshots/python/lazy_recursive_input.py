from typing import Optional
from enum import Enum

class OperationNameResult:
    filter_lazy: bool

class LazyStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"

class LazyFilter:
    name: Optional[str] = None
    status: Optional[LazyStatus] = None
    any_of: Optional[list["LazyFilter"]] = None

class OperationNameVariables:
    filter: LazyFilter
