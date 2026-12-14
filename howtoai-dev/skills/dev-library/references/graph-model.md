# dev-library graph model

The parts and typed links the extractors write, and the hubs that join them. Read it when a search result or a resolve needs explaining, or before changing an extractor.

## Parts

Every part has an id `<source>:<path>#<qualified name>` (a file part is `<source>:<path>`), a kind, a name, its lines, a short text for keyword search, and, for the kinds marked *card*, a card: a few plain words (names split into words, member names, doc comments) that get a meaning vector.

| Extractor | Kinds |
| --- | --- |
| Markdown | `doc-page`; `doc` (one per heading section of levels 1 to 3, up to about 2,500 characters, *card*; a body under a "Contents" heading is kept) |
| C# (tree-sitter) | `file`; `class`, `interface`, `record`, `struct`, `enum` (*card*); `method`, `constructor`; `dbset` (*card*) |
| TypeScript and TSX (tree-sitter) | `module` (*card*); `component`, `class` (*card*); `function` (also a `useCallback`, `useMemo`, `memo`, or `forwardRef` function, contained by the component it is defined in), `interface`; `slice` (Redux, *card*) |
| Python (`ast`) | `module`, `class` (*card*); `function` |
| SQL (patterns) | `file` (*card* for a script with no `CREATE`, such as a seed or post-deploy script); `table`, `procedure` (*card*; views, functions, and triggers are `procedure`); `row` (*card*; in a script with no `CREATE`, one per `INSERT ... VALUES` tuple or `UPDATE ... WHERE` statement, up to 150 a file, named by its key columns such as `Concept`, `Entity`, `Name`, or `Code`, with its column values; a JSON value also lists its `action`, `name`, `key`, and `code` values; secret-named columns, and rows whose key names a secret, keep no values) |
| Terraform (patterns) | `file`; `resource`, `tfmodule` (*card*) |
| BPMN (XML) | `file`; `process` (*card*); `task` (service, user, and other tasks, call activities, start, end, and intermediate events; a user task's text lists its complete options and any option with activities it does not offer); `activity` (*card*, one per complete option of a task's `activities` input, with its templates and destinations); `gateway` (*card*; its text lists each outgoing flow with its condition and target, and the default flow, or that there is none, so that a value no condition covers raises an incident) |
| Ocelot (JSON) | `file`; `gateway-route` (*card*) |
| Pipelines (YAML lines) | `pipeline` (*card*) |
| appsettings (JSON) | `settings-file` (*card*), with key names only |

## Hubs

A hub is a join point with no file, id `hub:<kind>:<key>`, so code in different files and languages meets on one key.

| Hub | Key | Who links to it |
| --- | --- | --- |
| `route` | the route normalized: lower case, parameters `{}`, catch-all `{*}`, host and one leading `api` dropped | frontend and Python HTTP calls (`calls-api`), controller and function endpoints (`serves`), gateway routes (`routes-to`), docs that name `/api/...` (`describes`) |
| `table` | table name, lower case, without schema | EF `DbSet` and `[Table]` (`maps-to`), SQL `CREATE TABLE` (`defines`), SQL reads and writes, also from statements outside any `CREATE` (post-deploy and seed scripts, linked from the file), foreign keys (`references`) |
| `topic` | topic, queue, or message name | Service Bus senders (`publishes`), processors and topic attributes (`subscribes`), BPMN external tasks (`runs-task`), BPMN messages (`waits-for`) |
| `setting` | the `:`-joined key path, lower case | appsettings files (`defines`), configuration reads in C# (`reads-setting`) |
| `service` | a gateway host or pipeline image name | gateway routes (`routes-to`), pipelines (`deploys`) |
| `process` | the BPMN process id | the process (`defines`), call activities (`calls`) |
| `job` | the Hangfire job id, or the job class or interface for `AddOrUpdateRecurringJob<T>(job => ...)` and on-demand `Enqueue...<T>(x => ...)` | `RecurringJob.AddOrUpdate` and generic `AddOrUpdate...<T>` calls, on-demand `Enqueue...<T>` and `Schedule...<T>` calls (`schedules`), SQL scripts naming the job's cron row (`schedules`) |
| `variable` | a BPMN process variable name | user task form fields (`sets-variable`), the source of a sequence flow whose condition reads it (`reads-variable`) |
| `screen` | a React Router path | `<Route path>` (`shows`) |
| `folder` | a Terraform module folder | module sources (`uses-module`), the folder's files (`part-of-module`) |
| `event` | an event class name | handlers whose base is `I...Handler<T>` or `I...Consumer<T>` (`handles`), `Publish(new T(...))` and the like (`publishes`) |
| `template` | an e-mail or document template code | BPMN `templateCode` input parameters and C# calls or assignments with "template" in their name (`uses-template`) |
| `tfvar` | a Terraform variable name | `variable` blocks (`declares`), `tfvars` files, which keep key names only (`sets`) |
| `api` | a framework call or attribute, words joined by `-` (`as-split-query`, `change-tracker.clear`) | C# attributes and multi-word calls whose name no method or type of the same repository has (`uses-api`) |
| `field` | a filter or form field key, lower case | frontend `X['key'] =` on a filter or field object and `...Field('key')`, `register('key')` calls (`sets-field`); C# `filter.Member.Equals("Key")` and `field == "Key"` (`reads-field`) |
| `option` | a workflow task's complete option (`MGR_REJECT`) | user tasks whose form offers it (`offers`), `activity` parts keyed by it (`runs-on`) |

Code also joins a table hub through EF: `ToTable("X")` (`maps-to`), an entity class named like a table a SQL file defines (`entity-of`), and `IEntityTypeConfiguration<T>` (`configures`). A BPMN message's id and name meet through `named`, and code that correlates a message by name joins it (`correlates`). Generated API clients join route hubs through their `/api/...` URL strings, and route configuration objects (`{ path, component }`) join screen hubs (`shows`) and render their component.

A catch-all route hub links to every route under its prefix with `matches`.

## Links

`contains` joins a file to its parts and a type to its members. The other types are listed in [Hubs](#hubs) and [Name links](#name-links), plus `flows-to` (a BPMN task, event, or gateway to the next one along a sequence flow), `imports` (TypeScript and Python module to module), `links-to` (doc page to doc page), `uses-template` (pipeline to pipeline template), and `references` (Terraform resource to resource or module). Each link keeps the line it came from; `conf` is `exact` for links from the file itself, `name` for name links, and `prefix` for `matches`.

## Name links

A link to a part in another file is kept by name and resolved after each update: `calls`, `inherits`, `creates`, `uses-type` (the request and response types in a method's signature), `tests` (a `XTests` class, `X.test.tsx`, or `test_x.py` to `X`), `configures`, `registers` (DI), `schedules` (Hangfire), `renders` (JSX), `runs-task` (BPMN class delegates), `reads` and `writes` (a `DbSet` used through a context; a generic data call such as `Where<Entity>()` or `AddAsync<Entity>()`, and a `...Repository<Entity>` base class, to the entity class), `maps-to` (`DbSet` to entity), `describes` (a doc chunk naming a type, in backticks or CamelCase), and Terraform `references`. A name with more than 5 matching parts is not linked, because it is too common to tell which one is meant; very common method names (`Add`, `Get`, `Select`, and the like) are never linked. Code links by name stay inside one repository and one language, BPMN delegates and Terraform references inside their repository, and only docs link across repositories; a doc links by name only to specific names (two or more capitalized words, or a long or underscored name), never to generic words such as `Status` or `Configuration`. A controller method with no route prefix on its class gets no `serves` link, because its full route is unknown.

## What is never stored

- Files on the `exclude` list (generated code, `.env` files, keys and certificates, `*.tfvars`, `secrets/` folders).
- Settings values: appsettings files give key names only. SQL script rows keep their values, because seed and configuration rows are behaviour, except secret-named columns and rows whose key names a secret.
- Method bodies as text: a method, function, or component keeps only the identifiers and short string literals its body uses, for keyword search; a search reads the lines themselves from git at the indexed commit when it shows them, and redacts secret-looking values first.
- Secret-looking values in doc text and cards, replaced by `[redacted]` (flag words such as yes and no stay).
