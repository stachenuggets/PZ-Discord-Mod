"""Project Zomboid war bot. Setup is in README.md."""
import asyncio
import configparser
import os
import sys
import time

import discord
from discord import app_commands
from discord.ext import tasks

from host import LogReader, Panel, PanelError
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
WAR_HOURS = cfg["rules"].getfloat("war_hours", 48)
RADIUS = cfg["rules"].getint("radius", 30)
COOLDOWN = cfg["rules"].getint("cooldown", 300)

state = State(os.path.join(HERE, "state.json"))
reader = LogReader(cfg["log"])
panel = Panel(cfg["panel"])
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


async def announce(text):
    """In-game broadcast. Best effort: the server may be off."""
    if panel.ready:
        try:
            clean = "".join(c for c in text if c.isprintable() and c not in '"\\')
            await asyncio.to_thread(panel.command, f'servermsg "{clean}"')
        except PanelError as err:
            print(f"In-game message failed: {err}", flush=True)


# ---------- raid alerts ----------

def admin_embed(e, verdict):
    title, color = {
        WAR: ("Raid: war active", 0x2E86C1),
        OFFLINE: ("Rule break? Raid with no defenders online", 0xC0392B),
        NO_WAR: ("Gunfire near a base, no war declared", 0xE67E22),
    }[verdict]
    embed = discord.Embed(title=title, color=color, description=(
        f"**{esc(e['shooter'])}** ({esc(e['attackers']) or 'no faction'}) fired a {esc(e['weapon'])} near "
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


async def raise_alert(e, verdict):
    flag = f"<@&{ADMIN_ROLE}>" if verdict != WAR else ""
    for channel, text, embed in ((ADMIN_CHANNEL, flag, admin_embed(e, verdict)),
                                 (WAR_CHANNEL, public_text(e, verdict), None)):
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
        await announce(text)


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


war = app_commands.Group(name="war", description="Declare and end wars")
faction = app_commands.Group(name="faction", description="Link in-game factions to Discord roles")
server = app_commands.Group(name="server", description="Control the game server (admins)")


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


async def pick_war(i, typed):
    choices = [(f"{w['attacker']} vs {w['defender']}"[:100], w["id"]) for w in state.active(now())]
    return [app_commands.Choice(name=n, value=v) for n, v in choices if typed.casefold() in n.casefold()][:25]


@war.command(name="declare", description="Declare war on another faction. Raids can start right away.")
@app_commands.autocomplete(target=pick_faction)
async def war_declare(i: discord.Interaction, target: str):
    mine = state.factions_for_roles({r.id for r in i.user.roles})
    enemy = state.faction(target)
    if len(mine) != 1:
        return await say(i, "You need a faction role to declare war. Ask an admin." if not mine
                         else "You have more than one faction role, so I can't tell who is declaring.")
    if not enemy:
        return await say(i, "I don't know that faction. Try `/faction list`.")
    if enemy == mine[0]:
        return await say(i, "You can't declare war on yourself.")
    if state.war_between(mine[0], enemy, now()):
        return await say(i, "You're already at war with them.")
    w = state.declare(mine[0], enemy, now(), WAR_HOURS)
    await say(i, f"{ping(enemy)} **{esc(mine[0])}** has declared war on **{esc(enemy)}**! "
                 f"Raids can start now, as long as at least one defender is online. "
                 f"Ends <t:{w['end']}:R> unless `/war end` is used first.", private=False)
    if i.channel_id != WAR_CHANNEL:
        await post(WAR_CHANNEL, f"**{esc(mine[0])}** has declared war on **{esc(enemy)}**! Ends <t:{w['end']}:R>.")
    await announce(f"WAR: {mine[0]} has declared war on {enemy}!")


@war.command(name="end", description="Attackers: call it off. Defenders: offer peace. Admins: end any war.")
@app_commands.rename(war_id="war")
@app_commands.autocomplete(war_id=pick_war)
async def war_end(i: discord.Interaction, war_id: int):
    w = next((w for w in state.active(now()) if w["id"] == war_id), None)
    if not w:
        return await say(i, "That war isn't active. Pick one from the list.")
    mine = state.factions_for_roles({r.id for r in i.user.roles})
    both = f"{ping(w['attacker'])} {ping(w['defender'])}"
    if w["attacker"] in mine:
        how = f"{w['attacker']} ended it"
    elif w["defender"] in mine and not is_admin(i.user):
        return await say(i, f"{ping(w['attacker'])} **{esc(w['defender'])}** offers peace. "
                            f"To accept, run `/war end`. Until then the war is still on.", private=False)
    elif is_admin(i.user):
        how = "ended by an admin"
    else:
        return await say(i, "Only the two factions or an admin can end this war.")
    state.end(w, now())
    text = f"The war between {w['attacker']} and {w['defender']} is over ({how})."
    await say(i, f"{both} {esc(text)}", private=False)
    if i.channel_id != WAR_CHANNEL:
        await post(WAR_CHANNEL, esc(text))
    await announce(text)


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


async def run_power(i, signal, warn):
    if not await admin_only(i):
        return
    if not panel.ready:
        return await say(i, "The host panel isn't set up in config.ini.")
    await i.response.defer()
    try:
        if warn:
            word = "restarting" if signal == "restart" else "shutting down"
            await i.followup.send(f"Server {word} in 60 seconds.")
            await announce(f"Server {word} in 60 seconds. Get somewhere safe.")
            await asyncio.sleep(60)
        await asyncio.to_thread(panel.power, signal)
        await i.followup.send(f"Sent `{signal}` to the server.")
    except PanelError as err:
        await i.followup.send(f"Failed: {err}.")


@server.command(name="start", description="Admin: start the server")
async def server_start(i: discord.Interaction):
    await run_power(i, "start", warn=False)


@server.command(name="stop", description="Admin: stop the server after a 60 second warning")
async def server_stop(i: discord.Interaction):
    await run_power(i, "stop", warn=True)


@server.command(name="restart", description="Admin: restart the server after a 60 second warning")
async def server_restart(i: discord.Interaction):
    await run_power(i, "restart", warn=True)


@server.command(name="status", description="Is the server up?")
async def server_status(i: discord.Interaction):
    if not panel.ready:
        return await say(i, "The host panel isn't set up in config.ini.")
    await i.response.defer(ephemeral=True)
    try:
        await i.followup.send(f"Server is **{await asyncio.to_thread(panel.status)}**.")
    except PanelError as err:
        await i.followup.send(f"Failed: {err}.")


client = Client()

if __name__ == "__main__":
    token = cfg["discord"].get("token", "").strip()
    if not token:
        sys.exit("config.ini: [discord] token is empty")
    client.run(token)
