"""Scoped fresh channel inventory for the pinned discord.py 2.7.1 Host.

ServerHome (20) is accepted only as a top-level, overwrite-free opaque
identity. It is counted, never modeled as a normal channel or assigned ACLs.
This is not a complete Games audit or an upstream dependency patch.
"""
import discord
from services.guild_channels import fetch_channels as _fetch_guild_channels


class ChannelInventory(list):
    def __init__(self, models, opaque_ids=()):
        super().__init__(models)
        self.opaque_ids = frozenset(opaque_ids)

    @property
    def total_count(self):
        return len(self) + len(self.opaque_ids)

    def verify_bindings(self, *identifiers):
        if any(str(value) in {str(i) for i in self.opaque_ids}
               for value in identifiers if value is not None):
            raise ValueError("An opaque Discord resource is referenced by a managed binding.")


def project(guild, raw):
    """Match the pinned library's factory for supported types, fail closed otherwise."""
    if not isinstance(raw, list):
        raise ValueError("Discord channel inventory is not a list.")
    from discord.channel import _guild_channel_factory

    models, seen, opaque = [], set(), set()
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Invalid Discord channel inventory row.")
        identifier = row.get("id")
        kind = row.get("type")
        if (not isinstance(identifier, str) or not identifier.isdecimal()
                or not 0 < int(identifier) < 2**64 or type(kind) is not int
                or str(row.get("guild_id", guild.id)) != str(guild.id)):
            raise ValueError("Invalid Discord channel inventory identity.")
        ident = int(identifier)
        if ident in seen:
            raise ValueError("Duplicate Discord channel identity.")
        seen.add(ident)
        if kind == 20:
            if (opaque or row.get("parent_id") is not None
                    or row.get("permission_overwrites", []) != []
                    or row.get("topic")):
                raise ValueError("Unsupported ServerHome resource shape.")
            opaque.add(ident)
            continue
        factory, _ = _guild_channel_factory(kind)
        if factory is None:
            raise ValueError("Unsupported Discord channel type; owner review required.")
        channel = factory(guild=guild, state=guild._state, data=row)
        if channel.id != ident or channel.guild.id != guild.id:
            raise ValueError("Discord channel model identity mismatch.")
        models.append(channel)

    if any(str(row.get("parent_id")) in {str(i) for i in opaque} for row in raw):
        raise ValueError("Opaque Discord resource has children.")
    if {c.id for c in models} | opaque != seen or len(models) + len(opaque) != len(raw):
        raise ValueError("Discord channel coverage mismatch.")
    return ChannelInventory(models, opaque)


async def fetch(guild, *, bound_ids=()):
    # Restrict the private factory contract to the exact reviewed dependency
    # and actual Guild object. Other versions keep their normal fail-closed API.
    if type(guild) is discord.Guild and discord.__version__ == "2.7.1":
        result = project(guild, await guild._state.http.get_all_guild_channels(guild.id))
    else:
        result = ChannelInventory(await _fetch_guild_channels(guild))
    result.verify_bindings(*bound_ids)
    return result


def total_count(guild):
    return len(guild.channels) + len(getattr(guild, "opaque_channel_ids", ()))
