# GamerHQ — task-based development coordination

Proposed organizational update, owner direction 2026-12-15. Replaces the permanent AI role model introduced on 2026-12-11, not the existing release or security controls. The historical protocol remains available in Git history.

## 1. Work directly on the task

- The owner chooses priorities and retains all required integration and release approvals. Any authorized session can develop, diagnose, review, test or document a scoped task. No permanent AI release-manager appointment or chat-to-chat prompt relay is required for ordinary development.
- Use the existing issue and PR as the shared record. Read the relevant repository rules, current issue, dependencies, exact branch heads and CI before working. Check the [shared queue](../../AGENTS.md#cross-project-handoffs) and roadmap when selecting a new task. Do not duplicate existing work.
- Keep one active writer per task/branch. Use a dedicated branch and record scope, starting commit, current head, dependency and next gate in the existing issue at meaningful changes. Claims are advisory, not atomic locks.
- Resolve overlap before writing. Never force-push, overwrite another worker's branch or assume an inactive chat has released a claim. A handover records the exact head, open issues, evidence and next action; preserve the prior work.

## 2. Keep the existing PR and release process

- Continue scoped implementation, relevant tests, self-review and documentation through a reviewable PR. Use draft PRs for incomplete work. Record exact-head/base CI, test counts and limitations, changed scope, dependencies, risks, and required owner action. Preserve earlier evidence; a changed head requires the applicable requalification.
- Use the existing SDLC, repository ownership/handoff rules and normal develop integration path. For a documented incompatible branch history, use a separately reviewed scoped transfer; do not force integration. Protected branch merges remain subject to the existing owner approval and branch protection rules.
- Record meaningful task status in the existing issue. BACKLOG, IN PROGRESS, CI_RUNNING, NEEDS_REVIEW, BLOCKED, READY_FOR_INTEGRATION, INTEGRATED, STAGING_VERIFIED, READY_FOR_PRODUCTION and RELEASED remain valid historical and current status labels. A reserved or frozen task does not become available merely because a writer stops. Close only after actual agreed acceptance.
- Ordinary documentation and development work need not wait for an unrelated frozen release. Do not change that release's candidate, controller, approvals or evidence.

## 3. Coordinate each actual release

- A release must have a single unambiguous responsible workstream and an explicit, recorded owner approval as required by the existing release process. The owner may assign responsibility for an individual release; no standing AI job title is needed. No simultaneous live release controllers. If responsibility or scope is unclear, stop before shared/live writes and resolve it with the owner.
- Existing reservations, active coordination claims and blocked release checkpoints remain valid. Transfer or close an active assignment only at a safe checkpoint with an explicit recorded owner decision; do not assume authority from repository access, chat title or prior activity.
- Follow RELEASE_WORKFLOW.md, RELEASE_CHECKLIST.md, PRODUCTION_RULES.md and applicable deployment, backup/restore, immutable artifact, security, tenant isolation, acceptance and recovery rules. Green CI alone is not permission to deploy. No automatic promotion or change to registered workflows, permissions, controllers or environments is implied by this document.
- Do not retry or reproduce a blocked operation by another channel, weaken a safety gate, or activate an unqualified helper. RC33 and the unfinished R5 work retain their current documented gates and evidence. Tool safety restrictions are independent of this organizational agreement.

## 4. Minimal communication

Use the existing issue or PR for useful updates: task, branch and head, what changed, test evidence, blocker or next action. Use targeted comments for reviews, conflicts and handovers. Do not post repetitive status messages, private logs, tokens, private data or secrets. GitHub comments neither wake inactive chats nor enforce a hard lock. The owner can assign the next independent task directly without a separate manager approval.

The canonical product roadmap and the issues remain the shared sources of truth. This document changes organizational guidance only; it creates no execution authority or new runtime mechanism.
