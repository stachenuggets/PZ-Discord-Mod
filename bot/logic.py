"""War rules and saved state. No Discord or network code in here."""
import json
import os

WAR, OFFLINE, NO_WAR = "war", "offline", "no_war"


def parse(line):
    """One line of SafehouseAlarm.log -> dict, or None if malformed. kind is "shot" or "presence"."""
    parts = line.rstrip("\r\n").split("\t")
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

    def war_between(self, a, b, when):
        pair = {a.casefold(), b.casefold()}
        for w in self.wars:
            stop = w["end"] if w["ended"] is None else w["ended"]
            if {w["attacker"].casefold(), w["defender"].casefold()} == pair and w["start"] <= when < stop:
                return w
        return None

    def declare(self, attacker, defender, now, hours):
        war = {"id": len(self.wars) + 1, "attacker": attacker, "defender": defender,
               "start": now, "end": now + int(hours * 3600), "ended": None}
        self.wars.append(war)
        self.save()
        return war

    def end(self, war, now):
        war["ended"] = now
        self.save()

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
        a, d = event["attackers"], event["defenders"]
        war = self.war_between(a, d, event["time"]) if a and d else None
        verdict = NO_WAR if not war else WAR if event["online"] else OFFLINE
        key = (event["kind"], a or event["shooter"], event["owner"], event["title"], verdict)
        if key in self.recent and event["time"] - self.recent[key] < cooldown:
            return None
        self.recent[key] = event["time"]
        return verdict
