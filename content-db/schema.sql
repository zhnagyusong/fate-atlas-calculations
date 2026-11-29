PRAGMA user_version = 1;
PRAGMA application_id = 1178698068;
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;
CREATE TABLE methods (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT UNIQUE NOT NULL,
    english_url TEXT UNIQUE NOT NULL, region TEXT NOT NULL, intro TEXT NOT NULL
) STRICT;
CREATE TABLE sources (
    url TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, modified TEXT
) STRICT;
CREATE TABLE method_sources (
    method_id TEXT NOT NULL REFERENCES methods(id),
    source_url TEXT NOT NULL REFERENCES sources(url),
    PRIMARY KEY (method_id, source_url)
) STRICT;
CREATE INDEX method_sources_by_url ON method_sources(source_url);
CREATE TABLE answers (
    method_id TEXT NOT NULL REFERENCES methods(id),
    language TEXT NOT NULL CHECK(language IN ('zh-Hans', 'en')),
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    PRIMARY KEY (method_id, language, question)
) STRICT;
