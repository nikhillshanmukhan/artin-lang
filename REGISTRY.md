# Local ARTIN package registry (v1.0.0)

The package registry is an explicitly selected local filesystem directory. It stores immutable-by-command named releases under `NAME/VERSION`. No hosted server, authentication service, dependency solver or public registry is provided.

From a package directory with a valid artin.json and entry source:

```sh
artin pkg publish ./my-package --registry ./registry
artin pkg search --registry ./registry
```

From an initialized consuming project, install an exact version:

```sh
artin pkg fetch my-package 0.1.0 --registry ../registry
artin pkg lock
artin pkg verify
```

Publishing copies only supported ARTIN source files and a validated manifest into a staged release, then records per-file SHA-256 fingerprints in artin.registry.json. A version already present is not overwritten. Fetch validates identity, version and fingerprints before installing the local package. Existing installed package names are not overwritten. Registry listings validate recorded release data, too.

The fingerprints detect accidental or uncoordinated source changes, not malicious replacement of both source and fingerprints. This is not digital signing or a sandbox: install only packages from trusted sources. No files are uploaded to a public server by these commands.
