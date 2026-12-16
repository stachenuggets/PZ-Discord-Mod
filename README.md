# Zomboid War Bot (Build 42)

A mod logs gunfire near claimed safehouses. A Discord bot handles wars and raid pings. Starting and stopping the server is left to the host's own bot.

## Commands
| Command | Who | Does |
|---|---|---|
| `/war declare` | Anyone with a faction role | Starts a war right away |
| `/war end` | Attackers | Ends it |
| `/war end` | Defenders | Offers peace; attackers run `/war end` to accept |
| `/war end` | Admins | Ends any war |
| `/war list`, `/faction list` | Anyone | Info |
| `/server say` | Message role only | Broadcasts a message to everyone in the game |
| `/faction link`, `/faction unlink` | Admins | Ties an in-game faction to a Discord role |

## What happens on gunfire near a base
| Situation | Defenders | Admins |
|---|---|---|
| War on, a defender online | Pinged | Logged, no ping |
| War on, nobody online | Pinged | Pinged: possible rule break |
| No war | Pinged, shooter not named | Pinged, full details |

## What happens when someone is found at a base
The mod also checks every 15 seconds for players standing inside, or within 5 tiles of, a safehouse that isn't theirs, shooting or not.
This catches raids with melee, sledgehammers or just looting. These alerts go to the **admin channel only**, never
the public one, so finding a base doesn't announce it to everyone. Admins are pinged when no defender is online, or when there is no war.

## Setup
### 1. Mod
1. Copy `Workshop/SafehouseAlarm` into `Zomboid/Workshop/` on your own PC.
2. In the game's main menu, open Workshop and upload it (it's set to unlisted).
3. On the server, add the Workshop ID to `WorkshopItems=` and `SafehouseAlarm` to `Mods=`, then restart.

### 2. Discord app
1. discord.com/developers > New Application > Bot > Reset Token. Put the token in `bot/config.ini`.
2. OAuth2 > URL Generator: scopes `bot` and `applications.commands`; permissions View Channels,
   Send Messages, Embed Links, Mention Everyone (needed to ping roles). Open the URL to invite it.
3. Make sure it can see both channels. Keep the admin channel private: it shows coordinates.

### 3. Host
1. `[log]`: copy the SFTP or FTP details from your host's panel. `path` is where
   `Zomboid/mod_storage/safehousealarm/SafehouseAlarm.log` sits (Build 42 redirects mod files there); the file appears after the first logged shot.
2. Copy `bot/example.config.ini` to `bot/config.ini` and fill it in.

### 4. In-game messages (optional)
Set `message_role_id` in `[discord]` to the role allowed to use `/server say`, and fill `[rcon]` with
the server's RCON host, port and password (the same `RCON_PASSWORD` the server is started with).
Leave either blank and the command stays off. Starting and stopping stays with the host's bot.

### 5. Run
Needs Python 3.10+ on a machine that stays on (a rented game server usually can't run it).

    cd bot
    pip install -r requirements.txt
    python bot.py

### 6. Factions
Each group makes an in-game faction. Run `/faction link` with its exact name and Discord role.
If a faction isn't linked, its raids still reach admins but it can't be pinged.

## Game settings to check
The bot tracks wars; it doesn't change what the game allows. Safehouse settings in the server .ini
(trespass, loot, PVP) must allow raiding all the time, or raiders will be locked out even during a war.
Leave the game's own `War=` off so there aren't two war systems.

Keep `config.ini` private. It holds your bot token, host password and RCON password.
