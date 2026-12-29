# Safehouse Alarm (Project Zomboid Build 42)

Know when a base is being raided, even when its owners are offline. This project has two parts:

| Part | Where it runs | What it does |
|---|---|---|
| **Safehouse Alarm mod** | Your game server and its players ([Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3856954545)) | Logs wars, gunfire near safehouses and outsiders at a base. Adds **Declare war** from anywhere, preparation time and cooldowns |
| **Discord bot** (`bot/`) | Any computer that stays on | Reads that log and posts war announcements and raid alerts |

The mod is for multiplayer servers. The war features work without the bot, but Discord alerts need both parts.

- [Before you start](#before-you-start)
- [Step 1: Install the mod](#step-1-install-the-mod)
- [Step 2: Create the Discord bot](#step-2-create-the-discord-bot)
- [Step 3: Prepare your Discord server](#step-3-prepare-your-discord-server)
- [Step 4: Install and configure the bot](#step-4-install-and-configure-the-bot)
- [Step 5: Run the bot](#step-5-run-the-bot)
- [Step 6: Link factions](#step-6-link-factions)
- [Step 7: Test it](#step-7-test-it)
- [How it works](#how-it-works): [commands](#commands), [wars](#wars), [alerts](#alerts)
- [Troubleshooting](#troubleshooting)
- [Updating](#updating)

## Before you start

You need:

- A Build 42 multiplayer server whose settings you can edit.
- Admin rights on your Discord server.
- Python 3.10 or newer on a computer that stays on. A rented game server usually can't run the bot.
- A way for the bot to read the server's files: SFTP or FTP details from your host's panel, or the bot running on the same machine as the server.

## Step 1: Install the mod

1. Stop the server and open its `.ini` file.
2. Add the Workshop ID to `WorkshopItems=` and the mod ID to `Mods=`. Separate entries with `;` and write the mod ID in the same format as the mods already listed.

   ```ini
   WorkshopItems=3856954545
   Mods=SafehouseAlarm
   ```

3. In the same file, change these settings:

   ```ini
   War=true
   SafehouseAllowTrepass=false
   SafehouseAllowLoot=false
   WarStartDelay=300
   WarDuration=86400
   WarSafehouseHitPoints=3
   ```

   | Setting | What it does |
   |---|---|
   | `War` | Turns on the game's safehouse wars. Without it, **Declare war** doesn't appear |
   | `SafehouseAllowTrepass` | `false` keeps outsiders out unless a war is on. "Trepass" is how the game spells it |
   | `SafehouseAllowLoot` | `false` stops outsiders taking items unless a war is on |
   | `WarStartDelay` | Seconds the owner has to answer a claim. 300 is 5 minutes |
   | `WarDuration` | Seconds a war lasts. 86400 is 24 hours |
   | `WarSafehouseHitPoints` | Refused or unanswered claims a safehouse can take before it is removed |

4. Optional: change these on the **Safehouse Alarm** page of the sandbox options.

   | Option | Default | What it does |
   |---|---|---|
   | War preparation (minutes) | 15 | Time between a claim being accepted and the war starting. 0 uses what is left of the answer countdown |
   | War cooldown (minutes) | 1440 (24 hours) | Time before the same safehouse can be claimed again. 0 turns it off |

5. Start the server.

## Step 2: Create the Discord bot

1. Open <https://discord.com/developers/applications> and choose **New Application**.
2. On the **Bot** page, choose **Reset Token** and copy the token. You need it in step 4. Anyone who has it controls your bot, so never post it.
3. On the **OAuth2** page, open the **URL Generator** and tick:
   - Scopes: `bot` and `applications.commands`
   - Bot permissions: **View Channels**, **Send Messages**, **Embed Links** and **Mention Everyone** (needed to ping roles)
4. Open the generated URL and add the bot to your Discord server.

The bot doesn't need any of the privileged intents.

## Step 3: Prepare your Discord server

1. Make two text channels and make sure the bot can see and post in both:
   - A **war channel** that everyone can read.
   - An **admin channel** that only staff can read. It shows player names and coordinates.
2. Make a role for each faction, or use ones you already have. You also need an admin role.
3. Turn on **Developer Mode** in your Discord settings (under Advanced).
4. Right-click your server, both channels and the admin role, and use **Copy ID** on each. You need these IDs in the next step.

## Step 4: Install and configure the bot

1. Download this project (**Code > Download ZIP**, then extract it) or clone it:

   ```
   git clone https://github.com/stachenuggets/PZ-Discord-Mod.git
   ```

2. Open a terminal in the `bot` folder and install what it needs:

   ```
   pip install -r requirements.txt
   ```

3. Copy `example.config.ini` to `config.ini` and fill it in as below.

**`[discord]`**

| Setting | Value |
|---|---|
| `token` | The bot token from step 2 |
| `guild_id` | Your Discord server's ID |
| `war_channel_id` | The public war channel's ID |
| `admin_channel_id` | The private admin channel's ID |
| `admin_role_id` | The admin role's ID. It is pinged for possible rule breaks and can link factions |
| `message_role_id` | Optional. The role allowed to use `/server say`. Blank turns the command off |

**`[rules]`**

| Setting | Value |
|---|---|
| `radius` | How close to a base, in tiles, counts for an alert. Default 5, maximum 100. Outsiders who aren't shooting are only logged within 5 tiles |
| `cooldown` | Seconds before the same attackers and base can alert again. Default 300 |

**`[log]`**

| Setting | Value |
|---|---|
| `type` | `sftp`, `ftp` or `local`. Use `local` when the bot runs on the game server's machine. Prefer `sftp`: plain FTP sends your password unencrypted |
| `host`, `port`, `username`, `password` | From your host's panel. SFTP is often port 22 and FTP port 21, but many hosts use others. Not used for `local` |
| `path` | The full path to `SafehouseAlarm.log`, as your file manager or SFTP program shows it |

Build 42 saves the log at `mod_storage/safehousealarm/SafehouseAlarm.log` inside the server's `Zomboid` data folder. Hosts name that folder differently, for example `/server-data/mod_storage/safehousealarm/SafehouseAlarm.log`. The file doesn't exist until the mod logs its first event.

**`[rcon]`** is optional and only used by `/server say`. Enter the server's RCON host, port and password. Leave the host or password blank to turn it off.

**Keep `config.ini` private.** It holds your bot token, host password and RCON password. Git ignores it so it can't be committed by accident.

## Step 5: Run the bot

In the `bot` folder:

```
python bot.py
```

It prints `Logged in as ...` when it connects. Leave the window open: alerts stop when the bot stops. It checks the log every 10 seconds.

On its first start the bot skips anything already in the log. After that it remembers its place, so events logged while it was off are posted when it comes back.

## Step 6: Link factions

1. Each group makes a faction in game.
2. In Discord, someone with the admin role runs `/faction link` with the faction's exact in-game name and its Discord role.
3. Check the result with `/faction list`.

Each role can be linked to one faction. If a faction isn't linked, its raids are still posted, but nobody in it is pinged.

## Step 7: Test it

1. Have a player stand inside or within 5 tiles of a safehouse they don't belong to. They must not be in its owner's faction either.
2. Wait about 30 seconds. An alert should appear in the **admin channel**.
3. Have them fire a gun next to it. An alert should appear in **both** channels.

Members of a safehouse, and anyone in its owner's faction, never set off alerts at that base.

## How it works

### Commands

| Command | Who | Does |
|---|---|---|
| `/war list` | Anyone | Shows active wars |
| `/faction list` | Anyone | Shows linked factions |
| `/faction link`, `/faction unlink` | Admin role | Ties an in-game faction to a Discord role, or removes the link |
| `/server say` | Message role | Broadcasts a message to everyone in the game |

The bot doesn't start or stop the game server.

### Wars

Wars use the game's own safehouse war system. Right-click anywhere in game, choose **Declare war** and pick a safehouse. You can have one claim at a time. The bot posts each step in the war channel.

| Step | What it means |
|---|---|
| Claimed | The safehouse owner has `WarStartDelay` to accept or refuse |
| Accepted | Preparation time runs, then the war starts |
| War is on | Attackers can get in and loot until `WarDuration` is up |
| Refused or not answered | The safehouse takes a hit. At `WarSafehouseHitPoints` hits the claim is removed |
| Called off or over | Cancelled, ended by an admin, or out of time |

- The owner doesn't have to be online for a claim, so an offline owner's safehouse can take hits.
- A war covers one safehouse, not every base the faction owns.
- With Jeeve's Claims installed, the attacker's faction can crowbar the safehouse's doors and windows while the war is on.
- Wars are saved with the world and restored after a restart. Time the server is down still counts.
- After a war is over, refused or unanswered, the safehouse can't be claimed again until the cooldown ends. A claim made in that time is dropped without damage.

### Alerts

**Gunfire near a base** is posted in both channels:

| Situation | War channel | Admin channel |
|---|---|---|
| War on, a defender online | Defenders pinged | Logged, no ping |
| War on, no defenders online | Defenders pinged | Admins pinged: possible rule break |
| No war | Defenders pinged, shooter not named | Admins pinged, full details |

While a war is on, defenders firing near the attackers' bases doesn't raise an alert.

**An outsider at a base** is posted in the admin channel only, so finding a base doesn't announce it to everyone. The mod checks every 15 seconds for players inside or within 5 tiles of a safehouse that isn't theirs. This catches raids with melee weapons, sledgehammers or just looting. Admins are pinged when there is no war or no defender is online.

Admin alerts include the player, distance, number of defenders online and a `/teleportto` command.

## Troubleshooting

| Problem | What to check |
|---|---|
| Bot is online but never posts | Check `path` first. A wrong path gives **no error**, because the bot treats a missing file as "nothing logged yet". Find the file in your file manager and copy its exact path |
| `SafehouseAlarm.log` doesn't exist | It appears after the first event. Do the test in step 7, and check that the mod is in both `Mods=` and `WorkshopItems=` |
| `Can't read the raid log: ...` | Wrong host, port, username or password, or the host is down. The bot keeps retrying |
| Same message, with `BadHostKeyException` | Your host's SFTP key changed. If you know why (for example, the server was moved), delete `bot/known_hosts` and restart the bot |
| `config.ini: ... must be a number` | An ID is missing or isn't a number. Copy it again with Developer Mode on |
| `Couldn't post to channel ...` | The bot can't see or post in that channel, or lacks Embed Links |
| Alerts appear but nobody is pinged | Link the faction with its exact name, and give the bot Mention Everyone |
| Slash commands don't show up | Check `guild_id`, invite the bot again with `applications.commands`, then restart Discord |
| `/server say` fails | Check `message_role_id` and `[rcon]`, and that the bot's computer can reach the RCON port |
| **Declare war** is missing | Set `War=true`. It also stays hidden while you have an open claim, or when there is no other faction's or player's safehouse to claim |

## Updating

- **Mod:** Steam updates it. Restart the server so it matches the players' version.
- **Bot:** stop it, replace the files in `bot/` (or run `git pull`), run `pip install -r requirements.txt` again and start it. Keep `config.ini` and `state.json`. `state.json` holds your faction links and war history.

## For developers

The mod is in `Workshop/SafehouseAlarm`. Copy that folder to `Zomboid/Workshop/` on your PC to upload it from the game's Workshop menu. In the bot, `logic.py` holds the war rules, `host.py` reads the log and talks to RCON, and `bot.py` is the Discord side.
