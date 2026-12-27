-- Tells the server "I fired a gun". The server works out everything else.
local lastSent = {}

local function onAttack(player, weapon)
    if not isClient() then return end
    if not player or not weapon or not instanceof(player, "IsoPlayer") then return end
    if not player:isLocalPlayer() or not weapon:isRanged() then return end

    local id = player:getPlayerNum()
    local now = getTimestampMs()
    if lastSent[id] and now - lastSent[id] < 2000 then return end
    lastSent[id] = now
    sendClientCommand(player, "SafehouseAlarm", "shot", {})
end

-- Both fire around a shot; the throttle above removes the duplicate.
Events.OnWeaponSwing.Add(onAttack)
Events.OnWeaponSwingHitPoint.Add(onAttack)

-- The game only offers a war claim when you right-click the safehouse itself. This lists
-- every safehouse you can claim against, wherever you are. The server still validates it.
local function factionName(username)
    local faction = Faction.getPlayerFaction(username)
    return faction and faction:getName()
end

local function declareWar(houseId, username)
    sendWarManagerUpdate(houseId, username, State.Claimed)
end

local function addWarMenu(playerNum, context, worldobjects, test)
    if test or not isClient() or not getServerOptions():getBoolean("War") then return end
    local player = getSpecificPlayer(playerNum)
    if not player then return end
    local username = player:getUsername()
    if WarManager.isWarClaimed(username) then return end -- one claim at a time

    local mine = factionName(username)
    local houses = SafeHouse.getSafehouseList()
    local menu
    for i = 0, houses:size() - 1 do
        local house = houses:get(i)
        local theirs = factionName(house:getOwner())
        -- By name: playerAllowed(player) is true for admins at every safehouse, which empties the list.
        if not house:playerAllowed(username) and not (mine and mine == theirs) then
            if not menu then
                local option = context:addOption("Declare war", nil, nil)
                menu = ISContextMenu:getNew(context)
                context:addSubMenu(option, menu)
            end
            local label = house:getOwner() .. (theirs and " [" .. theirs .. "]" or "") .. ": " .. house:getTitle()
            menu:addOption(label, house:getOnlineID(), declareWar, username)
        end
    end
end

Events.OnFillWorldObjectContextMenu.Add(addWarMenu)

Events.OnServerCommand.Add(function(module, command, args)
    if module ~= "SafehouseAlarm" or command ~= "cooldown" then return end
    local player = getPlayer()
    if player then
        player:setHaloNote("That safehouse is on war cooldown: " .. args.minutes .. " min left", 255, 80, 80, 300)
    end
end)
