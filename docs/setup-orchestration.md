# Setup Orchestration

**Status:** Initial implementation  
**Phase:** 1 — Repository and Development Foundation

## Purpose

The setup orchestrator coordinates environment discovery, dependency planning, package acquisition, installation, verification, and manifest updates.

Individual services remain independently testable. The orchestrator connects them without embedding vendor-specific installation behavior.

## Workflow

1. Receive dependency definitions and environment detections.
2. Generate an installation plan.
3. Block setup if the plan requires review or storage is insufficient.
4. Present the plan for explicit approval.
5. Download selected packages from approved HTTPS sources.
6. Verify package integrity.
7. Execute available installations through component-specific providers.
8. Continue independent operations when an individual package fails.
9. Record successful, verified installations in the manifest.
10. Produce a setup report.

## Approval

Approval is tied to the installation plan fingerprint.

Changing the destination, selected dependencies, or other fingerprinted plan details invalidates the approval.

No package installation occurs without valid approval.

Downloading packages also happens only after the installation plan has been approved in the current initial implementation.

## Failure handling

An individual download or installation failure does not automatically cancel independent operations.

The final report distinguishes:

- Blocked setup
- Approval required
- Already configured
- Completed successfully
- Partially completed

Successful installations are retained and recorded. Failed components remain available for diagnosis and a subsequent setup attempt.

## Dependency ordering

The initial dependency model uses the order supplied by the setup profile.

Profiles must list dependencies in the order required for installation.

A future dependency graph can replace this approach when dependency relationships become more complex.

## Provider selection

Each component is associated with an installation provider.

The provider router dispatches installation requests by component identifier.

This keeps vendor-specific behavior outside the orchestration service.

## Manifest persistence

The orchestrator returns an updated manifest.

Persistence is supplied through an explicit callback, allowing the application to control where and when the manifest is saved.

Only installations reported as successful are eligible for recording as application-managed installations.

## Safety requirements

- No shell-based command execution.
- No automatic elevation.
- No unverified packages.
- No silent upgrades or replacement of existing software.
- No automatic deletion of existing installations.
- No installation when the plan is blocked.
- No recording simulated installations as real installations.
- No plaintext storage of secrets.

## Current limitations

- The initial dependency model uses an ordered list rather than a dependency graph.
- Package definitions and checksums are not yet populated for actual vendor releases.
- Real vendor installer behavior has not yet been validated on the development machine.
- The initial setup workflow is a Python service, not yet a complete interactive setup interface.
- Installation rollback is not guaranteed; a failed installer may have made partial system changes. Such cases require detection and explicit recovery guidance.
- 