# finnish-inflection-core

The Finnish inflection logic behind
[finnish-drill](https://github.com/reedpen/finnish-inflection): analyzing word
lists, generating full inflection tables with UralicNLP, building question
pools, progressive hints, and a daily-review engine (FSRS scheduling per word,
mastery per word class and form, and a daily plan that mixes the two).

The library does no printing, file, network, or clock access of its own.
Callers pass in the morphology model, so it works the same in a terminal app,
a web server, or tests. The one explicit, opt-in exception is
`finnish_core.model`: it reads and hashes the installed model files to check
them against the checked-in manifest, and has a command-line entry point
(`python -m finnish_core.model --check`). Nothing else in the core does I/O.

Licensed under the Apache License 2.0. The Finnish model that UralicNLP
downloads (Omorfi) is GPL-licensed and is not part of this package.
