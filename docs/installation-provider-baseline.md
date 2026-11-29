# Installation Provider Baseline

**Status:** Initial implementation baseline  
**Last reviewed:** 2026-11-29

## Purpose

This document records the initial software versions and installation sources used by the STARFLEET: COMMAND environment manager.

Versions are reviewed implementation targets, not permanent pins. Before a release-specific package is downloaded or installed, its official source, version, architecture, checksum, and installation requirements must be verified.

## Windows development environment

| Component | Baseline | Classification | Notes |
| --- | --- | --- | --- |
| Python | 3.15.2 | Required | Already installed in the initial development environment |
| Django | 6.1.3 | Required application dependency | Installed inside the project virtual environment |
| PostgreSQL | 18.7 | Required database | PostgreSQL 18 remains the selected major version |
| Docker Desktop | 4.100.1 | Development-only | Optional for players who do not use the containerized development workflow |
| Ruff | Project-pinned version | Development-only | Installed in the project virtual environment |
| pytest | Project-pinned version | Development-only | Installed in the project virtual environment |
| pytest-django | Project-pinned version | Development-only | Installed in the project virtual environment |

## Compatibility decisions

### Python

Python 3.15.2 is the current development baseline.

The environment manager must not install another Python version when a compatible interpreter is already available.

Official source:

<https://www.python.org/downloads/release/python-3152/>

### Django

Django 6.1.3 supports Python 3.15.

Django is a Python project dependency, not a system-wide application. It must be installed into the project's selected virtual environment.

Official sources:

- <https://docs.djangoproject.com/en/6.1/releases/6.1/>
- <https://www.djangoproject.com/download/>

### PostgreSQL

PostgreSQL 18.7 is the selected baseline.

PostgreSQL 19 has been released, but the project retains major version 18 for this implementation. A future major-version change requires an explicit architecture decision.

The Windows installer is supplied by EDB. Installation must allow the user to choose the application and database data locations separately.

Official sources:

- <https://www.postgresql.org/download/windows/>
- <https://www.postgresql.org/support/versioning/>
- <https://www.enterprisedb.com/docs/supported-open-source/postgresql/installing/windows/>
- <https://www.enterprisedb.com/docs/supported-open-source/postgresql/installing/command_line_parameters/>

### Docker Desktop

Docker Desktop is a development-only dependency.

The initial Windows installation preference is per-user installation, subject to the host meeting Docker's current requirements.

The environment manager must not enable Windows features, install WSL, change virtualization settings, or restart the computer without separate user approval.

Official sources:

- <https://docs.docker.com/desktop/setup/install/windows-install/>
- <https://docs.docker.com/desktop/release-notes/>

## Installation rules

1. Use official vendor sources or explicitly approved package sources.
2. Verify package checksums before execution.
3. Do not overwrite existing packages or installations without explicit approval.
4. Do not silently upgrade compatible existing software.
5. Keep application dependencies in the project virtual environment.
6. Keep database data separate from application binaries.
7. Do not assume that Docker Desktop is required by every player.
8. Verify installation success using a separate detection or version-check operation.
9. Record an installation as successful only after verification.
10. Preserve user-selected installation and data locations.

## Release metadata

Package URLs and checksums must be maintained as version-specific metadata.

The application must not assume that a URL, installer filename, or checksum remains valid across vendor releases.

A release-specific package definition must include:

- Component identifier
- Product version
- Operating system and architecture
- Official source URL
- Approved source hostname
- Expected SHA-256 checksum
- Expected package size, when known
- Installer type
- Installation options
- Verification procedure
- Relevant vendor documentation

If any required integrity or compatibility information is missing, the package must remain unavailable for automatic installation.
