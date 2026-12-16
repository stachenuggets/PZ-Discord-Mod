-- Logs gunfire near safehouses the shooter doesn't belong to, and players found
-- inside or right next to a safehouse they don't belong to (catches raids with no shooting).
-- Output: Zomboid/mod_storage/safehousealarm/SafehouseAlarm.log (B42 redirects getFileWriter there), tab separated. Alert radius and
-- cooldown live in the bot's config.ini, so tuning needs no mod update.
if not isServer() then return end

local MAX_DISTANCE = 100     -- tiles; the bot filters down from here
local THROTTLE = 10          -- seconds between shot lines per shooter + safehouse
local PRESENCE_DISTANCE = 5   -- tiles from the safehouse boundary that count as "at the base"
local PRESENCE_EVERY = 15    -- seconds between position checks
local PRESENCE_THROTTLE = 60 -- seconds between presence lines per player + safehouse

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

-- kind is "shot" or "presence"; the bot reads it as the 13th field.
local function logLine(kind, now, name, weaponName, x, y, z, house, dist)
    local fields = {
        now, name, weaponName,
        math.floor(x), math.floor(y), math.floor(z),
        house:getOwner(), house:getTitle(),
        math.floor(dist), membersOnline(house),
        factionOf(name), factionOf(house:getOwner()),
        kind,
    }
    for i = 1, 13 do fields[i] = clean(fields[i]) end
    local writer = getFileWriter("SafehouseAlarm.log", true, true)
    if writer then
        writer:write(table.concat(fields, "\t") .. "\n")
        writer:close()
    end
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

Events.OnClientCommand.Add(function(module, command, player, args)
    if module == "SafehouseAlarm" and command == "shot" and player then onShot(player) end
end)

Events.OnTick.Add(checkPresence)
