"""Project Zomboid war bot. Setup is in README.md."""
import asyncio
import configparser
import os
import sys
import time

import discord
from discord import app_commands
from discord.ext import tasks

from host import LogReader, Rcon, RconError
from logic import NO_WAR, OFFLINE, WAR, State, parse

HERE = os.path.dirname(os.path.abspath(__file__))
cfg = configparser.ConfigParser(interpolation=None)
cfg.read(os.path.join(HERE, "config.ini"), encoding="utf-8-sig")


def id_of(key):
    value = cfg["discord"].get(key, "").strip()
    if not value.isdigit():
        sys.exit(f"config.ini: [discord] {key} must be a number")
    return int(value)


GUILD = discord.Object(id_of("guild_id"))
WAR_CHANNEL, ADMIN_CHANNEL, ADMIN_ROLE = map(id_of, ("war_channel_id", "admin_channel_id", "admin_role_id"))
_msg_role = cfg["discord"].get("message_role_id", "").strip()
if _msg_role and not _msg_role.isdigit():
    sys.exit("config.ini: [discord] message_role_id must be a number")
MESSAGE_ROLE = int(_msg_role) if _msg_role else None
RADIUS = cfg["rules"].getint("radius", 5)
COOLDOWN = cfg["rules"].getint("cooldown", 300)

state = State(os.path.join(HERE, "state.json"))
reader = LogReader(cfg["log"])
rcon = Rcon(cfg["rcon"])
PINGS = discord.AllowedMentions(everyone=False, users=False, roles=True)


def esc(text):
    """Escape markdown, and break up '@' so a player-chosen name can't form a role ping."""
    return discord.utils.escape_markdown(str(text)).replace("@", "@\u200b")


def now():
    return int(time.time())


def is_admin(member):
    return any(r.id == ADMIN_ROLE for r in member.roles)


def ping(faction):
    name = state.faction(faction) if faction else None
    return f"<@&{state.factions[name]}>" if name else ""


async def post(channel_id, content="", embed=None):
    channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
    await channel.send(content or None, embed=embed, allowed_mentions=PINGS)


# ---------- raid alerts ----------

def admin_embed(e, verdict):
    inside = e["kind"] == "presence"
    title, color = {
        WAR: ("Presence: war active" if inside else "Raid: war active", 0x2E86C1),
        OFFLINE: ("Rule break? Someone at a base, no defenders online" if inside
                  else "Rule break? Raid with no defenders online", 0xC0392B),
        NO_WAR: ("Someone at a base, no war declared" if inside
                 else "Gunfire near a base, no war declared", 0xE67E22),
    }[verdict]
    action = ("is inside" if not e["dist"] else f"is {e['dist']} tiles from") if inside else f"fired a {esc(e['weapon'])} near"
    embed = discord.Embed(title=title, color=color, description=(
        f"**{esc(e['shooter'])}** ({esc(e['attackers']) or 'no faction'}) {action} "
        f"**{esc(e['owner'])}**'s base ({esc(e['defenders']) or 'no faction'})"))
    embed.add_field(name="Distance", value=f"{e['dist']} tiles" if e["dist"] else "Inside the base")
    embed.add_field(name="Defenders online", value=str(e["online"]))
    embed.add_field(name="Time", value=f"<t:{e['time']}:T>")
    embed.add_field(name="Go there", value=f"`/teleportto {e['x']},{e['y']},{e['z']}`", inline=False)
    return embed


def public_text(e, verdict):
    """Seen by everyone, so no coordinates, and no names unless there's a war."""
    who = ping(e["defenders"]) or f"**{esc(e['owner'])}**"
    when = f"<t:{e['time']}:t>"
    if verdict == NO_WAR:
        return f"{who} Gunfire near **{esc(e['owner'])}**'s base at {when}. No war is declared. Admins have been notified."
    text = f"{who} **{esc(e['owner'])}**'s base is being raided by **{esc(e['attackers'])}**! ({when})"
    return text + (" Nobody was online to defend. Admins have been notified." if verdict == OFFLINE
                   else " Get on and defend!")


def war_text(e):
    """Public announcement for one step of an in-game war, or None to stay quiet."""
    attacker = f"**{esc(e['faction'] or e['user'])}**"
    base = f"**{esc(e['owner'])}**'s base ({esc(e['title'])})"
    them, us = ping(e["faction"]), ping(e["defenders"])
    when = f"<t:{e['time'] + e['seconds']}:R>"
    step = e["state"]
    if step == "Claimed":
        return (f"{us} {attacker} has claimed war on {base}. **{esc(e['owner'])}** must accept or refuse "
                f"in game; the claim runs out {when}. Refusing or not answering damages the safehouse.")
    if step == "Accepted":
        return f"{them} {us} War on {base} was accepted. {attacker} can raid it from {when}."
    if step == "Started":
        if not state.start_war(e):
            return None
        return f"{them} {us} **War is on!** {attacker} can now raid {base}. It ends {when}."
    if step == "Refused":
        return f"{them} {us} The war claim by {attacker} on {base} was refused. The safehouse takes a hit."
    if step == "Lapsed":
        return f"{them} {us} Nobody answered the war claim by {attacker} on {base}. The safehouse takes a hit."
    if step == "Cooldown":
        return f"{them} The war claim by {attacker} on {base} was dropped: it's on cooldown until <t:{e['time'] + e['seconds']}:f>."
    if step == "Canceled":
        return f"{them} {us} The war by {attacker} on {base} was called off before it started."
    if not state.end_war(e):
        return None  # already announced when its time ran out
    return f"{them} {us} The war between {attacker} and {base} is over."


async def raise_alert(e, verdict):
    flag = f"<@&{ADMIN_ROLE}>" if verdict != WAR else ""
    targets = [(ADMIN_CHANNEL, flag, admin_embed(e, verdict))]
    if e["kind"] == "shot":  # presence is admin-only: a public ping would reveal a found base
        targets.append((WAR_CHANNEL, public_text(e, verdict), None))
    for channel, text, embed in targets:
        try:
            await post(channel, text, embed)
        except discord.HTTPException as err:
            print(f"Couldn't post to channel {channel}: {err}", flush=True)


last_log_error = None


@tasks.loop(seconds=10)
async def watch_log():
    global last_log_error
    try:
        pos, lines = await asyncio.to_thread(reader.poll, state.log_pos)
        last_log_error = None
    except Exception as err:  # host down, bad login, ... keep trying
        message = f"{type(err).__name__}: {err}"
        if message != last_log_error:
            print(f"Can't read the raid log: {message}", flush=True)
            last_log_error = message
        return
    for line in lines:
        event = parse(line)
        if event and event["kind"] == "war":
            text = war_text(event)
            if text:
                try:
                    await post(WAR_CHANNEL, text.strip())
                except discord.HTTPException as err:
                    print(f"Couldn't announce war: {err}", flush=True)
            continue
        verdict = event and state.judge(event, RADIUS, COOLDOWN)
        if verdict:
            await raise_alert(event, verdict)
    if pos != state.log_pos:
        state.log_pos = pos
        state.save()


@tasks.loop(minutes=1)
async def expire_wars():
    for w in state.expire(now()):
        text = f"The war between {w['attacker']} and {w['defender']} is over (time ran out)."
        try:
            await post(WAR_CHANNEL, f"{ping(w['attacker'])} {ping(w['defender'])} {esc(text)}")
        except discord.HTTPException as err:
            print(f"Couldn't announce war end: {err}", flush=True)


# ---------- commands ----------

class Client(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents(guilds=True))
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        for group in (war, faction, server):
            self.tree.add_command(group, guild=GUILD)
        await self.tree.sync(guild=GUILD)

    async def on_ready(self):
        print(f"Logged in as {self.user}", flush=True)
        for loop in (watch_log, expire_wars):
            if not loop.is_running():
                loop.start()


war = app_commands.Group(name="war", description="Safehouse wars (declared in game)")
faction = app_commands.Group(name="faction", description="Link in-game factions to Discord roles")
server = app_commands.Group(name="server", description="Talk to the game server")


async def say(i, text, private=True):
    await i.response.send_message(text, ephemeral=private, allowed_mentions=PINGS)


async def admin_only(i):
    if is_admin(i.user):
        return True
    await say(i, "Admins only.")
    return False


async def pick_faction(i, typed):
    return [app_commands.Choice(name=n[:100], value=n[:100])
            for n in state.factions if typed.casefold() in n.casefold()][:25]


@war.command(name="list", description="Show active wars")
async def war_list(i: discord.Interaction):
    lines = [f"**{esc(w['attacker'])}** vs **{esc(w['defender'])}**, ends <t:{w['end']}:R>" for w in state.active(now())]
    await say(i, "\n".join(lines)[:1900] or "No active wars.")


@faction.command(name="link", description="Admin: link an in-game faction to a Discord role")
@app_commands.describe(name="Exact in-game faction name")
async def faction_link(i: discord.Interaction, name: str, role: discord.Role):
    if not await admin_only(i):
        return
    name = name.strip()
    if not name or len(name) > 100 or role.is_default():
        return await say(i, "Give a faction name (up to 100 characters) and a normal role.")
    if role.id in [r for n, r in state.factions.items() if n != state.faction(name)]:
        return await say(i, "That role is already linked to another faction.")
    state.factions[state.faction(name) or name] = role.id
    state.save()
    await say(i, f"Linked **{esc(name)}** to {role.mention}.")


@faction.command(name="unlink", description="Admin: remove a faction")
@app_commands.autocomplete(name=pick_faction)
async def faction_unlink(i: discord.Interaction, name: str):
    if not await admin_only(i):
        return
    found = state.faction(name)
    if not found:
        return await say(i, "I don't know that faction.")
    if any(found in (w["attacker"], w["defender"]) for w in state.active(now())):
        return await say(i, "They're in an active war. End it first.")
    del state.factions[found]
    state.save()
    await say(i, f"Removed **{esc(found)}**.")


@faction.command(name="list", description="Show linked factions")
async def faction_list(i: discord.Interaction):
    await say(i, "\n".join(f"**{esc(n)}**: <@&{r}>" for n, r in state.factions.items())[:1900]
              or "No factions linked yet.")


@server.command(name="say", description="Send a message to everyone in the game (message role only)")
@app_commands.describe(message="What to broadcast (up to 200 characters)")
async def server_say(i: discord.Interaction, message: str):
    if not MESSAGE_ROLE or not any(r.id == MESSAGE_ROLE for r in i.user.roles):
        return await say(i, "You don't have the role needed to message the server.")
    if not rcon.ready:
        return await say(i, "In-game messaging isn't set up in config.ini.")
    # One console line: drop control characters and the quote/backslash that could end the text early.
    clean = lambda t: "".join(c for c in t if c.isprintable() and c not in '"\\').strip()
    text = clean(message)[:200]
    if not text:
        return await say(i, "Nothing to send.")
    await i.response.defer(ephemeral=True)
    try:
        await asyncio.to_thread(rcon.command, f'servermsg "[{clean(i.user.display_name)[:32]}] {text}"')
    except RconError as err:
        return await i.followup.send(f"Failed: {err}.")
    await i.followup.send("Sent to the server.")


client = Client()

if __name__ == "__main__":
    token = cfg["discord"].get("token", "").strip()
    if not token:
        sys.exit("config.ini: [discord] token is empty")
    client.run(token)
