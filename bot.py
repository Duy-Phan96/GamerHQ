import logging
import asyncio
import os
from contextlib import suppress
import aiohttp
import discord
from discord.ext import commands

try:
    from config import TOKEN, GUILD_ID, validate_startup, ConfigurationError
except ValueError as error:
    raise SystemExit(f"Configuration error: {error}") from None
from database import db, tenants
from services.tenant_routing import (
    GuildAdmissionError, GuildCommandTree, GuildConnectionState, MEMBERSHIP_EVENTS,
    PILOT_ENV, event_guild, event_guild_ids, pilot_routes,
)


class GamerHQBot(commands.Bot):
    @property
    def guilds(self):
        if getattr(self, 'guild_routes', None) is None:
            primary = getattr(self, 'legacy_guild_id', None)
            return [guild for guild in super().guilds if primary is None or guild.id == primary]
        tenant = tenants.current()
        guild = self.get_guild(tenant.guild_id) if tenant else None
        return [guild] if guild else []

    def get_channel(self, channel_id, /):
        channel = super().get_channel(channel_id)
        if getattr(self, 'guild_routes', None) is None:
            return channel
        tenant = tenants.current()
        guild = getattr(channel, 'guild', None)
        return channel if tenant and guild and guild.id == tenant.guild_id else None

    async def fetch_channel(self, channel_id, /):
        if getattr(self, 'guild_routes', None) is None:
            return await super().fetch_channel(channel_id)
        tenant = tenants.current()
        if tenant is None:
            raise GuildAdmissionError('Channel lookup requires a verified tenant scope.')
        channel = await super().fetch_channel(channel_id)
        current = tenants.current()
        guild = getattr(channel, 'guild', None)
        if current != tenant or guild is None or guild.id != tenant.guild_id:
            raise GuildAdmissionError('Channel does not belong to this guild.')
        return channel

    def _get_state(self, **options):
        return GuildConnectionState(dispatch=self.dispatch, handlers=self._handlers, hooks=self._hooks,
                                    http=self.http, **options)

    def dispatch(self, event, /, *args, **kwargs):
        routes = getattr(self, 'guild_routes', None)
        if routes is not None and event in MEMBERSHIP_EVENTS:
            routes.accepting = False
            routes.invalidate()
        if routes is not None and event in {'ready', 'resumed', 'guild_join', 'guild_remove'}:
            routes.accepting = False
            previous = getattr(self, '_pilot_ready_task', None)
            if previous is not None and not previous.done():
                previous.cancel()
            self._pilot_ready_task = self.loop.create_task(self._prepare_pilot_guilds())
        return super().dispatch(event, *args, **kwargs)

    async def _prepare_pilot_guilds(self):
        routes = self.guild_routes
        try:
            await routes.refresh(self.http, require_permissions=True)
            for guild_id in sorted(routes.allowed):
                with routes.scope(guild_id):
                    for name in ('Games', 'ServerChanges'):
                        cog = self.get_cog(name)
                        if cog is not None:
                            cog.restore_tenant_views(guild_id)
            await routes.sync_commands(self.tree)
            for guild_id in sorted(routes.allowed):
                await routes.restore(self.skill_runtime, guild_id)
            await self.skill_runtime.start_scheduler()
            routes.accepting = True
            await self._pilot_startup_notices(routes)
        except GuildAdmissionError:
            routes.invalidate()
            logging.getLogger(__name__).warning("Guild pilot paused pending exact membership and storage verification.")
        except Exception:
            routes.invalidate()
            logging.getLogger(__name__).exception("Guild pilot startup failed.")

    async def _pilot_startup_notices(self, routes):
        """Per-guild startup work that on_ready does in single-guild mode.

        In pilot mode the process-wide ready listener is held, so deployment
        notice, feature-guide sync, bot-post previews and the after-deploy
        self-test never ran. Run them once per process inside each guild scope.
        """
        from services.server_log_service import startup, startup_checks
        for guild_id in sorted(routes.allowed):
            guild = self.get_guild(guild_id)
            if guild is None or guild_id in self.operational_log_started:
                continue
            self.operational_log_started.add(guild_id)
            try:
                with routes.scope(guild_id):
                    await startup(guild, self)
                    await startup_checks(guild, self)
            except Exception:
                logging.getLogger(__name__).warning('Startup diagnostics unavailable guild=%s; review /server manage.', guild_id)

    async def _run_event(self, coro, event_name, *args, **kwargs):
        routes = getattr(self, 'guild_routes', None)
        if routes is None:
            primary = getattr(self, 'legacy_guild_id', None)
            if primary is not None and event_guild_ids(args) - {primary}:
                return
            return await super()._run_event(coro, event_name, *args, **kwargs)
        guild_id = event_guild(event_name, args)
        if guild_id is None or not routes.accepting:
            return  # Process-wide or ambiguous listeners are held by the pilot.
        try:
            scope = routes.interaction(args[0]) if event_name == 'on_interaction' else routes.scope(guild_id)
            with scope:
                return await super()._run_event(coro, event_name, *args, **kwargs)
        except GuildAdmissionError:
            return

    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        from config import GOCDKEYS_ENABLED, GOCDKEYS_AUTOMATIC_SUPPORTED
        intents.message_content = GOCDKEYS_ENABLED and GOCDKEYS_AUTOMATIC_SUPPORTED
        intents.voice_states = True
        trace = aiohttp.TraceConfig()

        async def verify_active_scope(*_):
            # aiohttp starts each Discord HTTP attempt, including transport retries.
            tenants.current()

        trace.on_request_start.append(verify_active_scope)
        from services import loop_watch
        trace.on_request_start.append(loop_watch.answer_started)
        trace.on_request_end.append(loop_watch.answer_finished)
        # Slash commands only: with message text available, "!help" must stay other bots' business.
        # Text of members never pings a role or everyone, whatever rights the bot has; a message that should names its role.
        super().__init__(command_prefix="!", help_command=None, intents=intents, tree_cls=GuildCommandTree, http_trace=trace,
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        request = self.http.request

        async def scoped_request(route, **kwargs):
            routes = getattr(self, "guild_routes", None)
            if routes is None:
                return await request(route, **kwargs)
            return await routes.discord_request(request, route, super(GamerHQBot, self).get_channel, **kwargs)

        self.http.request = scoped_request
        from services.operation_context import install_http_metrics
        install_http_metrics(self.http)
        from services.response_service import tree_error
        self.tree.on_error = tree_error
        self.health_task = None
        self.loop_watch_task = None
        self.operational_log_started = set()
        self.skill_runtime = None
        self.web_api_server = None
        self.public_api_server = None

    async def on_message(self, message):
        """No prefix commands: message text is never parsed as a command. Cog listeners still run."""

    def _use_message_content_if_allowed(self):
        """#counting needs message text. Ask for it only when the owner switched on Message
        Content Intent in the Developer Portal: Discord refuses the whole connection otherwise.
        Runs after login, before the gateway connects."""
        flags = getattr(self.application, 'flags', None)
        if flags is not None and (flags.gateway_message_content or flags.gateway_message_content_limited):
            self._connection._intents.message_content = True

    async def setup_hook(self):
        self._use_message_content_if_allowed()
        routes = getattr(self, "guild_routes", None)
        if routes is None:
            return await self._prepare_application()
        routes.accepting = False
        await routes.refresh(self.http, require_permissions=True)
        for guild_id in routes.store.additional_guilds:
            with routes.store.scope(guild_id):
                db.verify_pilot_schema()
        with routes.bootstrap_scope():
            db.verify_pilot_schema()
        # Same additive catalog refresh as single-guild startup, once every
        # database is verified: new library games arrive hidden, without roles or chats.
        for guild_id in routes.store.additional_guilds:
            with routes.store.scope(guild_id):
                db.seed_catalog()
        with routes.bootstrap_scope():
            db.seed_catalog()
            await self._prepare_application()

    async def _prepare_application(self):
        # Container-only, ephemeral heartbeat. Local development needs no /tmp.
        from pathlib import Path
        if Path('/.dockerenv').exists():
            from tools.container_health import heartbeat
            self.health_task = asyncio.create_task(heartbeat(self))
        from services import loop_watch
        self.loop_watch_task = asyncio.create_task(loop_watch.run())
        from config import DB_PATH
        print(f"[GamerHQ] Runtime database: {DB_PATH.resolve()}")
        if getattr(self, 'guild_routes', None) is None:
            db.init_db()
            db.seed_catalog()

        from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
        from skills import first_party_skills
        from hosts.gamerhq.skill_packages import configured_skill_ids, load_external_skill_packages
        from config import EXTERNAL_SKILLS
        self.skill_runtime = GamerHQSkillRuntime(self)
        for skill in first_party_skills():
            self.skill_runtime.register(skill, source_kind="built-in")
        load_external_skill_packages(
            self.skill_runtime,
            configured_skill_ids(EXTERNAL_SKILLS),
        )
        await self.skill_runtime.register_all()

        from config import (
            GAMERHQ_WEB_API_ENABLED,
            GAMERHQ_WEB_API_HOST,
            GAMERHQ_WEB_API_PORT,
            GAMERHQ_WEB_API_SECRET,
        )
        if GAMERHQ_WEB_API_ENABLED:
            from hosts.gamerhq.web_api import GamerHQWebApiServer
            self.web_api_server = GamerHQWebApiServer(
                bot=self,
                skill_runtime=self.skill_runtime,
                shared_secret=GAMERHQ_WEB_API_SECRET,
                host=GAMERHQ_WEB_API_HOST,
                port=GAMERHQ_WEB_API_PORT,
            )
            await self.web_api_server.start()
            print(
                f"[GamerHQ] Internal Web API listening on "
                f"{GAMERHQ_WEB_API_HOST}:{GAMERHQ_WEB_API_PORT}"
            )

        import config
        if config.GAMERHQ_PUBLIC_API_ENABLED:
            from hosts.gamerhq.public_api import GamerHQPublicApiServer
            self.public_api_server = GamerHQPublicApiServer(
                bot=self,
                skill_runtime=self.skill_runtime,
                guild_id=GUILD_ID,
                secret=config.GAMERHQ_PUBLIC_API_SECRET,
                client_id=config.GAMERHQ_PUBLIC_API_CLIENT_ID,
                member_writes=config.GAMERHQ_PUBLIC_API_MEMBER_WRITES,
                host=config.GAMERHQ_PUBLIC_API_HOST,
                port=config.GAMERHQ_PUBLIC_API_PORT,
            )
            await self.public_api_server.start()

        await self.load_extension("cogs.games")
        await self.load_extension("cogs.voice")
        await self.load_extension("cogs.voice_controls")
        await self.load_extension("cogs.welcome")
        await self.load_extension("cogs.area")
        await self.load_extension("cogs.server")
        await self.load_extension("cogs.server_changes")
        await self.load_extension("cogs.owner_changelog")
        await self.load_extension("cogs.gocdkeys")
        await self.load_extension("cogs.text_translations")
        await self.load_extension("cogs.roles")
        await self.load_extension("cogs.profile")
        await self.load_extension("cogs.progression_activity")
        await self.load_extension("cogs.progression_appreciation")
        await self.load_extension("cogs.support_area")
        await self.load_extension("cogs.role_dividers")
        await self.load_extension("cogs.streamer_welcome")
        await self.load_extension("cogs.streamer_join")
        await self.load_extension("cogs.streamer_invites")
        await self.load_extension("cogs.streamer_setup")
        await self.load_extension("cogs.weekly_report")
        await self.load_extension("cogs.electricity_offer")
        await self.load_extension("cogs.partner_pictures")
        await self.load_extension("cogs.member_messages")
        await self.load_extension("cogs.looking_posts")
        await self.load_extension("cogs.looking_for")
        await self.load_extension("cogs.minigames")
        await self.load_extension("cogs.monster_hunt")
        await self.load_extension("cogs.coin_and_dice")
        if self.skill_runtime.registry.contains("translator"):
            await self.load_extension("cogs.translator")
        await self.load_extension("cogs.suggestions")
        await self.load_extension("cogs.website_applications")
        await self.load_extension("cogs.move_conversation")
        await self.load_extension("cogs.tickets")
        # Event Manager adapters are selected by the installed public Skill,
        # never by a second Host implementation of its domain.
        from hosts.gamerhq.event_cutover import owns_events
        if self.skill_runtime.registry.contains("event-manager") or owns_events(GUILD_ID):
            await self.load_extension("cogs.event_manager")
        else:
            await self.load_extension("cogs.lfg")
            await self.load_extension("cogs.lobby_admin")
        if getattr(self, "guild_routes", None) is None:
            await self.load_extension("cogs.streamer")

        if getattr(self, "guild_routes", None) is not None:
            return  # Guild-specific command writes wait for fresh membership proof.
        guild = discord.Object(id=GUILD_ID)

        # Aktuelle Commands sofort auf GamerHQ registrieren
        self.tree.copy_global_to(guild=guild)
        guild_synced = await self.tree.sync(guild=guild)

        # Alte globale Commands bei Discord entfernen,
        # damit sie nicht zusätzlich zu den Guild-Commands erscheinen.
        self.tree.clear_commands(guild=None)
        global_synced = await self.tree.sync()

        print(f"Synced {len(guild_synced)} command group(s) to GamerHQ.")
        print(f"Cleared global commands: {len(global_synced)} remaining.")
        logging.getLogger(__name__).warning("GamerHQ startup: %s extensions, %s persistent views. Administration: /server manage; technical tools: /server dev.", len(self.extensions), len(self.persistent_views))

    async def close(self):
        # Each owned resource must close even if an earlier cleanup fails.
        try:
            try:
                pilot_task = getattr(self, '_pilot_ready_task', None)
                if pilot_task is not None:
                    pilot_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await pilot_task
                routes = getattr(self, 'guild_routes', None)
                if routes is not None:
                    routes.accepting = False
                for task in (self.health_task, getattr(self, 'loop_watch_task', None)):
                    if task:
                        task.cancel()
                        with suppress(asyncio.CancelledError):
                            await task
            finally:
                if getattr(self, 'twitch_hub', None):
                    await self.twitch_hub.close()
        finally:
            try:
                try:
                    public_api_server = getattr(self, "public_api_server", None)
                    if public_api_server is not None:
                        await public_api_server.close()
                finally:
                    web_api_server = getattr(self, "web_api_server", None)
                    if web_api_server is not None:
                        await web_api_server.close()
            finally:
                try:
                    skill_runtime = getattr(self, 'skill_runtime', None)
                    if skill_runtime is not None:
                        await skill_runtime.close()
                finally:
                    await super().close()


bot = GamerHQBot()


@bot.event
async def on_ready():
    print(f"GamerHQ Bot is online as {bot.user}!")
    if bot.skill_runtime is not None:
        try:
            await bot.skill_runtime.start_scheduler()
        except Exception:
            logging.getLogger(__name__).exception('Skill Scheduler failed to start.')

    for guild in bot.guilds:
        first_start = guild.id not in bot.operational_log_started
        if first_start:
            bot.operational_log_started.add(guild.id)
            from services.server_log_service import startup
            try:
                await startup(guild, bot)
            except Exception:
                logging.getLogger(__name__).warning('Startup diagnostics unavailable; review /server manage.')
        if bot.skill_runtime is not None and bot.skill_runtime.registry.ids():
            try:
                await bot.skill_runtime.restore_guild(guild_id=guild.id)
            except Exception:
                logging.getLogger(__name__).exception('Skill Runtime restore failed for guild %s.', guild.id)

        # Legacy channel migration is an explicit maintenance operation only.
        # Startup must not delete DB-linked game channels or rename community channels.
        try:
            legacy_count = sum(bool(game.get("memes_channel_id")) for game in db.get_area_games())
            if legacy_count:
                print(f"[GamerHQ] {legacy_count} legacy game memes link(s) need staff review; nothing changed.")
        except Exception as exc:
            print(f"[GamerHQ] Legacy channel report failed: {exc}")

        voice_cog = bot.get_cog("VoiceGenerator")
        if voice_cog:
            await voice_cog.cleanup_empty_temp_channels(guild)

        if first_start:
            # After the restore: before it every Skill still counts as not running.
            from services.server_log_service import startup_checks
            try:
                await startup_checks(guild, bot)
            except Exception:
                logging.getLogger(__name__).warning('Startup checks unavailable; run /server dev → Self-Test.')

        # Managed structure/message maintenance is now an explicit admin operation.
        # Persistent handlers are registered by cogs; ordinary member/event lifecycles continue.
        print('[GamerHQ] Managed resources unchanged at startup. Administration: /server manage.')


if __name__ == "__main__":
    print('[GamerHQ] Run only ONE active process against this live guild. Stop the local bot before starting the VPS bot; SQLite stores and process locks are separate.')
    try:
        validate_startup()
    except ConfigurationError as error:
        raise SystemExit(f"Configuration error: {error}") from None
    from tools.instance_lock import instance_lock
    from config import DB_PATH
    try:
        bot.guild_routes = pilot_routes(os.environ.get(PILOT_ENV), primary=GUILD_ID,
                                         database=DB_PATH, get_guild=bot.get_guild)
        bot.legacy_guild_id = GUILD_ID if bot.guild_routes is None else None
        db.tenant_scope_required = bot.guild_routes is not None
        with instance_lock(DB_PATH):
            bot.run(TOKEN)
    except (RuntimeError, GuildAdmissionError) as error:
        raise SystemExit(str(error)) from None
