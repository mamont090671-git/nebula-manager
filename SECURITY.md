# Security Policy

## Supported Versions

nebula-manager is pre-1.0 and moves fast — only the latest release line
receives security fixes. Upgrade to the newest release before reporting.

| Version        | Supported |
| -------------- | --------- |
| 0.1.x (latest) | Yes       |
| < 0.1          | No        |

## Reporting a Vulnerability

Please do NOT report security vulnerabilities through public GitHub issues.

Use GitHub private vulnerability reporting: open the **Security** tab of this
repository and click **"Report a vulnerability"**. This keeps the report
private between you and the maintainer until a fix is available.

Please include:

- A description of the vulnerability and its impact.
- Steps to reproduce (a proof-of-concept if you have one).
- The affected version(s) and environment.

What to expect:

- Acknowledgement as soon as reasonably possible.
- An assessment of the report and, if confirmed, a fix timeline.
- Credit in the release notes or a security advisory, if you want it.

## Scope

**In scope:** nebula-manager itself — the web UI, REST API, token auth/RBAC,
Nebula config and firewall-rule generation, SSH-based deploy logic, and the
Docker image.

**Out of scope:** Nebula itself (report to the Slack nebula project), the
operating system, third-party dependencies (report upstream), and issues that
require physical access or social engineering.

## Security-sensitive areas

Reports are especially valuable around firewall/access-rule generation
(`config/generator.py`), token authentication and RBAC (`api/tokens.py`), and
the SSH deploy path (`api/deploy.py`) — a logic error in any of these can
open or break network access.