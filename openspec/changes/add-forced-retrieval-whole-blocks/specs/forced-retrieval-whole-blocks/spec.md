## ADDED Requirements

### Requirement: Whole parent blocks in the forced first search

The forced first search of `FASRCDocsAgent` SHALL render the whole `page_content` of each result when
`services.chat_app.forced_retrieval_whole_blocks` is `true`, without the per-document body limit and without
the default result ceiling.

#### Scenario: Setting on

- **WHEN** the setting is `true` and the forced search returns five parent blocks of 9,000 characters each
- **THEN** the tool result contains every block in full and carries no truncation marker

#### Scenario: Matched span is ignored

- **WHEN** the setting is `true` and a document records a valid matched span
- **THEN** the text before and after that span is rendered as well

#### Scenario: Document count still applies

- **WHEN** the setting is `true` and the tool is built with `max_documents` of 2
- **THEN** only the first two documents are rendered

### Requirement: Safety ceiling for whole-block results

A whole-block result SHALL be bounded at 100,000 characters, with the standard truncation marker when
content is dropped.

#### Scenario: Pathological block

- **WHEN** a single block is longer than 100,000 characters
- **THEN** the result is at most 100,000 characters and ends with the truncation marker

### Requirement: Default rendering is unchanged

With the setting absent, `false` or null, every search tool SHALL render exactly as before this change.

#### Scenario: Setting absent

- **WHEN** the setting is not declared
- **THEN** the forced search shows matched passages within the 8,000-character ceiling

#### Scenario: New argument at its default

- **WHEN** `create_retriever_tool` is called without `whole_blocks`, or with `whole_blocks=False`
- **THEN** its output for the same documents is identical in both cases

### Requirement: The model's own search tool is not affected

The setting SHALL change only the forced first search. The `search_vectorstore_hybrid` tool the model calls
SHALL keep the default rendering.

#### Scenario: Setting on, model searches again

- **WHEN** the setting is `true` and the model calls `search_vectorstore_hybrid`
- **THEN** that result shows matched passages within the 8,000-character ceiling

### Requirement: The setting survives the config render

The base config template SHALL emit `forced_retrieval_whole_blocks` when it is declared with a non-null
value, as a boolean, and SHALL leave it out otherwise.

#### Scenario: Declared

- **WHEN** the deployment config declares the key as `true` or `false`
- **THEN** the rendered config carries the same boolean

#### Scenario: Undeclared or null

- **WHEN** the key is absent or null
- **THEN** the rendered config does not contain it
