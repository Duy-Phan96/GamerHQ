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
    "XP rank roles": rule("xp_rank_roles", "XP rank roles", "Community",
                          "Rank roles Bronze to Legend are missing or not safe to assign.",
                          "Owner: Update Server, then Apply Template; GamerHQ creates and orders them.", "structure"),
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
    "Game selector roles": rule("game_selector_roles", "Game selection availability", "Games",
                                "Members may not be able to choose a game yet.",
                                "Review game visibility and role mappings.", "games", core=True),
    "Game channel duplicate": rule("game_duplicate", "Duplicate game channel mapping", "Games",
                                   "More than one game may point to the same channel.",
                                   "Review mappings without replacing existing channels.", "games", core=True),
    "Amazon bot #amazon access": rule("amazon_access", "Amazon bot channel access", "Integrations",
                                      "Configured posting access needs verification.",
                                      "Review the existing integration permissions.", "integrations"),
    "Awin bot #random-coupons access": rule("awin_access", "Awin bot channel access", "Integrations",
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


# The scanner emits these exact stable names for optional external identities.
# Membership/availability warnings are not privacy findings; permissions and
# broad-grant warnings remain actionable even for an optional integration.
for name, label in (
    ("jockie", "Jockie Music"), ("pancake", "Pancake"),
    ("instant-gaming", "Instant Gaming"), ("dealgecko", "DealGecko"),
):
    group = "🎵 Music Bots" if name in {"jockie", "pancake"} else "🤖 Gaming Bots"
    for scanner_name, suffix in ((name, "availability"), (f"{label} → {group}", "membership")):
        RULES[scanner_name] = rule(
            f"external_{name}_{suffix}", f"{label} {suffix}", "Integrations",
            "An optional external bot or its membership was not confirmed.",
            "Review the integration if you use it.", "integrations", optional=("WARN",))
    RULES[f"{name} permissions"] = rule(
        f"external_{name}_permissions", f"{label} permissions", "Security & Privacy",
        "An external bot may have broader permissions than needed.",
        "Review existing grants; do not expand access.", "integrations", core=True)
    RULES[f"{name} grouping"] = rule(
        f"external_{name}_group", f"{label} role grouping", "Integrations",
        "The external bot's role grouping needs review.",
        "Review integration roles.", "integrations", recommendations=("WARN",))

RULES.update({
    "Instant Gaming bot ID": rule("ig_identity", "Instant Gaming identity", "Integrations",
                                  "An optional external bot identity was not configured.",
                                  "Review the integration if used.", "integrations", optional=("WARN",)),
    "Instant Gaming bot": rule("ig_bot", "Instant Gaming availability", "Integrations",
                               "The optional external bot was not confirmed.",
                               "Review the integration if used.", "integrations", optional=("WARN",)),
    "Amazon Affiliate → Marketplace": rule("amazon_membership", "Amazon Affiliate availability", "Integrations",
                                          "The optional Amazon bot was not confirmed.",
                                          "Review the integration if used.", "integrations", optional=("WARN",)),
    "Gaming Bots privacy": rule("gaming_bots_privacy", "Gaming bot private access", "Security & Privacy",
                                "A private resource may grant access to external bots.",
                                "Review the protected channel permissions.", "structure", core=True),
    "Music Bots permissions": rule("music_permissions", "Music bot permissions", "Integrations",
                                   "Some scoped music bot grants need verification.",
                                   "Review the existing integration permissions.", "integrations"),
    "Partner category permissions": rule("marketplace_permissions", "Marketplace permissions", "Security & Privacy",
                                         "The managed category permission policy needs review.",
                                         "Review the existing structure and permissions.", "structure"),
    "Ticket Staff access": rule("ticket_staff_access", "Staff ticket access", "Support",
                                "Staff access to support tickets needs verification.",
                                "Review the existing support configuration.", "support", core=True),
    "Ticket capacity": rule("ticket_capacity", "Support category capacity", "Support",
                            "The ticket category is nearing capacity.",
                            "Review retained history before any manual archival.", "support",
                            recommendations=("WARN",)),
    "Managed changes: repair_failed": rule("managed_change_failure", "Managed change failure", "Core",
                                          "An earlier managed repair did not complete successfully.",
                                          "Review the private Server Log and existing repair tools.", "server_log", core=True),
    "Managed change delivery": rule("managed_change_delivery", "Managed change notifications", "Core",
                                   "Some operational notifications were not delivered.",
                                   "Review the private Server Log.", "server_log"),
    "Reconciliation": rule("reconciliation", "Resource mapping review", "Core",
                           "Managed resource ownership or mapping needs verification.",
                           "Review existing mappings before any repair.", "structure", core=True),
    "Managed Messages": rule("managed_messages", "Managed message duplicates", "Core",
                             "Managed messages may have duplicate candidates.",
                             "Review existing messages without removing unknown content.", "management"),
    "Temporary Voice creation": rule("voice_creation", "Temporary voice recovery", "LFG & Voice",
                                    "A pending room creation needs review.",
                                    "Review existing voice management.", "management", core=True),
    "Temporary Voice record": rule("voice_record", "Temporary voice mapping", "LFG & Voice",
                                  "A stored room mapping could not be verified.",
                                  "Review the existing room before any cleanup.", "management"),
    "Temporary Voice owner": rule("voice_owner", "Temporary voice owner", "LFG & Voice",
                                 "Room ownership was not confirmed by the cache.",
                                 "Review the occupied room; preserve it.", "management",
                                 recommendations=("WARN",)),
    "LFG expiry": rule("lfg_expiry", "Lobby recovery", "LFG & Voice",
                       "An overdue lobby requires scheduler recovery review.",
                       "Review existing lobby management.", "management"),
    "LFG dashboard": rule("lfg_dashboard", "Lobby card mapping", "LFG & Voice",
                           "A lobby card mapping could not be verified.",
                           "Review the existing lobby and scheduler.", "management"),
    "LFG dashboard message": rule("lfg_message", "Lobby card availability", "LFG & Voice",
                                  "The existing lobby card could not be verified.",
                                  "Review the technical report or retry the check.", "technical"),
    "LFG dashboard author": rule("lfg_author", "Lobby card ownership", "LFG & Voice",
                                 "A mapped card may belong to another author.",
                                 "Preserve it and review the existing lobby.", "management"),
    "LFG diagnostic limit": rule("lfg_limit", "Lobby inspection coverage", "LFG & Voice",
                                 "The detailed scan inspected a bounded number of messages.",
                                 "Review the technical report for coverage.", "technical",
                                 recommendations=("WARN",)),
})

# Use finite, reviewed scanner keys; never infer importance from arbitrary
# channel names, technical details, or the presence of the word "optional".
for key, title, area in (
    ("START-HERE", "Start Here category", "Core"),
    ("SET-UP-YOUR-PROFILE", "Set Up Your Profile category", "Core"),
    ("HELP-FEEDBACK", "Help & Feedback category", "Core"),
    ("GAMES", "Games category", "Games"),
    ("COMMUNITY", "Community category", "Community"),
    ("EVENTS", "Events category", "LFG & Voice"),
    ("VOICE-CHANNELS", "Voice category", "LFG & Voice"),
    ("MARKETPLACE", "Deals & Shopping category", "Integrations"),
    ("Gaming category", "Shared gaming category", "Games"),
):
    RULES[key] = rule(f"category_{key.lower().replace(' ', '_')}", title, area,
                      "The managed category could not be verified.",
                      "Review existing category mappings and permissions.", "structure",
                      core=area in {"Core", "Games"})

for key, title, area in (
    ("welcome", "Welcome", "Core"), ("rules", "Rules", "Core"),
    ("announcements", "Announcements", "Core"), ("guide", "Guide", "Core"),
    ("choose-your-games", "Game selection", "Games"),
    ("choose-your-roles", "Role selection", "Core"),
    ("looking-for-group", "Looking for Group", "LFG & Voice"),
    ("need-support", "Need Support", "Support"),
    ("gaming-chat", "Gaming chat", "Community"),
    ("newbies", "New members", "Community"), ("general", "General", "Community"),
    ("introductions", "Introductions", "Community"),
    ("membercards", "Member cards", "Community"),
    ("suggestions", "Suggestions", "Community"),
    ("xp-progression", "XP & Progression", "Community"),
    ("bot-commands", "Bot commands", "Core"),
    ("create-event", "Suggest Event", "LFG & Voice"),
    ("public-events", "Events", "LFG & Voice"),
    ("community-events", "Community Events", "LFG & Voice"),
    ("tournaments", "Tournaments", "LFG & Voice"),
    ("giveaways", "Giveaways", "LFG & Voice"),
):
    for suffix, topic, impact in (
        ("", "channel", "The managed channel could not be verified."),
        (" mapping", "mapping", "An existing channel may need linking."),
        (" duplicates", "duplicates", "Multiple resource candidates require review."),
        (" permissions", "permissions", "The expected channel permissions differ."),
        (" pin", "message", "The existing managed message could not be verified."),
    ):
        RULES[key + suffix] = rule(
            f"board_{key}_{topic}", f"{title} {topic}", area, impact,
            "Review the existing structure and managed resources.", "structure",
            core=area in {"Core", "Games", "Support"})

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
        key = row.rule.check_id
        if key in seen:
            continue
        seen.add(key)
        top.append(row)
        if len(top) == 3:
            break
    return OwnerStatus(verdict, rows, tuple(top))
