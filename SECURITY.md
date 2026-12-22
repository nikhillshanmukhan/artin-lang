# Security and trust

ARTIN is a general-purpose language, not a sandbox. Run only code and bytecode from sources you trust. Filesystem, database and network operations inherit the user's permissions. The execution, source, token and bytecode limits are defense-in-depth, not total memory, CPU or I/O quotas. Native compilation executes a local C toolchain; native executables have their own resource limits.

The Windows package is unsigned. SHA-256 checksums detect accidental changes relative to the published files, but are not digital signatures. Local package locks detect content changes relative to a trusted lockfile; packages are not signed or remotely verified. No independent security audit has been performed.

Report vulnerabilities through the repository's private vulnerability reporting feature if available. Otherwise contact the maintainer privately before disclosing exploit details. Use GitHub issues for non-sensitive defects.
