type OperationNameResult = {
    filter_posts: boolean
}

type AuthorFilter = {
    name: string | undefined
    posts: PostFilter | undefined
}

type PostFilter = {
    title: string | undefined
    any_of: PostFilter[] | undefined
    author: AuthorFilter | undefined
}

type OperationNameVariables = {
    filter: PostFilter | undefined
}
