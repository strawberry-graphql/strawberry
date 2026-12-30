enum LazyStatus {
    ACTIVE = "ACTIVE",
    ARCHIVED = "ARCHIVED",
}

type OperationNameResult = {
    filter_lazy: boolean
}

type LazyFilter = {
    name: string | undefined
    status: LazyStatus | undefined
    any_of: LazyFilter[] | undefined
}

type OperationNameVariables = {
    filter: LazyFilter
}
