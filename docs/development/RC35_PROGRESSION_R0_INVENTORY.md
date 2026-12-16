# RC35 — XP activation and Community Ranks: R0 inventory

Status: R0 source inventory, 2026-12-16. Base: `develop` = `main` RC33
(`2414863`). Coordination: #511 (R0/R1), #458 (Progression release), #468
(member list / tier names). Production state is **not** verified by this
document; the read-only live check below supplies it.

## 1. What already exists (source evidence)

| Area | Evidence | Status |
| --- | --- | --- |
| Progression Skill | `requirements-skills.lock`: `gamerhq-skill-xp-progression` 0.3.0, wheel SHA256 `e07c16b2…9aca9d` (re-verified locally) | Pinned in RC33 image |
| Bundled Skill | `hosts/gamerhq/skill_packages.py` `BUNDLED_SKILL_IDS` contains `progression` | Installed with Host |
| Enable/disable | `cogs/server_management.py` Skill detail → Enable/Disable with review/confirm (`SkillToggleConfirmView`) | Owner UI exists |
| Admin config | `ProgressionView`: XP Sources, Level Curve, Achievements, Rewards (level roles), Announcements, Leaderboard; `cogs/progression_admin.py` review/confirm | Owner UI exists |
| Activity adapters | `cogs/progression_activity.py`: voice sampler (1/min, ≥2 humans, no AFK), member signals (first game, booster), LFG completion award; all skip unless Skill `enabled` | Loaded in `bot.py` |
| Event awards | `services/progression_event_awards.py`, `services/progression_completion.py` (Event Manager completion → canonical key `event:<id>:<startAt>:<participant|host>:<member>`) | Present |
| Member UI | `services/progression_member_ui.py`: private My Progression in `/profile`, opt-in leaderboard, visibility toggle | Present, private only |
| Role safety | `services/progression_role_policy.py` (`require_cosmetic_role`), `hosts/gamerhq/skill_discord.py` `grant_role`/`remove_role` (permissionless, below bot, not Staff/game/managed/team) | Present |

So **activating XP needs no deployment** (and the live check shows it is
already enabled in Production, see §5): RC33 already ships everything for
ordinary XP. Activation is an owner action in Discord (`/server manage` →
Skills → Progression) and therefore a Production change that needs owner
approval.

## 2. Skill 0.3.0 defaults (from the released wheel)

Level curve: XP to next level = `100 + 20L + 2L²`, max level 100.

| Source | XP | Daily cap |
| --- | ---: | ---: |
| Voice (10 eligible min, ≥2 humans, no AFK/deafened) | 5 | 180 |
| Chat (5-min window) | 3 | 120 |
| LFG participation | 25 | 125 |
| Event host | 40 | 120 |
| Official community event | 50 | 100 |
| Tournament participation / win | 75 / 100 | 75 / 100 |
| Server Booster achievement (once) | 250 | — |

Announcements default **off** (no channel), leaderboard default **off**,
rewards default empty. The roadmap (Phase 3) proposed chat XP initially off;
the Skill default has it on.

Cumulative XP and rough time to reach a level (150 XP/day ≈ 1 h voice + some
chat/LFG; 300 XP/day ≈ very active):

| Level | Total XP | @150/day | @300/day |
| ---: | ---: | ---: | ---: |
| 5 | 660 | 4 days | 2 days |
| 10 | 2,370 | 16 days | 8 days |
| 20 | 10,640 | 2.4 months | 5 weeks |
| 30 | 28,710 | 6 months | 3 months |
| 35 | 42,670 | 9 months | 5 months |
| 40 | 60,580 | 13 months | 7 months |
| 50 | 110,250 | 2 years | 1 year |
| 60 | 181,720 | 3.3 years | 1.7 years |
| 75 | 338,550 | 6 years | 3 years |
| 100 | 765,600 | 14 years | 7 years |

Rank thresholds at level 75/100 (#511 table) are practically unreachable with
the default curve.

## 3. Gaps for R1 Community Ranks

1. **Exactly one rank role.** Skill 0.3.0 level rewards only *add* roles
   (`progression.py` reward application calls `grant_role`; no revoke).
   Members would accumulate all lower rank roles. Needed: a Host-side rank
   reconciler that, after a level/reward event, keeps only the highest
   configured rank role and removes lower ones via the existing reviewed
   `remove_role` path. Only roles configured as Progression level rewards are
   touched; Staff/game/booster/team roles never.
2. **Rank roles.** Eight permissionless, non-hoisted (per #511) cosmetic roles
   must exist below the bot role. Created by the owner in Discord or by a
   reviewed preview/confirm step; then configured as level rewards (existing
   `New Level Role` flow, starts disabled).
3. **Existing members.** Members with XP before rank activation never trigger
   a level reward again. Reconcile once via preview/confirm (assign current
   rank, no XP change).
4. **Rank in My Progression.** Private view shows level/XP but no rank or
   next-rank progress.
5. **Public Progression board.** None exists. The Skill leaderboard API is
   actor-bound and opt-in only. A public managed board (`🏆・progression`
   per roadmap) can show how to earn XP, the rank table and the opt-in top
   list, refreshed by an admin action through the existing managed-message
   service. Never show non-opted-in members.

## 4. Decisions

**Owner decision 2026-12-16 (rank names and levels, #511 table):** Bronze 1,
Silver 5, Gold 10, Platinum 20, Diamond 35, Master 50, Grandmaster 75,
Legend 100; not hoisted; colors as proposed in #511. Accepted with the note
that levels 75/100 take years with the default curve. #468 names are
superseded for ranks; the #468 member-list/bot grouping stays separate.

Still open:

- Rank names: #468 (accepted 2026-12-11) Rookie, Bronze, Silver, Gold,
  Platinum, Diamond, Elite, Legend vs. #511 (supplied 2026-12-12) Bronze,
  Silver, Gold, Platinum, Diamond, Master, Grandmaster, Legend. (Roadmap
  Phase 3 had a third, older set.)
- Rank levels (see table above).
- XP start values: Skill defaults vs. roadmap proposal (chat off).
- Announcement channel and whether the leaderboard starts enabled.

## 5. Read-only live check (owner runs on the VPS)

Prints only aggregates (no member IDs, no secrets, guild IDs truncated). Opens
the database read-only; does not stop or touch the bot.

```bash
python3 -I - <<'EOF'
import json, sqlite3, collections
db = sqlite3.connect("file:/opt/gamerhq/data/gamerhq.db?mode=ro", uri=True)
def curve_level(xp, c):
    lvl = 1
    while lvl < c["maxLevel"]:
        need = c["base"] + c["linear"]*lvl + c["quadratic"]*lvl*lvl
        if xp < need: break
        xp -= need; lvl += 1
    return lvl
print("== skill_guild_state progression")
for r in db.execute("select guild_id%1000, installed, configured, enabled, version, datetime(updated_at,'unixepoch') from skill_guild_state where skill_id='progression'"):
    print("guild…%03d installed=%s configured=%s enabled=%s version=%s updated=%s" % r)
for (g,) in db.execute("select distinct guild_id from skill_storage where skill_id='progression'"):
    print("== guild …%03d" % (g % 1000))
    raw = db.execute("select value_json from skill_storage where guild_id=? and skill_id='progression' and storage_key='config.v1'", (g,)).fetchone()
    cfg = json.loads(raw[0]) if raw else None
    if cfg is None:
        print("config.v1: NICHT gespeichert (Skill-Standardwerte)")
        c = {"base":100,"linear":20,"quadratic":2,"maxLevel":100}
    else:
        c = cfg.get("levelCurve", {"base":100,"linear":20,"quadratic":2,"maxLevel":100})
        print("revision:", cfg.get("revision"), "| curve:", c)
        for k, v in (cfg.get("xpSources") or {}).items():
            print("  source %-24s enabled=%s xp=%s cap=%s" % (k, v.get("enabled"), v.get("xp"), v.get("dailyCap")))
        a = cfg.get("achievements") or []
        print("achievements: %d (enabled %d)" % (len(a), sum(1 for x in a if x.get("enabled"))))
        for rw in cfg.get("rewards") or []:
            t = rw.get("trigger", {})
            print("  reward %s enabled=%s trigger=%s:%s grants=%s" % (rw.get("name"), rw.get("enabled"), t.get("type"), t.get("level") or t.get("xp") or t.get("achievementId"), [x.get("type") for x in rw.get("grants", [])]))
        an = cfg.get("announcements") or {}
        print("announcements: enabled=%s channel_set=%s levelUp=%s achievement=%s reward=%s" % (an.get("enabled"), bool(an.get("channelId")), an.get("levelUp"), an.get("achievement"), an.get("reward")))
        print("leaderboard:", cfg.get("leaderboard"))
    rows = db.execute("select value_json from skill_storage where guild_id=? and skill_id='progression' and storage_key like 'member.v1:%'", (g,)).fetchall()
    levels = collections.Counter(); total = 0; pending = 0; visible = 0
    for (v,) in rows:
        s = json.loads(v); xp = int(s.get("totalXp", 0)); total += xp
        levels[curve_level(xp, c)] += 1
        pending += bool(s.get("pendingRewards")); visible += s.get("leaderboardVisible") is True
    print("members with state: %d | total XP: %d | pending rewards: %d | leaderboard opt-in: %d" % (len(rows), total, pending, visible))
    print("level histogram:", dict(sorted(levels.items())))
    keys = collections.Counter(k.split(":")[0] for (k,) in db.execute("select storage_key from skill_storage where guild_id=? and skill_id='progression'", (g,)))
    print("storage key types:", dict(keys))
    print("last write:", db.execute("select datetime(max(updated_at),'unixepoch') from skill_storage where guild_id=? and skill_id='progression'", (g,)).fetchone()[0])
EOF
```

### Live result (owner, 2026-12-16)

Production guild: Progression `installed=1 enabled=1 configured=0`, state
version `0.2.0` from 2026-11-04 (image runs 0.3.0 since RC33). Stored config
revision 1: all sources enabled, 8 achievements enabled, announcements off, no
rewards, leaderboard unset (validated as off). **No member state at all**: zero
XP has been awarded in six weeks although the Skill is enabled.

Source facts relevant to that:
- Only voice, event/LFG completion and member signals (first game, booster)
  have Host adapters. **Chat and tournament XP have no adapter** and never
  award, even when enabled; the public board therefore lists only voice,
  LFG, event host and official event.
- Voice needs two non-bot humans in a non-AFK channel for a full 10-minute
  window.
- Masked log check: no Progression errors. Owner two-person voice test in
  Production 2026-12-16: 5 XP awarded, Level 1. **Voice XP works**; zero
  members before means no qualifying activity, not a defect.
- Owner idea: show what XP was last earned for. Host part done (XP by source
  from `sourceXp`). A real "last awards" list needs the Skill to expose
  `lastActivity` or an award history (Skill repository, separate handoff).

## 6. Planned slices

1. **Activation plan (no code):** owner enables Progression in Production via
   `/server manage`, with backup first; XP sources per decision.
2. **R1 ranks (Host PR → develop):** rank reconciler, one-time preview/confirm
   reconcile for existing members, rank in My Progression; tests for
   no-XP, level-up, Staff, cross-guild, missing permissions.
3. **Public Progression board (Host PR → develop):** managed board, admin
   refresh, opt-in only.

No changes to Event Manager / Skill repositories, forum port or health files.
