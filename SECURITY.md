# Security Policy

## Supported Version

Security fixes are applied to the current `master` branch.

## Reporting a Vulnerability

Do not open a public issue for a suspected vulnerability or exposed secret.
Use GitHub's private vulnerability reporting feature for this repository.

Include:

- affected component and version or commit
- reproduction steps
- expected impact
- any suggested mitigation

Please avoid accessing data that is not yours, disrupting services, or
publishing details before a fix is available.

## Deployment Boundary

The default Docker Compose configuration is intended for a local,
single-user deployment. User-facing ports bind to `127.0.0.1` by default.
Operators who bind services to another interface are responsible for placing
them behind an authenticated, encrypted network boundary such as Tailscale or
a properly configured HTTPS reverse proxy.
