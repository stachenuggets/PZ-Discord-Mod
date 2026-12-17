"""War rules and saved state. No Discord or network code in here."""
import json
import os

WAR, OFFLINE, NO_WAR = "war", "offline", "no_war"
WAR_STATES = ("Claimed", "Accepted", "Started", "Refused", "Canceled", "Lapsed", "Ended", "Cooldown")


def parse(line):
    """One line of SafehouseAlarm.log -> dict, or None if malformed. kind is "shot", "presence" or "war"."""
    parts = line.rstrip("\r\n").split("\t")
    if len(parts) == 10 and parts[1] == "war":
        return parse_war(parts)
    if len(parts) not in (12, 13):  # 12 = older lines, always gunfire
        return None
    kind = parts[12] if len(parts) == 13 else "shot"
    if kind not in ("shot", "presence"):
        return None
    try:
        # Lua may print numbers as 123, 123.0 or 1.7E9
        nums = [int(float(parts[i])) for i in (0, 3, 4, 5, 8, 9)]
    except (ValueError, OverflowError):  # OverflowError: "inf"
        return None
    event = dict(zip(("time", "x", "y", "z", "dist", "online"), nums))
    event.update(shooter=parts[1], weapon=parts[2], owner=parts[6], title=parts[7],
                 attackers=parts[10], defenders=parts[11], kind=kind)
    return event


def parse_war(parts):
    if parts[2] not in WAR_STATES:
        return None
    try:
        time, house, seconds = (int(float(parts[i])) for i in (0, 3, 9))
    except (ValueError, OverflowError):
        return None
    return {"kind": "war", "time": time, "state": parts[2], "house": house, "seconds": seconds,
            "user": parts[4], "faction": parts[5], "owner": parts[6], "defenders": parts[7], "title": parts[8]}


class State:
    def __init__(self, path):
        self.path = path
        self.factions = {}  # in-game name -> Discord role id
        self.wars = []      # ended wars are kept as history
        self.log_pos = None
        self.recent = {}    # alert cooldowns, not saved
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.factions, self.wars, self.log_pos = data["factions"], data["wars"], data["log_pos"]

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"factions": self.factions, "wars": self.wars, "log_pos": self.log_pos}, f, indent=1)
        os.replace(tmp, self.path)

    def faction(self, name):
        """Registered spelling of a faction name, ignoring case."""
        wanted = name.strip().casefold()
        return next((n for n in self.factions if n.casefold() == wanted), None)

    def factions_for_roles(self, role_ids):
        return [n for n, role in self.factions.items() if role in role_ids]

    def active(self, now):
        return [w for w in self.wars if w["ended"] is None and w["start"] <= now < w["end"]]

    def war_for(self, event):
        """The war that lets this shooter raid this safehouse at that moment, if any."""
        for w in self.wars:
            stop = w["end"] if w["ended"] is None else w["ended"]
            side = w.get("user") == event["shooter"] or (
                w.get("faction") and w["faction"] == event["attackers"])
            if (side and w.get("owner") == event["owner"] and w.get("title") == event["title"]
                    and w["start"] <= event["time"] < stop):
                return w
        return None

    def returning_fire(self, event):
        """True for a defender's gunfire near the attackers' base while their war is running."""
        for w in self.wars:
            stop = w["end"] if w["ended"] is None else w["ended"]
            defending = w.get("owner") == event["shooter"] or (
                event["attackers"] and event["attackers"] == w.get("defender"))
            attackers_base = w.get("user") == event["owner"] or (
                w.get("faction") and w["faction"] == event["defenders"])
            if defending and attackers_base and w["start"] <= event["time"] < stop:
                return True
        return False

    def _open_war(self, event):
        return next((w for w in self.wars if w["ended"] is None
                     and w.get("house") == event["house"] and w.get("user") == event["user"]), None)

    def start_war(self, event):
        """Record a war the game has started. None if it's already recorded."""
        if self._open_war(event):
            return None
        war = {"id": len(self.wars) + 1, "house": event["house"], "user": event["user"],
               "faction": event["faction"], "attacker": event["faction"] or event["user"],
               "defender": event["defenders"] or event["owner"], "owner": event["owner"],
               "title": event["title"], "start": event["time"],
               "end": event["time"] + event["seconds"], "ended": None}
        self.wars.append(war)
        self.save()
        return war

    def end_war(self, event):
        """Close the recorded war. None if there isn't an open one."""
        war = self._open_war(event)
        if war:
            war["ended"] = event["time"]
            self.save()
        return war

    def expire(self, now):
        done = [w for w in self.wars if w["ended"] is None and now >= w["end"]]
        for w in done:
            w["ended"] = w["end"]
        if done:
            self.save()
        return done

    def judge(self, event, radius, cooldown):
        """WAR, OFFLINE or NO_WAR if this shot deserves an alert, else None."""
        if event["dist"] > radius:
            return None
        a = event["attackers"]
        war = self.war_for(event)
        # Fighting back isn't a raid. Being at their base still shows up as presence.
        if not war and event["kind"] == "shot" and self.returning_fire(event):
            return None
        verdict = NO_WAR if not war else WAR if event["online"] else OFFLINE
        key = (event["kind"], a or event["shooter"], event["owner"], event["title"], verdict)
        if key in self.recent and event["time"] - self.recent[key] < cooldown:
            return None
        self.recent[key] = event["time"]
        return verdict
