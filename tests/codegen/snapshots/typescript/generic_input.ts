type OperationNameResult = {
    filter_people: boolean
}

type StrComparator = {
    eq: string | undefined
}

type IntComparator = {
    eq: number | undefined
}

type PersonFilter = {
    name: StrComparator | undefined
    age: IntComparator | undefined
}

type OperationNameVariables = {
    filter: PersonFilter | undefined
}
