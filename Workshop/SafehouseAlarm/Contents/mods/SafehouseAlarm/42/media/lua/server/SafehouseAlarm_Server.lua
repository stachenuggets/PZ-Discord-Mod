-- Logs gunfire near safehouses the shooter doesn't belong to, players found inside or right
-- next to a safehouse they don't belong to (catches raids with no shooting), and each step
-- of the game's own safehouse wars.
-- Output: Zomboid/mod_storage/safehousealarm/SafehouseAlarm.log (B42 redirects getFileWriter there), tab separated. Alert radius and
-- cooldown live in the bot's config.ini, so tuning needs no mod update.
if not isServer() then return end

local MAX_DISTANCE = 100     -- tiles; the bot filters down from here
local THROTTLE = 10         -- seconds between shot lines per shooter + safehouse
local PRESENCE_DISTANCE = 5   -- tiles from the safehouse boundary that count as "at the base"
local PRESENCE_EVERY = 15    -- seconds between position checks
local PRESENCE_THROTTLE = 60 -- seconds between presence lines per player + safehouse
local WAR_EVERY = 2          -- seconds between war state checks

local lastLogged = {}

local function clean(value)
    return (string.gsub(tostring(value or ""), "[\t\r\n]", " "))
end

local function factionOf(name)
    local faction = Faction.getPlayerFaction(name)
    return faction and faction:getName() or ""
end

-- Safehouse members, plus anyone in the owner's faction.
local function belongs(house, name)
    if house:getOwner() == name or house:getPlayers():contains(name) then return true end
    local faction = factionOf(name)
    return faction ~= "" and faction == factionOf(house:getOwner())
end

-- Distance in tiles from a point to the safehouse rectangle. 0 = inside.
local function distanceTo(house, x, y)
    local dx = math.max(house:getX() - x, 0, x - (house:getX() + house:getW()))
    local dy = math.max(house:getY() - y, 0, y - (house:getY() + house:getH()))
    return math.sqrt(dx * dx + dy * dy)
end

local function membersOnline(house)
    local players = getOnlinePlayers()
    local count = 0
    for i = 0, players:size() - 1 do
        if belongs(house, players:get(i):getUsername()) then count = count + 1 end
    end
    return count
end

local function writeLine(fields)
    for i = 1, #fields do fields[i] = clean(fields[i]) end
    local writer = getFileWriter("SafehouseAlarm.log", true, true)
    if writer then
        writer:write(table.concat(fields, "\t") .. "\n")
        writer:close()
    end
end

-- kind is "shot" or "presence"; the bot reads it as the 13th field.
local function logLine(kind, now, name, weaponName, x, y, z, house, dist)
    writeLine({
        now, name, weaponName,
        math.floor(x), math.floor(y), math.floor(z),
        house:getOwner(), house:getTitle(),
        math.floor(dist), membersOnline(house),
        factionOf(name), factionOf(house:getOwner()),
        kind,
    })
end

local function onShot(player)
    -- Don't trust the client: the server must also see a gun in hand.
    local weapon = player:getPrimaryHandItem()
    if not weapon or not instanceof(weapon, "HandWeapon") or not weapon:isRanged() then return end

    local name = player:getUsername()
    local x, y, z = player:getX(), player:getY(), player:getZ()
    local now = getTimestamp()
    local houses = SafeHouse.getSafehouseList()
    local nearby = {}

    for i = 0, houses:size() - 1 do
        local house = houses:get(i)
        local dist = distanceTo(house, x, y)
        if belongs(house, name) then
            if dist == 0 then return end -- firing from inside their own base
        elseif dist <= MAX_DISTANCE then
            table.insert(nearby, { house = house, dist = dist })
        end
    end

    for _, entry in ipairs(nearby) do
        local house = entry.house
        local key = name .. "|" .. tostring(house:getX()) .. "," .. tostring(house:getY())
        if not lastLogged[key] or now - lastLogged[key] >= THROTTLE then
            lastLogged[key] = now
            logLine("shot", now, name, weapon:getDisplayName(), x, y, z, house, entry.dist)
        end
    end
end

-- Anyone standing at (within PRESENCE_DISTANCE of) a safehouse that isn't theirs, shooting or not.
local lastCheck = 0
local function checkPresence()
    local now = getTimestamp()
    if now - lastCheck < PRESENCE_EVERY then return end
    lastCheck = now

    local players = getOnlinePlayers()
    local houses = SafeHouse.getSafehouseList()
    if not players or players:size() == 0 or houses:size() == 0 then return end

    for i = 0, players:size() - 1 do
        local player = players:get(i)
        local name = player:getUsername()
        local x, y, z = player:getX(), player:getY(), player:getZ()
        for j = 0, houses:size() - 1 do
            local house = houses:get(j)
            local dist = distanceTo(house, x, y)
            if dist <= PRESENCE_DISTANCE and not belongs(house, name) then
                local key = "in|" .. name .. "|" .. tostring(house:getX()) .. "," .. tostring(house:getY())
                if not lastLogged[key] or now - lastLogged[key] >= PRESENCE_THROTTLE then
                    lastLogged[key] = now
                    logLine("presence", now, name, "-", x, y, z, house, dist)
                end
            end
        end
    end
end

-- The game has no Lua event for wars, so poll them. The bot reads these lines by their
-- second field, "war". "seconds" is the time left on the war's current timer.
local wars = {} -- "safehouse id|attacker" -> what was last seen
local lastWarCheck = 0

local function logWar(state, war, seconds)
    writeLine({
        getTimestamp(), "war", state, war.id, war.attacker, war.attackerFaction,
        war.owner, war.ownerFaction, war.title, seconds,
    })
end

-- Cooldown per safehouse, kept in ModData so it survives restarts.
local function cooldowns()
    return ModData.getOrCreate("SafehouseAlarm_Cooldowns")
end

local function startCooldown(houseId)
    local options = SandboxVars.SafehouseAlarm
    local minutes = options and options.WarCooldownMinutes or 1440
    cooldowns()[tostring(houseId)] = getTimestamp() + minutes * 60
end

-- The game uses one countdown (WarStartDelay) for both answering a claim and preparing.
-- Once a claim is accepted, restart it as the preparation time. Runs every tick so that a
-- last-second accept is caught before the old countdown starts the war.
local function startPreparation()
    local options = SandboxVars.SafehouseAlarm
    local minutes = options and options.WarPrepMinutes or 15
    if minutes <= 0 then return end

    for _, seen in pairs(wars) do
        if seen.state == "Claimed" and not seen.prepared then
            local war = WarManager.getWar(seen.id, seen.attacker)
            if war and war:getState():name() == "Accepted" then
                local start = GameTime.getServerTimeMills() + minutes * 60000
                war:setTimestamp(start)
                WarManager.updateWar(seen.id, seen.attacker, State.Accepted, start) -- resends to players
                seen.prepared = true
            end
        end
    end
end

-- The game doesn't keep wars across a restart, so they're saved in ModData. Deadlines are
-- stored as clock time ("endsAt") because the game's war timer restarts with the server.
local restored = false

local function saveWars()
    local store = ModData.getOrCreate("SafehouseAlarm_Wars")
    local gone = {}
    for key in pairs(store) do
        if not wars[key] then table.insert(gone, key) end
    end
    for _, key in ipairs(gone) do store[key] = nil end

    for key, seen in pairs(wars) do
        local left = math.floor((seen.deadline - GameTime.getServerTimeMills()) / 1000)
        store[key] = {
            id = seen.id, attacker = seen.attacker, attackerFaction = seen.attackerFaction,
            owner = seen.owner, ownerFaction = seen.ownerFaction, title = seen.title,
            state = seen.state, prepared = seen.prepared, endsAt = getTimestamp() + left,
        }
    end
end

local function safehouseExists(id)
    local houses = SafeHouse.getSafehouseList()
    for i = 0, houses:size() - 1 do
        if houses:get(i):getOnlineID() == id then return true end
    end
    return false
end

local function restoreWars()
    for key, saved in pairs(ModData.getOrCreate("SafehouseAlarm_Wars")) do
        if safehouseExists(saved.id) then
            local state, left = saved.state, saved.endsAt - getTimestamp()
            -- A war whose preparation ran out while the server was down has begun.
            if state == "Accepted" and left <= 0 then
                state, left = "Started", left + getServerOptions():getInteger("WarDuration")
            end
            local seen = {
                id = saved.id, attacker = saved.attacker, attackerFaction = saved.attackerFaction,
                owner = saved.owner, ownerFaction = saved.ownerFaction, title = saved.title,
                state = saved.state, prepared = saved.prepared,
                deadline = GameTime.getServerTimeMills() + left * 1000,
            }
            if left > 0 then
                WarManager.updateWar(seen.id, seen.attacker, State[state], seen.deadline)
            elseif seen.state == "Claimed" then
                -- Nobody could answer while the server was down: drop it without damage.
                seen.deadline = math.huge
            end
            -- An accepted war that would also have finished during the downtime is just dropped.
            if left > 0 or seen.state ~= "Accepted" then
                wars[key] = seen -- the next check reports anything that changed
            end
        end
    end
end

local function checkWars()
    local now = getTimestamp()
    if now - lastWarCheck < WAR_EVERY then return end
    lastWarCheck = now

    if not restored then
        restored = true
        restoreWars()
    end

    -- A claim needs the attacker online, so this finds every new one.
    local players = getOnlinePlayers()
    local houses = SafeHouse.getSafehouseList()
    for i = 0, players:size() - 1 do
        local name = players:get(i):getUsername()
        for j = 0, houses:size() - 1 do
            local house = houses:get(j)
            local id = house:getOnlineID()
            local key = id .. "|" .. name
            local war = not wars[key] and WarManager.getWar(id, name)
            local state = war and war:getState():name()
            if state and state ~= "Ended" then
                local seen = {
                    id = id, attacker = name, attackerFaction = factionOf(name),
                    owner = house:getOwner(), ownerFaction = factionOf(house:getOwner()),
                    title = house:getTitle(),
                }
                local left = (cooldowns()[tostring(id)] or 0) - now
                if state == "Claimed" and left > 0 then
                    -- Ending a claim removes it without damaging the safehouse.
                    WarManager.updateWar(id, name, State.Ended, GameTime.getServerTimeMills())
                    logWar("Cooldown", seen, left)
                    sendServerCommand(players:get(i), "SafehouseAlarm", "cooldown",
                        { minutes = math.ceil(left / 60) })
                else
                    wars[key] = seen
                end
            end
        end
    end

    local finished = {}
    for key, seen in pairs(wars) do
        local war = WarManager.getWar(seen.id, seen.attacker)
        local state = war and war:getState():name()
        if state and state ~= "Ended" then
            seen.deadline = war:getTimestamp()
            -- Blocked is only the cooldown after a cancel, which was already reported.
            if state ~= seen.state and state ~= "Blocked" then
                local left = math.floor((seen.deadline - GameTime.getServerTimeMills()) / 1000)
                logWar(state, seen, math.max(left, 0))
            end
            seen.state = state
        else
            if seen.state == "Started" then
                logWar("Ended", seen, 0)
            elseif seen.state == "Claimed" and GameTime.getServerTimeMills() >= seen.deadline then
                logWar("Lapsed", seen, 0) -- nobody answered in time
            elseif seen.state == "Claimed" or seen.state == "Accepted" then
                logWar("Canceled", seen, 0) -- an admin ended it before it started
            end
            -- A cancelled or admin-ended claim doesn't start a cooldown.
            if seen.state == "Started" or seen.state == "Refused"
                or (seen.state == "Claimed" and GameTime.getServerTimeMills() >= seen.deadline) then
                startCooldown(seen.id)
            end
            table.insert(finished, key)
        end
    end
    for _, key in ipairs(finished) do wars[key] = nil end
    saveWars()
end

Events.OnClientCommand.Add(function(module, command, player, args)
    if module == "SafehouseAlarm" and command == "shot" and player then onShot(player) end
end)

Events.OnTick.Add(checkPresence)
Events.OnTick.Add(startPreparation) -- before checkWars, so it logs the new time
Events.OnTick.Add(checkWars)
