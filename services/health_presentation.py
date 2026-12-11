"""Pure, conservative owner-facing projection of existing health findings.

The scanner remains authoritative. Never use presentation severity to bypass
authorization, release gates, repair confirmation or technical diagnostics.
"""
from dataclasses import dataclass
from enum import IntEnum


class Priority(IntEnum):
    PASS = -1
    INFORMATION = 0
    OPTIONAL = 1
    RECOMMENDATION = 2
    ACTION = 3
    CRITICAL = 4


@dataclass(frozen=True)
class Rule:
    check_id: str
    title: str
    area: str
    impact: str
    next_action: str
    destination: str
    core: bool = False
    # Lower urgency only for explicitly reviewed scanner states.
    recommendation_states: frozenset[str] = frozenset()
    optional_states: frozenset[str] = frozenset()


def rule(check_id, title, area, impact, next_action, destination, *,
         core=False, recommendations=(), optional=()):
    return Rule(check_id, title, area, impact, next_action, destination, core,
                frozenset(recommendations), frozenset(optional))


RULES = {
    "Database": rule("database", "Runtime storage", "Core",
                     "Required server data could not be verified.",
                     "Review the runtime storage and operational logs.", "technical", core=True),
    "Host permissions": rule("host_permissions", "Host permissions", "Security & Privacy",
                             "Required bot permissions may be missing.",
                             "Review the Host Permission Check.", "permissions", core=True),
    "Server Log": rule("server_log", "Private Server Log", "Core",
                        "Operational warnings may not reach the private staff log.",
                        "Review the existing private log destination.", "server_log",
                        recommendations=("REPAIRABLE",)),
    "Runtime / commands": rule("runtime_commands", "Command availability", "Core",
                                "Some registered commands may be unavailable.",
                                "Review the technical command inventory.", "technical", core=True),
    "Persistent controls": rule("persistent_controls", "Persistent buttons", "Core",
                                "Some buttons may not recover correctly after restart.",
                                "Review the technical registration report.", "technical", core=True),
    "Ticket System": rule("ticket_system", "Support tickets", "Support",
                          "Ticket access or retained records require verification.",
                          "Review support and private access before any repair.", "support", core=True),
    "Ticket creation permissions": rule("ticket_permissions", "Support permissions", "Support",
                                       "Members may be unable to create tickets safely.",
                                       "Review support permissions.", "support", core=True),
    "Staff suggestions privacy": rule("suggestion_privacy", "Private suggestion inbox", "Security & Privacy",
                                      "Staff-only access has not been verified.",
                                      "Review the private staff inbox.", "structure", core=True),
    "Music Bots privacy": rule("music_privacy", "Music bot privacy", "Security & Privacy",
                               "Protected resources may have unexpected access grants.",
                               "Review protected channel permissions.", "structure", core=True),
    "Music bot membership": rule("music_membership", "Music bot availability", "Integrations",
                                 "No configured music bot membership was confirmed.",
                                 "Review the integration if music playback is wanted.", "integrations",
                                 optional=("WARN", "INFO")),
    "Instant Gaming integration": rule("instant_gaming", "Instant Gaming configuration", "Integrations",
                                       "An external integration is optional.",
                                       "Configure only if needed.", "integrations", optional=("INFO",)),
    "DealGecko free-games access": rule("dealgecko_access", "Free-games bot access", "Integrations",
                                        "Optional automated free-games posts may be unavailable.",
                                        "Review the integration if it is in use.", "integrations",
                                        optional=("WARN", "INFO")),
    "Affiliate Stats": rule("affiliate_stats", "Affiliate statistics access", "Integrations",
                            "The private statistics category or its access policy needs review.",
                            "Review private access before applying any change.", "integrations"),
    "EVENTS order": rule("event_order", "Event channel order", "LFG & Voice",
                         "The channel order differs from the intended layout.",
                         "Review the server structure.", "structure",
                         recommendations=("REPAIRABLE",)),
    "Partner channel order": rule("partner_order", "Marketplace channel order", "Integrations",
                                  "The channel order differs from the intended layout.",
                                  "Review the server structure.", "structure",
                                  recommendations=("REPAIRABLE",)),
    "Game channel order": rule("game_order", "Game channel order", "Games",
                               "Game channels are not in the intended order.",
                               "Review the game channel layout.", "games",
                               recommendations=("REPAIRABLE",)),
    "Game selection readiness": rule("game_selection", "Game selection", "Games",
                                      "Some selectable games may not be ready for members.",
                                      "Review the existing game setup.", "games", core=True),
    "Game chat coverage": rule("game_chat_coverage", "Game chat availability", "Games",
                               "Some selected games may lack a usable chat.",
                               "Review the existing game setup.", "games", core=True),
    "Create Voice": rule("create_voice", "Temporary voice rooms", "LFG & Voice",
                         "Temporary room creation may be unavailable.",
                         "Review the voice configuration.", "management", core=True),
    "Game channel": rule("game_channel", "Game channel configuration", "Games",
                         "A game channel or its role-gated access needs review.",
                         "Review the existing game setup.", "games", core=True),
    "Game role": rule("game_role", "Game role mapping", "Games",
                      "A selectable game may have an unavailable role.",
                      "Review the existing game setup.", "games", core=True),
    "Game channel duplicate": rule("game_duplicate", "Duplicate game channel mapping", "Games",
                                   "More than one game may point to the same channel.",
                                   "Review mappings without replacing existing channels.", "games", core=True),
    "Amazon bot #amazon access": rule("amazon_access", "Amazon bot channel access", "Integrations",
                                      "Configured posting access needs verification.",
                                      "Review the existing integration permissions.", "integrations"),
    "Role settings": rule("role_settings", "Member role settings", "Community",
                           "Member role panels or notification mappings need review.",
                           "Review existing roles and permissions.", "management", core=True),
    "Managed message registry": rule("message_registry", "Managed messages", "Core",
                                      "One or more board mappings need verification.",
                                      "Review the existing managed-message controls.", "management", core=True),
    "Support permissions": rule("support_board_permissions", "Support board access", "Support",
                                 "The public support board permissions need review.",
                                 "Review the managed support structure.", "structure"),
    "Unknown categories": rule("retained_categories", "Unmapped server categories", "Review findings",
                               "Existing custom categories are retained; ownership has not been verified.",
                               "Review the structure; do not remove unknown content.", "structure",
                               recommendations=("MANUAL_REVIEW",)),
    "Legacy game resources": rule("legacy_games", "Retained game history", "Games",
                                  "Older resources remain preserved for separate review.",
                                  "Review the migration preview; preserve history.", "games",
                                  recommendations=("MANUAL_REVIEW",)),
    "Legacy partner channels": rule("legacy_partners", "Retained marketplace history", "Integrations",
                                    "Older channels require a separate retirement review.",
                                    "Review retained resources; do not delete automatically.", "structure",
                                    recommendations=("MANUAL_REVIEW",)),
    "Retired direct-support": rule("retired_support", "Retained support history", "Support",
                                   "Retired support content remains preserved for separate review.",
                                   "Review the retained channel before any separate retirement.", "structure",
                                   recommendations=("MANUAL_REVIEW",)),
}

FALLBACK = rule("unclassified", "Additional diagnostic finding", "Review findings",
                "The existing scanner reported a condition that needs interpretation.",
                "Open the technical report for the exact finding.", "technical")


@dataclass(frozen=True)
class OwnerFinding:
    rule: Rule
    priority: Priority
    # Only the explicit technical report may display the original strings.
    technical_name: str
    technical_state: str
    technical_detail: str


@dataclass(frozen=True)
class OwnerStatus:
    verdict: str
    findings: tuple[OwnerFinding, ...]
    top_actions: tuple[OwnerFinding, ...]

    def count(self, priority):
        return sum(row.priority == priority for row in self.findings)


def classify(finding):
    metadata = RULES.get(finding.name, FALLBACK)
    state = finding.state
    if state == "CRITICAL":
        priority = Priority.CRITICAL
    elif state == "PASS":
        priority = Priority.PASS
    elif state in metadata.optional_states:
        priority = Priority.OPTIONAL
    elif state == "INFO":
        priority = Priority.INFORMATION
    elif state in metadata.recommendation_states:
        priority = Priority.RECOMMENDATION
    else:
        # Unknown states and unclassified warnings must not silently disappear.
        priority = Priority.ACTION
    return OwnerFinding(metadata, priority, finding.name, state, finding.detail)


def project(findings):
    """Preserve every raw row, with at most three prioritized overview actions."""
    rows = tuple(sorted((classify(f) for f in findings),
                        key=lambda r: (-r.priority, not r.rule.core, r.rule.check_id)))
    storage_verified = any(r.rule.check_id == "database" and
                           r.priority == Priority.PASS for r in rows)
    if not storage_verified or any(r.priority == Priority.CRITICAL for r in rows):
        verdict = "BLOCKED"
    elif any(r.priority == Priority.ACTION for r in rows):
        verdict = "ACTION REQUIRED"
    elif any(r.priority == Priority.RECOMMENDATION for r in rows):
        verdict = "READY WITH RECOMMENDATIONS"
    else:
        verdict = "READY"
    top = []
    seen = set()
    for row in rows:
        if row.priority < Priority.RECOMMENDATION:
            continue
        key = (row.rule.check_id, row.technical_name)
        if key in seen:
            continue
        seen.add(key)
        top.append(row)
        if len(top) == 3:
            break
    return OwnerStatus(verdict, rows, tuple(top))
