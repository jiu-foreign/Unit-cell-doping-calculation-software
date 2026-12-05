# Security policy

CellDopeEnum runs locally and does not contact the network, start servers, or collect telemetry. Its
main inputs are structure files (`.cif`, `.xsd`) and user-provided form values.

## Reporting a vulnerability

Please report security issues privately via GitHub Security Advisories (“Report a vulnerability” on
the repository's Security tab). Do not open a public issue for an exploitable problem.

Include:

- affected version/commit,
- a minimal reproduction (input file and command),
- expected vs. actual behaviour,
- any potential impact.

## Scope

Relevant examples include unsafe file handling, command injection through GUI/CLI inputs, or crashes
triggered by malicious structure files. Scientific modelling limitations (e.g. unrelaxed structures)
are documented in the README and are not security vulnerabilities.
