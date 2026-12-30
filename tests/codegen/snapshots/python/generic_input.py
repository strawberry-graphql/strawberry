from typing import Optional

class OperationNameResult:
    filter_people: bool

class StrComparator:
    eq: Optional[str] = None

class IntComparator:
    eq: Optional[int] = None

class PersonFilter:
    name: Optional[StrComparator] = None
    age: Optional[IntComparator] = None

class OperationNameVariables:
    filter: Optional[PersonFilter]
